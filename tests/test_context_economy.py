"""What each agent call COSTS, and what the builder's prompt spends it on.

Three mechanisms, all from the agentic-retrieval literature, all aimed at the
one problem this project's record says ends its runs — wall-clock time per
agent call, and a prompt that grows until the call is slow:

  1. `llm.usage_scope` / `usage_by_agent` — per-agent cost, written into
     summary.txt. AgenticRAG reports tokens-per-query and tool-calls-per-query
     beside every quality number; this project reported one run total, to the
     UI footer only, so no logged run can say which agent spent the hour.

  2. `_state_block` provenance + the UNCHANGED read notice — A-RAG's context
     tracker, which answers a repeated read with a notice instead of the
     content. `run_script` already returns the post-script state, so a
     `get_state` straight after one buys nothing; the log has a build that
     spent its whole 40-step cap on exactly that, at 60-1000 s a call.

  3. `llm.format_history` — AgenticRAG's context management: keep the evidence
     still being cited, drop the rest. Failures keep their script forever
     because `_retry_block` reads it; superseded successes keep their digest
     and lose their source.

Every check below was confirmed to FAIL when the mechanism it covers is
reverted — the vacuity trap this suite records repeatedly. Two of them are
degradation tests, and they assert what still WORKS rather than merely that
nothing raised, which is the exact weakness `test_design_checks` records in
its own `design_intent` case.
"""

import tempfile

from _harness import check, report, section

import llm
import pipeline


class FakeResponse:
    """An OpenAI-shaped response carrying a token count."""

    def __init__(self, tokens=None, text=""):
        self.usage = type("U", (), {"total_tokens": tokens})()
        message = type("M", (), {"content": text})()
        self.choices = [type("C", (), {"message": message})()]


# ═══════════════════════════════════════════════════════════════════════════
section("Per-agent cost accounting")
# ═══════════════════════════════════════════════════════════════════════════

llm.reset_tokens()
with llm.usage_scope("designPlannerAgent"):
    llm.note_usage(FakeResponse(4451))
with llm.usage_scope("geometryAgent"):
    llm.note_usage(FakeResponse(9200))
with llm.usage_scope("geometryAgent"):
    llm.note_usage(FakeResponse(11000))

usage = llm.usage_by_agent()
check("calls are attributed to the agent that made them",
      usage["geometryAgent"]["calls"] == 2
      and usage["designPlannerAgent"]["calls"] == 1,
      f"{ {k: v['calls'] for k, v in usage.items()} }")
check("tokens are attributed per agent",
      usage["geometryAgent"]["tokens"] == 20200)
check("the run total still counts every call",
      llm.tokens_used() == 4451 + 9200 + 11000,
      "the TUI footer reads this; per-agent must not replace it")

# The repair pass is a SECOND model call on the same output, made inside
# get_agent_decision's scope. Filing it anywhere but the agent whose output is
# being repaired would credit a builder's malformed script to nobody — and
# CLAUDE.md records that this call site already went missing once, silently,
# because it opted out of the model routing.
with llm.usage_scope("geometryAgent"):
    with llm.usage_scope("geometryAgent"):     # _repair_agent_output
        llm.note_usage(FakeResponse(500))
check("a nested (repair) call bills the agent being repaired",
      llm.usage_by_agent()["geometryAgent"]["calls"] == 3)
check("the scope is restored after nesting", llm.current_usage_agent() == "")

# A call from llm.py's own single-agent loop, or from model_bench, has no
# scope. It is filed under a name rather than dropped: a table that silently
# omits calls understates the run, which is the failure this block prevents.
llm.note_usage(FakeResponse(77))
check("an unscoped call is named, not dropped",
      llm.usage_by_agent()[llm.UNATTRIBUTED]["calls"] == 1)

# Wall clock is measured by the SCOPE, not by note_usage, because the calls
# that take minutes are the ones that 504 or get retried and return no usage
# at all. Timing the response would report the one number that is never slow.
try:
    with llm.usage_scope("critiqueAgent"):
        raise llm.PipelineError("gateway timeout")
except llm.PipelineError:
    pass
