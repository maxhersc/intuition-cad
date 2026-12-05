"""Run, score and tabulate the CAD-interface experiment (`CAD_RESEARCH.md`).

    python3 -m benchmark.experiment run   --root ~/athena-bench/exp1 \\
            --briefs hinged-box robot-arm --arms typed geom-python --reps 2 --parallel 3
    python3 -m benchmark.experiment score --root ~/athena-bench/exp1
    python3 -m benchmark.experiment table --root ~/athena-bench/exp1 [--json]

A run is one `claude -p` session (`benchmark_launch.launch`) on one brief, with
the MCP server in one research arm (`ATHENA_ARM`) and the script sandbox on.
Folders are `<root>/<brief>/<arm>/r<k>`; a folder that already has a
`claude_run.json` is never run again, so `run` resumes. Scoring is a separate
step, so a scorer fix rescores without spending a model call. Every number in
the table comes from files in the run folders: `claude_run.json` (the client),
`run_output.json` and `arm.json` (the server), `score.json` (the independent
scorer, which sees only `part.step`, `state.json` and `joints.json`).
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SHEETS = ROOT / "benchmark" / "sheets"
ARMS = ("typed", "kernel-python", "geom-python", "freecad-python",
        "geom-layout", "geom-feedback", "b123d-python", "build123d-mcp",
        "freecad-sim", "freecad-plus", "freecad-gate", "build123d-mcp-checks",
        "program", "program-review", "program-held", "program-held-nofacts")

#: The PRODUCT as it builds since 2026-11-27, not a research arm: the MCP
#: server with no ATHENA_ARM, building with `program` (program_recipe.py),
#: and with the design review switched on or off (exp3).
#: `program` and `program-review` are exp3's, which had no `held` gate; it is
#: on by default since 2026-11-28, so they turn it off to stay what exp3
#: measured, and `program-held` is the product as it now ships.
PRODUCT_ARMS = {"program": {"AI_CAD_AUTHORING": "program", "AI_CAD_HELD": "0"},
                "program-review": {"AI_CAD_AUTHORING": "program",
                                   "AI_CAD_DESIGN_REVIEW": "1", "AI_CAD_HELD": "0"},
                "program-held": {"AI_CAD_AUTHORING": "program", "AI_CAD_HELD": "1"},
                # the product without check's unasked overlaps and thinnest
                # walls (design_checks.measured_facts), to measure them
                "program-held-nofacts": {"AI_CAD_AUTHORING": "program", "AI_CAD_HELD": "1",
                                         "AI_CAD_FACTS": "0"}}

#: The third-party competitor, run as it ships (CAD_RESEARCH.md): its own MCP
#: server, its own tools and prompt, nothing of Intuition CAD's.
COMPETITOR = "build123d-mcp"
COMPETITOR_BIN = os.environ.get(
    "ATHENA_BD_MCP", os.path.expanduser("~/athena-bench/_venvs/b123dmcp/bin/build123d-mcp"))
COMPETITOR_LINE = ("You design parts with the tools of a CAD kernel. Units are "
                   "millimetres. Build the part the user describes with the tools, "
                   "and export it when it is finished.")
#: The competitor with the one thing our harness adds that it lacks: being
#: told to declare checkable requirements and measure them before finishing
#: (REPORT §5: our build123d arm beat it, and the prompt and the gate were not
#: separated). Its tools are unchanged; there is no gate, only the words.
COMPETITOR_CHECKS = COMPETITOR + "-checks"
CHECKS_LINE = (" Before building, write down the brief's checkable requirements, "
               "each with its number and tolerance. Before exporting, measure "
               "every one with the tools and fix what fails; if one cannot be "
               "met, say which and why.")
COMPETITOR_TAIL = ("\n\nWhen the design is finished, give every separate body its own "
                   "name with show(), then export them all together as one STEP file: "
                   "call `export` with filename \"final.step\", format \"step\" and "
                   "object_name \"*\".")

_PRINT = threading.Lock()


def say(*args):
    with _PRINT:
        print(*args, flush=True)


def briefs() -> dict[str, str]:
    from benchmark.briefs import BRIEFS
    return dict(BRIEFS)


def folders(root: Path):
    for run in sorted(root.glob("*/*/r*")):
        if run.is_dir():
            yield run.parent.parent.name, run.parent.name, run


# ── run ─────────────────────────────────────────────────────────────────────

def product_prompt(arm: str) -> str:
    """A product arm's whole prompt: the MCP server's own instructions, plus
    the design review's paragraph when it is on (render is the MCP's look)."""
    import athena_mcp
    import benchmark_launch
    import one_agent
    saved = {k: os.environ.get(k) for k in PRODUCT_ARMS[arm]}
    os.environ.update(PRODUCT_ARMS[arm])
    try:
        text = athena_mcp.instructions()
        if one_agent.design_review():
            text += one_agent._REVIEW_NOTE.replace("`look` at it", "`render` it")
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    return benchmark_launch.SYSTEM_LINE + "\n\n" + text


def system_prompt(arm: str, prompt: str = "full") -> str:
    """The one line, then the arm's WHOLE prompt. Claude Code truncates an MCP
    server's instructions at about 2,000 characters, which cut every arm's
    prompt mid-paragraph and dropped the API references entirely; the system
    prompt is delivered whole. The competitor's own instructions (1,784
    characters) fit, so it runs as it ships."""
    import athena_mcp
    import benchmark_launch
    import research_arms
    if prompt == "compact":
        os.environ["ATHENA_PROMPT"] = "compact"
    else:
        os.environ.pop("ATHENA_PROMPT", None)
    text = research_arms.instructions(arm).replace(athena_mcp._ASK, athena_mcp._ASK_HERE)
    return benchmark_launch.SYSTEM_LINE + "\n\n" + text


def _competitor(brief_text, model, folder, max_turns, max_seconds, checks=False):
    """One run of the third-party server, with the same client flags and the
    same tools-only gate as `benchmark_launch.launch`. *checks* adds
    `CHECKS_LINE` to its one-line prompt (arm `build123d-mcp-checks`)."""
    import shutil
    from datetime import datetime

    import baseline_run
    alias, model_id = baseline_run.resolve_model(model)
    folder.mkdir(parents=True, exist_ok=False)
    cwd = folder / "cwd"
    cwd.mkdir()
    config = {"mcpServers": {"build123d": {"command": COMPETITOR_BIN, "args": []}}}
    config_path = folder / "mcp.json"
    config_path.write_text(json.dumps(config, indent=2) + "\n")
    claude = shutil.which("claude")
    command = baseline_run.build_command(
        claude, model_id, config_path, COMPETITOR_LINE + (CHECKS_LINE if checks else ""),
        max_turns, server_name="build123d")
    env = {k: v for k, v in os.environ.items() if k not in baseline_run.SCRUBBED_ENV}
    seen: dict = {}
    prefix = "mcp__build123d__"

    def gate(event):
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            tools = [str(t) for t in event.get("tools") or []]
            seen["tools"], seen["model"] = tools, str(event.get("model") or "")
            outside = [t for t in tools if not t.startswith(prefix)]
            if outside or not tools:
                return f"refused: tools outside the server: {outside[:8]}"
        elif kind == "assistant":
            for block in (event.get("message") or {}).get("content") or []:
                if (isinstance(block, dict) and block.get("type") == "tool_use"
                        and not str(block.get("name", "")).startswith(prefix)):
                    name = str(block.get("name", ""))
                    if name in seen.get("tools", []):
                        return f"refused: a tool call outside the server: {name}"
                    seen["phantom_calls"] = seen.get("phantom_calls", 0) + 1
        return ""

    started = datetime.now().isoformat(timespec="seconds")
    run = baseline_run.run_claude(
        command, brief=brief_text + COMPETITOR_TAIL, cwd=cwd,
        transcript=folder / "transcript.jsonl", renders=folder / "renders", env=env,
        max_seconds=max_seconds, max_turns=max_turns, on_event=gate)
    final = cwd / "final.step"
    if final.exists():
        shutil.copy(final, folder / "part.step")
    reported = run.result or {}
    record = {"schema": 1, "run_dir": str(folder), "started": started,
              "route": "competitor:build123d-mcp" + ("+checks" if checks else ""),
              "requested_model": model_id,
              "model_seen": seen.get("model", ""), "tools_seen": seen.get("tools", []),
              "claude_version": baseline_run.claude_version(claude),
              "stopped": run.stopped, "refused": run.stopped if run.stopped.startswith("refused") else "",
              "returncode": run.returncode, "turns": run.turns,
              "elapsed_s": round(run.elapsed, 1), "usage": run.usage,
              "tokens_total": baseline_run.total_tokens(run.usage),
              "total_cost_usd_reported": reported.get("total_cost_usd"),
              "result_text": str(reported.get("result") or "")[:2000],
              "tool_calls": run.tool_calls, "phantom_calls": seen.get("phantom_calls", 0),
              "max_turns": max_turns, "max_seconds": max_seconds}
    (folder / "claude_run.json").write_text(json.dumps(record, indent=2, default=str) + "\n")
    (folder / "run_output.json").write_text(json.dumps(
        {"ended": "done (exported final.step)" if final.exists() else "not done (no final.step)",
         "errors": []}) + "\n")
    return run


#: Set once a run comes back cut by the usage limit: every run after it would
#: be cut too, so none is started and each is said to be HELD (B5).
_STOP = threading.Event()


def _limit_hit(brief, arm, folder) -> bool:
    if not cut_off(folder):
        return False
    first = not _STOP.is_set()
    _STOP.set()
    why = "the usage limit" if cut_reason(folder) == "ratelimited" else "an API failure"
    say(f"LIMIT {brief}/{arm}/{folder.name}: stopped by {why}; left out")
    if first:
        say(f"LIMIT no more runs start. {reset_time(folder) or 'The reset time was not given.'} "
            f"Rerun the same command with --retry-cut after it.")
    return True


def reset_time(folder: Path) -> str:
    """The limit message's own words about when it resets, or ''."""
    import re
    text = str(_read(folder, "claude_run.json").get("result_text") or "")
    m = re.search(r"resets?\b[^\n.|]*", text, re.I)
    return m.group(0).strip() if m else ""


