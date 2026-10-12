"""pipeline._retry_block / _stall_reason — notice a build going nowhere, and
eventually stop it.

Replays the failure sequence from self_correction_logs/20260725_203429, where
a build spent 8 of 13 steps guessing at the API and escalation never fired
because no two errors matched; and 20260728_224517, where the escalation was
silenced by the agent taking its advice.

The stall thresholds get false-positive coverage as well as detection, for the
reason design_checks does: stopping a build that would have recovered throws
away real work, so the boundary matters as much as the catch.
"""

from _harness import ROOT, check, report, section

import llm
import pipeline

STUCK = pipeline.STUCK_AFTER_FAILURES
STALL_RUN = pipeline.STALL_CONSECUTIVE_FAILURES
STALL_SAME = pipeline.STALL_REPEATED_ERROR


def fail(err):
    return {"tool": "run_script", "status": "failure", "error": err}


def ok():
    return {"tool": "run_script", "status": "success", "error": None}


def state():
    """A get_state step, as run_builder records it — status "success"."""
    return {"tool": "get_state", "status": "success", "state_text": "..."}


def tb(last_line, line_no=2):
    return (f'Traceback (most recent call last):\n'
            f'  File "<fusion_script>", line {line_no}\n{last_line}')


# The actual errors, in order, from that run.
REAL = [
    fail(tb("RuntimeError: 3 : Bad index parameter")),
    fail(tb("NameError: name '_s' is not defined")),
    fail(tb("RuntimeError: 3 : Bad index parameter", 4)),
    fail(tb("AttributeError: module 'adsk.core' has no attribute 'degrees'", 4)),
    fail(tb("AttributeError: module 'adsk.core' has no attribute 'val_deg'", 4)),
]

section("the real sequence")
out1 = pipeline._retry_block(REAL[:1])
check("1 failure → plain 'fix this cause'",
      "Fix this specific cause" in out1 and "in a row" not in out1)

out_stuck = pipeline._retry_block(REAL[:STUCK])
check(f"{STUCK} different errors in a row → escalates",
      "failed scripts in a row" in out_stuck)
check("  ...tells it to read state first", "get_state" in out_stuck)
check("  ...names the bare-helper trap", "val_deg(360)" in out_stuck)
check("  ...offers pause as the exit", "pause and ask" in out_stuck)
check("5 in a row still escalates",
      "5 failed scripts in a row" in pipeline._retry_block(REAL))

section("the same-error path must not regress")
out_same = pipeline._retry_block([fail(tb("RuntimeError: 3 : Bad index parameter"))] * 2)
check("identical error twice → SAME-error escalation", "SAME error" in out_same)
check("  ...and not the different-error one", "in a row" not in out_same)

section("boundaries")
check("no failures → empty block", pipeline._retry_block([ok(), ok()]) == "")
check("last step succeeded → empty block",
      pipeline._retry_block(REAL[:STUCK] + [ok()]) == "")
check("empty history → empty block", pipeline._retry_block([]) == "")

broken_run = REAL[:STUCK] + [ok()] + REAL[:2]
check("a success resets the consecutive counter",
      "in a row" not in pipeline._retry_block(broken_run),
      f"{STUCK - 1} failures since the last success")
check("the counter re-arms after the reset",
      f"{STUCK} failed scripts in a row" in pipeline._retry_block(broken_run + [REAL[3]]))

section("preflight rejections count as failures")
pre = [{"tool": "run_script", "status": "failure", "preflight": True,
        "error": "The script was NOT sent to Fusion — `_s` is not defined."}] * STUCK
out_pre = pipeline._retry_block(pre)
check(f"{STUCK} preflight rejections escalate too",
      "SAME error" in out_pre or "in a row" in out_pre)

section("a missing injected helper is not the agent's mistake to fix")
# self_correction_logs/20260727_125220 asked for a 20 mm cube. Step 06 called
# profile_of() — a helper check_script permits, because FUSION_SCRIPT_GLOBALS
# says the bridge injects it — and Fusion answered NameError, because the
# INSTALLED add-in predated it. Retrying cannot get past that, so the agent has
# to be told to route around the helper rather than to fix its own code.
stale = [{"tool": "run_script", "status": "failure",
          "error": "Traceback (most recent call last):\n"
                   '  File "<fusion_script>", line 2, in <module>\n'
                   "NameError: name 'profile_of' is not defined"}]
out_stale = pipeline._retry_block(stale)
check("the block says the helper is unavailable, not mistyped",
      "IS NOT AVAILABLE" in out_stale)
check("  ...and that retrying will not help",
      "Retrying will fail again" in out_stale)
check("  ...and tells it to write the step without that helper",
      "WITHOUT" in out_stale and "profile_of" in out_stale)
check("  ...and that the user has been told, so it does not ask",
      "user has been told" in out_stale)

# An ordinary typo must still get the ordinary correction — blaming the add-in
# for every NameError would send the agent chasing an install problem it does
# not have.
ordinary = [{"tool": "run_script", "status": "failure",
             "error": "NameError: name 'ext' is not defined"}]
check("an ordinary NameError is not blamed on the add-in",
      "IS NOT AVAILABLE" not in pipeline._retry_block(ordinary))

section("taking the advice must not silence the advice")
# self_correction_logs/20260728_224517. The escalation above tells the agent to
# "call get_state and read what actually exists right now". get_state is
# recorded with status "success", and _retry_block keyed off steps[-1] — so the
# step AFTER a get_state got no retry block at all: no error, no history
# pointer, no escalation. The agent re-sent the same script, and the run went
# fail / get_state / fail / get_state / fail with the SAME
# `'Point3D' object is not callable` four times without ever being told.
POINT3D = tb("TypeError: 'Point3D' object is not callable", 12)
after_state = pipeline._retry_block([fail(POINT3D), state()])
check("a get_state between failures does not hide the failure",
      "YOUR LAST ATTEMPT FAILED" in after_state,
      "the step after a get_state used to get no retry block at all")
check("  ...and the error itself still reaches the agent",
      "Point3D" in after_state)
check("  ...and a get_state does not count as progress",
      "SAME error" in pipeline._retry_block(
          [fail(POINT3D), state(), fail(POINT3D), state()]))

# The real interleaving from that run, script-only: 4 fails, one good script,
# then the Point3D loop. The consecutive counter must survive the get_states.
REAL_224517 = [fail(POINT3D), state(), fail(POINT3D), state(), fail(POINT3D)]
check("consecutive failures are counted over scripts, not steps",
      f"{STUCK} failed scripts in a row" in pipeline._retry_block(REAL_224517)
      or "SAME error" in pipeline._retry_block(REAL_224517),
      "3 failed scripts with 2 get_states mixed in is still 3 in a row")

# ...but a genuinely successful SCRIPT must still reset it, or the block would
# nag about a wall the build has already climbed over.
check("a successful script still resets the counter",
      pipeline._retry_block([fail(POINT3D), fail(POINT3D), ok()]) == "")

section("the builder is warned before the harness stops it")
# A guard that only cuts the flailing off leaves the reviewer a build that
# ended mid-sentence. Warned, the builder can call done and NAME what beat it,
# which is a result the reviewer can act on.
warned = pipeline._retry_block([fail(tb(f"RuntimeError: {i}")) for i in range(STALL_RUN - 1)])
check("one failure short of the stall, it is told this is the last attempt",
      "LAST ATTEMPT AT THIS" in warned, f"{STALL_RUN - 1} of {STALL_RUN}")
check("  ...and that the unbuilt stays unbuilt", "stays unbuilt" in warned)
check("  ...and is offered done-with-a-named-failure as the exit",
      'call "done" NOW' in warned and "could not get working" in warned)
check("earlier failures are NOT warned — two retries are normal and correct",
      "LAST ATTEMPT AT THIS" not in pipeline._retry_block([fail(tb("RuntimeError: 1"))]))
same_warn = pipeline._retry_block([fail(POINT3D)] * (STALL_SAME - 1))
check("the repeated-error path warns at its own threshold too",
      "LAST ATTEMPT AT THIS" in same_warn, f"{STALL_SAME - 1} of {STALL_SAME}")

