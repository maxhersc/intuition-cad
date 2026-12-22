"""How real and finished a built part LOOKS: a judged score and measured signals.

The research's parts passed their checklists and looked like diagrams
(benchmark/research/renders/results_r1.png). The checklist scores function only, so
nothing rewarded a part that looks made. This adds a second score, kept apart
from the checklist:

* **the judge**: a model (Sonnet through `claude -p`, the owner's login) is shown
  the part from the corner and the front, the same two views the owner rated on
  the rating page, and scores it on the owner's rubric: 1 (a diagram of the idea)
  to 5 (a real, well-designed product), and four yes/no marks (recognisable,
  believable proportions, mounting and fastening features, finished). It sees the
  brief, never which setup made the part.
* **measured signals**, which cannot be argued with and catch the judge
  drifting: the share of edges that are rounded (tangent), faces per body, and
  round features (cylindrical faces) per body, read from the kernel's state of
  the part.

A judge is trusted only once `calibrate` shows it agrees with the owner on the
rated parts (benchmark/research/looks/). Until then its scores are reported as UNCALIBRATED.

    python3 -m benchmark.looks judge --run <run folder> [--brief <id>]
    python3 -m benchmark.looks judge --root /Users/Shared/athena-bench/exp3
    python3 -m benchmark.looks calibrate benchmark/research/looks/owner_ratings.json benchmark/research/looks/rating_key.json

Rendering and the signals use the CAD kernel (as the rating page did); the
judge's words are its own. Nothing here is part of the product.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

#: Where benchmark folders live: outside the home folder, because a run there
#: would read the project context above it. macOS's shared folder there;
#: Linux has no /Users, so /var/tmp, which every user may write (docs/LINUX.md).
BENCH_DEFAULT = ("/Users/Shared/athena-bench" if sys.platform == "darwin"
                 else "/var/tmp/athena-bench")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

#: The owner's rubric, word for word as the rating page put it.
RUBRIC = (
    "Score 1-5: 1 = a diagram of the idea, 3 = a plausible first prototype, 5 = looks "
    "like a real, well-designed product you could print and use.\n"
    "Marks (true/false): recognisable (it reads as the object asked for); "
    "proportions (believable proportions); features (real mounting and fastening "
    "features: bosses, horns, screw seats); finish (rounded edges, ribs, printable "
    "details).")

JUDGE_SYSTEM = (
    "You are a senior mechanical designer judging how real and finished a 3D-printed "
    "part looks, from two rendered views (corner and front). You judge the design, "
    "not the rendering. Judge it the way you would a part a colleague handed you. "
    "Answer with ONE JSON object and nothing else: "
    '{"score": 1-5, "recognisable": bool, "proportions": bool, "features": bool, '
    '"finish": bool, "why": "one or two sentences"}.')

MARKS = ("recognisable", "proportions", "features", "finish")
JUDGE_MODEL = "sonnet"
JUDGE_SECONDS = 300


# ── rendering and signals (the CAD kernel) ──────────────────────────────────

class _Kernel:
    """One kernel for a batch of parts, unfenced (it reads STEP files)."""

    def __init__(self):
        import kernel_client
        os.environ["AI_CAD_KERNEL_UNFENCED"] = "1"
        tmp = Path(tempfile.mkdtemp(prefix="athena-looks-"))
        self.k = kernel_client.Kernel(autosave=tmp / "a.FCStd", log_path=tmp / "k.log",
                                      home=tmp / "home", store=tmp / "store")
        self.k.start()

    def view(self, step: Path, out: Path) -> tuple[dict, dict]:
        """Render corner and front views of *step* into *out*, and read its state."""
        self.k.request("new_document")
        out.mkdir(parents=True, exist_ok=True)
        paths = {"iso": str(out / "corner.png"), "front": str(out / "front.png")}
        script = ("import Part\nfrom athena_kernel import model\n"
                  f"s = Part.Shape(); s.read({str(step)!r})\n"
                  "for i, so in enumerate(s.Solids): model.add_body('b%d' % i, so)\n")
        r = self.k.request("execute_script", script=script, timeout=300, render=paths)
        if r.get("status") != "success":
            raise RuntimeError(f"could not load {step}: {(r.get('error') or '')[-300:]}")
        return paths, r.get("state") or {}

    def stop(self):
        self.k.stop()


def signals(state: dict) -> dict:
    """Measured finish signals from the kernel's state of the part."""
    bodies = [b for b in state.get("bodies") or [] if isinstance(b, dict) and "error" not in b]
    if not bodies:
        return {"bodies": 0}
    edges = sum(int(b.get("edge_count") or 0) for b in bodies)
    tangent = sum(int(b.get("tangent_edges") or 0) for b in bodies
                  if isinstance(b.get("tangent_edges"), int))
    faces = [int(b.get("face_count") or 0) for b in bodies]
    return {"bodies": len(bodies),
            "rounded_edge_share": round(tangent / edges, 3) if edges else 0.0,
            "faces_per_body": round(statistics.mean(faces), 1),
            "min_faces_body": min(faces),
            "primitive_bodies": sum(1 for f in faces if f <= 6)}