def move_cut(root: Path) -> list[Path]:
    """Move every cut run folder to `<root>_excluded/ratelimited/` (the usage
    limit) or `<root>_excluded/apierror/` (the API not reached), so the next
    `run` starts it again. Returns where each went."""
    moved = []
    for brief, arm, folder in folders(root):
        reason = cut_reason(folder)
        if not reason:
            continue
        dest = root.parent / f"{root.name}_excluded" / reason / brief / arm / folder.name
        k = 1
        while dest.exists():
            k += 1
            dest = dest.with_name(f"{folder.name}-{k}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        folder.rename(dest)
        moved.append(dest)
    return moved


def _one(brief, arm, folder, model, max_turns, max_seconds, prompt="full"):
    import benchmark_launch
    if _STOP.is_set():
        say(f"HELD  {brief}/{arm}/{folder.name}: the usage limit was hit; not started")
        return
    if arm in (COMPETITOR, COMPETITOR_CHECKS):
        if folder.exists() and any(f.name != "brief.json" for f in folder.iterdir()):
            say(f"skip  {brief}/{arm}/{folder.name} (already run)")
            return
        say(f"start {brief}/{arm}/{folder.name}")
        try:
            r = _competitor(briefs()[brief], model, folder, max_turns, max_seconds,
                            checks=arm == COMPETITOR_CHECKS)
            _limit_hit(brief, arm, folder)
            say(f"end   {brief}/{arm}/{folder.name}: stopped={r.stopped or 'ended'} turns={r.turns}")
        except Exception as exc:   # noqa: BLE001
            say(f"FAIL  {brief}/{arm}/{folder.name}: {type(exc).__name__}: {exc}")
        finally:
            _record_after(folder, brief)
        return
    if (folder / "claude_run.json").exists():
        say(f"skip  {brief}/{arm}/{folder.name} (already run)")
        return
    if folder.exists() and any(f.name != "brief.json" for f in folder.iterdir()):
        say(f"skip  {brief}/{arm}/{folder.name}: a half-written folder; move it away to rerun")
        return
    say(f"start {brief}/{arm}/{folder.name}")
    if arm in PRODUCT_ARMS:
        env = {**PRODUCT_ARMS[arm], "ATHENA_ARM": ""}
        system = product_prompt(arm)
    else:
        env = {"ATHENA_ARM": arm, "ATHENA_PROMPT": prompt, "ATHENA_BRIEF": briefs()[brief]}
        system = system_prompt(arm, prompt)
    try:
        result = benchmark_launch.launch(
            briefs()[brief], model, folder, max_turns=max_turns, max_seconds=max_seconds,
            extra_env=env, system=system)
    except Exception as exc:   # noqa: BLE001 — one run's refusal never stops the rest
        say(f"FAIL  {brief}/{arm}/{folder.name}: {type(exc).__name__}: {exc}")
        return
    finally:
        _record_after(folder, brief)
    _limit_hit(brief, arm, folder)
    say(f"end   {brief}/{arm}/{folder.name}: stopped={result.stopped or 'ended'} "
        f"turns={result.turns} {result.elapsed:.0f}s refused={result.refused or '-'}")


def brief_version(text: str) -> str:
    """The first 8 hex digits of the brief text's SHA-256: two runs of a brief
    are comparable only when they ran the same words."""
    import hashlib
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]