section("_stall_reason: when the harness gives up")
check("a clean build never stalls", pipeline._stall_reason([ok(), ok(), ok()]) == "")
check("no steps at all never stalls", pipeline._stall_reason([]) == "")

# The measured boundary. The longest run of consecutive failures any logged
# build RECOVERED from is 4 (20260726_125623, 20260728_224517), so 4 must stay
# silent and 5 must stop.
runs_of = [fail(tb(f"RuntimeError: {i} : distinct error", i)) for i in range(STALL_RUN)]
check(f"{STALL_RUN - 1} consecutive failures do not stall — a real build "
      f"recovered from that", pipeline._stall_reason(runs_of[:STALL_RUN - 1]) == "")
stalled = pipeline._stall_reason(runs_of)
check(f"{STALL_RUN} consecutive failures do", stalled != "")
check("  ...and the reason names the evidence, not just 'stalled'",
      "in a row" in stalled and str(STALL_RUN) in stalled, stalled)

# get_state must not launder a streak — this is the same bug as above, in the
# guard rather than the prompt, and it is the one that would make the whole
# stop condition unreachable in the exact run that motivated it.
laundered = []
for step in runs_of:
    laundered += [step, state()]
check("get_state calls between them do not break the streak",
      pipeline._stall_reason(laundered) != "",
      "otherwise the observed fail/get_state/fail loop never stalls")

# The second signature: an operation that fails, is worked around, comes back.
# Never runs up a streak, so consecutive-failures alone would miss it. Most
# repeats any logged build recovered from is 2.
def repeated(n):
    out = []
    for _ in range(n):
        out += [fail(POINT3D), ok()]
    return out


check(f"{STALL_SAME - 1} repeats of one error do not stall",
      pipeline._stall_reason(repeated(STALL_SAME - 1)) == "",
      "2 is the most a logged build ever recovered from")
same = pipeline._stall_reason(repeated(STALL_SAME))
check(f"{STALL_SAME} repeats of one error do, despite the successes between them",
      same != "", "consecutive-failure counting alone cannot see this")
check("  ...and the reason quotes the error that kept coming back",
      "Point3D" in same and f"{STALL_SAME} times" in same, same)

# Different errors interleaved with successes are ordinary progress: a build
# that hits a new problem, solves it, and hits another is working, not stuck.
varied = []
for i in range(STALL_SAME + 2):
    varied += [fail(tb(f"RuntimeError: {i} : a new problem each time", i)), ok()]
check("many DIFFERENT errors with progress between them do not stall",
      pipeline._stall_reason(varied) == "",
      "solving one problem and meeting the next is a working build")

# Preflight rejections never reach Fusion, but they DO cost an agent call, and
# the agent call is the resource being conserved here.
pre = [{"tool": "run_script", "status": "failure", "preflight": True,
        "error": "The script was NOT sent to Fusion — `_s` is not defined."}
       ] * STALL_RUN
check("preflight rejections count toward the stall too",
      pipeline._stall_reason(pre) != "",
      "they cost an agent call, which is the expensive part")

section("a build that never fails and never builds is stuck too")
# The third kind of stuck, invisible to both guards above by construction: they
# count FAILURES, and a builder that only reads the state or only asks
# questions has failed nothing. get_state and pause are both recorded
# `status: "success"` — the same reading `_scripts()` exists to prevent.
#
# Measured before this existed: a builder answering `get_state` every turn, and
# one answering `pause` every turn, each ran the full 40-step cap. Forty agent
# calls at 60-1000 s, no script sent, the geometry untouched — and in the pause
# case forty consecutive questions put to the user, when MAX_PAUSE_ROUNDS caps
# every other stage at six.
IDLE = pipeline.STALL_IDLE_STEPS


def pause_step():
    """A pause step, as run_builder records it — also status "success"."""
    return {"tool": "pause", "status": "answered",
            "state_text": "User answered: sure"}


check("the idle cap is the same one every other stage already has",
      IDLE == pipeline.MAX_PAUSE_ROUNDS, f"MAX_PAUSE_ROUNDS = {IDLE}")
check(f"{IDLE - 1} state reads in a row do not stall",
      pipeline._stall_reason([state()] * (IDLE - 1)) == "")
idle_stall = pipeline._stall_reason([state()] * IDLE)
check(f"{IDLE} do", idle_stall != "")
check("  ...naming the evidence, not just 'stalled'",
      "ran no script" in idle_stall and str(IDLE) in idle_stall, idle_stall)
check("the same is true of questions, which cost the USER as well",
      pipeline._stall_reason([pause_step()] * IDLE) != "")
check("  ...and of the two mixed, since neither builds anything",
      pipeline._stall_reason(([state(), pause_step()] * IDLE)[:IDLE]) != "")

# The false-positive half, which matters more: reading the state between
# scripts is exactly what the builder is TOLD to do, and a guard that punished
# it would fight the prompt.
working = []
for _ in range(6):
    working += [ok(), state(), state()]
check("reading the state between every script is not a stall",
      pipeline._stall_reason(working) == "",
      "the builder is told to verify its work — that must stay free")
check("one script then a long run of reads still stalls",
      pipeline._stall_reason([ok()] + [state()] * IDLE) != "",
      "progress before the drift does not excuse the drift")
check("a run of reads BROKEN by a script does not stall",
      pipeline._stall_reason([state()] * (IDLE - 1) + [ok()]
                             + [state()] * (IDLE - 1)) == "")
check("no steps at all is not idle", pipeline._stall_reason([]) == "")

# And the agent has to be told before it is stopped — the same reason
# _retry_block warns one attempt ahead. It cannot do this job itself: it
# returns "" unless the last SCRIPT failed, and a builder that has only called
# get_state has no last script at all.
check("_retry_block is silent here, so it could not carry the warning",
      pipeline._retry_block([state()] * IDLE) == "")
warned = pipeline._idle_block([state()] * (IDLE - 1))
check("the builder is warned one step before the stop", warned != "")
check("  ...told the design is unchanged, which is the actual problem",
      "no script" in warned and "as it was" in warned,
      warned.strip().splitlines()[-1][:70])
check("  ...that the build ends if it continues",
      "stopped" in warned and "unbuilt" in warned)
check("  ...and given the sanctioned exit, not just a prohibition",
      '"done"' in warned)
check("it stays quiet while the builder is still building",
      pipeline._idle_block(working) == "")
check("  ...and while the drift is still short",
      pipeline._idle_block([state()] * (IDLE - 2)) == "")
check("the builder actually receives it",
      "_idle_block(steps[window:])" in (ROOT / "pipeline.py").read_text())

section("a build whose scripts SUCCEED and build nothing is stuck too")
# The fourth kind of stuck, and the one all three guards above are blind to for
# the same reason: `_idle_steps` breaks on any run_script at all, and both
# failure counters return "" the moment `failures` is empty. So a builder
# sending scripts that succeed and touch nothing reads as healthy to every test
# written before this one, and spends the whole 40-step cap.
#
# The shape is the one this codebase already calls the dangerous one. Run
# 20260728_180258 sent `if f.boundingBox.minPoint.z < body.boundingBox.minPoint.z`
# — never true, because no face of the body lies below the body — so the guarded
# feature was skipped, "No bottom face found" was printed, and the script
# exited 0. A silent no-op reporting success.
NOPE = pipeline.STALL_NO_PROGRESS_SCRIPTS


def built(n):
    """A successful script that left the timeline at *n* features."""
    return {"tool": "run_script", "status": "success", "error": None,
            "timeline_len": n}


check("the threshold is no tighter than the failure one",
      NOPE >= STALL_RUN,
      "a clean script is weaker evidence of trouble than one that raises")
check(f"{NOPE - 1} no-op scripts do not stall",
      pipeline._stall_reason([built(6)] * (NOPE - 1), baseline=6) == "")
frozen = pipeline._stall_reason([built(6)] * NOPE, baseline=6)
check(f"{NOPE} do", frozen != "")
check("  ...naming the evidence, not just 'stalled'",
      "without changing the timeline" in frozen and str(NOPE) in frozen, frozen)

