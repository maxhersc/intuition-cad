"""The FreeCAD-free half of `thermal` (docs/sim/thermal.md): what it takes in, the deck
CalculiX is handed, and the `thermal_max` acceptance kind read from a scripted answer.
Runs with no kernel, gmsh or ccx.

What is pinned:

  * the UNITS: the decks are in mm, N and s, so power is mW: 1 W/(m K) is 1, 1 W/(m2 K)
    and 1 W/m2 are 1e-3, 1 W is 1e3 (`fem.py` derives them);
  * the four faces of a C3D10 as CalculiX's manual numbers them for *DFLUX and *FILM
    (1-2-3, 1-4-2, 2-4-3, 3-4-1), and the order of a *FILM line (sink, then h);
  * the solver's integration points: an area and a volume come out exact, curved too;
  * a figure with no source is kept as a guess; a MISSING one is NOT MEASURED naming it;
  * a static deck with no temperatures is what it was before (`test_stress_inputs`).

The real solver against closed forms is `test_kernel_thermal.py` and
`test_kernel_thermal_stress.py`.
"""
import importlib
import importlib.util
import math
import sys

from _harness import ROOT, check, report, section

import acceptance as A

_spec = importlib.util.spec_from_file_location(
    "athena_kernel", ROOT / "kernel" / "athena_kernel" / "__init__.py",
    submodule_search_locations=[str(ROOT / "kernel" / "athena_kernel")])
_pkg = importlib.util.module_from_spec(_spec)
sys.modules["athena_kernel"] = _pkg
_spec.loader.exec_module(_pkg)
fem = importlib.import_module("athena_kernel.fem")
ti = importlib.import_module("athena_kernel.thermal_inputs")

SRC = "brief: the test's own number"


def why(fn, *args, **kwargs):
    """What NOT MEASURED said, as one string; '' when it was taken."""
    try:
        fn(*args, **kwargs)
    except ti.NotMeasured as exc:
        got = exc.args[0]
        return got if isinstance(got, str) else "; ".join(got)
    return ""


NODES = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1), (0.5, 0, 0), (0.5, 0.5, 0), (0, 0.5, 0),
         (0, 0, 0.5), (0, 0.5, 0.5), (0.5, 0, 0.5)]
TET = tuple(range(10))
# the outside faces as 6-node triangles: corners, then the middles of edges 01, 12, 20
TRIS = [(0, 1, 2, 4, 5, 6), (0, 3, 1, 7, 9, 4), (1, 3, 2, 9, 8, 5), (2, 3, 0, 8, 7, 6)]
MESH = fem.Mesh(nodes=list(NODES), tets=[TET], tris=list(TRIS), regions=[1])

section("the units: mm, N, s, so power is in mW")
check("1 W is 1000 mW, 1 W/(m K) is 1 mW/(mm K), 1 W/m2 and 1 W/(m2 K) are 1e-3 per mm2",
      (fem.W_TO_DECK, fem.W_MK_TO_DECK, fem.W_M2_TO_DECK) == (1000.0, 1.0, 0.001))
# the same conductance, W/K, both ways: a 1 m cube of 1 W/(m K)
check("a 1 m cube of 1 W/(m K) carries 1 W per kelvin in the deck's units too",
      math.isclose(1.0 * fem.W_MK_TO_DECK * 1000.0 ** 2 / 1000.0, 1.0 * fem.W_TO_DECK))
check("  ...and 1 m2 at 1 W/(m2 K) sheds 1 W per kelvin",
      math.isclose(1.0 * fem.W_M2_TO_DECK * 1000.0 ** 2, 1.0 * fem.W_TO_DECK))

section("the faces of an element, and what the solver integrates")
sides = fem.element_faces(MESH, range(4))
check("each outside triangle is its element's face, numbered as the manual does (1-2-3, 1-4-2, "
      "2-4-3, 3-4-1)", sides == {0: [(0, 1)], 1: [(0, 2)], 2: [(0, 3)], 3: [(0, 4)]}, sides)