def _record_after(folder: Path, brief: str) -> None:
    """`brief.json` once the run is over (or refused): the launcher refuses a
    run folder that is not empty, so it cannot be written before. A launch that
    made no folder leaves none."""
    if folder.is_dir():
        record_brief(folder, brief)


def record_brief(folder: Path, brief: str) -> None:
    """`brief.json` in the run folder: which brief, which version of its text,
    and the text itself (2026-12-04: the briefs were rewritten as
    specifications, so a brief's name no longer says what was asked)."""
    text = briefs()[brief]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "brief.json").write_text(json.dumps(
        {"brief": brief, "version": brief_version(text), "text": text}, indent=2,
        ensure_ascii=False) + "\n")


def run(args) -> int:
    root = Path(args.root).expanduser().resolve()
    known = briefs()
    for b in args.briefs:
        if b not in known:
            raise SystemExit(f"no brief {b!r}: {sorted(known)}")
    for a in args.arms:
        if a not in ARMS:
            raise SystemExit(f"no arm {a!r}: {ARMS}")
    if args.retry_cut:
        for dest in move_cut(root):
            say(f"moved a limit-cut run aside to rerun it: {dest}")
    jobs = [(b, a, root / b / a / f"r{k}") for k in range(1, args.reps + 1)
            for b in args.briefs for a in args.arms]
    say(f"{len(jobs)} run(s), {args.parallel} at a time, model {args.model}")
    with ThreadPoolExecutor(max_workers=args.parallel) as pool:
        for job in jobs:
            pool.submit(_one, *job, args.model, args.max_turns, args.max_seconds, args.prompt)
    return 0