# The false-positive half, which matters more here than anywhere: this is the
# only guard that fires on a build where NOTHING has gone visibly wrong.
check("a build that keeps adding features never stalls",
      pipeline._stall_reason([built(7), built(8), built(9), built(10),
                              built(11), built(12)], baseline=6) == "")
check("  ...even when each step adds only one",
      pipeline._stall_reason([built(6 + i) for i in range(1, NOPE + 3)],
                             baseline=6) == "")
check("a no-op run BROKEN by real progress does not stall",
      pipeline._stall_reason([built(6)] * (NOPE - 1) + [built(7)],
                             baseline=6) == "")
check("a script that REMOVES a feature counts as progress, not as a no-op",
      pipeline._stall_reason([built(5)] * NOPE, baseline=6) == "",
      "a cut or a combine can shorten the timeline — it still changed it")
check("reading the state between no-op scripts does not launder the streak",
      pipeline._stall_reason(
          ([built(6), state()] * NOPE)[:NOPE * 2], baseline=6) != "",
      "the same laundering _scripts() exists to prevent for failures")
check("a FAILED script breaks the run — that is the other guard's case",
      pipeline._stall_reason([built(6)] * (NOPE - 1) + [fail(tb("boom"))],
                             baseline=6) == "")

# Degrading to silence on a missing measurement is what makes this safe to
# ship: every caller that predates it passes steps with no timeline_len, and a
# state Fusion could not export must not be read as "built nothing".
check("steps carrying no timeline_len never stall",
      pipeline._stall_reason([ok()] * (NOPE + 3)) == "",
      "no measurement is not the same as no progress")
check("  ...and neither does a baseline that could not be read",
      pipeline._stall_reason([built(6)] * NOPE, baseline=None) == "")
# The case above is VACUOUS as a test of the None contract: with NOPE steps the
# first comparison is skipped and the rest make NOPE - 1, under the threshold,
# so it passed while a None baseline silenced only one step. Past NOPE the
# later scripts compare with each other and used to reach it. run_builder now
# passes None for the materials phase precisely to switch the test off, so the
# whole contract is asserted here — and the warning block with it.
check("  ...however long the run: None switches the test OFF, not one step",
      pipeline._stall_reason([built(6)] * (NOPE + 3), baseline=None) == ""
      and pipeline._no_progress_scripts([built(6)] * (NOPE + 3), None) == 0)
check("  ...and the warning block is silenced with it",
      pipeline._no_progress_block([built(6)] * (NOPE + 3), None) == "")
check("  ...nor one step in the run missing its length",
      pipeline._stall_reason(
          [built(6)] * (NOPE - 1) + [{"tool": "run_script",
                                      "status": "success"}], baseline=6) == "")
check("llm.timeline_len reports None rather than 0 when it cannot tell",
      llm.timeline_len(None) is None and llm.timeline_len({}) is None
      and llm.timeline_len({"timeline": "??"}) is None)
check("  ...and 0 for a document that genuinely holds nothing",
      llm.timeline_len({"timeline": []}) == 0,
      "an empty document is measured, not unmeasurable")

# Warned one step ahead, like the other two — and neither of them can do it.
check("_retry_block is silent here (nothing failed)",
      pipeline._retry_block([built(6)] * NOPE) == "")
check("_idle_block is silent here (every step ran a script)",
      pipeline._idle_block([built(6)] * NOPE) == "")
noprog = pipeline._no_progress_block([built(6)] * (NOPE - 1), baseline=6)
check("the builder is warned one step before the stop", noprog != "")
check("  ...told the scripts are succeeding, which is why it looks fine",
      "succeeding" in noprog.lower() and "timeline" in noprog, noprog[:80])
check("  ...and given the cause the record actually shows",
      "can never fire" in noprog and "boundingBox" in noprog,
      "a guard that is never true is what produced this in the logs")
check("  ...with the fix the cheatsheet already teaches",
      "body.faces" in noprog)
check("  ...and the sanctioned exit, not just a prohibition",
      '"done"' in noprog)
check("it stays quiet while the build is progressing",
      pipeline._no_progress_block([built(7), built(8), built(9)],
                                  baseline=6) == "")
check("  ...and when nothing measured it",
      pipeline._no_progress_block([ok()] * NOPE) == "")
check("the builder actually receives it",
      "_no_progress_block(steps[window:], window_baseline)"
      in (ROOT / "pipeline.py").read_text())
check("run_builder reads the baseline before it sends anything",
      "else llm.timeline_len(ctx.state))" in (ROOT / "pipeline.py").read_text(),
      "None only for the materials phase; test_pipeline_flow drives both")
check("  ...and records a length on every script step",
      (ROOT / "pipeline.py").read_text().count('"timeline_len": llm.timeline_len') == 3,
      "the preflight-rejected step and the identical-repeat refusal need one "
      "too, or the run breaks there")

# ═══════════════════════════════════════════════════════════════════════════
# What the error MEANS, not just what Fusion said
# ═══════════════════════════════════════════════════════════════════════════
# Several of Fusion's messages describe a symptom in terms that give the agent
# nothing to change, and all three below were retried verbatim in logged runs.
# The explanation goes in _retry_block — the point of decision — rather than
# into _condense_error, which is also the repeat-detection signature.
section("cryptic errors are translated at the point of decision")

# `param name is not valid` is the single largest failure class in this
# project's history: 74 of 217. It is what userParameters.add() says when the
# name is ALREADY TAKEN, which is what happens on every run after the first in
# a document nothing ever cleared. Run 20260626_013931 met it 31 times in a row.
PARAM_STATE = {"parameters": [{"name": "width"}, {"name": "height"},
                              {"name": "depth"}]}
PARAM_SCRIPT = ("userParams = design.userParameters\n"
                "userParams.add('width', val_mm(50), 'mm', 'Bottle width')\n")
param = llm.explain_fusion_error(
    tb("RuntimeError: 3 : param name is not valid"), PARAM_SCRIPT, PARAM_STATE)
check("'param name is not valid' is explained as a name COLLISION",
      "ALREADY EXISTS" in param)
check("  ...listing the names already taken, which Fusion never says",
      "width, height, depth" in param)
check("  ...and naming the fix, which is to assign, not to add",
      "expression" in param and "itemByName" in param)

# `Bad index parameter` for a body that a Join operation had already merged
# away — run 20260728_224517 then spent five steps combining a body with
# itself, with its own edges, and with a collection containing only itself.
idx = llm.explain_fusion_error(
    'Traceback (most recent call last):\n'
    '  File "<fusion_script>", line 2, in <module>\n'
    '  File "/x/adsk/fusion.py", line 15573, in item\n'
    '    return _fusion.BRepBodies_item(self, index)\n'
    'RuntimeError: 3 : Bad index parameter',
    "body = root.bRepBodies.itemByName('MugBody')\n"
    "handle = root.bRepBodies.item(1)\n",
    {"bodies": [{"name": "MugBody"}]})
check("a bad body index reports how many bodies there actually are",
      "1 body(ies)" in idx and "MugBody" in idx)
check("  ...and names the cause: a Join merges rather than adding a body",
      "MERGES" in idx)

# A property called as a method. The preflight catches this now, but the
# explanation still has to work for the calls the preflight cannot know about.
prop = llm.explain_fusion_error(
    tb("TypeError: 'Point3D' object is not callable", 4),
    "body = root.bRepBodies.item(0)\n"
    "edges = adsk.core.ObjectCollection.create()\n"
    "for e in body.edges:\n"
    "    p = e.pointOnEdge(0.5)\n")
check("'object is not callable' is explained as a PROPERTY call",
      "PROPERTY" in prop)
check("  ...identifying the member from the failing line",
      "pointOnEdge" in prop)

section("the failing line of the agent's own script is quoted back")
# A traceback gives a line NUMBER for a script Fusion has no file for, so the
# agent has to count through its own source — and in the observed run it did
# not, re-sending the same line after being told "line 4".
where = llm.failing_script_line(tb("TypeError: x", 3), "a = 1\nb = 2\nc = bad()\n")
check("the failing line is resolved from the traceback", where == (3, "c = bad()"))
check("a line number past the end of the script is not invented",
      llm.failing_script_line(tb("TypeError: x", 9), "a = 1\n") is None)