check("areas: 1/2 for the three right faces, sqrt(3)/2 for the slanted one",
      all(math.isclose(fem.tri_area(t, NODES), a) for t, a in
          zip(TRIS, (0.5, 0.5, math.sqrt(3) / 2, 0.5))), [fem.tri_area(t, NODES) for t in TRIS])
check("the volume is 1/6", math.isclose(fem.tet_volume(TET, NODES), 1 / 6, rel_tol=1e-9),
      fem.tet_volume(TET, NODES))
check("the shape functions sum to 1 at every integration point",
      all(math.isclose(sum(n), 1.0) for n, _ in fem.tri_weights(TRIS[2], NODES))
      and all(math.isclose(sum(n), 1.0) for n, _ in fem.tet_weights(TET, NODES)))
FIELD = [3 * x * x - 2 * y * z + z - 5 for x, y, z in NODES]
P = (0.2, 0.3, 0.1)
got = fem.interpolate(MESH, FIELD, P)
check("a quadratic field is read exactly at a point inside the element",
      math.isclose(got, 3 * .04 - 2 * .03 + .1 - 5, rel_tol=1e-9), got)
check("  ...and a point outside every element has none", fem.interpolate(MESH, FIELD, (1, 1, 1)) is None)

section("the heat deck")
deck = fem.write_heat_inp(MESH, fem.Heat(
    fixed={3: 80.0}, flux=[(0, 1, 2.0)], film=[(0, 3, 0.025, 20.0)], sources={1: 0.5}), {1: 0.2})
check("a steady heat step with a conductivity and no mechanical card",
      "*HEAT TRANSFER, STEADY STATE\n1., 1.\n" in deck and "*CONDUCTIVITY\n0.2\n" in deck
      and "*ELASTIC" not in deck and "*STATIC" not in deck, deck[-500:])
check("a held temperature is degree of freedom 11", "*BOUNDARY\n4, 11, 11, 80\n" in deck)
check("a flux is on face S1 and the body source is BF over its set",
      "*DFLUX\n1, S1, 2\nE1, BF, 0.5\n" in deck)
check("a film line is the face, the SINK temperature, then the coefficient",
      "*FILM\n1, F3, 20, 0.025\n" in deck)
check("the temperatures and the nodal heat are asked for", deck.endswith(
    "*NODE FILE\nNT, RFL\n*END STEP\n"), deck[-80:])

section("temperatures in a static deck")
steel = fem.Material(200000.0, 0.3, expansion=1.2e-5)
plain = fem.write_inp(MESH, fem.Boundary(fixed={0, 1, 2}), steel)
check("a deck with no temperatures says nothing of expansion", "EXPANSION" not in plain
      and "TEMPERATURE" not in plain)
hot = fem.write_inp(MESH, fem.Boundary(fixed={0, 1, 2}, temperatures=[50.0] * 9 + [60.0],
                                       reference_c=20.0), steel)
check("the expansion is measured from the reference, which is the initial temperature too",
      "*EXPANSION, ZERO=20\n1.2e-05\n" in hot
      and "*INITIAL CONDITIONS, TYPE=TEMPERATURE\nNALL, 20\n*STEP" in hot, hot[-500:])
check("  ...and every node carries its own temperature inside the step",
      "*STATIC\n*TEMPERATURE\n1, 50\n" in hot and "\n10, 60\n" in hot)

section("the boundary conditions")
FACE = 'faces(at="min x")'
check("a temperature, a power, a flux, a body source and a film are taken",
      ti.parse_temperatures({"faces": FACE, "temp_c": -5}) == [([FACE], -5.0)]
      and ti.parse_heat([{"faces": FACE, "heat_w": 2}, {"faces": FACE, "flux_w_m2": 9},
                         {"body": "chip", "heat_w": 3}])
      == [("power", [FACE], 2.0), ("flux", [FACE], 9.0), ("body", "chip", 3.0)]
      and ti.parse_convection([{"faces": FACE, "h_w_m2k": 10, "h_source": SRC, "ambient_c": 0}])
      == [([FACE], (10.0, "brief", SRC), 0.0)])