# ── score ───────────────────────────────────────────────────────────────────

def outputs_of(folder: Path) -> Path:
    """The directory holding a run's `part.step`, `state.json`, `joints.json`
    and `run_output.json`: the run folder itself, or, since a design is a file
    in a project (2026-11-29), the one folder the server made for that design
    (`parts__<name>`, `assemblies__<name>`). With several designs the one
    assembly is the answer; with no single answer the run folder is returned,
    which then reads as holding no part."""
    if (folder / "part.step").exists():
        return folder
    made = [d for pattern in ("assemblies__*", "parts__*")
            for d in sorted(folder.glob(pattern)) if (d / "part.step").exists()]
    assemblies = [d for d in made if d.name.startswith("assemblies__")]
    for candidates in (assemblies, made):
        if len(candidates) == 1:
            return candidates[0]
    return folder


def score_one(brief: str, folder: Path, force: bool = False) -> dict | None:
    out = folder / "score.json"
    if out.exists() and not force:
        return json.loads(out.read_text())
    sheet = SHEETS / f"{brief}.json"
    built = outputs_of(folder)
    step = built / "part.step"
    if not (built / "run_output.json").exists() and not (folder / "claude_run.json").exists():
        return None
    if not step.exists():
        result = {"could_not_score": "no part.step (nothing was built, or the run "
                                     "never ended cleanly)"}
    else:
        # The run folder: part.step, and joints.json and state.json when present.
        cmd = [sys.executable, "-m", "benchmark.scorer", str(sheet), "--run", str(built),
               "--json"]
        proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=3600)
        try:
            result = json.loads(proc.stdout)
        except json.JSONDecodeError:
            result = {"could_not_score": f"the scorer said: {(proc.stdout + proc.stderr)[-800:]}"}
    out.write_text(json.dumps(result, indent=2) + "\n")
    return result