check("an error with no <fusion_script> frame yields nothing",
      llm.failing_script_line("RuntimeError: 2 : InternalValidationError", "a = 1") is None)

section("a plain error is left alone")
check("nothing is invented for an error that is already clear",
      llm.explain_fusion_error("RuntimeError: 2 : InternalValidationError : xlTool",
                               "x = 1", {}) == "")
check("an empty error explains nothing", llm.explain_fusion_error("", "x = 1") == "")

section("the explanation reaches the builder through _retry_block")
# Asserted through _retry_block rather than by calling the helper directly:
# the bug being guarded is a wiring one, and a helper nobody calls passes its
# own unit test perfectly.
wired = pipeline._retry_block(
    [{"tool": "run_script", "status": "failure", "script": PARAM_SCRIPT,
      "error": tb("RuntimeError: 3 : param name is not valid")}],
    PARAM_STATE)
check("the builder is told what the error means", "ALREADY EXISTS" in wired)
check("  ...and still gets the ordinary 'fix this cause' instruction",
      "Fix this specific cause" in wired)
check("_retry_block still works with no state, for callers that have none",
      "param name is not valid" in pipeline._retry_block(
          [{"tool": "run_script", "status": "failure", "script": PARAM_SCRIPT,
            "error": tb("RuntimeError: 3 : param name is not valid")}]))

# The explanation is subject to the same get_state blindness the rest of this
# block was fixed for: steps[-1] is a get_state whenever the agent has just
# followed the escalation's own advice, and a get_state step carries neither
# `error` nor `script`. Wired off the last SCRIPT, so it survives that.
check("the explanation survives a get_state after the failure",
      "ALREADY EXISTS" in pipeline._retry_block(
          [{"tool": "run_script", "status": "failure", "script": PARAM_SCRIPT,
            "error": tb("RuntimeError: 3 : param name is not valid")},
           state()],
          PARAM_STATE),
      "explain_fusion_error read steps[-1] and would go silent here")

section("the RECEIVER answer reaches the builder on the first failure")
# Every mechanism in this file that answers an error is only worth what it
# renders into the prompt, and `_retry_block` is the one place that happens.
# Driven here rather than at `explain_fusion_error`, which is the trap this
# suite keeps recording: a check written one level down passes with the call
# site deleted.
#
# The answer itself is new. Both Fusion's own "Did you mean" and the difflib
# near-miss search WITHIN the class that failed, so they can only offer a
# differently-spelled member of the WRONG OBJECT — and on
# `'Component' object has no attribute 'userParameters'` Fusion's suggestion,
# `modelParameters`, is a different collection that cannot add a parameter at
# all. The harness was repeating that suggestion back.
import fusion_api_surface  # noqa: E402

if fusion_api_surface.load() is None:
    print("SKIP  no generated API surface on this machine — run "
          "`python fusion_api_probe.py` with Fusion open")
else:
    receiver = pipeline._retry_block([fail(tb(
        "AttributeError: 'Design' object has no attribute 'features'"))])
    check("the first failure already carries the explanation",
          "Fix this specific cause" in receiver and "in a row" not in receiver)
    check("  ...and it names the class that HAS the member",
          "adsk.fusion.Component" in receiver, receiver[-260:])
    check("  ...saying the receiver is what is wrong, not the spelling",
          "wrong receiver" in receiver, receiver[-260:])

    # The case where the harness was actively unhelpful: it echoed Fusion's own
    # wrong near-miss instead of correcting it.
    params = pipeline._retry_block([fail(tb(
        "AttributeError: 'Component' object has no attribute 'userParameters'."
        " Did you mean: 'modelParameters'?"))])
    check("a wrong suggestion from Fusion is corrected, not amplified",
          "adsk.fusion.Design" in params, params[-260:])
    check("  ...and the harness does not repeat `modelParameters` as the fix",
          "closest real member is `modelParameters`" not in params,
          params[-260:])


section("`no body named X` is a LIE once a part has been filed")
# 15 of the 22 catalog actions find their body with `root.bRepBodies`, and
# `make_component` moves it out — so after a part is filed every one of them
# reports "no body named X" about a body that is very much still in the
# design. The obvious reading is "it was never built", and the recovery that
# follows is to build it again and leave a duplicate.
#
# It bites hardest where it costs most: `build_and_review` runs analysis, then
# critique, then REBUILDS on the same document, so every rebuild of a design
# that has filed its parts meets this.
_FILED_STATE = {"bodies": [
    {"name": "Lid", "component": "LidUnit"},
    {"name": "Base", "component": "BaseUnit"},
    {"name": "Scratch", "component": None},
]}
filed = llm.explain_fusion_error("ValueError: no body named 'Lid'",
                                 state=_FILED_STATE)
check("the harness says the body EXISTS rather than repeating the error",
      "THE BODY EXISTS" in filed, filed[:200])
check("  ...and names the part it is inside",
      "inside the part 'LidUnit'" in filed, filed[:200])
check("  ...and says not to build it again",
      "duplicate, not a fix" in filed, filed[:300])
check("  ...and names the way back",
      "unfile_component" in filed, filed[:300])
check("  ...and lists what IS reachable, so the next step has somewhere to go",
      "Scratch" in filed, filed[:400])
# The direction that matters most: a design with no assembly in it must read
# exactly as it always did. Every logged run in the record is that design.
plain = llm.explain_fusion_error(
    "ValueError: no body named 'Mug'",
    state={"bodies": [{"name": "Mug", "component": None}]})
check("a design with nothing filed says nothing new",
      "THE BODY EXISTS" not in plain, plain[:200])
check("  ...and neither does one from an add-in that cannot report parts",
      "THE BODY EXISTS" not in llm.explain_fusion_error(
          "ValueError: no body named 'Mug'",
          state={"bodies": [{"name": "Mug"}]}))
# Answered from the STATE rather than by parsing the message, which is what
# makes it general — `pin_socket` and `combine` word their failure completely
# differently and both get the same answer.
for _phrasing in ("pin_socket needs two EXISTING bodies in the root; the "
                  "design holds ['Scratch']. Missing: Lid",
                  "make_component needs bodies that are loose in the root; "
                  "['Lid'] are not there"):
    check("  ...whatever wording the action used",
          "THE BODY EXISTS" in llm.explain_fusion_error(
              _phrasing, state=_FILED_STATE), _phrasing[:60])
# An unrelated error must not pick this up just because a filed body exists.
check("an error that names no filed body is left alone",
      "THE BODY EXISTS" not in llm.explain_fusion_error(
          "RuntimeError: 3 : Bad index parameter", state=_FILED_STATE))
# AND THE CASE THAT MAKES THE SCOPING FALSIFIABLE. The check above passes with
# the phrasing scope deleted outright, because that error names no body at
# all. What separates them is a failure that DOES name a filed body and is not
# a lookup failure — a fillet that could not be applied to a part that is
# perfectly reachable. Without the scope this answers "THE BODY EXISTS" to a
# builder whose problem is the radius, which is a confident wrong diagnosis.
check("a real failure ON a filed body is not re-read as a lookup failure",
      "THE BODY EXISTS" not in llm.explain_fusion_error(
          "RuntimeError: 3 : the fillet radius is too large for the edges "
          "selected on 'Lid'", state=_FILED_STATE),
      "only a body LOOKUP failure means the body is out of reach")


# ═══════════════════════════════════════════════════════════════════════════
# "Bad index parameter" on a PROFILE says nothing about the sketch
#
# It is the same word a body lookup gets: an index, no sketch, and nothing
# about the gap. The state now carries `open_ends` per sketch, so the answer
# is on disk BEFORE the error arrives — the push bargain
# `param name is not valid` already makes, and the reason this costs no agent
# call.
# ═══════════════════════════════════════════════════════════════════════════

section("a profile lookup that found nothing")