check("a call that RAISED still records the seconds it burned",
      "critiqueAgent" in llm.usage_by_agent(),
      "a 504 after ten minutes is the exact case this table exists for")
check("a raised call leaves the scope restored", llm.current_usage_agent() == "")

# A provider that omits `usage` must still move the counters — a footer stuck
# at zero for a whole run is worse than an approximate one.
llm.reset_tokens()
with llm.usage_scope("analysisAgent"):
    llm.note_usage(FakeResponse(None, text="x" * 400))
check("a response with no usage block still counts a call",
      llm.usage_by_agent()["analysisAgent"]["calls"] == 1)
check("a response with no usage block still estimates tokens",
      llm.usage_by_agent()["analysisAgent"]["tokens"] == 100)

llm.reset_tokens()
check("reset_tokens clears the per-agent table too",
      llm.usage_by_agent() == {} and llm.tokens_used() == 0,
      "the UI calls this per prompt; a stale table would bill the next run")

check("the table is a copy, not the live dict",
      (llm.usage_by_agent().setdefault("x", {}), llm.usage_by_agent() == {})[1],
      "a caller mutating the report must not corrupt the accounting")

# ── the rendered table ─────────────────────────────────────────────────────
# The two orderings DISAGREE in this fixture on purpose: the slow agent has
# the FEWER tokens. Sorted by tokens the rows come out the other way round, so
# the ordering check below cannot pass on a table sorted by the wrong key —
# which it did, silently, on a fixture where one agent led on both.
table = llm.format_usage_table({
    "designPlannerAgent": {"calls": 3,  "tokens": 13000,  "seconds": 2100.0},
    "geometryAgent":      {"calls": 17, "tokens": 240000, "seconds": 900.0},
})
joined = "\n".join(table)
check("the table names every agent", "geometryAgent" in joined
      and "designPlannerAgent" in joined)
check("the table carries a TOTAL row", any(r.startswith("  TOTAL") for r in table))
check("the total sums the calls", "20" in [c for c in joined.splitlines()
                                           if c.startswith("  TOTAL")][0])
check("rows are ordered by seconds, worst first",
      joined.index("designPlannerAgent") < joined.index("geometryAgent"),
      "seconds, not tokens — runs here are abandoned on wall clock, and the "
      "slow agent in this fixture is the one with FEWER tokens")
check("a per-call figure is shown", "700.0" in joined,
      "2100 s over 3 calls is the number that decides the model question")
check("an empty table renders as nothing, not a header",
      llm.format_usage_table({}) == [],
      "a run that made no calls must not print an empty grid")

# ═══════════════════════════════════════════════════════════════════════════
section("State provenance — A-RAG's context tracker")
# ═══════════════════════════════════════════════════════════════════════════


class FakeCtx:
    state_text = "1 body: MugBody 122.2 cm3"


ctx = FakeCtx()
fresh = pipeline._state_block(ctx, [])
after_ok = pipeline._state_block(ctx, [
    {"tool": "run_script", "status": "success"},
    {"tool": "get_state", "status": "success"},
])
after_fail = pipeline._state_block(ctx, [
    {"tool": "run_script", "status": "failure"},
])
no_script = pipeline._state_block(ctx, [{"tool": "get_state", "status": "success"}])

check("the state block still carries the state text",
      ctx.state_text in fresh and ctx.state_text in after_ok)
check("a build with no steps says so", "not run anything yet" in fresh)
check("the stamp names the step whose script produced the state",
      "step 1" in after_ok,
      "AgenticRAG's line-numbered preview finding: say WHERE this came from")
check("the stamp reports that the script succeeded", "succeeded" in after_ok)
check("a failed script is stamped as failed, not as succeeded",
      "failed" in after_fail and "succeeded" not in after_fail,
      "the state after a rollback is not the state the agent intended")
check("the stamp says a get_state would return the same text",
      "would return exactly the text below" in after_ok,
      "this is the line that removes the REASON for the redundant call")
check("a get_state after the script does not become the provenance",
      "step 1" in after_ok and "step 2" not in after_ok,
      "only run_script can move the state; a read must not claim to have")
