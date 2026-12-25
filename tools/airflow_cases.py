#!/usr/bin/env python3
"""The fitted airflow engine against published figures, through the product's own `flow` call.

    python3 tools/airflow_cases.py                      lists the cases
    python3 tools/airflow_cases.py NAME [NAME ...]      runs them, one after another
        --out results.json   one small file, added to case by case (default airflow_results.json)
        --cores 4            --minutes N (else each case's own)

Works wherever the CAD kernel does (tools/cloud_setup.sh on Linux); the engine itself is got with
`python3 kernel/athena_kernel/cfd_fetch.py --get`. The cases MEASURE error: nothing in the
product knows of them. Each says where its published figure is from; `None` where there is none
and the case only shows that something runs."""
import argparse
import json
import math
import os
import platform
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("AI_CAD_BACKEND", "kernel")

SRC = "brief: the validation case's own number"
AIR = {"density_kg_m3": 1.225, "viscosity_pa_s": 1.8375e-5, "conductivity_w_mk": 0.026, "cp_j_kgk": 1006,
       "name": "the case's own air", "source": SRC}
NU = 1.5e-5


def wind(speed, lo, hi):
    """A stream of *speed* m/s along +x through the box *lo* *hi* (mm)."""
    return {"name": "wind", "side": "min x", "flow_m3_h": speed * (hi[1] - lo[1]) * (hi[2] - lo[2]) * 1e-6 * 3600}


def call(lo, hi, speed, sides, density=1.225, nu=NU, **more):
    return {"domain": {"box": [lo, hi]}, "inlet_c": 20, "fluid": {**AIR, "density_kg_m3": density,
                                                                 "viscosity_pa_s": density * nu},
            "fans": [wind(speed, lo, hi)], "openings": [{"side": "max x"}], "sides": sides, "source": SRC, **more}


CASES = {}


def case(minutes, about, published=None, source=None):
    def keep(make):
        CASES[make.__name__] = {"make": make, "minutes": minutes, "about": about, "published": published,
                                "source": source}
        return make
    return keep


def coefficients(answer, body, speed, area_m2, density=1.225):
    row = next(r for r in answer["bodies"] if r["body"] == body)
    q = 0.5 * density * speed ** 2 * area_m2
    trust = next((r for r in (answer.get("convergence") or {}).get("bodies", []) if r["body"] == body), {})
    return {"drag": row["force_n"][0] / q, "side": row["force_n"][1] / q, "lift": row["force_n"][2] / q,
            "drag_good_to": trust.get("force_good_to_n", [None])[0] and trust["force_good_to_n"][0] / q,
            "lift_good_to": trust.get("force_good_to_n", [None] * 3)[2] and trust["force_good_to_n"][2] / q,
            "verdict": trust.get("verdict"), "drag_verdict": trust.get("drag_verdict"), "words": trust.get("words")}


def in_wind(answer, body, speed, area_m2, deg, density=1.225):
    """`coefficients` along and across a stream that rises *deg* from +x toward +z."""
    got = coefficients(answer, body, speed, area_m2, density)
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    x, z = got["drag"], got["lift"]
    good = [v or 0.0 for v in (got.pop("drag_good_to"), got.pop("lift_good_to"))]
    return {**got, "drag": x * c + z * s, "lift": z * c - x * s, "drag_good_to": good[0] * abs(c) + good[1] * abs(s),
            "lift_good_to": good[1] * abs(c) + good[0] * abs(s)}


def slanting(lo, hi, speed, deg, sides, **more):
    """A stream that comes in at two sides together and leaves at the other two."""
    ask = call(lo, hi, speed * math.cos(math.radians(deg)), sides, **more)
    if deg:
        ask["fans"].append({"name": "rising", "side": "min z", "flow_m3_h": speed * math.sin(math.radians(deg)) * (
            hi[0] - lo[0]) * (hi[1] - lo[1]) * 1e-6 * 3600})
    ask["openings"].append({"side": "max z"})
    if not deg:
        ask["openings"].append({"side": "min z"})
    return ask


TM4074 = ("Ladson, NASA TM 4074 (1988), 80-grit strip, Mach 0.15, as listed by the NASA turbulence modeling resource "
          "(tmbwg.github.io/turbmodels), between its two nearest angles")


def naca0012(deg, far=40000, **more):
    speed = 90.0
    lo, hi = [-far, 0, -far], [1.5 * far, 100, far]
    shape = ('add_body("wing", airfoil("naca0012", 1000, at=(0, 0, 0), plane="xz").extrude(App.Vector(0, 100, 0)))')
    ask = slanting(lo, hi, speed, deg, {"min y": "symmetry", "max y": "symmetry"}, **more)
    return shape, ask, lambda a: in_wind(a, "wing", speed, 0.1, deg)


@case(12, "NACA 0012 section at 4 degrees, Reynolds 6 million, one slice", {"lift": 0.4272, "drag": 0.00823}, TM4074)
def naca0012_4():
    return naca0012(4)


