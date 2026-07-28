"""pipeline._retry_block — notice a run of DIFFERENT errors, not just repeats.

Replays the failure sequence from self_correction_logs/20260725_203429, where
a build spent 8 of 13 steps guessing at the API and escalation never fired
because no two errors matched.
"""

from _harness import check, report, section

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

raise SystemExit(report(min_checks=18))
