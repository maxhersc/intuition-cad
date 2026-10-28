"""The edit protocol, driven as the app drives it: a real bridge process.

FRONTIER.md 6.10 step 1. `--demo`'s scripted run ends with an `edit` event (a
hole made wider and a fillet added, with the part measured before and after)
and writes that edit into the design's session, so the app's Accept and Reject
reach the real `pipeline.decide_edit`. A demo edit has no part behind it, so
deciding replays nothing; what is checked here is the PROTOCOL: the diff the app
is sent, what each command answers, that a decision is recorded once, and that
a refusal is an answer and not silence. The replay itself is `test_edit_decisions`.
"""

import json
import os
import queue
import subprocess
import sys
import threading
import time

from _harness import ROOT, check, report, section

BRIDGE = ROOT / "gui_bridge.py"


class Session:
    """One bridge process, with its stdout read on a thread into a queue."""

    def __init__(self) -> None:
        env = dict(os.environ, PYTHONUNBUFFERED="1")
        self.proc = subprocess.Popen(
            [sys.executable, str(BRIDGE)], cwd=str(ROOT), env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, bufsize=1)
        self.lines: list[str] = []
        self.events: queue.Queue = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._drain_stderr, daemon=True).start()
        self.send({"cmd": "set", "keep_awake": False})

    def _read(self) -> None:
        for line in self.proc.stdout:
            self.lines.append(line)
            try:
                self.events.put(json.loads(line))
            except ValueError:
                self.events.put({"kind": "__not_json__", "line": line})

    def _drain_stderr(self) -> None:
        for _ in self.proc.stderr:
            pass

    def send(self, cmd: dict) -> None:
        self.proc.stdin.write(json.dumps(cmd) + "\n")
        self.proc.stdin.flush()

    def wait_for(self, kind: str, timeout: float = 60.0, **match) -> dict | None:
        """The next event of *kind* whose fields match, or None on timeout."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                ev = self.events.get(timeout=max(0.05, deadline - time.monotonic()))
            except queue.Empty:
                return None
            if ev.get("kind") == kind and all(ev.get(k) == v for k, v in match.items()):
                return ev
        return None

    def collect_until(self, kind: str, timeout: float = 60.0, **match) -> list[dict]:
        seen: list[dict] = []
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                ev = self.events.get(timeout=max(0.05, deadline - time.monotonic()))
            except queue.Empty:
                break
            seen.append(ev)
            if ev.get("kind") == kind and all(ev.get(k) == v for k, v in match.items()):
                break
        return seen

    def close(self) -> None:
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def demo(s, session):
    s.send({"cmd": "input", "session": session, "text": "a bracket", "demo": True, "history": []})
    s.wait_for("pause", timeout=60)
    s.send({"cmd": "answer", "text": "M4"})
    events = s.collect_until("run_state", timeout=90, state="idle", session=session)
    return events


section("a demo run ends with the edit it made, as a diff")
s = Session()
events = demo(s, "e1")
edits = [e for e in events if e.get("kind") == "edit"]
check("exactly one `edit` event arrives", len(edits) == 1, [e.get("kind") for e in events][-6:])
edit = (edits or [{}])[0].get("edit") or {}
check("stamped with the session", (edits or [{}])[0].get("session") == "e1")
check("it is pending, and can be put back", edit.get("status") == "pending"
      and edit.get("restorable") is True and edit.get("id") == "e1", edit)
diff = edit.get("diff") or {}
check("the diff names a changed and an added action",
      [a.get("change") for a in diff.get("actions") or []] == ["changed", "added"], diff.get("actions"))
check("with the line a person reads", "dia_mm 4 → 5" in ((diff.get("actions") or [{}])[0].get("line", "")))
check("and the measured size and volume before and after",
      (diff.get("measured") or {}).get("volume_cm3") == {"before": 12.4, "after": 11.9}, diff.get("measured"))
check("the snapshot the replay needs never reaches the app",
      "before" not in edit and "before" not in ((edits or [{}])[0].get("edits") or [{}])[0])
check("the edit arrives before the run is done",
      [e["kind"] for e in events].index("edit") < [e["kind"] for e in events].index("pipeline_done"))

section("reject: answered, recorded once, and the history says so")
s.send({"cmd": "edit_decision", "session": "e1", "edit": "e1", "decision": "reject"})
got = s.collect_until("run_state", timeout=30, state="idle")
decided = next((e for e in got if e.get("kind") == "edit_decided"), None)
check("the answer says it worked", (decided or {}).get("ok") is True
      and "Rejected" in (decided or {}).get("message", ""), decided)
hist = next((e for e in got if e.get("kind") == "edit_history"), None)
check("the history now says rejected", [e.get("status") for e in (hist or {}).get("edits") or []]
      == ["rejected"], hist)
check("the bridge is idle again, having been busy", any(
    e.get("kind") == "run_state" and e.get("state") == "running" for e in got))
s.send({"cmd": "edit_decision", "session": "e1", "edit": "e1", "decision": "reject"})
again = s.wait_for("edit_decided", timeout=30)
s.collect_until("run_state", timeout=10, state="idle")
check("rejecting twice is refused with a reason", (again or {}).get("ok") is False
      and (again or {}).get("message"), again)
s.send({"cmd": "edit_decision", "session": "e1", "edit": "e9", "decision": "accept"})
missing = s.wait_for("edit_decided", timeout=30)
s.collect_until("run_state", timeout=10, state="idle")
check("an edit that is not there is refused, naming it", (missing or {}).get("ok") is False
      and "e9" in (missing or {}).get("message", ""), missing)
s.send({"cmd": "edit_decision", "session": "e1"})
check("a decision with no edit is a notice, not a hang", s.wait_for("notice", timeout=10) is not None)

section("accept, and asking for the history")
events = demo(s, "e2")
s.send({"cmd": "edit_decision", "session": "e2", "edit": "e1", "decision": "accept"})
got = s.collect_until("run_state", timeout=30, state="idle")
decided = next((e for e in got if e.get("kind") == "edit_decided"), None)
check("accepting is answered", (decided or {}).get("ok") is True, decided)
s.send({"cmd": "edit_history", "session": "e2"})
hist = s.wait_for("edit_history", timeout=10, session="e2")
check("the history is the edit, accepted", [e.get("status") for e in (hist or {}).get("edits") or []]
      == ["accepted"], hist)
s.send({"cmd": "edit_history", "session": "e1"})
other = s.wait_for("edit_history", timeout=10, session="e1")
check("  (the first design still says rejected)", [e.get("status") for e in (other or {}).get("edits") or []]
      == ["rejected"], other)

section("a hand edit (hand_edit.py): answered, and a part that is not there is words")
s.send({"cmd": "hand_edit", "kind": "move"})
check("a hand edit with no session is a notice, not a hang", s.wait_for("notice", timeout=10) is not None)
s.send({"cmd": "hand_edit", "session": "e2", "kind": "move", "body": "Plate", "dx": 5})
got = s.collect_until("run_state", timeout=30, state="idle")
edited = next((e for e in got if e.get("kind") == "hand_edited"), None)
check("a demo design has no built part behind it: answered ok false, with the reason",
      (edited or {}).get("ok") is False and "no built part" in (edited or {}).get("message", "")
      and edited.get("edit_kind") == "move" and edited.get("session") == "e2", edited)
check("  ...the bridge was busy, and is idle again", any(
    e.get("kind") == "run_state" and e.get("state") == "running" for e in got))
s.send({"cmd": "edit_history", "session": "e2"})
hist = s.wait_for("edit_history", timeout=10, session="e2")
check("  ...and the edit history is unchanged", [e.get("status") for e in (hist or {}).get("edits") or []]
      == ["accepted"], hist)
s.close()

raise SystemExit(report(min_checks=21))