#: The standing sheet scored beside every machine run's own: does it hold
#: together (every exp3 arm passed its sheet and fell apart, 2026-11-28).
HELD_SHEET = SHEETS / "held.json"


def score_held(folder: Path, force: bool = False) -> dict | None:
    """`held.json` in the run folder: the held sheet's result, for a run that
    wrote a joints.json (a machine). None for any other."""
    out = folder / "held.json"
    if out.exists() and not force:
        return json.loads(out.read_text())
    built = outputs_of(folder)
    if not ((built / "part.step").exists() and (built / "joints.json").exists()):
        return None
    cmd = [sys.executable, "-m", "benchmark.scorer", str(HELD_SHEET), "--run", str(built),
           "--json"]
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=3600)
    try:
        result = json.loads(proc.stdout)
    except json.JSONDecodeError:
        result = {"could_not_score": f"the scorer said: {(proc.stdout + proc.stderr)[-800:]}"}
    out.write_text(json.dumps(result, indent=2) + "\n")
    return result


def _held_verdict(held: dict, ident: str = "held"):
    """True, False, or None when it was not scored or could not be measured.
    *ident* is the held sheet's item: `held` (it stays together) or `apart`
    (it comes apart with the fasteners out, so it can be put together)."""
    item = next((i for i in held.get("items") or [] if i.get("id") == ident), {})
    return {"pass": True, "fail": False}.get(item.get("result"))


def _read(folder: Path, name: str) -> dict:
    p = folder / name
    try:
        return json.loads(p.read_text()) if p.exists() else {}
    except json.JSONDecodeError:
        return {}


def _items(score: dict) -> list[dict]:
    """The scored items, without the ones left for a person to judge and the
    ones the sheet itself blocks (the same for every arm, so they say nothing
    about an arm; they are reported, not counted)."""
    return [i for i in score.get("items") or []
            if isinstance(i, dict) and i.get("result") != "for_a_person"
            and not str(i.get("why") or "").startswith("blocked")]