check("no script run yet is stated as unchanged from the start",
      "No script has run" in no_script)

# The notice itself: a read that returned what the agent already had says so,
# instead of re-serving a digest that reads like news.
unchanged = llm._format_step_for_history(
    3, {"tool": "get_state", "status": "success", "unchanged": True,
        "thought": "check the shell landed", "state_digest": "1 body: MugBody 122.2 cm3"})
changed = llm._format_step_for_history(
    3, {"tool": "get_state", "status": "success", "unchanged": False,
        "thought": "check the shell landed", "state_digest": "1 body: MugBody 122.2 cm3"})
check("an unchanged read is reported as UNCHANGED", "UNCHANGED" in unchanged)
check("an unchanged read does not repeat the digest",
      "122.2" not in unchanged,
      "A-RAG's tracker answers a repeat read at zero token cost")
check("an unchanged read says only run_script can move it",
      "only a run_script can move it" in unchanged)
check("a read that DID change still reports the digest",
      "122.2" in changed and "UNCHANGED" not in changed,
      "the notice must not swallow a real change — that would hide the build")

# ═══════════════════════════════════════════════════════════════════════════
section("History compaction — AgenticRAG's context management")
# ═══════════════════════════════════════════════════════════════════════════

SCRIPT = ("body = root.bRepBodies.itemByName('MugBody')\n"
          "top = max(body.faces, key=lambda f: f.boundingBox.maxPoint.z)\n"
          "col = adsk.core.ObjectCollection.create()\n"
          "col.add(top)\n"
          "inp = root.features.shellFeatures.createInput(col, False)\n"
          "inp.insideThickness = val_mm(3.5)\n")
MARKER = "insideThickness"
ERROR = "RuntimeError: 3 : param name is not valid"


def step(ok=True):
    return {"tool": "run_script", "thought": "shell the body", "script": SCRIPT,
            "status": "success" if ok else "failure",
            "stdout": "volume 122.2" if ok else "",
            "error": None if ok else ERROR,
            "state_digest": "1 body: MugBody 122.2 cm3"}


short = [step() for _ in range(llm.HISTORY_FULL_STEPS)]
check("a build inside the window is not compacted at all",
      llm.format_history(short).count("elided") == 0,
      f"the last {llm.HISTORY_FULL_STEPS} steps are the agent's working window")

long_run = [step(ok=(i % 5 != 0)) for i in range(40)]
rendered = llm.format_history(long_run)
failures = sum(1 for s in long_run if s["status"] == "failure")
window_start = 40 - llm.HISTORY_FULL_STEPS + 1        # first step still in full
old_failures = sum(1 for i, s in enumerate(long_run, 1)
                   if s["status"] == "failure" and i < window_start)

check("a long build elides superseded successful scripts",
      rendered.count("elided") > 20, f"{rendered.count('elided')} elided of 40")
# Counted against the OLD failures only, and read out of the text BEFORE the
# window starts. Counting every occurrence passed while old failures were
# being compacted, because the eight in-window steps alone cleared the total.
before_window = rendered.split(f"Step {window_start}:")[0]
check("an OLD failed script keeps its source, outside the full window",
      before_window.count(MARKER) == old_failures and old_failures >= 5,
      f"{before_window.count(MARKER)} kept of {old_failures} old failures — "
      "_retry_block, explain_fusion_error and repeat detection all read it")
check("no old SUCCESS keeps its source",
      before_window.count("elided") == (window_start - 1) - old_failures,
      "otherwise the saving is coming from somewhere other than compaction")
check("every failure keeps its error text",
      rendered.count("param name is not valid") == failures,
      "a rebuild must not re-learn the previous attempt's dead ends")
check("the most recent steps keep their source whatever their status",
      MARKER in rendered.split("Step 36:")[-1])
check("an elided step still says how long the script was",
      "line(s), elided" in rendered,
      "elided must not read as 'no script ran' — that is a different fact")
check("the elided line count is the script's real length",
      f"{len(SCRIPT.splitlines())} line(s), elided" in rendered
      and "0 line(s)" not in rendered,
      f"SCRIPT is {len(SCRIPT.splitlines())} lines; the one job this number "
      "has is to be true, and count('\\n')+1 over-counts a trailing newline")
