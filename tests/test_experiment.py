"""The research runner's bookkeeping, on fake run folders (no model, no CAD).

`benchmark/experiment.py` runs `claude -p` per (brief, arm, rep). Its rules
here each came from a real loss in the 2026-11-26 experiments:

* a run the subscription's usage limit cut is not a run of the arm: left out
  of every table, and once one is cut no further run starts (two batches lost
  runs to the limit, and every run started after the first cut was cut too);
* `--retry-cut` moves cut folders aside so they run again, matching the
  limit's own words ("session limit"), never the word "limit" alone: a real
  run that said "joint limit" was once moved by mistake;
* a run with no score.json is not a zero;
* the competitor-with-checks arm differs from the competitor by one sentence.

And `benchmark/research/analyze.py`'s sensitivity view drops the named ambiguous items
only, and counts full-sheet passes and `done` claims on failed sheets.
"""
import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

import importlib.util  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from benchmark import experiment  # noqa: E402

# research/ is a folder of scripts, not a package: load analyze.py by path.
_spec = importlib.util.spec_from_file_location(
    "research_analyze", Path(__file__).resolve().parent.parent / "benchmark" / "research" / "analyze.py")
analyze = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(analyze)

PASSED, FAILED = [], []


def check(label, ok, detail=""):
    (PASSED if ok else FAILED).append(label)
    print(("PASS  " if ok else "FAIL  ") + label + (f"  — {detail}" if detail and not ok else ""))


def section(title):
    print(f"\n═══ {title} ═══")


def report(min_checks):
    total = len(PASSED) + len(FAILED)
    if total < min_checks:
        print(f"\nRESULT: only {total} assertions ran, floor {min_checks}")
        return 1
    print(f"\nRESULT: {'ALL PASSED' if not FAILED else f'{len(FAILED)} FAILED'}  ({total} assertions)")
    return 0 if not FAILED else 1


TMP = Path(tempfile.mkdtemp(prefix="athena-experiment-test-"))
ROOT = TMP / "exp"


def make(brief, arm, rep, result_text="Done.", items=None, done=True, scored=True):
    f = ROOT / brief / arm / rep
    f.mkdir(parents=True)
    (f / "claude_run.json").write_text(json.dumps(
        {"result_text": result_text, "turns": 10, "elapsed_s": 60, "tokens_total": 1000}))
    (f / "run_output.json").write_text(json.dumps(
        {"ended": "done" if done else "not done"}))
    (f / "part.step").write_text("")
    if scored:
        (f / "score.json").write_text(json.dumps({"items": [
            {"id": k, "result": v, "why": ""} for k, v in (items or {}).items()]}))
    return f


HB = {"outside": "pass", "wall": "pass", "hinge-axis": "fail", "pin-fit": "pass"}
make("hinged-box", "a", "r1", items=HB)
make("hinged-box", "a", "r2", items=dict(HB, wall="fail"))
make("hinged-box", "b", "r1", items=dict(HB, **{"hinge-axis": "pass"}), done=False)
make("hinged-box", "b", "r2", items=HB, scored=False)
cut = make("hinged-box", "b", "r3", items=HB,
           result_text="You've hit your session limit · resets 3am (Europe/London)")
joint = make("hinged-box", "a", "r3", items=HB,
             result_text="Set the joint limit to 110 degrees; done.")

section("cut runs and unscored runs are not rows")
reps = {(r["arm"], r["rep"]) for r in experiment.rows(ROOT)}
check("a cut run is left out", ("b", "r3") not in reps, reps)
check("a run with no score.json is left out, not a zero", ("b", "r2") not in reps, reps)
check("a run that says 'joint limit' is a run", ("a", "r3") in reps, reps)
check("cut_off reads the limit's words", experiment.cut_off(cut) and not experiment.cut_off(joint))
weekly = make("hinged-box", "c", "r1",
              result_text="You've hit your weekly limit · resets Dec 1 at 4am (America/Toronto)")