def summarise(brief: str, arm: str, folder: Path) -> dict:
    claude = _read(folder, "claude_run.json")
    out = _read(outputs_of(folder), "run_output.json")
    armrec = _read(folder, "arm.json")
    score = _read(folder, "score.json")
    looks = _read(folder, "looks.json")
    asked = _read(folder, "brief.json")
    held = _read(folder, "held.json")
    items = _items(score)
    status = [str(i.get("result") or "") for i in items]
    passed = sum(1 for s in status if s == "pass")
    failed = sum(1 for s in status if s == "fail")
    unmeasured = sum(1 for s in status if s in ("could_not_measure",))
    scored = passed + failed + unmeasured
    done = str(out.get("ended", "")).startswith("done")
    usage = claude.get("usage") or {}
    return {
        "brief": brief, "arm": arm, "rep": folder.name, "folder": str(folder),
        # Which text of the brief the run was given; "" for a run made before
        # runs recorded it (2026-12-04).
        "brief_version": asked.get("version") or "",
        "stopped": claude.get("stopped") or "", "refused": claude.get("refused") or "",
        "model_seen": claude.get("model_seen"), "turns": claude.get("turns"),
        "elapsed_s": claude.get("elapsed_s"), "tokens_total": claude.get("tokens_total"),
        "output_tokens": usage.get("output_tokens"),
        "cost_usd_reported": claude.get("total_cost_usd_reported"),
        "ended": out.get("ended"), "done": done,
        "programs": armrec.get("programs"), "program_refusals": armrec.get("refused"),
        "layouts": armrec.get("layouts"),
        "built": (outputs_of(folder) / "part.step").exists(),
        "items_passed": passed, "items_failed": failed, "items_unmeasured": unmeasured,
        "items_scored": scored,
        # Every countable item passes (a blocked item would stop the sheet's own
        # `pass` for every arm alike, so it is left out here).
        "sheet_passed": scored > 0 and passed == scored,
        "could_not_score": score.get("could_not_score", ""),
        # Whether it holds together (the standing held sheet), apart from the
        # brief's own sheet: None for a run that is not a machine or was not scored.
        "held": _held_verdict(held),
        "apart": _held_verdict(held, "apart"),
        # How real and finished it looks (benchmark/looks.py), apart from the
        # checklist; None until judged, and UNCALIBRATED until calibrate trusts it.
        "looks_score": (looks.get("judge") or {}).get("score"),
        "looks_calibrated": bool(looks.get("calibrated")),
        "rounded_edge_share": (looks.get("signals") or {}).get("rounded_edge_share"),
        "item_results": {str(i.get("id")): s for i, s in zip(items, status)},
        # The sheet's figures (a machine's weight, its torque and tipping
        # margins): compared between arms, judged by no limit; None where the
        # item measured nothing.
        "figures": score.get("figures") or {},
    }


def score(args) -> int:
    root = Path(args.root).expanduser().resolve()
    for brief, arm, folder in folders(root):
        r = score_one(brief, folder, force=args.force)
        if r is None:
            continue
        score_held(folder, force=args.force)
        s = summarise(brief, arm, folder)
        (folder / "result.json").write_text(json.dumps(s, indent=2) + "\n")
        say(f"{brief}/{arm}/{folder.name}: {s['items_passed']}/{s['items_scored']} items, "
            f"done={s['done']} {s['could_not_score']}")
    return 0


# ── table ───────────────────────────────────────────────────────────────────

#: The limit messages a cut run ends with. "weekly limit" was missing on
#: 2026-11-27 and 21 exp3 runs started after the first was cut.
_LIMITED = ("session limit", "weekly limit", "usage limit", "rate limit",
            "hit your 5-hour limit")


#: The words of an API failure that is the machine's, not the arm's: on
#: 2026-11-27 DNS failed mid-batch and 28 exp3 runs ended "API Error: Can't
#: reach the API server ... (ENOTFOUND)" after 1 turn, and the Opus cell ended
#: on a CLI too old for the model. Matched only in a result that starts
#: "API Error:", so a run that mentions an overload in its own words is a run.
_UNREACHED = ("can't reach the api server", "enotfound", "econnrefused",
              "econnreset", "etimedout", "does not support this model",
              "overloaded", "internal server error")


def cut_reason(folder: Path) -> str:
    """'ratelimited' or 'apierror' for a run that is not a run of the arm, else ''."""
    text = str(_read(folder, "claude_run.json").get("result_text") or "").lower()
    if any(k in text for k in _LIMITED):
        return "ratelimited"
    if text.lstrip().startswith("api error:") and any(k in text for k in _UNREACHED):
        return "apierror"
    return ""


def cut_off(folder: Path) -> bool:
    """A run the subscription's usage limit stopped, or one the API never
    reached, is not a run of the arm: it is left out of every table (exp1 lost
    four runs to the limit, exp3 28 to a DNS outage)."""
    return bool(cut_reason(folder))


def rows(root: Path) -> list[dict]:
    return [summarise(b, a, f) for b, a, f in folders(root)
            if (f / "claude_run.json").exists() and (f / "score.json").exists()
            and not cut_off(f)]