check("an elided step keeps its state digest",
      rendered.count("122.2") >= 30,
      "what a superseded success has to carry is what it LEFT BEHIND")
check("an elided step keeps its result",
      rendered.count("Result:  SUCCESS") == 40 - failures)

full = "\n".join(llm._format_step_for_history(i, s)
                 for i, s in enumerate(long_run, 1))
saved = len(full) - len(rendered)
check("compaction saves a real fraction of the history",
      saved > len(full) * 0.20,
      f"{saved} chars saved of {len(full)} ({100 * saved / len(full):.0f}%)")

# Degradation: assert what still WORKS, not merely that nothing raised. A step
# missing the fields this function reads is what an older log replays as.
sparse = llm.format_history([{"tool": "run_script", "status": "success"}] * 12)
check("a step with no script degrades without eliding a phantom",
      "elided" not in sparse and "Step 12" in sparse,
      "no source to drop is not the same as a dropped source")
check("format_history on no steps is empty, not a stray newline",
      llm.format_history([]) == "")

# A get_state step has no script, so compaction must leave it alone entirely.
mixed = ([step() for _ in range(10)]
         + [{"tool": "get_state", "status": "success", "thought": "look",
             "unchanged": True}]
         + [step() for _ in range(10)])
check("compaction leaves a get_state step's notice intact",
      "UNCHANGED" in llm.format_history(mixed),
      "the two mechanisms must not cancel each other out")

# ═══════════════════════════════════════════════════════════════════════════
section("End to end — the real builder prompt")
# ═══════════════════════════════════════════════════════════════════════════
#
# Everything above tests the three functions. None of it touches the three
# CALL SITES, and that is the failure this project has already shipped twice:
# CLAUDE.md records the settled-row chip being disabled at the `_settle` call
# site and MISSED, and the script panel being reported twice because the check
# grepped for the wrong spelling. Reverting `_state_block` in `run_builder`
# passed every check above.
#
# So this drives the real `run_builder`. `call_vision_model` is the mock point
# rather than `get_agent_decision`, because `get_agent_decision` is itself
# under test here — it is the only place `usage_scope` is opened.

import json
from pathlib import Path

BUILDER_PROMPTS: list[str] = []
DECISIONS = ([{"thought": "base body", "tool": "run_action",
               "action": "user_parameters",
               "args": {"names": f"w{i}", "values_mm": f"{10 + i}"}}
              for i in range(12)]
             + [{"thought": "look", "tool": "get_state"},
                {"thought": "finished", "tool": "done", "summary": "built"}])
_cursor = {"i": 0}

BUILD_STATE = {"design_name": "T",
               "bodies": [{"name": "MugBody", "volume_cm3": 90.0, "is_solid": True,
                           "bounding_box_mm": {"min": [0, 0, 0], "max": [84, 84, 95]}}],
               "sketches": [], "parameters": [],
               "timeline": [{"index": 0, "name": "S1", "entity_type": "Sketch"}]}


BUILDER_PREFIXES = []


def fake_vision(prompt, image_path=None, text_model=None):
    BUILDER_PROMPTS.append(prompt)
    BUILDER_PREFIXES.append(llm.current_static_prefix())
    i = min(_cursor["i"], len(DECISIONS) - 1)
    _cursor["i"] += 1
    llm.note_usage(FakeResponse(1000))      # what a real call does on the way back
    return json.dumps(DECISIONS[i])


def fake_run_script(script):
    # A growing timeline, so the no-progress guard does not stop this build —
    # test_pipeline_flow records that a fake holding it still IS a stall.
    BUILD_STATE["timeline"] = BUILD_STATE["timeline"] + [
        {"index": len(BUILD_STATE["timeline"]), "name": "F", "entity_type": "ExtrudeFeature"}]
    return {"status": "success", "stdout": "ok", "state": BUILD_STATE,
            "render_updated": False}


pipeline.call_vision_model = fake_vision
pipeline.run_script_in_fusion = fake_run_script
pipeline.get_fusion_state = lambda: {"state": BUILD_STATE, "render_updated": False}
pipeline.format_state_for_prompt = llm.format_state_for_prompt

