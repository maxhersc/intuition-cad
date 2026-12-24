"""Anonymous usage counts (`telemetry.py`): what is in them, when none is sent,
and that a person is told first.

The promise to the person is PRIVACY.md: this pins the exact fields, so a new
one cannot be sent without this file and that page changing. No network: `post`
is a list. The real installed server is driven in `test_packaging`.
"""
import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path

from _harness import ROOT, check, report, section

for var in ("AI_CAD_TELEMETRY", "AI_CAD_TELEMETRY_KEY", "AI_CAD_TELEMETRY_URL",
            "DO_NOT_TRACK", "CI", "ATHENA_RUN_DIR"):
    os.environ.pop(var, None)

import paths  # noqa: E402
import telemetry  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="telemetry-test-"))
checkout = paths.is_installed
paths.support_dir = lambda: TMP

section("when nothing is sent")
check("a checkout never sends", "checkout" in telemetry.why_off(), telemetry.why_off())
paths.is_installed = lambda root=None: True
real_key, telemetry.KEY = telemetry.KEY, ""
check("with no key there is nowhere to send", "nowhere" in telemetry.why_off(), telemetry.why_off())
telemetry.show_notice()
check("  ...and no notice of counts that do not happen", not telemetry.state_path().exists())
telemetry.KEY = "k"
check("not before the notice was shown", "notice" in telemetry.why_off(), telemetry.why_off())
telemetry.show_notice()
check("after it, counts are sent", telemetry.why_off() == "", telemetry.why_off())
for var, value in (("AI_CAD_TELEMETRY", "0"), ("DO_NOT_TRACK", "1"), ("CI", "true"),
                   ("ATHENA_RUN_DIR", "/x")):
    os.environ[var] = value
    check(f"{var}={value}: off", telemetry.why_off() != "")
    os.environ.pop(var)

section("what is sent")
posts = []
usage = telemetry.Usage(post=posts.append, first_s=60)
usage.started({"name": "Claude Code (Max's laptop)"})
usage.count("build", False, 1.0)
usage.count("build", True, 2.04)
usage.count("check", False, 0.5)
usage.close()
events = posts[0] if posts else []
check("one post: the server started, then one event per tool",
      len(posts) == 1 and [e["event"] for e in events]
      == ["server started", "tool used", "tool used"], posts)
build = events[1]["properties"]
check("a tool's calls, errors and seconds are added up",
      (build["tool"], build["calls"], build["errors"], build["seconds"]) == ("build", 2, 1, 3.0), build)
COMMON = {"distinct_id", "version", "os", "arch", "python", "$process_person_profile",
          "$geoip_disable", "client"}
check("the fields are exactly these, and PRIVACY.md says each kind",
      set(events[0]["properties"]) == COMMON
      and set(build) == COMMON | {"tool", "calls", "errors", "seconds"}, (events[0], build))
check("the client is a name off the list, never its own words",
      build["client"] == "claude-code" and "Max" not in str(posts), posts)
check("  ...an unknown one is `other`, none is `unknown`",
      (telemetry.client_name({"name": "Max's tool"}), telemetry.client_name(None),
       telemetry.client_name({"name": "Visual Studio Code"})) == ("other", "unknown", "vscode"))

section("it never gets in the way")


def broken(events):
    raise OSError("no network")


usage = telemetry.Usage(post=broken, first_s=60)
usage.count("build", False, 1)
usage.close()
check("no network: nothing is raised", True)
slow = telemetry.Usage(post=lambda e: time.sleep(30), first_s=60)
slow.count("build", False, 1)
t = time.monotonic()
slow.close()
check("a server that does not answer holds the exit for the time limit only",
      time.monotonic() - t < telemetry.TIMEOUT_S + 1.5, time.monotonic() - t)
posts.clear()
live = telemetry.Usage(post=posts.append, first_s=0.05, every_s=0.05)
live.count("build", False, 1)
for _ in range(100):
    if posts:
        break
    time.sleep(0.05)
check("counts go out while the server runs, not only at its end", len(posts) == 1, posts)
before = telemetry._read()["id"]
telemetry.command("off")
live.count("build", False, 1)
time.sleep(0.4)
check("turning it off stops a server that is already running", len(posts) == 1, posts)
check("  ...and forgets the id", "id" not in telemetry._read())
live.close()
telemetry.show_notice()
check("an update never turns it back on", "turned it off" in telemetry.why_off(), telemetry.why_off())
telemetry.command("on")
check("turned on again it is a new id", telemetry.why_off() == ""
      and telemetry._read()["id"] != before)