@case(30, "the same with cells half as long", {"lift": 0.4272, "drag": 0.00823}, TM4074)
def naca0012_4_fine():
    return naca0012(4, detail=[{"body": "wing", "cell_mm": 5}])


@case(60, "the same with cells a quarter as long", {"lift": 0.4272, "drag": 0.00823}, TM4074)
def naca0012_4_finest():
    return naca0012(4, detail=[{"body": "wing", "cell_mm": 2.5}])


@case(15, "NACA 0012 section at 10 degrees, Reynolds 6 million, one slice", {"lift": 1.0586, "drag": 0.01191}, TM4074)
def naca0012_10():
    return naca0012(10)


@case(30, "the same with cells half as long", {"lift": 1.0586, "drag": 0.01191}, TM4074)
def naca0012_10_fine():
    return naca0012(10, detail=[{"body": "wing", "cell_mm": 5}])


@case(60, "the same with cells a quarter as long", {"lift": 1.0586, "drag": 0.01191}, TM4074)
def naca0012_10_finest():
    return naca0012(10, detail=[{"body": "wing", "cell_mm": 2.5}])


@case(30, "10 degrees, cells half as long, the sides five times further off (200 chords)", {
    "lift": 1.0586, "drag": 0.01191}, TM4074)
def naca0012_10_far():
    return naca0012(10, 200000, detail=[{"body": "wing", "cell_mm": 5}])


def ahmed(slant, body_mm, wake_mm, **more):
    """Ahmed's car body, half of it, 50 mm over a still floor, no stilts, Reynolds 2.78 million."""
    speed, area = 40.0, 0.389 * 0.288 / 2
    lo, hi = [-3000, 0, 0], [7000, 2000, 2500]
    shape = f"""
import math
L, W, H, G, S, f = 1044.0, 389.0, 288.0, 50.0, 222.0, math.radians({slant})
b = Part.makeBox(L, W, H, App.Vector(0, -W / 2, G))
b = b.makeFillet(100.0, [e for e in b.Edges if abs(e.BoundBox.XMax) < 1e-6])
x, z = L - S * math.cos(f), G + H
cut = Part.Face(Part.makePolygon([App.Vector(x, -W, z), App.Vector(L + 200, -W, z - S * math.sin(f) - 200 * math.tan(f)),
    App.Vector(L + 200, -W, z + 200), App.Vector(x, -W, z + 200), App.Vector(x, -W, z)])).extrude(App.Vector(0, 2 * W, 0))
b = b.cut(cut)
add_body("car", b.common(Part.makeBox(2000, 1000, 1000, App.Vector(-500, 0, 0))))
"""
    ask = call(lo, hi, speed, {"min y": "symmetry", "max y": "symmetry", "max z": "symmetry"}, detail=[
        {"body": "car", "cell_mm": body_mm, "layers": 4},
        {"box": [[-150, 0, 0], [2200, 350, 500]], "cell_mm": wake_mm}], **more)
    return shape, ask, lambda a: coefficients(a, "car", speed, area)


AHMED25 = "Ahmed 1984: 0.298 as quoted in MDPI Fluids 6(11):407; 0.2875 as read off SAE 840300's figure 4 by SimScale. Secondary"
AHMED35 = "about 0.26 and 0.28, seen only in a search summary of MDPI Energies 13(24):6592. Secondary"


@case(15, "Ahmed's body, 25 degree back, few cells: proves the case runs, not its figure", {"drag": 0.298}, AHMED25)
def ahmed_25_small():
    return ahmed(25, 20, 40)


@case(90, "Ahmed's body, 25 degree back", {"drag": 0.298}, AHMED25)
def ahmed_25():
    return ahmed(25, 9, 18, max_cells=1500000)


@case(90, "Ahmed's body, 35 degree back: steady models are known to get it wrong", {"drag": 0.26}, AHMED35)
def ahmed_35():
    return ahmed(35, 9, 18, max_cells=1500000)


def half_wing(cell_mm, **more):
    """A rectangular NACA 0012 wing, aspect ratio 6, 4 degrees, Reynolds 1 million, half of it."""
    speed, chord, half = 50.0, 300.0, 900.0
    shape = (f'add_body("wing", airfoil({{"section": "naca0012", "te_thickness": 0.004}}, {chord}, at=(0, 0, 0), '
             f'plane="xz").extrude(App.Vector(0, {half}, 0)))')
    ask = slanting([-4500, 0, -4500], [7500, 4500, 4500], speed, 4, {"min y": "symmetry", "max y": "symmetry"}, detail=[
        {"body": "wing", "cell_mm": cell_mm, "layers": 6}], **more)
    return shape, ask, lambda a: in_wind(a, "wing", speed, chord * half * 1e-6, 4)