llm.reset_tokens()
e2e_ctx = pipeline.PipelineContext(brief="a mug")
e2e_ctx.requirements = {"part": "mug", "process": "3d_print"}
e2e_ctx.plan = {"parameters": [], "steps": ["1. base", "2. shell"],
                "design_intent": {"archetype": "Mug"}}
e2e_ctx.refresh_state()
outcome = pipeline.run_builder("geometryAgent", e2e_ctx, "geometry", None,
                               lambda *a, **k: None, max_steps=14)

check("the fake build actually ran to done", outcome.ended == "done",
      f"ended={outcome.ended} after {outcome.steps_used} step(s) — "
      "a build that stalled here would make every check below vacuous")
check("the builder made enough steps to compact anything",
      outcome.scripts_run > llm.HISTORY_FULL_STEPS,
      f"{outcome.scripts_run} scripts run")

late = BUILDER_PROMPTS[-1]
check("the real builder prompt carries the state provenance stamp",
      "which is the last thing that could have moved it" in late,
      "reverting _state_block at the call site passes every unit check above")
check("the real builder prompt says a get_state would add nothing",
      "would return exactly the text below" in late)
check("the real builder prompt compacts its history",
      "line(s), elided" in late,
      "the call site must use format_history, not an inline join")
check("the real builder prompt still shows recent scripts in full",
      "design.userParameters.itemByName" in late)
check("the real builder prompt still carries the live state",
      "MugBody" in late)

# Prompt caching: the builder's catalog-spliced sheet is the cacheable system
# prefix, held identically across every call of the build, and every prompt
# opens with it — so `chat_messages` splits it off into its own system message.
check("every real builder call holds the same non-empty static prefix",
      BUILDER_PREFIXES and BUILDER_PREFIXES[0]
      and len(set(BUILDER_PREFIXES)) == 1,
      "run_builder must wrap its call in llm.static_prefix(standing)")
check("  ...and every builder prompt opens with it, so it is split off",
      all(p.startswith(BUILDER_PREFIXES[0]) for p in BUILDER_PROMPTS))
check("  ...and the prefix carries no run state",
      "STEPS SO FAR" not in (BUILDER_PREFIXES[0] or "")
      and "YOUR NEXT TOOL CALL" not in (BUILDER_PREFIXES[0] or ""))
with llm.static_prefix(BUILDER_PREFIXES[0]):
    _msgs = llm.chat_messages(BUILDER_PROMPTS[-1])
check("  ...and chat_messages puts the state in the user message only",
      _msgs[-2]["role"] == "system"
      and "YOUR NEXT TOOL CALL" in _msgs[-1]["content"]
      and "STEPS SO FAR" in _msgs[-1]["content"]
      and "YOUR NEXT TOOL CALL" not in _msgs[-2]["content"])

check("a get_state that changed nothing is recorded as unchanged",
      any("UNCHANGED" in p for p in BUILDER_PROMPTS),
      "run_script already returned this state; the read bought nothing")

e2e_usage = llm.usage_by_agent()
check("every builder call is billed to the builder",
      e2e_usage.get("geometryAgent", {}).get("calls") == len(BUILDER_PROMPTS),
      f"{e2e_usage} vs {len(BUILDER_PROMPTS)} prompts — get_agent_decision is "
      "the only place usage_scope is opened")
check("no builder call escaped attribution",
      llm.UNATTRIBUTED not in e2e_usage)

# The summary is the artifact the model decision is supposed to be settled
# from, so the table has to reach it — not just exist.
with tempfile.TemporaryDirectory() as tmp:
    pipeline._write_outcome(Path(tmp), e2e_ctx, "done", summary="built")
    written = (Path(tmp) / "summary.txt").read_text()
check("summary.txt carries the per-agent cost table",
      "cost by agent:" in written and "geometryAgent" in written,
      "a run that records no cost cannot settle which model to use")
check("summary.txt still carries how the run ended",
      "ended:  done" in written,
      "the new section must not displace what was already there")

raise SystemExit(report(min_checks=52))