_OPEN_STATE = {"sketches": [
    {"name": "BaseProfile", "profile_count": 0, "open_ends": 2},
    {"name": "Handle", "profile_count": 1, "open_ends": 0},
    # A sketch that HAS a profile and still carries loose ends: a closed
    # circle beside an open sweep path is exactly that, and it is a perfectly
    # good sketch. The profile lookup did not fail because of this one, so
    # naming it sends the builder to fix something that is not broken — the
    # mutation that reports every sketch was MISSED until this entry existed.
    {"name": "PathAndCircle", "profile_count": 1, "open_ends": 2},
]}
_note = llm.explain_fusion_error("RuntimeError: 3 : Bad index parameter",
                                 "prof = sk.profiles.item(0)", _OPEN_STATE)
check("an index error on a profile is explained as a sketch that does not close",
      "DO NOT CLOSE" in _note.upper(), _note[:200])
check("  ...naming the sketch and how many ends are loose",
      "'BaseProfile'" in _note and "2 loose end" in _note, _note[:220])
check("  ...and never a sketch that is fine",
      "'Handle'" not in _note and "'PathAndCircle'" not in _note, _note[:260])
check("  ...warning against the corner-to-corner 'fix' that made the cone",
      "line across the shape" in _note, _note[:400])
check("  ...and naming the helpers that cannot leave the gap",
      "arc_poly()" in _note and "profile_of(sketch)" in _note, _note[-300:])

# A sketch whose curves DO meet and still close into nothing is a different
# defect with a different fix, and reading it as an open loop sends the
# builder chasing an endpoint that is already right.
_FLAT_STATE = {"sketches": [{"name": "Flat", "profile_count": 0,
                             "open_ends": 0}]}
_flat = llm.explain_fusion_error("RuntimeError: 3 : Bad index parameter",
                                 "prof = sk.profiles.item(0)", _FLAT_STATE)
check("a closed loop enclosing no area is told apart from an open one",
      "encloses no area" in _flat and "DO NOT CLOSE" not in _flat.upper(),
      _flat[:220])

# An older add-in sends no open_ends at all, and guessing which of the two it
# is would be worse than saying neither.
_note = llm.explain_fusion_error("RuntimeError: 3 : Bad index parameter",
                                 "prof = sk.profiles.item(0)", {})
check("with nothing to read, it says what to read instead",
      "sketch.profiles.count" in _note and "loose end" not in _note,
      _note[:220])

# SCOPED TO A PROFILE LOOKUP, the lesson the filed-body diagnosis records: a
# design that happens to hold an empty sketch fails at plenty of other things,
# and answering all of them with "your sketch does not close" tells a builder
# whose problem is something else to go and fix a sketch that is fine.
check("a BODY index error on the same state is not answered about sketches",
      "loose end" not in llm.explain_fusion_error(
          "RuntimeError: 3 : in method 'BRepBodies_item' : Bad index parameter",
          "b = root.bRepBodies.item(3)", _OPEN_STATE))
check("  ...nor an unrelated failure that merely mentions an index",
      llm.explain_fusion_error(
          "RuntimeError: 2 : InternalValidationError", "x = 1",
          _OPEN_STATE) == "")
# The SWIG method name is the other way in, for a script that reached the
# profiles through a name this diagnosis cannot see.
check("the SWIG method name alone is enough to recognise it",
      "loose end" in llm.explain_fusion_error(
          "RuntimeError: 3 : in method 'Profiles_item' : Bad index parameter",
          "", _OPEN_STATE))


# ═════════════════════════════════════════════════════════════════════════════
section("a stuck OPERATION is not a stuck spelling")
# ═════════════════════════════════════════════════════════════════════════════
# Both escalation rungs above were entirely about the API — "you are guessing
# at the API", "the problem is the API call itself, not the values" — and
# neither had a rung saying the operation itself may be the wrong one for the
# shape. So a builder three failures into a cut nothing in the catalog can make
# was told to re-read the cheatsheet and copy its form exactly, for an
# operation no form of which exists. That is the shape of every logged dead
# tail here: 19 steps on one fillet, 15 on one cut, and 5 consecutive failures
# ending seven of the eighteen logged geometry builds.
#
# The content is design_knowledge.CONSTRUCTION_STRATEGY's four questions,
# delivered as PUSH knowledge — it arrives with the error and costs no agent
# call, the same bargain explain_fusion_error makes.

_same = pipeline._retry_block([fail(POINT3D)] * 2)
_run = pipeline._retry_block(REAL[:STUCK])

check("the same-error rung offers a different APPROACH, not only a different call",
      "THE APPROACH IS" in _same, _same[-400:])
check("the guessing-at-the-API rung offers one too",
      "THE APPROACH IS" in _run, _run[-400:])

# Four questions, and each one has to actually be there: a ladder that names
# the idea and gives nothing to do with it is an exhortation, which is what
# this file's own record says a builder ignores.
for _q in ("WHAT IS THE VOID", "WHAT IS THE COMPLEMENT",
           "WHICH TWO SIMPLE SOLIDS", "IS IT TOO LATE"):
    check(f"  ...naming {_q.lower()}", _q in _same, _same[-600:])

# It must not be standing advice. A build that never gets stuck resends the
# builder prompt up to MAX_PHASE_BUILDER_STEPS times, and this is ~1 KB.
check("a first failure does not pay for it",
      "THE APPROACH IS" not in pipeline._retry_block([fail(tb("RuntimeError: 1"))]))
check("a healthy build does not pay for it",
      "THE APPROACH IS" not in pipeline._retry_block([ok(), ok()]))

# The knowledge and the ladder have to agree, or the planner is taught one set
# of moves and the builder pushed toward another. CONSTRUCTION_STRATEGY is
# where the four questions are stated at length; this is the same four,
# compressed, and a rename in one must not leave the other behind.
from agents.design_knowledge import CONSTRUCTION_STRATEGY  # noqa: E402

for _q in ("VOID", "COMPLEMENT", "SIMPLE"):
    check(f"  ...and the knowledge states the same {_q.lower()} question",
          _q in CONSTRUCTION_STRATEGY, CONSTRUCTION_STRATEGY[-800:])


# ═════════════════════════════════════════════════════════════════════════════
section("...and it reaches the prompt the builder actually receives")
# ═════════════════════════════════════════════════════════════════════════════
# The trap this suite keeps recording: every check above passes with the
# `_retry_block` call deleted from `run_builder`. So drive the real builder
# through a run of failing scripts and read the prompt that goes out.
# `call_vision_model` is the mock point, not `get_agent_decision`.

import json  # noqa: E402

STUCK_PROMPTS: list[str] = []
# geometryAgent builds only with catalog actions, so the stuck build sends an
# action. The depth changes each time so the identical-resend guard is not what
# answers it.
def _bad_for(n):
    return {"thought": "cut it on a slant", "tool": "run_action",
            "action": "cut_pocket",
            "args": {"body_name": "Block", "center_x_mm": 0, "center_y_mm": 0,
                     "length_mm": 10, "width_mm": 10, "depth_mm": 2 + n}}



_done = {"thought": "give up", "tool": "done", "summary": "could not cut"}
_seen = {"n": 0}

_STUCK_STATE = {"design_name": "T", "bodies": [], "sketches": [],
                "parameters": [], "timeline": []}


def _stuck_vision(prompt, image_path=None, text_model=None):
    STUCK_PROMPTS.append(prompt)
    _seen["n"] += 1
    return json.dumps(_bad_for(_seen["n"]) if _seen["n"] <= STALL_RUN else _done)


def _always_fails(script):
    return {"status": "failure",
            "error": tb("RuntimeError: 3 : No target body found to cut!"),
            "stdout": "", "state": _STUCK_STATE, "render_updated": False}


_saved = (pipeline.call_vision_model, pipeline.run_script_in_fusion,
          pipeline.get_fusion_state)
pipeline.call_vision_model = _stuck_vision
pipeline.run_script_in_fusion = _always_fails
pipeline.get_fusion_state = lambda: {"state": _STUCK_STATE,
                                     "render_updated": False}