check("a run cut by the WEEKLY limit is cut too (21 exp3 runs started after one)",
      experiment.cut_off(weekly) and experiment.reset_time(weekly).startswith("resets Dec 1"))
dns = make("hinged-box", "c", "r2", result_text=(
    "API Error: Can't reach the API server \u2014 check your internet or DNS (ENOTFOUND)"))
old_cli = make("hinged-box", "c", "r3", result_text=(
    "API Error: 400 Claude Code 2.1.241 does not support this model; version 2.1.280 "
    "or newer is required."))
own = make("hinged-box", "c", "r4", result_text="Done. The server was overloaded with parts, so I merged two.")
check("a run the API never reached is cut (28 exp3 runs, DNS down), and says why",
      experiment.cut_reason(dns) == "apierror" and experiment.cut_reason(old_cli) == "apierror",
      (experiment.cut_reason(dns), experiment.cut_reason(old_cli)))
check("  ...but a run that says 'overloaded' in its own words is a run",
      not experiment.cut_off(own) and experiment.cut_reason(weekly) == "ratelimited")
import shutil as _sh  # noqa: E402
_sh.rmtree(weekly.parent)
check("reset_time quotes when it resets", experiment.reset_time(cut).startswith("resets 3am"),
      experiment.reset_time(cut))

section("--retry-cut moves only the cut run aside")
moved = experiment.move_cut(ROOT)
check("one folder moved", len(moved) == 1, moved)
check("  ...to <root>_excluded/ratelimited/<brief>/<arm>/<rep>",
      moved and moved[0] == TMP / "exp_excluded" / "ratelimited" / "hinged-box" / "b" / "r3",
      moved)
check("  ...and the joint-limit run stayed", joint.exists())
check("  ...and the cut folder's place is free for the rerun", not cut.exists())
make("hinged-box", "b", "r3", result_text="You've hit your session limit · resets 4am")
again = experiment.move_cut(ROOT)
check("a second cut of the same rep does not overwrite the first",
      again and again[0].name == "r3-2" and moved[0].exists(), again)

section("once the limit is hit, no run starts")
experiment._STOP.clear()
out = io.StringIO()
with contextlib.redirect_stdout(out):
    hit = experiment._limit_hit("hinged-box", "b", make("hinged-box", "b", "r9",
                                result_text="You've hit your session limit · resets 5am"))
    experiment._one("hinged-box", "b", ROOT / "hinged-box" / "b" / "r10", "sonnet", 1, 1)
said = out.getvalue()
check("a cut run sets the stop", hit and experiment._STOP.is_set())
check("  ...says when the limit resets", "resets 5am" in said, said)
check("  ...and the next run is HELD, not started",
      "HELD  hinged-box/b/r10" in said and not (ROOT / "hinged-box" / "b" / "r10").exists(), said)
experiment._STOP.clear()

section("the competitor-with-checks arm is one sentence apart")
seen = {}
import baseline_run  # noqa: E402
real = baseline_run.build_command


def capture(claude, model_id, config_path, line, max_turns, server_name=""):
    seen["line"] = line
    raise RuntimeError("stop here")


baseline_run.build_command = capture
try:
    for checks in (False, True):
        try:
            experiment._competitor("a brief", "sonnet", TMP / f"comp{checks}", 1, 1, checks=checks)
        except RuntimeError:
            pass
        seen[checks] = seen.pop("line", None)
finally:
    baseline_run.build_command = real
check("the plain competitor gets its own line only", seen[False] == experiment.COMPETITOR_LINE,
      seen[False])
check("the checks arm gets that line plus the checks sentence",
      seen[True] == experiment.COMPETITOR_LINE + experiment.CHECKS_LINE, seen[True])
check("  ...and it is an arm the runner knows", experiment.COMPETITOR_CHECKS in experiment.ARMS)

