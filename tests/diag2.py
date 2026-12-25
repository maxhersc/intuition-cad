"""One case, one setting changed at a time, on whatever OpenFOAM is here."""
import re, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kernel"))
from athena_kernel import cfd_case, cfd_fetch
HERE = Path(__file__).parent / "diagcase"
S, F = "system/fvSchemes", "system/fvSolution"
V = {
 "as it is": [],
 "not consistent": [(F, "consistent yes", "consistent no"), (F, "p 1;", "p 0.3;")],
 "corrected": [(S, "Gauss linear limited corrected 0.5", "Gauss linear corrected"), (S, "default limited corrected 0.5", "default corrected")],
 "uncorrected": [(S, "Gauss linear limited corrected 0.5", "Gauss linear uncorrected"), (S, "default limited corrected 0.5", "default uncorrected")],
 "no limiters": [(S, "cellLimited Gauss linear 1", "Gauss linear")],
 "grad(U) unlimited, upwind's limited": [(S, "grad(U) cellLimited Gauss linear 1", "grad(U) Gauss linear")],
 "upwind's grad(U)": [(S, "linearUpwind limited", "linearUpwind grad(U)")],
 "central": [(S, "linearUpwind limited", "linear")],
 "upwind": [(S, "linearUpwind limited", "upwind")],
 "not bounded": [(S, "bounded Gauss linearUpwind", "Gauss linearUpwind")],
 "tight solves": [(F, "relTol 0.05", "relTol 0.001")],
}
def one(name, env, root):
    case = root / re.sub(r"\W+", "_", name); shutil.copytree(HERE, case)
    for f, a, b in V[name]:
        t = (case / f).read_text(); assert a in t, (name, a); (case / f).write_text(t.replace(a, b))
    c = case / "system/controlDict"; c.write_text(re.sub(r"stopAt \w+;", "stopAt endTime;", re.sub(r"endTime \d+;", "endTime 1500;", c.read_text())))
    t0 = time.time(); r = subprocess.run([shutil.which("simpleFoam", path=env["PATH"]), "-case", str(case)], env=env, capture_output=True, text=True)
    out = []
    for k in ("b0", "b1"):
        _, p, f, _ = cfd_case.forces(case, k); v = (p + f)[-1] / (0.5 * 1.2 * 0.15 ** 2 * 1e-4) if len(p) else [np.nan] * 3
        out += [round(float(v[0]), 4), round(float(v[2]), 4)]
    return f"{name:38s} front drag {out[0]} lift {out[1]}  back drag {out[2]} lift {out[3]}  exit {r.returncode} {time.time() - t0:.0f} s {r.stderr[-200:] if r.returncode else ''}"
program = cfd_fetch.find()
print("DIAG", program)
with cfd_fetch.ready(program) as (env, _), tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(3) as pool:
    for line in pool.map(lambda n: one(n, env, Path(tmp)), V): print("DIAG", line, flush=True)
