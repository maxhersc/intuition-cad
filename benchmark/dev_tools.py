"""The research tools of Intuition CAD's MCP server (`athena_mcp.py --dev`).

A developer's or a research swarm's view of Intuition CAD, for an agent that is
itself the model: which briefs exist, start one, SCORE the part it built with
the real scorer, read what runs have done, compare configurations, and run
the test suite. Nothing here talks to a model, and nothing here changes a
design: the tools read the logs the harness already writes and call the
scorer, the ledger and the lessons miner exactly as the command line does.

They are off in a normal install (`--dev` turns them on) because they expose
the run logs and the test runner, which a person designing a part has no use for.

THE SCORER IS NOT BLIND HERE. `benchmark/scorer.py` reports every item of a
sheet with the measured number, so an agent that scores, reads and rebuilds is
tuning to the sheet. That is right for finding what is wrong with Intuition CAD and
wrong for a held-out comparison; a paper that reports a pass rate must say
which kind of run produced it (`SWARM.md`). `score` says so in its reply.

THE SERVER'S OWN SESSIONS. Every handler takes the design the call is about;
`athena_mcp.AthenaServer` supplies it, so a swarm of agents sharing one server
each scores their own part.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import workspace

ROOT = Path(__file__).resolve().parent.parent

#: A reply longer than this is cut from the front (what matters is last).
CLIP = 6000

_SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")
_SAFE_FILTER = re.compile(r"^[A-Za-z0-9_.,-]{0,120}$")

SCOPE = {"type": "string", "enum": ["mine", "swarm"],
         "description": ("`mine`: this worker's own runs (default). `swarm`: "
                         "every worker's, when this server was started in a "
                         "swarm folder.")}


def _spec(name: str, description: str, properties: dict | None = None,
          required: list[str] | None = None) -> dict:
    schema = {"type": "object", "properties": properties or {}}
    if required:
        schema["required"] = required
    return {"name": name, "description": description, "inputSchema": schema}


TOOLS = [
    _spec("briefs",
          "The held briefs: the name and the request each one is, and whether "
          "a scoring sheet exists for it. Start one with `brief`."),
    _spec("brief",
          "Start a run on a held brief, on a NEW empty design: returns the "
          "request in the person's words, then build it with the other tools "
          "and `done`. `score` measures what you built.",
          {"name": {"type": "string", "description": "A name from `briefs`."}},
          ["name"]),
    _spec("score",
          "Measure the part as it stands against a brief's acceptance sheet "
          "with the REAL scorer (a separate FreeCAD process that shares "
          "nothing with this app's own checks). Every item comes back "
          "pass / fail / could_not_measure with the number. It is not blind: "
          "do not report a result you tuned to it as a held-out pass.",
          {"name": {"type": "string",
                    "description": "A brief name; default: the brief this "
                                   "session started."}}),
    _spec("runs",
          "Recent runs from the ledger: when, how each ended, how far it got, "
          "how long it took, the model and condition, and the request.",
          {"scope": SCOPE,
           "limit": {"type": "integer", "description": "How many (default 20)."}}),
    _spec("run",
          "One run's log: its summary.txt, its steps, and the error of each "
          "failed step. `id` is a folder name from `runs`.",
          {"id": {"type": "string"}, "scope": SCOPE}, ["id"]),
    _spec("compare",
          "The ledger's configurations side by side: runs, how far each got, "
          "median time. The answer to \"did my change help\".",
          {"scope": SCOPE}),
    _spec("lessons",
          "The failures that recurred across runs, worst first, as the "
          "builder is told them.", {"scope": SCOPE}),
    _spec("script_shapes",
          "The kernel-script shapes (calls without numbers) used three or more "
          "times: each a candidate for a catalog action.", {"scope": SCOPE}),
    _spec("edit_summary",
          "Accepted, rejected, reverted and undone edits by action id.",
          {"scope": SCOPE}),
    _spec("swarm",
          "Every worker's run count and last run, and the folder the combined "
          "ledger was written to (`all_runs.jsonl`, one row per run, with the "
          "worker named): the data for a paper.", {}),
    _spec("tests",
          "Start the test suite (tests/run_tests.py, optionally a filter such "
          "as `kernel_measure`) in the background. Returns a job id: poll it "
          "with `job`. Slow, and exits 2 when the machine is not set up.",
          {"filter": {"type": "string"}}),
    _spec("job", "A background job's status and the tail of its output.",
          {"id": {"type": "string"}}, ["id"]),
]

NAMES = tuple(t["name"] for t in TOOLS)


# ── helpers ─────────────────────────────────────────────────────────────────

def _clip(text: str, limit: int = CLIP) -> str:
    text = str(text)
    return text if len(text) <= limit else "…" + text[-limit:]


def _log_dirs(scope: str | None) -> list[Path]:
    """The log folders a read covers. `swarm` falls back to this worker's own
    when the server is not in a swarm folder, and says nothing about it."""
    import llm
    if scope == "swarm":
        found = workspace.ledger_dirs()
        if found:
            return found
    return [Path(llm.LOG_DIR)]


def _briefs() -> dict[str, str]:
    import baseline_run
    return dict(baseline_run.BRIEFS)


def _sheet_path(name: str) -> Path | None:
    path = ROOT / "benchmark" / "sheets" / f"{name}.json"
    return path if path.is_file() else None


def _ok(text: str):
    return text, False


def _bad(text: str):
    return text, True


# ── the tools ───────────────────────────────────────────────────────────────

def briefs(_args, _ctx):
    lines = []
    for name, text in _briefs().items():
        sheet = "sheet" if _sheet_path(name) else "no sheet"
        lines.append(f"{name} ({sheet}): {text}")
    return _ok("\n\n".join(lines))


def score(args, ctx):
    import benchmark.scorer as scorer
    import llm
    name = str(args.get("name") or ctx.brief_name or "").strip()
    if not name:
        return _bad("Say which brief to score against (`name`), or start one "
                    "with `brief`. See `briefs`.")
    sheet = _sheet_path(name) if _SAFE_ID.match(name) else None
    if sheet is None:
        return _bad(f"No scoring sheet named {name!r}. `briefs` lists them.")
    folder = ctx.scores_dir()
    target = folder / f"{ctx.design_id}-{int(time.time())}.step"
    llm.use_design(ctx.design_id)
    try:
        written = llm.export_part(target)
        result = scorer.score(sheet, written["path"],
                              sheets_dir=sheet.parent)
    except (llm.PipelineError, scorer.SheetError) as exc:
        return _bad(f"Could not score: {exc}")
    text = scorer.format_result(result)
    return _ok(text + f"\n\n(part: {written['path']}. Not blind: this sheet "
                      "was visible to you.)")


def runs(args, _ctx):
    import ledger
    limit = max(1, min(200, int(args.get("limit") or 20)))
    rows = []
    for folder in _log_dirs(args.get("scope")):
        rows += ledger.read(folder)
    rows.sort(key=lambda r: getattr(r, "at", ""))
    if not rows:
        return _ok("No runs recorded yet. A row is written when a run ends.")
    lines = [f"{len(rows)} run(s); the last {min(limit, len(rows))}:"]
    for r in rows[-limit:]:
        lines.append(
            f"{r.at}  {r.ended:<22} {r.stage:<12} {r.seconds:>6.0f}s  "
            f"{ledger.condition_of(r.config):<2} {ledger.describe(r.config)[:30]:<30}  "
            f"{(r.brief or '')[:70]}")
    return _ok("\n".join(lines))


def _find_run(run_id: str, scope: str | None) -> Path | None:
    if not _SAFE_ID.match(run_id):
        return None
    for folder in _log_dirs(scope):
        candidate = folder / run_id
        if candidate.is_dir() and candidate.resolve().parent == folder.resolve():
            return candidate
    return None


def run(args, _ctx):
    folder = _find_run(str(args.get("id") or ""), args.get("scope"))
    if folder is None:
        return _bad("No such run. `runs` lists folder names.")
    parts = []
    summary = folder / "summary.txt"
    parts.append(_clip(summary.read_text(encoding="utf-8", errors="replace"), 4000)
                 if summary.is_file() else "(no summary.txt: the run did not end cleanly)")
    steps = sorted(p for p in folder.iterdir() if p.is_dir())
    parts.append(f"\n{len(steps)} step(s): " + ", ".join(p.name for p in steps[:40]))
    failed = []
    for step in steps:
        try:
            response = json.loads((step / "response.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(response, dict) and response.get("status") == "failure":
            failed.append(f"  {step.name}: {str(response.get('error') or '?')[-300:]}")
    if failed:
        parts.append(f"{len(failed)} failed step(s):\n" + "\n".join(failed[:12]))
    return _ok(_clip("\n".join(parts)))


def compare(args, _ctx):
    import ledger
    rows = []
    for folder in _log_dirs(args.get("scope")):
        rows += ledger.read(folder)
    groups = ledger.compare(rows)
    if not groups:
        return _ok("Nothing to compare: no full runs recorded.")
    return _ok("\n".join(ledger.format_table(groups)))


def lessons(args, _ctx):
    import lessons as mined
    found = []
    for folder in _log_dirs(args.get("scope")):
        found += mined.mine(log_dir=folder)
    text = mined.render(found)
    return _ok(text or "No failure has recurred across runs.")


def script_shapes(args, _ctx):
    import guarded_script
    rows = []
    for folder in _log_dirs(args.get("scope")):
        rows += guarded_script.read(folder)
    found = guarded_script.recurring(rows)
    lines = [f"{len(rows)} script(s) logged; {len(found)} shape(s) used "
             f"{guarded_script.CANDIDATE_MIN}+ times."]
    for e in found:
        lines.append(f"  {e['uses']:>3}x in {e['runs']} run(s), {e['held']} held: "
                     + " > ".join(e["calls"] or []))
    return _ok("\n".join(lines))


def edit_summary(args, _ctx):
    import edit_stream
    rows = []
    for folder in _log_dirs(args.get("scope")):
        rows += edit_stream.read(folder)
    return _ok("\n".join(edit_stream.format_summary(rows)))


def swarm(_args, _ctx):
    import ledger
    root = workspace.swarm_root()
    found = workspace.workers(root)
    if root is None or not found:
        return _ok("This server is not in a swarm folder (start it with "
                   "`--workspace <root>/<worker>`).")
    lines, combined = [f"{len(found)} worker(s) under {root}:"], []
    for w in found:
        rows = ledger.read(workspace.log_dir(w))
        last = max((r.at for r in rows), default="-")
        lines.append(f"  {w.name:<16} {len(rows):>4} run(s), last {last}")
        for r in rows:
            record = json.loads(r.to_json())
            record["worker"] = w.name
            combined.append(record)
    out = root / "all_runs.jsonl"
    try:
        out.write_text("".join(json.dumps(c) + "\n" for c in combined),
                       encoding="utf-8")
        lines.append(f"{len(combined)} row(s) written to {out}")
    except OSError as exc:
        lines.append(f"could not write {out}: {exc}")
    return _ok("\n".join(lines))


# ── background jobs ─────────────────────────────────────────────────────────

_JOBS: dict[str, dict] = {}
_JOBS_LOCK = threading.Lock()


def tests(args, ctx):
    pattern = str(args.get("filter") or "").strip()
    if not _SAFE_FILTER.match(pattern):
        return _bad("The filter is letters, digits, `_`, `.`, `-` and `,`.")
    folder = ctx.jobs_dir()
    job_id = datetime.now().strftime("t%Y%m%d-%H%M%S")
    log = folder / f"{job_id}.log"
    command = [sys.executable, str(ROOT / "tests" / "run_tests.py")]
    if pattern:
        command.append(pattern)
    # A closed lid freezes a run for minutes without failing it (CLAUDE.md).
    if sys.platform == "darwin" and shutil.which("caffeinate"):
        command = ["caffeinate", "-is"] + command
    handle = open(log, "wb")
    proc = subprocess.Popen(command, cwd=str(ROOT), stdout=handle,
                            stderr=subprocess.STDOUT)
    with _JOBS_LOCK:
        _JOBS[job_id] = {"proc": proc, "log": log, "handle": handle,
                         "started": time.time(), "command": " ".join(command[-2:])}
    return _ok(f"Started {job_id}. Poll `job` with this id; the suite takes "
               "minutes, longer with the lid closed.")


def job(args, _ctx):
    job_id = str(args.get("id") or "")
    with _JOBS_LOCK:
        entry = _JOBS.get(job_id)
    if entry is None:
        return _bad("No such job in this server (jobs do not survive a restart).")
    code = entry["proc"].poll()
    entry["handle"].flush()
    text = entry["log"].read_text(encoding="utf-8", errors="replace")
    state = ("running" if code is None else
             "PASSED" if code == 0 else
             "machine not set up (exit 2)" if code == 2 else f"FAILED (exit {code})")
    took = int(time.time() - entry["started"])
    return _ok(f"{job_id}: {state}, {took}s.\n" + _clip("".join(text.splitlines(True)[-60:])))


HANDLERS = {"briefs": briefs, "score": score, "runs": runs, "run": run,
            "compare": compare, "lessons": lessons,
            "script_shapes": script_shapes, "edit_summary": edit_summary,
            "swarm": swarm, "tests": tests, "job": job}