try:
    _ctx = pipeline.PipelineContext(brief="a wedge-topped block")
    _ctx.requirements = {"part": "block", "process": "3d_print"}
    _ctx.plan = {"parameters": [], "steps": ["1. block", "2. slant the top"],
                 "design_intent": {"archetype": "Block"}}
    _ctx.refresh_state()
    _out = pipeline.run_builder("geometryAgent", _ctx, "geometry", None,
                                lambda *a, **k: None, max_steps=STALL_RUN + 2)
finally:
    (pipeline.call_vision_model, pipeline.run_script_in_fusion,
     pipeline.get_fusion_state) = _saved

check("the fake build really did get stuck",
      len(STUCK_PROMPTS) >= 3,
      f"{len(STUCK_PROMPTS)} prompt(s), ended={_out.ended} — fewer than three "
      "makes every check below vacuous")
check("the REAL builder prompt carries the strategy ladder once stuck",
      any("THE APPROACH IS" in p for p in STUCK_PROMPTS),
      "reverting the ladder at the _retry_block call site passes every unit "
      "check above")
check("  ...and the first prompt of the build does not",
      "THE APPROACH IS" not in STUCK_PROMPTS[0],
      "a build pays for this only once it is stuck")


# ═════════════════════════════════════════════════════════════════════════════
section("a failing FINISHING operation gets the finishing ladder, not the "
        "decomposition one")
# ═════════════════════════════════════════════════════════════════════════════
# 20260910_130331 — the first run the strategy ladder ever reached — reached it
# on a bottom chamfer. chamfer_edges failed twice with its own diagnosis
# ("reduce it, or narrow `where`") and the escalation said the problem was
# "the API call itself, not the values" and asked four questions about taking
# a SHAPE apart. The builder re-sent the identical call twice and the stall
# guard ended the build on its last step. The error below is that run's own.
_CHAMFER_ERR = tb(
    "ValueError: the chamfer added no faces, so nothing was cut: 12 edges "
    "were selected at 0.5 mm and the count stayed at 34. The distance is "
    "probably larger than an adjacent face — reduce it, or narrow `where`", 44)
_CHAMFER_SCRIPT = ("body = root.bRepBodies.itemByName('Box')\n"
                   "ch = root.features.chamferFeatures\n")


def _finish_fail(err=_CHAMFER_ERR, script=_CHAMFER_SCRIPT):
    return {"tool": "run_script", "status": "failure", "error": err,
            "script": script}


_fin2 = pipeline._retry_block([ok(), _finish_fail(), _finish_fail()])
check("a chamfer failing the SAME way twice gets the finishing ladder",
      "THIS IS A FINISHING OPERATION" in _fin2, _fin2[-400:])
check("  ...and is NOT told the problem is the call rather than the values",
      "not the values" not in _fin2)
check("  ...nor handed the shape-decomposition questions",
      "THE APPROACH IS" not in _fin2 and "WHAT IS THE VOID" not in _fin2)
check("  ...and is told the exit rule 10 gives it",
      "call \"done\" naming the edges" in _fin2)
_fil_script = "f = root.features.filletFeatures\n"
_fin3 = pipeline._retry_block([
    _finish_fail(tb("RuntimeError: 3 : fillet failed"), _fil_script),
    _finish_fail(tb("ValueError: the fillet added no faces"), _fil_script),
    _finish_fail(tb("AttributeError: 'BoundingBox3D' object has no attribute "
                    "'minZ'"), _fil_script)])
check(f"{STUCK} DIFFERENT failures on a fillet get the finishing ladder too",
      "THIS IS A FINISHING OPERATION" in _fin3
      and "You are guessing at the API" not in _fin3, _fin3[-300:])
_cut2 = pipeline._retry_block([fail(tb("RuntimeError: 3 : No target body")),
                               fail(tb("RuntimeError: 3 : No target body"))])
check("a repeated failure on anything else still gets the strategy ladder",
      "THE APPROACH IS" in _cut2 and "FINISHING OPERATION" not in _cut2)
check("  ...judged off the SCRIPT'S collection, not the error's wording",
      pipeline._finishing_failure("x = root.features.chamferFeatures")
      and pipeline._finishing_failure("x = root.features.filletFeatures")
      and not pipeline._finishing_failure("x = root.features.extrudeFeatures"))

# And through the REAL builder, for the reason the section above gives.
FIN_PROMPTS: list[str] = []
_fin_seen = {"n": 0}
def _fin_bad_for(n):
    return {"thought": "chamfer the base", "tool": "run_action",
            "action": "chamfer_edges",
            "args": {"body_name": "Box", "distance_mm": 0.5 + n / 10,
                     "where": "bottom"}}


def _fin_vision(prompt, image_path=None, text_model=None):
    FIN_PROMPTS.append(prompt)
    _fin_seen["n"] += 1
    return json.dumps(_fin_bad_for(_fin_seen["n"]) if _fin_seen["n"] <= 3 else _done)


def _fin_fails(script):
    return {"status": "failure", "error": _CHAMFER_ERR, "stdout": "",
            "state": _STUCK_STATE, "render_updated": False}


_saved = (pipeline.call_vision_model, pipeline.run_script_in_fusion,
          pipeline.get_fusion_state)
pipeline.call_vision_model = _fin_vision
pipeline.run_script_in_fusion = _fin_fails
pipeline.get_fusion_state = lambda: {"state": _STUCK_STATE,
                                     "render_updated": False}
try:
    _ctx = pipeline.PipelineContext(brief="a box")
    _ctx.requirements = {"part": "box", "process": "3d_print"}
    _ctx.plan = {"parameters": [], "steps": ["1. box", "2. chamfer the base"],
                 "design_intent": {"archetype": "Box"}}
    _ctx.refresh_state()
    pipeline.run_builder("geometryAgent", _ctx, "geometry", None,
                         lambda *a, **k: None, max_steps=6)
finally:
    (pipeline.call_vision_model, pipeline.run_script_in_fusion,
     pipeline.get_fusion_state) = _saved

check("the REAL builder prompt carries the finishing ladder on a stuck chamfer",
      any("THIS IS A FINISHING OPERATION" in p for p in FIN_PROMPTS),
      f"{len(FIN_PROMPTS)} prompts")
check("  ...and never the decomposition ladder",
      not any("WHAT IS THE VOID" in p.split("YOUR LAST ATTEMPT FAILED")[-1]
              for p in FIN_PROMPTS[1:]))


# ═════════════════════════════════════════════════════════════════════════════
section("a step that will not build is set aside, and the rest is still built")
# ═════════════════════════════════════════════════════════════════════════════
# 20261008_144235, a Pi 5 case: plan step 5 failed on a guard five times, the
# stall guard ended the build, and steps 6-8 — the lid, the port slot and every
# fillet — were never attempted. Driven through the REAL builder: step 1
# builds, step 2 fails however it is sent, step 3 builds.

SKIP_PROMPTS: list[str] = []
SKIP_SCRIPTS: list[str] = []
_skip_state = {"design_name": "T", "bodies": [], "sketches": [],
               "parameters": [], "timeline": []}


def _rect(name, plan_step, n=0):
    return {"thought": f"build {name}", "tool": "run_action",
            "action": "extrude_rectangle", "plan_step": plan_step,
            "args": {"body_name": name, "length_mm": 10 + n, "width_mm": 10,
                     "height_mm": 5}}


def _skip_turns(n):
    if n == 1:
        return _rect("Base", 1)
    if 2 <= n <= 1 + STALL_RUN:
        return _rect("Bad", 2, n)            # a different size each time
    if n == 2 + STALL_RUN:
        return _rect("Top", 3)
    return {"thought": "finished", "tool": "done",
            "summary": "built steps 1 and 3; step 2 could not be built"}


_skip_seen = {"n": 0}


def _skip_vision(prompt, image_path=None, text_model=None):
    SKIP_PROMPTS.append(prompt)
    _skip_seen["n"] += 1
    return json.dumps(_skip_turns(_skip_seen["n"]))