# ── the judge (claude -p, the owner's login) ────────────────────────────────

def _brief_text(brief: str | None) -> str:
    if not brief:
        return "(no brief given)"
    from benchmark.briefs import BRIEFS
    return dict(BRIEFS).get(brief, brief)


def judge_images(images: dict, brief: str | None, model: str = JUDGE_MODEL) -> dict:
    """Ask the judge about two rendered views. Returns its verdict dict, with
    `error` when no usable answer came back (never a made-up score)."""
    claude = shutil.which("claude")
    if claude is None:
        return {"error": "no `claude` on PATH"}
    # The run folder must live outside the home folder (benchmark_launch's rule:
    # project context above it), so the judge works in BENCH_DEFAULT.
    base = Path(os.environ.get("ATHENA_LOOKS_DIR", f"{BENCH_DEFAULT}/_looks"))
    base.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="judge-", dir=base))
    for name, src in images.items():
        shutil.copy(src, work / {"iso": "corner.png"}.get(name, f"{name}.png"))
    prompt = (f"The brief the designer was given:\n{_brief_text(brief)}\n\n"
              f"Read corner.png and front.png in the current folder (two views of the "
              f"part, colours only tell bodies apart), then judge.\n\n{RUBRIC}")
    import baseline_run
    env = {k: v for k, v in os.environ.items() if k not in baseline_run.SCRUBBED_ENV}
    cmd = [claude, "-p", "--model", model, "--tools", "Read", "--allowedTools", "Read",
           "--permission-mode", "dontAsk", "--system-prompt", JUDGE_SYSTEM,
           "--setting-sources", "project", "--disable-slash-commands",
           "--no-session-persistence", "--output-format", "json"]
    try:
        proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                              timeout=JUDGE_SECONDS, cwd=str(work), env=env)
    except subprocess.TimeoutExpired:
        return {"error": f"the judge ran over {JUDGE_SECONDS} s"}
    try:
        outer = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"error": f"no JSON from claude: {(proc.stdout + proc.stderr)[-300:]}"}
    out = parse_verdict(str(outer.get("result") or ""))
    if "error" not in out:
        out["model"] = model
        out["cost_usd_reported"] = outer.get("total_cost_usd")
    return out


def parse_verdict(text: str) -> dict:
    """The judge's JSON verdict from its answer, or `{"error": ...}`: a score
    that is missing, not a number, or outside 1-5 is never guessed."""
    if any(k in text.lower() for k in ("session limit", "weekly limit", "5-hour limit")):
        return {"error": "usage limit: " + text[:200]}
    m = re.search(r"\{.*\}", text, re.S)
    try:
        verdict = json.loads(m.group(0)) if m else None
    except json.JSONDecodeError:
        verdict = None
    score = verdict.get("score") if isinstance(verdict, dict) else None
    if isinstance(score, bool) or not isinstance(score, (int, float)) or not 1 <= score <= 5:
        return {"error": f"the judge's answer was not a verdict: {text[:300]}"}
    out = {"score": float(score), "why": str(verdict.get("why") or "")}
    for k in MARKS:
        out[k] = verdict.get(k) is True
    return out


def judge_run(folder: Path, brief: str | None, kernel: _Kernel,
              model: str = JUDGE_MODEL, force: bool = False) -> dict:
    """Judge one run folder; writes `looks.json` beside its score."""
    out = folder / "looks.json"
    if out.exists() and not force:
        kept = json.loads(out.read_text())
        # A verdict is kept; an error is judged again. On 2026-11-27 the 5-hour
        # limit cut the judge after 28 parts and the other 32 were saved as
        # "usage limit" errors, which a rerun then skipped as done.
        if "could_not_judge" in kept or "score" in (kept.get("judge") or {}):
            return kept
    step = folder / "part.step"
    if not step.exists():
        result = {"could_not_judge": "no part.step"}
    else:
        images, state = kernel.view(step, folder / "looks")
        result = {"signals": signals(state), "judge": judge_images(images, brief, model),
                  "calibrated": calibrated()}
    out.write_text(json.dumps(result, indent=2) + "\n")
    return result


