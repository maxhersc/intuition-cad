"""One case, one setting changed at a time, on whatever OpenFOAM is here."""
import re, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kernel"))
from athena_kernel import cfd_case, cfd_fetch
HERE = Path(__file__).parent / "diagcase"
S, F = "system/fvSchemes", "system/fvSolution"
B = "constant/polyMesh/boundary"
def sides(kind):
    def go(case):
        for f in (case / "0").glob("*"):
            f.write_text(re.sub(r"(y[01] \{type )empty;", rf"\g<1>{kind};", f.read_text()))
        t = re.sub(r"(y[01]\s*\{\s*type\s+)empty;", rf"\g<1>{kind};", (case / B).read_text())
        t = re.sub(r"(y[01]\s*\{[^}]*?)inGroups[^;]*;", r"\1", t)
        assert t.count(kind + ";") >= 2; (case / B).write_text(t)
    return go
def nu(share):
    def go(case):
        f = case / "constant/transportProperties"; f.write_text(re.sub(r"nu ([-\d.e]+);", lambda m: f"nu {float(m[1]) * share:g};", f.read_text()))
    return go
V = {"empty sides, as it is": None, "symmetry sides": sides("symmetry"), "symmetryPlane sides": sides("symmetryPlane"), "nu x 0.77": nu(0.77)}
def one(name, env, root):
    case = root / re.sub(r"\W+", "_", name); shutil.copytree(HERE, case)
    shutil.rmtree(case / "0"); shutil.copytree(case / "0.orig", case / "0")
    if V[name]: V[name](case)
    c = case / "system/controlDict"; c.write_text(re.sub(r"stopAt \w+;", "stopAt endTime;", re.sub(r"endTime \d+;", "endTime 1500;", c.read_text())))
    t0 = time.time(); r = subprocess.run([shutil.which("simpleFoam", path=env["PATH"]), "-case", str(case)], env=env, capture_output=True, text=True)
    out = []
    for k in ("b0", "b1"):
        _, p, f, _ = cfd_case.forces(case, k); v = (p + f)[-1] / (0.5 * 1.2 * 0.15 ** 2 * 1e-4) if len(p) else [np.nan] * 3
        out += [round(float(v[0]), 4), round(float(v[2]), 4)]
    return f"{name:38s} front drag {out[0]} lift {out[1]}  back drag {out[2]} lift {out[3]}  exit {r.returncode} {time.time() - t0:.0f} s {r.stderr[-600:] if r.returncode else ''}"
program = cfd_fetch.find()
print("DIAG", program)
with cfd_fetch.ready(program) as (env, _), tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(3) as pool:
    for line in pool.map(lambda n: one(n, env, Path(tmp)), V): print("DIAG", line, flush=True)
