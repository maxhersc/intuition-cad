"""Anonymous usage counts (`telemetry.py`): what is in them, and when none is sent.

The promise to the person is PRIVACY.md: this pins the exact fields, so a new
one cannot be sent without this file and that page changing. No network: `post`
is a list. The real installed server is driven in `test_packaging`.
"""
import os
import re
import tempfile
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

section("the page and the code agree")
page = (ROOT / "PRIVACY.md").read_text(encoding="utf-8")
check("PRIVACY.md names both events and the off switches",
      all(w in page for w in ("`server started`", "`tool used`", "telemetry off",
                              "AI_CAD_TELEMETRY=0", "DO_NOT_TRACK=1")))
check("the key is a PostHog public key or not there yet",
      real_key == "" or re.fullmatch(r"phc_[A-Za-z0-9]+", real_key) is not None)
raise SystemExit(report(min_checks=22))