def table(args) -> int:
    root = Path(args.root).expanduser().resolve()
    data = rows(root)
    if args.json:
        print(json.dumps(data, indent=2))
        return 0
    groups: dict[tuple, list[dict]] = {}
    for r in data:
        # Runs of different texts of one brief are different experiments.
        label = r["brief"] + (f"@{r['brief_version']}" if r.get("brief_version") else "")
        groups.setdefault((label, r["arm"]), []).append(r)
    bw = max([13] + [len(b) + 1 for b, _ in groups])
    aw = max([16] + [len(r["arm"]) + 1 for r in data])
    head = (f"{'brief':<{bw}}{'arm':<{aw}}{'n':>2} {'items passed':>15} {'sheet':>6} "
            f"{'done':>5} {'done&fail':>9} {'built':>6} {'held':>6} {'apart':>6} {'min':>6} "
            f"{'Mtok':>6}")
    print(head)
    print("-" * len(head))
    for (brief, arm), rs in sorted(groups.items()):
        frac = [r["items_passed"] / r["items_scored"] for r in rs if r["items_scored"]]
        mean = statistics.mean(frac) if frac else 0.0
        spread = (f"±{statistics.stdev(frac):.2f}" if len(frac) > 1 else "")
        sheet = sum(r["sheet_passed"] for r in rs)
        done = sum(r["done"] for r in rs)
        overclaim = sum(1 for r in rs if r["done"] and not r["sheet_passed"])
        built = sum(r["built"] for r in rs)
        judged = [r["held"] for r in rs if r.get("held") is not None]
        held = f"{sum(judged)}/{len(judged)}" if judged else "-"
        taken = [r["apart"] for r in rs if r.get("apart") is not None]
        apart = f"{sum(taken)}/{len(taken)}" if taken else "-"
        mins = statistics.mean([(r["elapsed_s"] or 0) / 60 for r in rs])
        toks = statistics.mean([(r["tokens_total"] or 0) / 1e6 for r in rs])
        print(f"{brief:<{bw}}{arm:<{aw}}{len(rs):>2} {mean:>9.2f}{spread:>6} {sheet:>4}/{len(rs)} "
              f"{done:>3}/{len(rs)} {overclaim:>7}/{len(rs)} {built:>4}/{len(rs)} "
              f"{held:>6} {apart:>6} {mins:>6.1f} {toks:>6.2f}")
    figs = figure_rows(groups)
    if figs:
        print("\nfigures (compared, not judged: mean, then the range, over the runs that measured it)")
        for line in figs:
            print(line)
    return 0


def figure_rows(groups: dict) -> list[str]:
    """One line per (brief, arm, figure): its mean, range and how many runs
    measured it."""
    lines = []
    for (brief, arm), rs in sorted(groups.items()):
        names = sorted({n for r in rs for n in (r.get("figures") or {})})
        for name in names:
            vals = [r["figures"][name] for r in rs
                    if isinstance((r.get("figures") or {}).get(name), (int, float))]
            if not vals:
                lines.append(f"  {brief} {arm} {name}: not measured in any run")
                continue
            lines.append(f"  {brief} {arm} {name}: {statistics.mean(vals):.4g} "
                         f"[{min(vals):.4g} .. {max(vals):.4g}] n={len(vals)}/{len(rs)}")
    return lines


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m benchmark.experiment")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--root", required=True)
    r.add_argument("--briefs", nargs="+", required=True)
    r.add_argument("--arms", nargs="+", required=True)
    r.add_argument("--reps", type=int, default=1)
    r.add_argument("--model", default="sonnet")
    r.add_argument("--parallel", type=int, default=2)
    r.add_argument("--max-turns", type=int, default=120)
    r.add_argument("--max-seconds", type=float, default=2700)
    r.add_argument("--prompt", choices=("full", "compact"), default="full",
                   help="compact: exp2's short shared prompt for every arm")
    r.add_argument("--retry-cut", action="store_true",
                   help="move runs the usage limit cut to <root>_excluded/ratelimited "
                        "first, so they run again")
    s = sub.add_parser("score")
    s.add_argument("--root", required=True)
    s.add_argument("--force", action="store_true")
    t = sub.add_parser("table")
    t.add_argument("--root", required=True)
    t.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    return {"run": run, "score": score, "table": table}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
