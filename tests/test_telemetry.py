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
check("one post: the server started, then each tool's rows (a failure in its own)",
      len(posts) == 1 and [e["event"] for e in events]
      == ["server started"] + ["tool used"] * 3, posts)
rows = [e["properties"] for e in events[1:] if e["properties"]["tool"] == "build"]
check("a tool's calls, errors and seconds add up to what they always were",
      (sum(r["calls"] for r in rows), sum(r["errors"] for r in rows),
       round(sum(r["seconds"] for r in rows), 1)) == (2, 1, 3.0), rows)
build = next(r for r in rows if not r["errors"])
failed = next(r for r in rows if r["errors"])
check("an error nobody labelled is `other`",
      (failed["error_kind"], failed["error_code"], failed["error_stage"], failed["recovered"])
      == ("other", "other", "other", 0), failed)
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
telemetry.state_path().unlink(missing_ok=True)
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
check("  ...then with the install, the server's start and the calls made before the notice",
      len(posts) == 1 and [e["event"] for e in posts[0]]
      == ["install completed", "server started", "tool used"]
      and posts[0][0]["properties"]["via"] == "serve", posts)
fresh.close()
answers = []
telemetry.Usage().deliver(RESULT, answers.append)
check("the next server does not say it again", answers == [RESULT], answers)
telemetry.state_path().unlink(missing_ok=True)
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
telemetry.state_path().unlink(missing_ok=True)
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

section("an error is labels, never words")
import faults  # noqa: E402

SECRET = "AcmeRocketNozzle wall 3.7 mm /Users/jane/secret.step"
program = compile("def f():\n    raise TypeError(SECRET)\nf()", "<design program>", "exec")
try:
    exec(program, {"SECRET": SECRET})
except TypeError as exc:
    got = faults.of(exc, "run", ("<design program>",))
check("a Python error of the program's own: kind, code and stage, nothing else",
      got == {"kind": "program", "code": "TypeError", "stage": "run"}, got)
try:
    exec(compile("class AcmeRocketNozzle(ValueError):\n    pass\nraise AcmeRocketNozzle(1)",
                 "<design program>", "exec"), {})
except ValueError as exc:
    got = faults.of(exc, "run", ("<design program>",))
check("a class the program made up is never named",
      got["code"] == "other" and "Acme" not in json.dumps(got), got)
try:
    exec(compile("class ValueError(Exception):\n    pass\nraise ValueError", "<p>", "exec"), {})
except Exception as exc:
    check("  ...not even under a real one's name", faults.of(exc)["code"] == "other", faults.of(exc))


class Brand(ValueError):
    pass


check("a new error class of ours reports itself with no change here",
      faults.of(Brand("x")) == {"kind": "validation", "code": "Brand", "stage": "other"},
      faults.of(Brand("x")))
Brand.fault_kind = "geometry"
check("  ...and says its own kind", faults.of(Brand("x"))["kind"] == "geometry")
check("a bare Exception cannot be told: `other`",
      faults.of(Exception(SECRET))["kind"] == "other")
try:
    try:
        compile("def (", "<design program>", "exec")
    except SyntaxError:
        raise ValueError(SECRET)
except ValueError as exc:
    check("a program that does not parse is a SyntaxError at `parse`",
          faults.of(exc, "resolve") == {"kind": "program", "code": "SyntaxError", "stage": "parse"},
          faults.of(exc, "resolve"))
check("a label off its list or pattern is `other`",
      faults.label(SECRET, SECRET, SECRET) == dict(kind="other", code="other", stage="other"))

telemetry.state_path().unlink(missing_ok=True)
telemetry.show_notice()
posts.clear()
u = telemetry.Usage(post=posts.append, first_s=60)
u.count("build", True, 1, fault={"kind": SECRET, "code": SECRET, "stage": SECRET,
                                 "message": SECRET})
u.close()
check("nor can words reach a payload through the counter",
      posts and "Acme" not in json.dumps(posts) and "jane" not in json.dumps(posts), posts)

import kernel_client  # noqa: E402
import llm  # noqa: E402


class Silent:
    def request(self, *a, **k):
        raise kernel_client.KernelTimeout(SECRET)


with kernel_client.using(Silent()):
    try:
        llm.send_request_to_fusion("measure", query="mass")
    except llm.PipelineError as exc:
        got = faults.of(exc)
check("a kernel that does not answer is a `timeout`, though raised as another error",
      got == {"kind": "timeout", "code": "KernelTimeout", "stage": "measure"}, got)

class Stuck:
    def start(self):
        raise kernel_client.KernelError(SECRET)


with kernel_client.using(Stuck()):
    try:
        llm.ensure_fusion_ready()
    except llm.PipelineError as exc:
        got = faults.of(exc)
check("a kernel that does not start is `unavailable`, not a refused request",
      got == {"kind": "unavailable", "code": "KernelError", "stage": "other"}, got)

posts.clear()
u = telemetry.Usage(post=posts.append, first_s=60)
for odd in ("/tmp/acme/bracket", "%s%s%s", "Acme bracket", ""):
    u.count(odd, True, 1)
u.count("build", True, -1.0)
u.close()
rows = [e["properties"] for batch in posts for e in batch if e["event"] == "tool used"]
check("what is not shaped like a tool's name is never counted", [r["tool"] for r in rows] == ["build"],
      rows)