HELMBOLD = ("theory, not a measurement: Helmbold's slope 2 pi A / (2 + sqrt(A^2 + 4)) with A = 6, 4.53 a radian, which "
            "takes the section's own as 2 pi and the fluid as frictionless")


@case(15, "a wing of aspect ratio 6 at 4 degrees, few cells: proves the case runs", {"lift": 0.3162}, HELMBOLD)
def wing_small():
    return half_wing(10)


@case(30, "the same with cells half as long", {"lift": 0.3162}, HELMBOLD)
def wing_middle():
    return half_wing(5)


@case(90, "a wing of aspect ratio 6 at 4 degrees", {"lift": 0.3162}, HELMBOLD)
def wing():
    return half_wing(4, max_cells=2000000)


@case(6, "a sphere at Reynolds 100, laminar: a quarter of it between two symmetry sides", {"drag": 1.0917},
      "Schiller and Naumann's correlation, 24/Re (1 + 0.15 Re^0.687), the value the MFiX-Exa guide's sphere page gives "
      "(mfix.netl.doe.gov, steady flow around a sphere)")
def sphere_100():
    d, speed = 10.0, 100 * NU / 0.010
    lo, hi = [-80, 0, 0], [160, 80, 80]
    shape = f'add_body("ball", Part.makeSphere({d / 2}))'
    ask = call(lo, hi, speed, {"min y": "symmetry", "min z": "symmetry", "max y": "symmetry", "max z": "symmetry"},
               detail=[{"body": "ball", "cell_mm": 0.45}])
    return shape, ask, lambda a: coefficients(a, "ball", speed, math.pi * 0.005 ** 2 / 4)


# ── running them ────────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("names", nargs="*")
    ap.add_argument("--out", default="airflow_results.json")
    ap.add_argument("--cores", type=int)
    ap.add_argument("--minutes", type=float)
    args = ap.parse_args()
    if not args.names:
        for name, c in CASES.items():
            print(f"{name:26s} {c['minutes']:4g} min  {c['about']}")
        return 0
    unknown = [n for n in args.names if n not in CASES]
    if unknown:
        print(f"no case called {unknown[0]}: {', '.join(CASES)}")
        return 2
    import kernel_client
    if kernel_client.find_kernel() is None:
        print("no CAD kernel is installed: " + kernel_client.install_hint())
        return 2
    out = Path(args.out).resolve()
    worst = 0
    for name in args.names:
        c = CASES[name]
        with tempfile.TemporaryDirectory(prefix="athena-airflow-") as tmp:
            tmp = Path(tmp)
            kernel = kernel_client.Kernel(autosave=tmp / "autosave.FCStd", log_path=tmp / "kernel.log",
                                          home=tmp / "home", store=tmp / "store")
            kernel.start()
            try:
                row = run(kernel, name, c, args)
            finally:
                kernel.stop()
        kept = json.loads(out.read_text()) if out.is_file() else {}
        kept[name] = row
        out.write_text(json.dumps(kept, indent=1))
        print(json.dumps({k: row.get(k) for k in ("status", "summary", "got", "published", "error", "minutes")}, indent=1))
        worst = max(worst, 0 if row["status"] == "MEASURED" else 1)
    print(f"written to {out}")
    return worst


def run(kernel, name, c, args):
    shape, ask, read = c["make"]()
    import program_recipe
    reply = kernel.request("execute_script", script=program_recipe.script(shape), timeout=300)
    if reply["status"] != "success":
        return {"status": "NOT BUILT", "why": str(reply["error"])[-600:]}
    ask = {**ask, "engine": "fitted", "minutes": args.minutes or c["minutes"], "time_limit_s": 30}
    if args.cores:
        ask["cores"] = args.cores
    shown = None
    while True:
        reply = kernel.request("measure", query="flow", args=ask, timeout=600)
        if reply["status"] != "success":
            return {"status": "ERROR", "why": str(reply["error"])[-1500:]}
        got = reply["measurement"]
        if got.get("status") != "RUNNING":
            break
        if got["summary"] != shown:
            shown = got["summary"]
            print(f"{time.strftime('%H:%M:%S')} {name}: {shown[:150]}", flush=True)
        ask = {"job": got["job"]["id"], "time_limit_s": 30}
    row = {"about": c["about"], "status": got["status"], "summary": got.get("summary"), "job": got.get("job"),
           "machine": f"{platform.system()} {platform.machine()}, {os.cpu_count()} cores", "published": c["published"],
           "source": c["source"], "minutes": (got.get("job") or {}).get("took_minutes"), "warnings": got.get("warnings")}
    if got.get("measured"):
        row["got"] = read(got)
        row["settled"], row["grid"], row["bodies"] = got["settled"], got["grid"], got["bodies"]
        row["convergence"] = got.get("convergence")
        row["error"] = {k: round(row["got"][k] / v - 1, 4) for k, v in (c["published"] or {}).items()
                        if v and row["got"].get(k) is not None}
    return row


if __name__ == "__main__":
    raise SystemExit(main())