section("the product with and without check's unasked facts (2026-12-04)")
check("program-held-nofacts is program-held with AI_CAD_FACTS=0 and nothing else",
      experiment.PRODUCT_ARMS.get("program-held-nofacts")
      == {**experiment.PRODUCT_ARMS["program-held"], "AI_CAD_FACTS": "0"}
      and "program-held-nofacts" in experiment.ARMS,
      experiment.PRODUCT_ARMS.get("program-held-nofacts"))

section("analysis: sensitivity, full sheets and overclaims")
for f in (ROOT / "hinged-box" / "b").glob("r9*"):
    import shutil
    shutil.rmtree(f)
a = analyze.analyse(ROOT)
s = analyze.analyse(ROOT, drop=analyze.AMBIGUOUS)
check("arm a: 0.67 of items with hinge-axis, 0.83 without",
      abs(a["arms"]["a"]["all"]["mean"] - (0.75 + 0.5 + 0.75) / 3) < 1e-9
      and abs(s["arms"]["a"]["all"]["mean"] - (1 + 2 / 3 + 1) / 3) < 1e-9,
      (a["arms"]["a"]["all"]["mean"], s["arms"]["a"]["all"]["mean"]))
check("no full sheet with the ambiguous item, two without",
      a["arms"]["a"]["sheet_passed"] == 0 and s["arms"]["a"]["sheet_passed"] == 2,
      (a["arms"]["a"], s["arms"]["a"]))
check("every done of arm a is an overclaim with it, one without",
      a["arms"]["a"]["overclaim"] == 3 and s["arms"]["a"]["overclaim"] == 1)
check("arm b passed its sheet and did not say done: no overclaim",
      a["arms"]["b"]["overclaim"] == 0 and a["arms"]["b"]["sheet_passed"] == 1)
check("the sensitivity drops only the named item",
      set(s["items"]) == {"hinged-box|outside", "hinged-box|wall", "hinged-box|pin-fit"},
      sorted(s["items"]))
md = analyze.markdown(a)
check("the table shows full sheets and overclaims", "| 0/3 | 3/3 |" in md, md)

# ── a run whose design is a file writes its outputs in a folder of its own ──
with tempfile.TemporaryDirectory() as tmp:
    run = Path(tmp)
    check("an empty run folder is its own answer", experiment.outputs_of(run) == run)
    for name in ("parts__arm", "parts__lid"):
        (run / name).mkdir()
        (run / name / "run_output.json").write_text('{"ended": "done accepted"}')
    (run / "parts__arm" / "part.step").write_text("x")
    check("the one design that wrote a part is found",
          experiment.outputs_of(run) == run / "parts__arm")
    check("its run reads as built and done",
          experiment.summarise("gearbox", "program-held", run)["built"] is True
          and experiment.summarise("gearbox", "program-held", run)["done"] is True)
    (run / "parts__lid" / "part.step").write_text("x")
    check("two parts and no assembly is no single answer", experiment.outputs_of(run) == run)
    (run / "assemblies__all").mkdir()
    (run / "assemblies__all" / "part.step").write_text("x")
    check("the one assembly is the answer", experiment.outputs_of(run) == run / "assemblies__all")
    (run / "part.step").write_text("x")
    check("a part in the run folder itself wins", experiment.outputs_of(run) == run)

section("Figures: compared between arms, judged by no limit")
with tempfile.TemporaryDirectory() as tmp:
    run = Path(tmp) / "r1"
    run.mkdir()
    (run / "score.json").write_text(json.dumps(
        {"items": [], "figures": {"mass_g": 270.6, "tip_margin_mm": None}}))
    check("a run's figures are read from its score, a figure not measured kept as None",
          experiment.summarise("arm-payload", "program-held", run)["figures"]
          == {"mass_g": 270.6, "tip_margin_mm": None})
rows_ = {("arm-payload", "a"): [{"figures": {"mass_g": 200.0, "tip_margin_mm": None}},
                                 {"figures": {"mass_g": 300.0, "tip_margin_mm": None}},
                                 {"figures": {}}]}