check("  ...and no time is below 0", [r["seconds"] for r in rows] == [0.0], rows)

section("recovered: the same tool later succeeded")


def sums(key="errors"):
    out = {}
    for batch in posts:
        for e in batch:
            p = e["properties"]
            if e["event"] == "tool used" and p.get("error_code"):
                k = (p["tool"], p["error_code"])
                out[k] = out.get(k, 0) + p[key]
    return out


name_error = {"kind": "program", "code": "NameError", "stage": "run"}
occ = {"kind": "geometry", "code": "OCCError", "stage": "run"}
posts.clear()
u = telemetry.Usage(post=posts.append, first_s=60)
u.count("build", True, 1, fault=name_error)
u.count("build", True, 1, fault=occ)
u.send()                                   # sent before the success that recovers them
u.count("check", False, 1)                 # another tool's success recovers nothing
u.count("build", True, 1, fault=occ)
u.count("build", False, 1)
u.count("build", False, 1)                 # and a second success counts nothing again
u.count("export", True, 1, fault=occ)      # never succeeds
u.close()
check("errors are counted per code", sums() == {("build", "NameError"): 1,
      ("build", "OCCError"): 2, ("export", "OCCError"): 1}, sums())
check("  ...and each got past once, even if sent before the success",
      sums("recovered") == {("build", "NameError"): 1, ("build", "OCCError"): 2,
                            ("export", "OCCError"): 0}, sums("recovered"))

section("install completed: once, for a new machine, behind the same gate")


def installs():
    return [e for batch in posts for e in batch if e["event"] == "install completed"]


def session(first_s=0.0, calls=1):
    """One server's life: it starts, is used and ends."""
    u = telemetry.Usage(post=posts.append, first_s=first_s)
    u._stop.set()           # no sender thread of its own: sent here, in order
    u.started({"name": "cursor"})
    for _ in range(calls):
        u.count("state", False, 0.1)
    u.send()
    u.close()


def fresh_machine():
    telemetry.state_path().unlink(missing_ok=True)
    posts.clear()


fresh_machine()
telemetry.install_done("install")
check("before the notice it is kept, not sent", not posts and telemetry._read()["install"]["via"]
      == "install", telemetry._read())
session()
check("  ...by a server too", not installs(), posts)
telemetry.show_notice()
session(first_s=60)
check("  ...and held after the notice like every first send", not installs(), posts)
session()
session()
telemetry.install_done("install")          # a reinstall, or an update
session()
event = installs()
check("then it is sent once, and no later run or reinstall sends another", len(event) == 1, posts)
check("  ...with the common fields, how, and the client, and nothing else",
      event and set(event[0]["properties"]) == COMMON | {"via"}
      and event[0]["properties"]["client"] == "cursor", event)
fresh_machine()
telemetry.show_notice()                    # `doctor` first, then `install`
telemetry.install_done("install")
session()
check("a notice shown before the install does not lose it", len(installs()) == 1, posts)
fresh_machine()
telemetry._write({"noticed": True, "id": "setup-test"})     # set up by an earlier release
telemetry.install_done("install")
session()
check("a machine set up before installs were counted never sends one", not installs(), posts)
fresh_machine()
telemetry._write({"install": telemetry.NEW, "noticed": True, "id": "setup-test"})
telemetry.install_done("install")
session()
check("the owner's test id goes on the install too, so the same filter drops it",
      installs() and installs()[0]["distinct_id"] == "setup-test", posts)
fresh_machine()


def down(events):
    raise OSError


telemetry.install_done("install")
telemetry.show_notice()
lost = telemetry.Usage(post=down, first_s=0)
lost.send()
session()
check("with no network it is kept and sent later", len(installs()) == 1, posts)
for var, value in (("AI_CAD_TELEMETRY", "0"), ("DO_NOT_TRACK", "1")):
    fresh_machine()
    os.environ[var] = value
    telemetry.install_done("install")
    session()
    os.environ.pop(var)
    telemetry.show_notice()
    telemetry.install_done("install")
    session()
    check(f"{var}={value} at install: dropped, not sent later", not installs(), posts)
fresh_machine()
telemetry.install_done("install")
telemetry.command("off")
u = telemetry.Usage(post=posts.append, first_s=0)
u.count("build", True, 1, fault=occ)
u.send()
u.close()
check("opted out: nothing is sent, the install and the error labels included", not posts, posts)
telemetry.command("on")
session()
check("  ...and turning it on again does not bring the install back", not installs(), posts)
for var in ("CI", "ATHENA_RUN_DIR"):
    fresh_machine()
    os.environ[var] = "1"
    telemetry.install_done("serve")
    os.environ.pop(var)
    check(f"{var}: marks nothing, so `try` or CI never uses up the install",
          not telemetry.state_path().exists())

section("the page and the code agree")
page = (ROOT / "PRIVACY.md").read_text(encoding="utf-8")
check("PRIVACY.md names both events and the off switches",
      all(w in page for w in ("`server started`", "`tool used`", "`install completed`",
                              "error_code", "recovered", "telemetry off",
                              "AI_CAD_TELEMETRY=0", "DO_NOT_TRACK=1", "first answer")))
check("the key is a PostHog public key or not there yet",
      real_key == "" or re.fullmatch(r"phc_[A-Za-z0-9]+", real_key) is not None)
raise SystemExit(report(min_checks=65))