section("a server started with no install says it in its first answer")
telemetry.state_path().unlink()
posts.clear()


def said(answer) -> int:
    return json.dumps(answer).count("telemetry off")


def dropped(answer):
    raise BrokenPipeError


fresh = telemetry.Usage(post=posts.append, first_s=0.6)
fresh.started({"name": "cursor"})
fresh.count("part", False, 1)
time.sleep(1.0)
check("before the notice nothing is sent, and nothing is lost", not posts and fresh._tools, posts)
RESULT = {"content": [{"type": "text", "text": "answer"}], "isError": False}
for var, value in (("AI_CAD_TELEMETRY", "0"), ("DO_NOT_TRACK", "1"), ("CI", "true"),
                   ("ATHENA_RUN_DIR", "/x")):
    os.environ[var] = value
    answers = []
    fresh.deliver(RESULT, answers.append)
    check(f"{var}={value}: no notice of counts that do not happen", answers == [RESULT], answers)
    os.environ.pop(var)
try:
    fresh.deliver(RESULT, dropped)
except BrokenPipeError:
    pass
check("an answer that was not written has not told anybody",
      telemetry.why_off() == telemetry.NOT_NOTICED, telemetry.why_off())
answers = []


def slowly(answer):
    time.sleep(0.02)        # long enough for the others to ask too
    answers.append(answer)


callers = [threading.Thread(target=fresh.deliver, args=(RESULT, slowly)) for _ in range(8)]
for thread in callers:
    thread.start()
for thread in callers:
    thread.join()
check("of eight answers at once one carries it, after what the tool said",
      len(answers) == 8 and sum(map(said, answers)) == 1
      and all(a["content"][0]["text"] == "answer" for a in answers) and said(RESULT) == 0, answers)
check("then counts may be sent, but not at once", telemetry.why_off() == "" and not posts)
other = telemetry.Usage(post=posts.append, first_s=60)
other.count("part", False, 1)
other.close()
check("  ...by another server on this machine neither", not posts, posts)
for _ in range(100):
    if posts:
        break
    time.sleep(0.05)
check("  ...then with the server's start and the calls made before the notice",
      len(posts) == 1 and [e["event"] for e in posts[0]] == ["server started", "tool used"], posts)
fresh.close()
answers = []
telemetry.Usage().deliver(RESULT, answers.append)
check("the next server does not say it again", answers == [RESULT], answers)
telemetry.state_path().unlink()
posts.clear()
opted = telemetry.Usage(post=posts.append, first_s=0.2)
opted.started({"name": "cursor"})
opted.count("part", False, 1)
opted.deliver(RESULT, lambda a: None)
telemetry.command("off")
time.sleep(0.7)
opted.close()
check("turned off right after the notice: nothing was ever sent", not posts, posts)
real_write, telemetry._write = telemetry._write, lambda data: False
telemetry.state_path().unlink()
unwritable = telemetry.Usage(post=posts.append, first_s=0)
answers = []
unwritable.count("part", False, 1)
unwritable.deliver(RESULT, answers.append)
unwritable.deliver(RESULT, answers.append)
unwritable.close()
check("where it cannot be kept, it is said once per server and nothing is sent",
      sum(map(said, answers)) == 1 and not posts, (answers, posts))
telemetry._write = real_write
check("the answer's notice names what, what never, the page and the way out",
      all(w in telemetry.ANSWER_NOTICE for w in ("anonymous", "never designs", "PRIVACY.md",
                                                 "uvx intuition-cad telemetry off")))

section("the page and the code agree")
page = (ROOT / "PRIVACY.md").read_text(encoding="utf-8")
check("PRIVACY.md names both events and the off switches",
      all(w in page for w in ("`server started`", "`tool used`", "telemetry off",
                              "AI_CAD_TELEMETRY=0", "DO_NOT_TRACK=1", "first answer")))
check("the key is a PostHog public key or not there yet",
      real_key == "" or re.fullmatch(r"phc_[A-Za-z0-9]+", real_key) is not None)
raise SystemExit(report(min_checks=37))
