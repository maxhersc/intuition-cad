"""git_bridge's three threads (GITHUB.md): the Project page's first screen is
local git, and it used to wait behind GitHub.

What is load-bearing:

  * A SLOW GITHUB ANSWER DOES NOT HOLD UP `status`. `design_pulls` made up to
    twenty requests one after another (about 12 s cold, measured) on the one
    queue the repository's own status and log used, so the page sat on its
    placeholder for all of it. Ops that only read GitHub run on their own
    thread now.
  * THE SIDEBAR'S PULL REQUESTS ARE ASKED FOR TOGETHER, and the answer is kept
    for a minute, so opening the page again does not ask GitHub again. A pull
    request opened, merged or closed from here forgets it.
  * A WRITE STILL RUNS ALONE: the ops that change the repository stay on
    `_jobs`, in order.
"""
import threading
import time

from _harness import check, report, section

import git_bridge  # noqa: E402
import git_repo  # noqa: E402
import github_api  # noqa: E402


class FakeBridge:
    worker = None

    def __init__(self):
        self.events = []
        self.cond = threading.Condition()

    def send(self, kind, **fields):
        with self.cond:
            self.events.append((kind, fields))
            self.cond.notify_all()

    def wait(self, op, timeout=5.0):
        end = time.monotonic() + timeout
        with self.cond:
            while True:
                for kind, f in self.events:
                    if kind == "git" and f.get("op") == op:
                        return f
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self.cond.wait(left)


# ═════════════════════════════════════════════════════════════════════════════
section("Reading GitHub is on a thread of its own")

check("the network reads are named", {"design_pulls", "pulls", "pull_detail", "issues",
                                      "issue_detail", "releases", "people", "me"} <= git_bridge.NETWORK_READS)
check("no write is among them", not (git_bridge.NETWORK_READS & {"commit", "push", "pull", "merge",
                                                                  "switch", "pull_create", "pull_merge"}))

release = threading.Event()
calls = {"pulls": 0, "files": 0}
active = {"now": 0, "most": 0}
lock = threading.Lock()


def fake_pulls(owner, repo, state="open"):
    calls["pulls"] += 1
    release.wait(5)  # a slow answer from the network
    return [{"number": n, "state": "open", "draft": False, "url": f"u{n}", "title": f"t{n}",
             "head_sha": f"s{n}"} for n in range(1, 7)]


def fake_files(owner, repo, number):
    with lock:
        calls["files"] += 1
        active["now"] += 1
        active["most"] = max(active["most"], active["now"])
    time.sleep(0.05)
    with lock:
        active["now"] -= 1
    return [{"path": f"Part{number}.athena"}]


real = (github_api.pulls, github_api.pull_files, git_repo.remote_url, git_repo.github_repo,
        git_repo.status, git_repo.draft_message, git_repo.folder)
github_api.pulls, github_api.pull_files = fake_pulls, fake_files
git_repo.remote_url = lambda p: "https://github.com/o/r.git"
git_repo.github_repo = lambda u: ("o", "r")
git_repo.status = lambda p: {"repo": True, "branch": "main"}
git_repo.draft_message = lambda p: "draft"
git_repo.folder = lambda p: p

try:
    bridge = FakeBridge()
    gb = git_bridge.GitBridge(bridge)
    gb.handle({"cmd": "git", "op": "design_pulls", "project": "/p"})
    time.sleep(0.2)  # the thread is now inside the slow call
    started = time.monotonic()
    gb.handle({"cmd": "git", "op": "status", "project": "/p"})
    status = bridge.wait("status", timeout=2)
    took = time.monotonic() - started
    check("status answers while GitHub is still thinking", status is not None and took < 1.0)
    check("and the slow call is still going", calls["pulls"] == 1 and bridge.wait("design_pulls", 0.1) is None)

    release.set()
    answer = bridge.wait("design_pulls")
    check("the sidebar's answer arrives", answer is not None and answer["ok"])
    check("every pull request's files were asked for", calls["files"] == 6)
    check("the files were asked for together, not one after another", active["most"] > 1)
    check("each design has its pull request",
          sorted(answer["data"]["designs"]) == [f"Part{n}.athena" for n in range(1, 7)])

    # ═════════════════════════════════════════════════════════════════════════
    section("The answer is kept for a minute")

    before = (calls["pulls"], calls["files"])
    bridge.events.clear()
    gb.handle({"cmd": "git", "op": "design_pulls", "project": "/p"})
    again = bridge.wait("design_pulls")
    check("asked again, GitHub is not", (calls["pulls"], calls["files"]) == before)
    check("the same answer comes back", again["data"] == answer["data"])

    gb._design_pulls[("o", "r")] = (time.monotonic() - git_bridge.DESIGN_PULLS_SECONDS - 1,
                                    gb._design_pulls[("o", "r")][1])
    bridge.events.clear()
    gb.handle({"cmd": "git", "op": "design_pulls", "project": "/p"})
    bridge.wait("design_pulls")
    check("after a minute it is asked again", calls["pulls"] == before[0] + 1)
    check("but only for pull requests it has not seen", calls["files"] == before[1])

    gb._gh({"op": "pull_merge", "project": "/p"})
    check("a pull request merged from here forgets it", ("o", "r") not in gb._design_pulls)
    gb._design_pulls[("o", "r")] = (time.monotonic(), {})
    gb._gh({"op": "pulls", "project": "/p"})
    check("reading pull requests does not", ("o", "r") in gb._design_pulls)
finally:
    (github_api.pulls, github_api.pull_files, git_repo.remote_url, git_repo.github_repo,
     git_repo.status, git_repo.draft_message, git_repo.folder) = real

raise SystemExit(report(min_checks=12))