row = ti.parse_convection([{"faces": FACE, "h_w_m2k": 10, "ambient_c": 20}])[0]
check("a film coefficient with no source is USED, kept as a guess", row[1][:2] == (10.0, "guess"), row)
for label, fn, value, wanted in (
        ("a temperature with no value", ti.parse_temperatures, [{"faces": FACE}], "temp_c"),
        ("a temperature on no face", ti.parse_temperatures, [{"temp_c": 20}], "names no `faces`"),
        ("a heat on nothing", ti.parse_heat, [{"heat_w": 2}], "exactly one of `faces`"),
        ("a heat with no amount", ti.parse_heat, [{"faces": FACE}], "exactly one of `heat_w`"),
        ("a flux inside a body", ti.parse_heat, [{"body": "a", "flux_w_m2": 2}], "`heat_w` (W)"),
        ("a film with no coefficient", ti.parse_convection, [{"faces": FACE, "ambient_c": 20}],
         "convection[0].h_w_m2k"),
        ("a film with no ambient", ti.parse_convection, [{"faces": FACE, "h_w_m2k": 5}], "ambient_c"),
        ("a film coefficient of 0", ti.parse_convection,
         [{"faces": FACE, "h_w_m2k": 0, "ambient_c": 20}], "above 0"),
        ("a stray field", ti.parse_convection, [{"faces": FACE, "h": 5}], "no field 'h'"),
        ("a value that is not a number", ti.parse_temperatures,
         [{"faces": FACE, "temp_c": "warm"}], "must be a number")):
    said = why(fn, value)
    check(f"{label} is NOT MEASURED, saying what is wrong", wanted in said, said)

section("each body's figures")
KEYS, BOTH = ti.BODY_KEYS, ti.BODY_STRESS_KEYS
rows = ti.body_figures(["a", "b"], {"k": (50, SRC)}, {"b": {"k_w_mk": 200, "k_source": "guess"}}, KEYS)
check("a body takes its own conductivity, else the shared one, each with its source",
      rows[0]["k"][:2] == (50.0, "brief") and rows[1]["k"][:2] == (200.0, "guess"), rows)
said = why(ti.body_figures, ["a", "b"], {"k": (None, None)}, {"b": {"k_w_mk": 200}}, KEYS)
check("a body with neither names the missing figure and its unit", "`k_w_mk` is needed" in said
      and "W/(m K)" in said, said)
said = why(ti.body_figures, ["a"], {"k": (None, None), "expansion": (None, None)}, None, BOTH)
check("a stress from temperatures names both missing figures at once",
      "k_w_mk" in said and "expansion_per_k" in said and "1/K" in said, said)
check("`expansion_per_k` belongs to `stress`, not to `thermal`", "no field 'expansion_per_k'" in why(
    ti.body_figures, ["a"], {"k": (1, SRC)}, {"a": {"expansion_per_k": 1e-5}}, KEYS))
check("a body that is not analysed is named", "'c'" in why(
    ti.body_figures, ["a"], {"k": (1, SRC)}, {"c": {"k_w_mk": 1}}, KEYS))
check("a missing reference temperature says what it is", "free of stress" in why(ti.reference, None))
check("0 C is a reference temperature", ti.reference(0) == 0.0)
check("a field `stress`'s `thermal` does not have is named", "no field 'mesh_mm'" in why(
    ti.check_stress_keys, {"mesh_mm": 2}))

section("the `thermal_max` acceptance kind")
COMMON = dict(body="chip", k_w_mk=100, k_source=SRC, heat=[{"body": "chip", "heat_w": 3}],
              convection=[{"faces": "faces()", "h_w_m2k": 10, "h_source": SRC, "ambient_c": 25}])
STATE = {"bodies": [{"name": "chip"}, {"name": "sink"}]}


def declare(**fields):
    return A.merge([], [{"id": "t", "says": "stays cool", "kind": "thermal_max", **fields}])[0][0]


