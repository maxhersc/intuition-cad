"""The kinds of a body (PART_KINDS.md), with no kernel.

`kernel/athena_kernel/kinds.py` imports FreeCAD only inside the two functions
that read a body, so its rules are loaded by path and tested here on any
machine: the category table agreeing with the library's, a library entry's
kind, `kinds.drift`'s numbers, the mass rule (a bought body never takes a
density-table mass), a stated mass with no source being kept and flagged, and
the harness side that resolves `add_body(library=)` stand-ins. Each check was
broken on purpose; the list is in the commit that added it.
"""
import importlib.util

from _harness import ROOT, check, report, section

import parts_library
import program_recipe as pr

_spec = importlib.util.spec_from_file_location(
    "athena_kinds", ROOT / "kernel" / "athena_kernel" / "kinds.py")
K = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(K)

lib = parts_library.library()


def raises(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError as exc:
        return str(exc)
    return ""


section("the kinds and the category table")
check("five kinds, in the note's order",
      K.KINDS == ("made", "bought", "hardware", "stock", "reference"), K.KINDS)
check("the kernel's table is the library's (the kernel holds no library, so a copy)",
      K.CATEGORY_KIND == parts_library.KIND_OF_CATEGORY and K.KINDS == parts_library.PART_KINDS,
      (K.CATEGORY_KIND, parts_library.KIND_OF_CATEGORY))
check("every library category has a kind, and no kind is `made`",
      set(parts_library.CATEGORIES) == set(K.CATEGORY_KIND)
      and "made" not in K.CATEGORY_KIND.values(), K.CATEGORY_KIND)
check("a fastener is hardware; a servo, bearing, board, cell and connector are bought",
      [K.for_category(c) for c in ("fastener", "motion", "board", "power", "connector", "device")]
      == ["hardware", "bought", "bought", "bought", "bought", "bought"])
check("an unknown category is bought, not made", K.for_category("nonsense") == "bought")
check("a kind is checked and lower-cased", K.check(" Bought ") == "bought")
say = raises(K.check, "buyed")
check("a word that is not a kind says what the kinds are",
      "made" in say and "bought" in say and "hardware" in say and "reference" in say, say)
check("an empty kind is refused too", bool(raises(K.check, "")))

section("a library entry's kind")
sg90, screw, cell = (lib.entries[i] for i in ("towerpro-sg90", "iso-4762-m3", "panasonic-ncr18650b"))
check("an SG90 is bought", parts_library.kind_of(sg90) == "bought")
check("an ISO 4762 screw is hardware", parts_library.kind_of(screw) == "hardware")
check("a T-slot extrusion is stock",
      parts_library.kind_of(lib.entries["tslot-motedis-b6-2020"]) == "stock")
check("an entry that states `kind` overrides its category",
      parts_library.kind_of({**sg90, "kind": "hardware"}) == "hardware")
check("every entry of the library has a kind in KINDS",
      all(parts_library.kind_of(e) in parts_library.PART_KINDS for e in lib.entries.values()))
check("the library as shipped still validates",
      not parts_library.validate_all(lib.entries))
bad = parts_library.validate_entry({**sg90, "kind": "printed"}, lib.sources)
check("an entry with a kind that is not one is a problem, named",
      any("kind 'printed'" in p for p in bad), bad[:3])
check("an entry with a good kind adds no problem about it",
      not any("kind" in p for p in parts_library.validate_entry({**sg90, "kind": "bought"}, lib.sources)))
spec = parts_library.solid_spec("towerpro-sg90", sg90["revision"], lib=lib)
check("a resolved spec carries the kind the kernel stamps", spec["kind"] == "bought", spec.get("kind"))
check("a resolved screw spec says hardware",
      parts_library.solid_spec("iso-4762-m3", screw["revision"], 10, lib=lib)["kind"] == "hardware")
check("an entry that states no mass gives the spec none (nothing is looked up)", "mass" not in spec)
cell_spec = parts_library.solid_spec("panasonic-ncr18650b", cell["revision"], lib=lib)
check("an entry that states a mass gives it, in grams, with the pages it was read from",
      cell_spec["mass"]["g"] == 48.5 and cell_spec["mass"]["source"].startswith("datasheet: ")
      and "Panasonic" in cell_spec["mass"]["source"], cell_spec.get("mass"))

section("a stated mass keeps its source, or is flagged")
check("a source with a tag is kept as written",
      K.source("datasheet: TowerPro SG90 page") == ("datasheet", "datasheet: TowerPro SG90 page"))
tag, text = K.source("")
check("no source at all is a guess, said so", tag == "guess" and "no source" in text, (tag, text))
tag, text = K.source("the box it came in")
check("a source that names no tag is a guess, and the words are kept",
      tag == "guess" and "the box it came in" in text and "datasheet" in text, (tag, text))

section("shape_drift: a body against the part it stands for")
ref = K.reference((30.3, 12.2, 32.3), 7190.4)
check("the reference is the three extents sorted", ref["size_mm"] == [12.2, 30.3, 32.3], ref)
same = K.drift(ref, (32.3, 12.2, 30.3), 7190.4, name="Servo", entry="the SG90")
check("the part itself, turned another way round, has not drifted",
      same["drifted"] is False and same["delta_mm"] == [0.0, 0.0, 0.0], same)
block = K.drift(ref, (23, 12.2, 29), 8137.4, name="Servo3", entry="the SG90")
check("a 23 x 12.2 x 29 block against it: each sorted extent's difference, in mm",
      block["drifted"] and block["delta_mm"] == [0.0, -7.3, -3.3], block["delta_mm"])
check("  ...in words with the numbers, and the volume for information",
      "Servo3" in block["text"] and "-7.3" in block["text"] and "13.2% above" in block["text"],
      block["text"])
near = K.drift(ref, (32.6, 12.2, 30.3), 7190.4)
check("0.3 mm over on one axis is inside the tolerance", near["drifted"] is False, near)
check("0.6 mm over on one axis is not", K.drift(ref, (32.9, 12.2, 30.3), 7190.4)["drifted"] is True)
check("no reference, nothing to drift from", K.drift(None, (1, 2, 3), 6) is None)

section("the mass of a body, by kind")
mat = {"name": "abs", "density_g_cm3": 1.04, "key": "abs"}
lib_mat = {"name": "iso-4762-m3 (library)", "density_g_cm3": 7.85, "key": "library",
           "source": "parts library iso-4762-m3: fasten.it"}
g, tag, src, why, ignored = K.mass_of("made", {}, mat, 8000.0)
check("a made body weighs its material's density times its volume: 8.32 g",
      abs(g - 8.32) < 1e-9 and why is None, (g, why))
g, tag, src, why, ignored = K.mass_of("bought", {}, mat, 8000.0)
check("a bought body with a printed material has NO mass: the density table is not its mass",
      g is None and "maker's number" in why and ignored == "abs", (g, why, ignored))
g, tag, src, why, ignored = K.mass_of(
    "bought", {"mass_g": 9.0, "mass_tag": "datasheet", "mass_source": "datasheet: SG90"}, mat, 8000.0)
check("...unless its mass is stated, with the source: 9 g, a datasheet's",
      g == 9.0 and tag == "datasheet" and src == "datasheet: SG90" and why is None, (g, tag, src))
g, tag, src, why, ignored = K.mass_of("bought", {}, None, 8000.0)
check("a bought body with no material and no stated mass is missing, and says what to do",
      g is None and "mass_g" in why and "source" in why, why)
g, tag, src, why, ignored = K.mass_of("hardware", {}, lib_mat, 1000.0)
check("a library fastener takes its entry's cited density: 7.85 g, a datasheet's",
      abs(g - 7.85) < 1e-9 and tag == "datasheet" and "fasten.it" in src, (g, tag, src))
g, *_ = K.mass_of("hardware", {}, mat, 1000.0)
check("hardware with a hand-set material has none either", g is None)
g, tag, src, why, ignored = K.mass_of("stock", {}, mat, 8000.0)
check("stock takes a stated material's density", abs(g - 8.32) < 1e-9)
g, tag, src, why, ignored = K.mass_of("reference", {}, mat, 8000.0)
check("a reference has no mass of its own unless stated", g is None and "reference" in why, why)
check("a stated mass that is a guess says so",
      K.mass_of("bought", {"mass_g": 5.0, "mass_tag": "guess", "mass_source": "guess: no source stated"},
                None, 1.0)[1] == "guess")

section("the harness resolves stand-ins: add_body(library=)")
CODE = ('add_body("Servo", Part.makeBox(23, 12.2, 29), kind="bought", library="towerpro-sg90")\n'
        'add_body("Pin", Part.makeBox(1, 1, 8), library="iso-4762-m3", length_mm=8)\n'
        'add_body("Ghost", Part.makeBox(1, 1, 1), kind="bought", library="no-such-part")\n'
        'add_body("Computed", Part.makeBox(1, 1, 1), library=NAME)\n'
        'library_part("bearing-608")\n')
check("the literal stand-ins are found, once each, with their length",
      pr.library_refs(CODE) == [("towerpro-sg90", None), ("iso-4762-m3", 8.0), ("no-such-part", None)],
      pr.library_refs(CODE))
check("a stand-in is not a library_part call (that list is unchanged)",
      pr.library_calls(CODE) == [("bearing-608", None)], pr.library_calls(CODE))
check("a program that does not parse has no stand-ins and says nothing here",
      pr.library_refs("add_body(") == [])
got = pr.resolve_parts(CODE, lib)
check("an SG90 stand-in is resolved into the entry's numbers, kind and all",
      got["towerpro-sg90"]["kind"] == "bought" and got["towerpro-sg90"]["steps"], list(got))
check("a library part the program places is resolved as it was",
      "bearing-608" in got and got["bearing-608"]["kind"] == "bought")
check("a stand-in for a part the library does not have is KEPT, with why, never a refusal",
      "no solid" not in got["no-such-part"].get("unresolved", "")
      and "has no 'no-such-part'" in got["no-such-part"]["unresolved"], got["no-such-part"])
check("a stand-in with a length resolves under its length key",
      "iso-4762-m3@8" in got and "unresolved" not in got["iso-4762-m3@8"], list(got))
refusal = ""
try:
    pr.resolve_parts('library_part("no-such-part")\n', lib)
except pr.ProgramError as exc:
    refusal = str(exc)
check("a library_part of a part that is not there is still refused, as before",
      "has no 'no-such-part'" in refusal, refusal)

check("needed_standin() reads the part from the kernel's own words",
      pr.needed_standin({"status": "failure",
                         "error": 'x library stand-in needed: ["a", 8.0] y'}) == ("a", 8.0)
      and pr.needed({"status": "failure", "error": 'library stand-in needed: ["a", null]'}) is None,
      "the two asks are told apart")
calls = []


def standin_kernel(script):
    calls.append(script)
    if "no-such-part" in script and "'unresolved'" in script:
        return {"status": "success", "error": None}
    return {"status": "failure", "error": 'ProgramError: library stand-in needed: ["no-such-part", null]'}


got = pr.run('add_body("A", b, library=NAME)\n', standin_kernel, lib)
check("a computed stand-in id the library lacks is KEPT and the program runs again, not refused",
      got["status"] == "success" and len(calls) == 2, calls)

raise SystemExit(report(min_checks=48))