CALIBRATION = ROOT / "benchmark" / "research" / "looks" / "calibration.json"


def calibrated() -> bool:
    """True once `calibrate` has found the judge agrees with the owner."""
    try:
        return bool(json.loads(CALIBRATION.read_text()).get("trusted"))
    except (OSError, json.JSONDecodeError):
        return False


# ── calibration against the owner's ratings ─────────────────────────────────

def _ranks(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    ranks = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman(a, b) -> float | None:
    if len(a) < 3:
        return None
    ra, rb = _ranks(a), _ranks(b)
    ma, mb = statistics.mean(ra), statistics.mean(rb)
    num = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    den = (sum((x - ma) ** 2 for x in ra) * sum((y - mb) ** 2 for y in rb)) ** 0.5
    return num / den if den else None


#: The bar the judge must clear to be trusted: it ranks parts as the owner
#: does (Spearman >= 0.6) and its scores are within a point on average.
TRUST_RHO, TRUST_MAE = 0.6, 1.0


def compare(owner: dict, judge: dict) -> dict:
    """*owner* and *judge*: {part: {"score", marks...}}. Returns agreement."""
    common = sorted(k for k in owner if k in judge and owner[k].get("score")
                    and judge[k].get("score"))
    a = [float(owner[k]["score"]) for k in common]
    b = [float(judge[k]["score"]) for k in common]
    rho = spearman(a, b)
    mae = statistics.mean(abs(x - y) for x, y in zip(a, b)) if common else None
    marks = {m: (sum(1 for k in common if bool(owner[k].get(m)) == bool(judge[k].get(m)))
                 / len(common) if common else None) for m in MARKS}
    trusted = rho is not None and mae is not None and rho >= TRUST_RHO and mae <= TRUST_MAE
    return {"n": len(common), "spearman": rho, "mean_abs_diff": mae,
            "mark_agreement": marks, "trusted": trusted,
            "bar": {"spearman_at_least": TRUST_RHO, "mean_abs_diff_at_most": TRUST_MAE}}


# ── command line ────────────────────────────────────────────────────────────

def _folders(root: Path):
    for run in sorted(root.glob("*/*/r*")):
        if run.is_dir():
            yield run.parent.parent.name, run


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python3 -m benchmark.looks")
    sub = p.add_subparsers(dest="cmd", required=True)
    j = sub.add_parser("judge")
    j.add_argument("--run")
    j.add_argument("--brief")
    j.add_argument("--root")
    j.add_argument("--model", default=JUDGE_MODEL)
    j.add_argument("--force", action="store_true")
    c = sub.add_parser("calibrate")
    c.add_argument("ratings", help="owner ratings JSON: {part: {score, marks...}}")
    c.add_argument("key", help="rating key JSON: {part: 'expN/brief/arm/rN'}")
    c.add_argument("--bench", default=BENCH_DEFAULT)
    c.add_argument("--model", default=JUDGE_MODEL)
    args = p.parse_args(argv)
    if args.cmd == "judge":
        kernel = _Kernel()
        try:
            if args.run:
                runs = [(args.brief, Path(args.run))]
            else:
                runs = list(_folders(Path(args.root)))
            for brief, folder in runs:
                r = judge_run(folder, brief, kernel, args.model, args.force)
                v = r.get("judge") or {}
                print(f"{folder}: {v.get('score', v.get('error', r.get('could_not_judge')))} "
                      f"{r.get('signals', {})}", flush=True)
        finally:
            kernel.stop()
        return 0
    owner = json.loads(Path(args.ratings).read_text())
    key = json.loads(Path(args.key).read_text())
    kernel = _Kernel()
    judged = {}
    try:
        for part, rel in key.items():
            if part not in owner:
                continue
            folder = Path(args.bench) / rel
            brief = rel.split("/")[1]
            r = judge_run(folder, brief, kernel, args.model)
            if (r.get("judge") or {}).get("score"):
                judged[part] = r["judge"]
    finally:
        kernel.stop()
    result = compare(owner, judged)
    CALIBRATION.parent.mkdir(parents=True, exist_ok=True)
    CALIBRATION.write_text(json.dumps({**result, "judge_model": args.model}, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
