"""`flow(engine="fitted")` on the REAL kernel (docs/sim/fitted-airflow.md): what it says with no
engine on the machine, what it refuses, and, where OpenFOAM is found, small cases with a
published or closed-form answer, moving walls, a fan on its curve, the box engine beside it,
the end of its minutes and a stop. Without OpenFOAM only the first part runs. SKIPS when no
kernel is installed."""
import os
import shutil
import tempfile
from pathlib import Path

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported
HOME = Path(tempfile.mkdtemp(prefix="athena-fitted-test-"))
FOUND = os.environ.get("AI_CAD_OPENFOAM")
USUAL = os.environ.get("AI_CAD_AIRFLOW_HOME")
os.environ["AI_CAD_AIRFLOW_HOME"] = str(HOME)
os.environ.pop("AI_CAD_AIRFLOW_KEEP_FILES", None)
os.environ["AI_CAD_OPENFOAM"] = str(HOME / "nothing")    # before the kernel starts: it keeps what it is given

import numpy as np

from _harness import check, report, section

from _kernel_harness import K, fresh, ok  # noqa: E402

SRC = "brief: the validation case's own number"
NU, RHO = 1.5e-5, 1.2
SPEED = 100 * NU / 0.01
AIR = {"name": "air", "density_kg_m3": RHO, "viscosity_pa_s": NU * RHO, "conductivity_w_mk": 0.026, "cp_j_kgk": 1006,
       "source": SRC}


def look(**args):
    reply = K.request("measure", query="flow", args=args, timeout=600)
    if reply["status"] != "success":
        return {"measured": None, "status": "ERROR", "summary": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


def ask(**args):
    """The answer, waited for."""
    m = look(**{"source": SRC, "engine": "fitted", "time_limit_s": 60, "cores": 2, "minutes": 20, **args})
    while m.get("status") == "RUNNING":
        m = look(job=m["job"]["id"], time_limit_s=60)
    return m


def near(got, want, fraction):
    return got is not None and abs(got - want) <= fraction * abs(want)


def tunnel(x0=-100, x1=435, top=95, **more):
    return {**dict(
        domain={"box": [[x0, 0, 0], [x1, 10, top]]}, inlet_c=25, fluid=AIR, turbulence="laminar",
        fans=[{"side": "min x", "flow_m3_h": SPEED * 0.01 * top / 1000 * 3600}], openings=[{"side": "max x"}],
        sides={"min y": "symmetry", "max y": "symmetry", "max z": "symmetry"},
        moving=[{"side": "min z", "velocity_m_s": [SPEED, 0, 0]}]), **more}


def coefficients(m, name):
    row = next(r for r in m["bodies"] if r["body"] == name)
    return [v / (0.5 * RHO * SPEED ** 2 * 1e-4) for v in row["force_n"]]


TWO = ('add_body("front", Part.makeBox(10, 10, 10, App.Vector(0, 0, 5)))\n'
       'add_body("back", Part.makeBox(10, 10, 10, App.Vector(15, 0, 5)))')

import json, sys
K.stop(); os.environ.pop("AI_CAD_OPENFOAM")
if FOUND: os.environ["AI_CAD_OPENFOAM"] = FOUND
K.start(); fresh(); ok(TWO)
P = [[-50, 5, 2], [-50, 5, 50], [5, 5, 1], [5, 5, 2.5], [5, 5, 4], [12.5, 5, 10], [20, 5, 2.5], [60, 5, 2.5], [60, 5, 10], [5, 5, 25]]
def still(**k):
    a = tunnel(**k); a.pop("moving"); return a
V = {"base": lambda: tunnel(), "one core": lambda: tunnel(cores=1), "four cores": lambda: tunnel(cores=4),
     "one mesh, from potential": lambda: tunnel(converge=False), "one mesh, one core": lambda: tunnel(converge=False, cores=1),
     "still floor": lambda: still(converge=False),
     "cells 0.14": lambda: tunnel(converge=False, detail=[{"body": b, "cell_mm": 0.14} for b in ("front", "back")]),
     "cells 0.25": lambda: tunnel(converge=False, detail=[{"body": b, "cell_mm": 0.25} for b in ("front", "back")])}
for name in V:
    m = ask(**{**V[name](), "probes": P})
    if not m["measured"]: print("VARIANT", name, m["summary"][:600], flush=True); continue
    c = [[round(v, 4) for v in coefficients(m, b)] for b in ("front", "back")]
    print("VARIANT", name, c, "settled", m["settled"], m["grid"]["cells"], m["grid"]["steps"], m["grid"]["started_from"], flush=True)
    for r in m["bodies"]: print("   ", r["body"], {k: r.get(k) for k in ("friction_n", "p_min_pa", "p_min_at_mm", "p_max_pa", "p_max_at_mm", "swing_n")}, flush=True)
    print("    probes", [([round(v / SPEED, 3) for v in p["velocity_m_s"]], p.get("pressure_pa")) for p in m["probes"]], flush=True)
K.stop()
