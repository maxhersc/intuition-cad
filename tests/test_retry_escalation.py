"""pipeline._retry_block — notice a run of DIFFERENT errors, not just repeats.

Replays the failure sequence from self_correction_logs/20260725_203429, where
a build spent 8 of 13 steps guessing at the API and escalation never fired
because no two errors matched.
"""

from _harness import check, report, section

import llm
import pipeline

STUCK = pipeline.STUCK_AFTER_FAILURES


def fail(err):
    return {"tool": "run_script", "status": "failure", "error": err}


def ok():
    return {"tool": "run_script", "status": "success", "error": None}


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

raise SystemExit(report(min_checks=34))