lines = experiment.figure_rows(rows_)
check("the table gives each figure's mean, range and how many runs measured it, and says "
      "when no run did", lines == ["  arm-payload a mass_g: 250 [200 .. 300] n=2/3",
                                   "  arm-payload a tip_margin_mm: not measured in any run"], lines)
check("a sheet with no figures adds no lines", experiment.figure_rows(
    {("gearbox", "a"): [{"figures": {}}]}) == [])

section("Each run records the text of the brief it ran")
# The real launcher refuses a run folder that is not empty (benchmark_launch,
# "a run folder is never reused"). brief.json was first written BEFORE the
# launch, so on 2026-12-05 all 40 runs of an A/B were refused at once; this
# stand-in refuses the same way, and the record must be written after.
import types  # noqa: E402
launched = []


def _fake_launch(text, model, folder, **kw):
    folder = Path(folder)
    if folder.exists() and any(folder.iterdir()):
        raise RuntimeError(f"{folder} is not empty")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "claude_run.json").write_text("{}")
    launched.append(folder)
    return types.SimpleNamespace(stopped="", turns=1, elapsed=1.0, refused="")


_real = sys.modules.get("benchmark_launch")
sys.modules["benchmark_launch"] = types.SimpleNamespace(launch=_fake_launch)
_saved_prompt, experiment.product_prompt = experiment.product_prompt, lambda arm: "system"
try:
    with tempfile.TemporaryDirectory() as tmp:
        run = Path(tmp) / "gearbox" / "program-held" / "r1"
        with contextlib.redirect_stdout(io.StringIO()) as said:
            experiment._one("gearbox", "program-held", run, "sonnet", 10, 60)
        check("a run is launched into an EMPTY folder (the launcher refuses any other)",
              launched == [run] and "FAIL" not in said.getvalue(), said.getvalue())
        check("...and brief.json is written once it is over",
              json.loads((run / "brief.json").read_text())["brief"] == "gearbox")
finally:
    experiment.product_prompt = _saved_prompt
    if _real is None:
        sys.modules.pop("benchmark_launch", None)
    else:
        sys.modules["benchmark_launch"] = _real
with tempfile.TemporaryDirectory() as tmp:
    run = Path(tmp) / "gearbox" / "program-held" / "r1"
    experiment.record_brief(run, "gearbox")
    rec = json.loads((run / "brief.json").read_text())
    from benchmark import briefs as _briefs
    check("brief.json holds the brief, its text, and a version that is the text's hash",
          rec["brief"] == "gearbox" and rec["text"] == _briefs.BRIEFS["gearbox"]
          and rec["version"] == experiment.brief_version(_briefs.BRIEFS["gearbox"])
          and len(rec["version"]) == 8)
    check("a different text is a different version",
          experiment.brief_version("a") != experiment.brief_version("b"))
    (run / "score.json").write_text(json.dumps({"items": []}))
    (run / "claude_run.json").write_text(json.dumps({"elapsed_s": 60, "tokens_total": 1}))
    old = run.parent / "r2"
    old.mkdir()
    (old / "score.json").write_text(json.dumps({"items": []}))
    (old / "claude_run.json").write_text(json.dumps({"elapsed_s": 60, "tokens_total": 1}))
    check("a run made before runs recorded it reads as no version",
          experiment.summarise("gearbox", "program-held", old)["brief_version"] == ""
          and experiment.summarise("gearbox", "program-held", run)["brief_version"] == rec["version"])
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        experiment.table(type("A", (), {"root": tmp, "json": False})())
    check("the table keeps the two apart: one row per text of the brief",
          f"gearbox@{rec['version']}" in out.getvalue()
          and sum(1 for line in out.getvalue().splitlines() if line.startswith("gearbox")) == 2,
          out.getvalue())

raise SystemExit(report(min_checks=37))
