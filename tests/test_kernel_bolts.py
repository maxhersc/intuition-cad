"""`simulate("bolts")` in the real kernel: bolts read off library screws give the
answer that stated positions give, with no number taken from anywhere else.

Four M3 cap screws (ISO 4762, thread 3 mm by the library entry) hold a PETG
plate on a steel base, under their heads at z = 5; the face that would slip is
z = 0. Worked: preload F = T / (K d) = 0.6 N*m x 1000 / (0.2 x 3) = 1000 N. The
load (0, -200, 0) N at (100, 0, 0) is the eccentric case of `test_bolts`:
J = 4 (15^2 + 10^2) = 1300, torsion -20000 N*mm, outer bolts
(2000/13, -50 - 3000/13) N: |V| = 320.16 N, slip margin 0.3 x 1000 / 320.16 = 0.937.

The design is read and never written. SKIPS when no kernel is installed.
"""
import math
import os
import tempfile
from pathlib import Path

from _harness import check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ.pop("AI_CAD_KERNEL_UNFENCED", None)

import llm  # noqa: E402
import program_recipe as pr  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-bolts-"))
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log",
                              home=TMP / "home", store=TMP / "store")
kernel_client.shared = lambda: KERNEL

SRC = "datasheet: a test figure"
XY = [(15, 10), (15, -10), (-15, 10), (-15, -10)]


def build(code):
    r = llm.run_script_in_fusion(pr.script_for(code))
    check("the program builds", r.get("status") == "success", (r.get("error") or "")[-600:])
    return r


def ask(**args):
    try:
        return llm.measure("bolts", **args), ""
    except llm.PipelineError as exc:
        return None, str(exc)


def fingerprint():
    return llm.run_script_in_fusion(
        "import json\nprint(json.dumps({k: str(v) for k, v in "
        "model.fingerprint().items()}, sort_keys=True))")["stdout"]


PLATES = '''
base = Part.makeBox(50, 40, 8, V(-25, -20, -8))
top = Part.makeBox(50, 40, 5, V(-25, -20, 0))
for x, y in [(15, 10), (15, -10), (-15, 10), (-15, -10)]:
    top = top.cut(Part.makeCylinder(1.7, 5, V(x, y, 0)))
    base = base.cut(Part.makeCylinder(1.5, 8, V(x, y, -8)))
add_body("Base", base)
ops.set_material("steel", "Base")
add_body("Top", top)
ops.set_material("petg", "Top")
sc = library_part("iso-4762-m3", length_mm=12)
for i, (x, y) in enumerate([(15, 10), (15, -10), (-15, 10), (-15, -10)]):
    add_body(f"Screw{i}", sc.at((x, y, 5)))
w = library_part("iso-7089-m3")
add_body("Washer", w.at((0, 0, 5)))
'''

build(PLATES)
before = fingerprint()
SCREWS = [f"Screw{i}" for i in range(4)]
LOAD = dict(force_n=[0, -200, 0], at=[100, 0, 0], torque_nm=0.6, nut_factor=0.2, mu=0.3,
            source=SRC, C=0.2, proof_mpa=600, stress_area_mm2=5.03, interface_at=[0, 0, 0])

section("Read off the screws, and stated as positions")
read, err = ask(screws=SCREWS, **LOAD)
stated, err2 = ask(positions=[[x, y, 5] for x, y in XY], axis=[0, 0, 1], d_mm=3, **LOAD)
check("both answer", read is not None and stated is not None, err + err2)
rows = read["bolts"]
check("each screw's axis point is under its head",
      [r["position_mm"] for r in rows] == [[x, y, 5] for x, y in XY], rows)
check("d = 3 mm from the entry's shank: 1000 N from 0.6 N*m at K 0.2",
      all(abs(r["preload_n"] - 1000) < 1e-3 for r in rows) and "d 3 mm" in read["summary"],
      read["summary"])
worst = math.hypot(2000 / 13, 50 + 3000 / 13)
check("outer bolts 320.16 N and slip margin 0.937, as by hand",
      abs(rows[0]["shear_n"] - worst) < 1e-3
      and abs(read["checks"]["slip"]["margin"] - 300 / worst) < 1e-3, read["checks"]["slip"])
diff = max(abs(a[k] - b[k]) for a, b in zip(rows, stated["bolts"])
           for k in ("shear_n", "external_tension_n", "preload_n", "slip_margin"))
check("screws and positions give the same numbers", diff < 1e-3
      and all(read["checks"][k]["margin"] == stated["checks"][k]["margin"]
              for k in read["checks"]), (diff, read["checks"], stated["checks"]))
check("the joint opens toward the heads, and that is said",
      read["axis"] == [0, 0, 1] and "under the screw heads" in read["summary"], read["summary"])
check("the PETG plate under the heads is said to creep, the steel base is not",
      "Top is petg, a plastic" in read["summary"] and "Base is" not in read["summary"],
      read["summary"])
got, err = ask(screws=SCREWS, **{k: v for k, v in LOAD.items() if k != "interface_at"})
check("without `interface_at` the screws' own positions do not place the face",
      got and got["measured"] is False and "interface_at" in got["summary"], got or err)
named, err = ask(screws=SCREWS, clamped=["Base"], **LOAD)
check("`clamped` replaces the guess of what is clamped",
      named and "plastic" not in named["summary"], named and named["summary"])

section("What is not a screw, and what is not there")
got, err = ask(screws=["Base"], **LOAD)
check("a plate is not read as a screw", got and got["measured"] is False
      and "not a library fastener" in got["summary"], got or err)
got, err = ask(screws=["Washer"], **LOAD)
check("nor is a washer", got and got["measured"] is False
      and "not read as a screw" in got["summary"], got or err)
got, err = ask(screws=["Nothing"], **LOAD)
check("a name that is not there is refused", got is None and "no body named" in err, err)
got, err = ask(screws=SCREWS, positions=[[0, 0, 0]], **LOAD)
check("the bolts given twice are refused", got is None and "once" in err, err)
check("the design is as it was", fingerprint() == before)

section("The same joint turned over in space")
# every body turned 90 deg about x and moved: (x, y, z) -> (x + 7, -z - 3, y + 11)
turned_plates = PLATES.replace('add_body("Base", base)', '''pl = App.Placement(V(7, -3, 11), App.Rotation(V(1, 0, 0), 90))
def moved(s):
    s = s.copy()
    s.Placement = pl.multiply(s.Placement)
    return s
add_body("Base", moved(base))''').replace('add_body("Top", top)', 'add_body("Top", moved(top))').replace(
    'sc.at((x, y, 5))', 'sc.at((x + 7, -8, y + 11), z="-Y")').replace('w.at((0, 0, 5))', 'w.at((7, -8, 11), z="-Y")')
build(turned_plates)
turned, err = ask(screws=SCREWS, **{**LOAD, "force_n": [0, 0, -200], "at": [107, -3, 11],
                                    "interface_at": [7, -3, 11]})
check("the margins are those of the joint as first built",
      turned is not None and turned["measured"]
      and all(abs(turned["checks"][k]["margin"] - read["checks"][k]["margin"]) < 1e-3
              for k in read["checks"] if read["checks"][k].get("margin") is not None),
      err or turned["summary"])
check("and the joint now opens along -y", turned and turned.get("axis") == [0, -1, 0],
      turned and turned.get("axis"))

raise SystemExit(report(min_checks=17))