def _skip_fusion(script):
    SKIP_SCRIPTS.append(script)
    if "'Bad'" in script:
        return {"status": "failure", "stdout": "", "render_updated": False,
                "error": tb("ValueError: the pocket removed only 13.9 mm3 of "
                            "the 38.5 it describes"),
                "state": dict(_skip_state)}
    _skip_state["timeline"] = _skip_state["timeline"] + [
        {"index": len(_skip_state["timeline"]), "name": "Extrude",
         "type": "ExtrudeFeature"}]
    return {"status": "success", "stdout": "ok", "error": None,
            "state": dict(_skip_state), "render_updated": False}


def _drive_skip(plan_steps, turns, max_steps=30):
    global _skip_turns
    SKIP_PROMPTS.clear(); SKIP_SCRIPTS.clear()
    _skip_seen["n"] = 0
    _skip_state["timeline"] = []
    _skip_turns, saved_turns = turns, _skip_turns
    saved = (pipeline.call_vision_model, pipeline.run_script_in_fusion,
             pipeline.get_fusion_state)
    pipeline.call_vision_model = _skip_vision
    pipeline.run_script_in_fusion = _skip_fusion
    pipeline.get_fusion_state = lambda: {"state": dict(_skip_state),
                                         "render_updated": False}
    try:
        ctx = pipeline.PipelineContext(brief="a stacked block")
        ctx.requirements = {"part": "block", "process": "3d_print"}
        ctx.plan = {"parameters": [], "steps": plan_steps,
                    "design_intent": {"archetype": "Block"}}
        ctx.refresh_state()
        out = pipeline.run_builder("geometryAgent", ctx, "geometry", None,
                                   lambda *a, **k: None, max_steps=max_steps)
    finally:
        (pipeline.call_vision_model, pipeline.run_script_in_fusion,
         pipeline.get_fusion_state) = saved
        _skip_turns = saved_turns
    return ctx, out


_PLAN3 = ["1. [extrude_rectangle] 'Base'", "2. [extrude_rectangle] 'Bad'",
          "3. [extrude_rectangle] 'Top'"]
_ctx, _out = _drive_skip(_PLAN3, _skip_turns)
check("the stuck step really did fail until it stalled",
      sum("'Bad'" in s for s in SKIP_SCRIPTS) >= STALL_RUN - 1,
      f"{sum(chr(39) + 'Bad' + chr(39) in s for s in SKIP_SCRIPTS)} attempts")
check("the build was NOT ended by the stall on step 2",
      _out.ended == "done", f"ended={_out.ended} {_out.stall_reason}")
check("  ...step 3, after the stuck one, was built",
      any("'Top'" in s for s in SKIP_SCRIPTS))
check("  ...and the outcome names step 2 as set aside",
      [n for n, _ in _out.skipped] == [2], str(_out.skipped))
_after = [p for p in SKIP_PROMPTS if "PLAN STEPS SET ASIDE" in p]
check("every prompt after the skip carries the notice in full",
      len(_after) >= 2 and all("Do NOT attempt step 2 again" in p for p in _after),
      f"{len(_after)} prompt(s)")
check("  ...and the plan shows it as given up, not as failing",
      "[-] 2." in _after[0] and "[!] 2." not in _after[0])
check("  ...and the prompt before the skip did not",
      "PLAN STEPS SET ASIDE" not in SKIP_PROMPTS[1])
check("the stall counters start again after the skip — no failure warning",
      "failed scripts in a row" not in _after[0].split("PLAN STEPS SET ASIDE")[-1])
_block = pipeline._build_outcome_block(_ctx, "reviewer", "geometry")
check("the reviewer is told step 2 could not be built, and why",
      "Plan step 2 could NOT be built" in _block and "13.9" in _block, _block[-400:])
check("setting a step aside spends no model call",
      len(SKIP_PROMPTS) == STALL_RUN + 2 + 1, f"{len(SKIP_PROMPTS)} calls")


def _first_fails(n):
    return _rect("Bad", 1, n)


_ctx, _out = _drive_skip(_PLAN3, _first_fails, max_steps=STALL_RUN + 3)
check("a build that has built NOTHING still stops on the stall",
      _out.ended == "stalled" and not _out.skipped, f"{_out.ended} {_out.skipped}")


def _last_left_fails(n):
    if n == 1:
        return _rect("Base", 1)
    if n == 2:
        return _rect("Top", 3)
    return _rect("Bad", 2, n)


_ctx, _out = _drive_skip(_PLAN3, _last_left_fails, max_steps=STALL_RUN + 4)
check("a stall on the ONLY step left still stops — there is nothing to go on to",
      _out.ended == "stalled" and not _out.skipped, f"{_out.ended} {_out.skipped}")


def _two_bad(n):
    if n == 1:
        return _rect("Base", 1)
    k = (n - 2) // STALL_RUN          # steps 2, 3, 4 each fail until they stall
    return _rect("Bad", 2 + k, n)


_PLAN5 = ["1. [extrude_rectangle] 'Base'"] + [
    f"{i}. [extrude_rectangle] 'Bad'" for i in (2, 3, 4)] + [
    "5. [extrude_rectangle] 'Top'"]
_ctx, _out = _drive_skip(_PLAN5, _two_bad, max_steps=40)
check(f"no more than {pipeline.MAX_SKIPPED_PLAN_STEPS} steps are set aside, "
      "then the stall ends the build",
      _out.ended == "stalled"
      and [n for n, _ in _out.skipped] == [2, 3], f"{_out.ended} {_out.skipped}")


# A builder that resends the WHOLE plan as one batch every turn: step 3 fails,
# and all-or-nothing rolls steps 1 and 2 back each time, so nothing ever stays
# built. Live 2026-10-10 (a Pi 5 case) this kept the set-aside from firing and
# the build stalled with an empty design. A rolled-back step DID run.
def _in_batch(name, plan_step, n=0):
    return {"action": "extrude_rectangle", "plan_step": plan_step,
            "args": _rect(name, plan_step, n)["args"]}


def _batch_from_1(n):
    if n <= STALL_RUN:
        return {"thought": "all of it", "tool": "run_actions", "actions": [
            _in_batch("Base", 1), _in_batch("Top", 2), _in_batch("Bad", 3, n)]}
    if n == STALL_RUN + 1:
        return {"thought": "without 3", "tool": "run_actions", "actions": [
            _in_batch("Base", 1), _in_batch("Top", 2), _in_batch("Lid", 4)]}
    return {"thought": "done", "tool": "done", "summary": "3 could not be built"}


_saved_revert = pipeline.revert_design_to


def _revert(marker, params, design_name=""):
    _skip_state["timeline"] = _skip_state["timeline"][:marker]
    return {"status": "success", "state": dict(_skip_state),
            "render_updated": False}


pipeline.revert_design_to = _revert
try:
    _PLAN4 = ["1. [extrude_rectangle] 'Base'", "2. [extrude_rectangle] 'Top'",
              "3. [extrude_rectangle] 'Bad'", "4. [extrude_rectangle] 'Lid'"]
    _ctx, _out = _drive_skip(_PLAN4, _batch_from_1, max_steps=40)
finally:
    pipeline.revert_design_to = _saved_revert
check("a step that fails every whole-plan batch is set aside, though its "
      "batch-mates were rolled back each time",
      [n for n, _ in _out.skipped] == [3] and _out.ended == "done",
      f"{_out.ended} {[n for n, _ in _out.skipped]} {_out.stall_reason}")
check("  ...and the rest of the plan is then built",
      any("'Lid'" in x for x in SKIP_SCRIPTS))

section("a stalled build that left nothing is not handed to the inspector")
# ═════════════════════════════════════════════════════════════════════════════
# 2026-10-10: a builder rewound to before plan step 1, stalled, and the
# inspector was handed an empty design — and paused to ask the user whether
# "Bodies: none" was really so.
_seen_agents: list[str] = []
_escalated: list[tuple] = []


def _empty_vision(prompt, image_path=None, text_model=None):
    agent = "analysisAgent" if "analysisAgent" in prompt[:400] else "geometryAgent"
    _seen_agents.append(agent)
    if agent == "analysisAgent":
        return json.dumps({"thought": "t", "tool": "verdict", "pass": True,
                           "issues": []})
    return json.dumps(_bad_for(len(_seen_agents)))


