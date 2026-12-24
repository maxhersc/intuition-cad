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
            "verdict": trust.get("verdict"), "words": trust.get("words")}


@case(6, "a sphere at Reynolds 100, laminar: a quarter of it between two symmetry sides", {"drag": 1.09}, "PENDING")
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
        print(json.dumps({k: row.get(k) for k in ("status", "got", "published", "error", "minutes")}, indent=1))
        worst = max(worst, 0 if row["status"] == "MEASURED" else 1)
    print(f"written to {out}")
    return worst


def run(kernel, name, c, args):
    shape, ask, read = c["make"]()
    reply = kernel.request("execute_script", script=shape, timeout=300)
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