def answer(**over):
    return {"measured": True, "body": "chip", "max_temp_c": 71.5, "heat_balance": {"closes": True},
            "warnings": [], "mesh": {"size_mm": 2.0}, "estimates": [],
            "bodies": [{"body": "chip", "max_temp_c": 71.5}, {"body": "sink", "max_temp_c": 60.0}],
            "inputs": {"k_w_mk": {"value": 100.0, "source": SRC}}, **over}


def read(item, got):
    calls = []

    def measure(query, **args):
        calls.append((query, args))
        return got
    return A.evaluate([item], STATE, measure=measure, held=False)[0], calls


item = declare(max_temp_c=85, limit_source="datasheet: 85 C", **COMMON)
check("it is a measured kind, described with its limit and source", "problem" not in item
      and "thermal_max" in A.DEEP and "at most 85 C [limit: datasheet: 85 C]" in A.describe(item),
      A.describe(item))
r, calls = read(item, answer())
check("71.5 C under 85 C PASSES, and the item's own arguments went to `thermal`",
      r.status == A.PASS and calls[0][0] == "thermal" and "max_temp_c" not in calls[0][1]
      and "71.50 C" in r.measured, (r.status, r.measured))
r, _ = read(declare(max_temp_c=70, limit_source=SRC, **COMMON), answer())
check("  ...and over 70 C it FAILS", r.status == A.FAIL, r.measured)
r, _ = read(declare(max_temp_c=65, of="sink", limit_source=SRC, **COMMON), answer())
check("`of` judges one body's hottest point: the sink's 60 C passes 65", r.status == A.PASS
      and "in sink" in r.measured, r.measured)
r, _ = read(declare(max_temp_c=65, of="lid", limit_source=SRC, **COMMON), answer())
check("  ...and a body that was not solved is NOT MEASURED, naming those that were",
      r.status == A.UNMEASURED and "chip, sink" in r.measured, r.measured)
r, _ = read(declare(max_temp_c=85, **COMMON), answer(estimates=["convection[0].h_w_m2k"]))
check("a guessed film coefficient and limit are judged and named", r.status == A.PASS
      and "convection[0].h_w_m2k" in r.measured and "the limit" in r.measured, r.measured)
r, _ = read(item, {"measured": False, "summary": "NOT MEASURED: there is no steady state"})
check("a solve that was not made is NOT MEASURED with its reason", r.status == A.UNMEASURED
      and "no steady state" in r.measured, r.measured)
r, _ = read(item, answer(heat_balance={"closes": False},
                         warnings=["the heat in does not equal the heat out (1 W in, 2 W out)"]))
check("a heat balance that does not close is NOT MEASURED, never a pass",
      r.status == A.UNMEASURED and "does not equal" in r.measured, r.measured)
r, _ = read(item, answer(convergence={"ran": True, "converged": False}))
check("a mesh asked to converge that did not is NOT MEASURED", r.status == A.UNMEASURED
      and "NOT CONVERGED" in r.measured, r.measured)
bad = declare(limit_source=SRC, **COMMON)
check("no limit is KEPT and says what is missing", "max_temp_c" in bad.get("problem", ""), bad)
bad = declare(max_temp_c=85, body="chip", k_w_mk=1, heat=COMMON["heat"])
check("nothing that takes heat away says there is no steady state",
      "steady state" in bad.get("problem", ""), bad)
item = A.merge([], [dict(id="s", says="x", kind="fem_stress", body="bar", fixed=FACE,
                         thermal={"reference_c": 20}, E_gpa=200, poisson=0.3, max_stress_mpa=100)])[0][0]
check("a `fem_stress` item may be loaded by `thermal` alone", "problem" not in item
      and item["sim"]["thermal"] == {"reference_c": 20}, item)

first = dict(id="t", says="x", kind="thermal_max", max_temp_c=85, of="chip", **COMMON)
held = A.merge([], [first])[0]
again = A.merge(held, [dict(first, of="sink")])[0][0]
same = A.merge(held, [dict(first)])[0][0]
check("changing `of` is a revision of the item, and the same item again is not",
      again.get("revised") == 1 and not same.get("revised"), (again, same))

raise SystemExit(report(min_checks=50))