def _review_of(state):
    _seen_agents.clear(); _escalated.clear()
    saved = (pipeline.call_vision_model, pipeline.run_script_in_fusion,
             pipeline.get_fusion_state, pipeline._escalate_cap)
    pipeline.call_vision_model = _empty_vision
    pipeline.run_script_in_fusion = lambda script: {
        **_always_fails(script), "state": state}
    pipeline.get_fusion_state = lambda: {"state": state, "render_updated": False}
    pipeline._escalate_cap = lambda phase, issues, reason="": (
        _escalated.append((phase, issues, reason)) or "accept")
    stage_calls: list[str] = []
    saved_analysis = pipeline.stage_analysis
    pipeline.stage_analysis = lambda *a, **k: (stage_calls.append("analysis")
                                               or {"pass": True, "issues": []})
    try:
        c = pipeline.PipelineContext(brief="a wedge-topped block")
        c.requirements = {"part": "block", "process": "3d_print"}
        c.plan = {"parameters": [], "steps": ["1. block", "2. slant the top"],
                  "design_intent": {"archetype": "Block"}}
        c.refresh_state()
        pipeline.build_and_review("geometryAgent", c, "geometry",
                                  lambda *a, **k: None)
    finally:
        (pipeline.call_vision_model, pipeline.run_script_in_fusion,
         pipeline.get_fusion_state, pipeline._escalate_cap) = saved
        pipeline.stage_analysis = saved_analysis
    return c, stage_calls


_c0, _an0 = _review_of(_STUCK_STATE)
check("the empty stalled build really stalled",
      _c0.build_outcome is not None and _c0.build_outcome.ended == "stalled",
      _c0.build_outcome and _c0.build_outcome.ended)
check("  ...and the inspector was NOT called on it", _an0 == [], _an0)
check("  ...and the user is told there is nothing to review, and why",
      len(_escalated) == 1 and "left nothing in the design" in _escalated[0][2]
      and "no geometry at all" in _escalated[0][1][0], _escalated)
_with_body = {**_STUCK_STATE, "bodies": [{"name": "Block"}]}
_c1, _an1 = _review_of(_with_body)
check("a stalled build that DID leave a part is still reviewed",
      _an1 == ["analysis"], _an1)

section("an action identical to one still in the design is already built")
# ═════════════════════════════════════════════════════════════════════════════
# 2026-10-10: a Pi 5 case cut its front port slot, lost track of it, and
# re-sent the identical cut five times; each "removed nothing" because the
# opening was already there, and the step was set aside as unbuildable.
_ab_cuts: list[str] = []
_ab_state = {"design_name": "T", "bodies": [{"name": "Base"}], "sketches": [],
             "parameters": [], "timeline": []}


def _ab_fusion(script):
    if "'Slot'" in script:
        _ab_cuts.append(script)
        if len(_ab_cuts) > 1:                      # the opening is already cut
            return {"status": "failure", "stdout": "", "render_updated": False,
                    "error": tb("ValueError: the pocket removed nothing"),
                    "state": dict(_ab_state)}
    _ab_state["timeline"] = _ab_state["timeline"] + [{"index": 0, "name": "F"}]
    return {"status": "success", "stdout": "ok", "error": None,
            "state": dict(_ab_state), "render_updated": False}


def _ab_drive(turns):
    prompts: list[str] = []
    seen = {"n": 0}

    def vision(prompt, image_path=None, text_model=None):
        prompts.append(prompt)
        seen["n"] += 1
        return json.dumps(turns[min(seen["n"], len(turns)) - 1])

    _ab_cuts.clear()
    _ab_state["timeline"] = []
    saved = (pipeline.call_vision_model, pipeline.run_script_in_fusion,
             pipeline.get_fusion_state, pipeline.revert_design_to)
    pipeline.call_vision_model = vision
    pipeline.run_script_in_fusion = _ab_fusion
    pipeline.get_fusion_state = lambda: {"state": dict(_ab_state),
                                         "render_updated": False}

    def revert(marker, params, design_name=""):
        _ab_state["timeline"] = _ab_state["timeline"][:marker]
        return {"status": "success", "state": dict(_ab_state),
                "render_updated": False}

    pipeline.revert_design_to = revert
    try:
        c = pipeline.PipelineContext(brief="a box with a slot")
        c.requirements = {"part": "box"}
        c.plan = {"parameters": [], "design_intent": {"archetype": "Box"},
                  "steps": ["1. [extrude_rectangle] 'Slot' cut", "2. finish"]}
        c.refresh_state()
        out = pipeline.run_builder("geometryAgent", c, "geometry", None,
                                   lambda *a, **k: None, max_steps=10)
    finally:
        (pipeline.call_vision_model, pipeline.run_script_in_fusion,
         pipeline.get_fusion_state, pipeline.revert_design_to) = saved
    return c, out, prompts


_CUT = {"thought": "cut the slot", "tool": "run_action",
        "action": "extrude_rectangle", "plan_step": 1,
        "args": {"body_name": "Slot", "length_mm": 80, "width_mm": 12,
                 "height_mm": 2, "operation": "cut"}}
_FIN = {"thought": "done", "tool": "done", "summary": "built"}
_c_ab, _o_ab, _p_ab = _ab_drive([_CUT, _CUT, _FIN])
check("an identical action that fails on finding its own work is counted BUILT",
      _o_ab.failures == 0 and len(_ab_cuts) == 2, (_o_ab.failures, len(_ab_cuts)))
check("  ...the builder is told so",
      len(_p_ab) > 2 and "ALREADY BUILT" in _p_ab[2], _p_ab[2][-600:] if len(_p_ab) > 2 else "")
check("  ...and it is not recorded in the recipe a second time",
      [e["action"] for e in _c_ab.recipe] == ["extrude_rectangle"], _c_ab.recipe)
# Sent twice: a rewind that would empty the design is refused once and
# honoured when asked again (the rewind guard), and on its own the second
# asking finds nothing left to rewind — either way the slot is gone after it.
_RW = {"thought": "again", "tool": "rewind", "plan_step": 1}
_c_rw, _o_rw, _ = _ab_drive([_CUT, _RW, _RW, _CUT, _CUT, _FIN])
check("after a REWIND took it out, the same action's failures are REAL failures",
      _o_rw.failures >= 1 and _c_rw.recipe == [], (_o_rw.failures, _c_rw.recipe))


section("a finishing step refused twice is set aside at once, even when last")
# 20261012_032709 built a Pi 5 case in 0.2 min and spent eight more on the
# plan's own fillets — R1, R2, R0.8 on a shelled 1.8 mm box, each refused with
# "resending this cannot succeed" — before the stall guard set one aside.


def _fillet(radius, n):
    return {"thought": f"round the edges at R{radius}", "tool": "run_action",
            "action": "fillet_edges", "plan_step": 2,
            "args": {"body_name": "Bad", "radius_mm": radius, "where": "all"}}


def _fin_turns(n):
    if n == 1:
        return _rect("Base", 1)
    if n in (2, 3, 4):
        return _fillet({2: 1.0, 3: 0.8, 4: 0.5}[n], n)
    return {"thought": "finished", "tool": "done", "summary": "the block, unrounded"}


_PLAN_FIN = ["1. [extrude_rectangle] 'Base'", "2. [fillet_edges] 'Bad' all edges R1"]
_fctx, _fout = _drive_skip(_PLAN_FIN, _fin_turns)
check("a fillet refused twice is set aside, though it is the plan's last step",
      [n for n, _ in _fout.skipped] == [2] and _fout.ended == "done",
      (_fout.skipped, _fout.ended, _fout.stall_reason))
check("  ...after two attempts, not the four or five a stall takes: the "
      "builder's very next prompt says so",
      len(SKIP_PROMPTS) >= 4 and "Do NOT attempt step 2 again" in SKIP_PROMPTS[3]
      and "Do NOT attempt step 2 again" not in SKIP_PROMPTS[2],
      [("Do NOT attempt step 2 again" in p) for p in SKIP_PROMPTS])

raise SystemExit(report(min_checks=62))
