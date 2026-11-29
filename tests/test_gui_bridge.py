"""gui_bridge.py — the Mac app's JSON Lines protocol, driven as a real process.

The app and the bridge never share a process, so the only honest test is the
one the app performs: start `python gui_bridge.py`, write commands to its
stdin, read events off its stdout. Everything here goes through `--demo`'s
scripted run (`tui.run_demo`), which needs no NVIDIA key and no Fusion, and
takes the same `pipeline.ask_user` path a real clarifying question does.

What is load-bearing:

  * STDOUT CARRIES NOTHING BUT JSON. One stray line from `llm.console` or a
    print anywhere in the pipeline would break the app's reader, and that is
    the failure the bridge's first few lines exist to prevent — so it is
    driven directly: a module that prints after importing the bridge must
    still leave stdout clean.
  * A clarifying question BLOCKS until the app answers, and the answer
    reaches the run.
  * STOP ends a run from anywhere, including while it waits on a question —
    the case where the worker is not at a pipeline checkpoint at all.
  * ONE RUN AT A TIME. Fusion has one active document, so a second input while
    a run holds it must be refused, never queued.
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


# ─────────────────────────────────────────────────────────────────────────────
section("stdout is the protocol, and a print anywhere cannot reach it")

probe = subprocess.run(
    [sys.executable, "-c",
     "import sys; sys.path.insert(0, %r)\n"
     "import gui_bridge, llm\n"
     "print('stray print')\n"
     "llm.console.print('stray rich output')\n"
     "import os; os.system('echo stray subprocess output')\n"
     "gui_bridge.Bridge().send('probe', ok=True)\n" % str(ROOT)],
    cwd=str(ROOT), capture_output=True, text=True, timeout=120)
out_lines = [line for line in probe.stdout.splitlines() if line.strip()]
check("the probe process ran", probe.returncode == 0,
      probe.stderr[-400:] if probe.returncode else "")
check("stdout holds exactly the one protocol line", len(out_lines) == 1, out_lines)
check("and that line is the event that was sent",
      bool(out_lines) and json.loads(out_lines[0]).get("kind") == "probe")
check("a plain print went to stderr instead", "stray print" in probe.stderr)
check("rich console output went to stderr instead", "stray rich output" in probe.stderr)
check("a subprocess's output went to stderr instead",
      "stray subprocess output" in probe.stderr)

# ─────────────────────────────────────────────────────────────────────────────
section("hello answers with the app's status and the run history")

s = Session()
s.send({"cmd": "hello"})
ready = s.wait_for("ready", timeout=60)
check("ready arrives", ready is not None)
ready = ready or {}
check("it carries the protocol version", ready.get("version") == 1)
check("it names the folder the pipeline runs from", ready.get("root") == str(ROOT))
check("it says whether a usable API key is set", isinstance(ready.get("key_ok"), bool))
check("it carries no Fusion add-in status: Fusion was removed",
      "fusion" not in ready, sorted(ready))
provider = ready.get("provider") or {}
check("it names the active model provider", provider.get("name") in {"anthropic", "cloud"})
cad = ready.get("cad") or {}
check("it names the CAD a run builds in, and says whether Intuition CAD's own "
      "kernel is on this machine",
      cad.get("backend") == "kernel"
      and isinstance(cad.get("kernel_found"), bool), cad)
check("with no kernel it says where to put one; with one, where it is",
      bool(cad.get("hint")) != bool(cad.get("kernel")), cad)
rows = cad.get("choices") or []
check("it names the picker's one row: Intuition CAD's own CAD",
      [r.get("id") for r in rows] == ["kernel"]
      and all(isinstance(r.get("title"), str) and r["title"] for r in rows), rows)
check("  available only when it is on this machine",
      rows and rows[0].get("available") is cad.get("kernel_found"), rows)
ledger_ev = s.wait_for("ledger", timeout=30)
check("the ledger follows", ledger_ev is not None)
check("with a list of rows", isinstance((ledger_ev or {}).get("rows"), list))

if provider.get("name") == "anthropic":
    efforts = provider.get("efforts") or []
    check("the Claude provider says which models the switcher offers, from the table",
          [e.get("effort") for e in efforts] == ["low", "medium", "high"]
          and all(str(e.get("model", "")).startswith("claude-") for e in efforts), efforts)
    check("and which is on", provider.get("effort") in ("low", "medium", "high"), provider)
    other = "high" if provider.get("effort") != "high" else "low"
    s.send({"cmd": "set", "effort": other})
    changed = s.wait_for("provider", timeout=30)
    check("choosing a level answers with the new provider",
          (changed or {}).get("provider", {}).get("effort") == other, changed)
    check("the model moved with it",
          (changed or {}).get("provider", {}).get("model")
          == next((e["model"] for e in efforts if e["effort"] == other), None)
          or (changed or {}).get("provider", {}).get("pinned"), changed)
    s.send({"cmd": "set", "effort": "ludicrous"})
    refused = s.wait_for("notice", timeout=30)
    check("a level that does not exist is a notice, and the model is unchanged",
          refused is not None and "ludicrous" in refused.get("text", ""), refused)

s.send({"cmd": "no_such_command"})
check("an unknown command is answered, not ignored",
      s.wait_for("notice", timeout=10) is not None)
s.proc.stdin.write("this is not json\n")
s.proc.stdin.flush()
check("a line that is not JSON is answered too",
      s.wait_for("notice", timeout=10) is not None)

# ─────────────────────────────────────────────────────────────────────────────
section("a demo run: a question blocks until answered, and the run finishes")

s.send({"cmd": "input", "session": "s1", "text": "a bracket", "demo": True,
        "history": []})
check("the run is announced", s.wait_for("run_state", timeout=10,
                                         state="running", session="s1") is not None)
before_pause = s.collect_until("pause", timeout=30)
pause = before_pause[-1] if before_pause else {}
check("the question arrives", pause.get("kind") == "pause")
check("stamped with the session asking it", pause.get("session") == "s1")
stages = [e for e in before_pause if e.get("kind") == "stage"]
check("the turn's stage arrived before it (a one-agent turn has one)",
      len(stages) >= 1, [e.get("label") for e in stages])
check("each stage carries its display name",
      all(e.get("display") for e in stages))
check("using the TUI's names ('Working on the part' is shown as 'Build')",
      any(e.get("display") == "Build" for e in stages))
waiting = [e for e in before_pause
           if e.get("kind") == "run_state" and e.get("state") == "waiting"]
check("the app is told the run is waiting on it", len(waiting) == 1)

time.sleep(1.0)
check("nothing moves while the question is open",
      s.events.empty(), "events arrived before the answer")
s.send({"cmd": "answer", "text": "M4 at 30 mm"})
answered = s.wait_for("pause_answered", timeout=10)
check("the answer reaches the run", (answered or {}).get("answer") == "M4 at 30 mm")

rest = s.collect_until("run_state", timeout=90, state="idle")
kinds = [e.get("kind") for e in rest]
check("the run finishes", "finished" in kinds, kinds[-6:])
check("and nothing failed", "failed" not in kinds)
check("the thought after the answer quotes it",
      any(e.get("kind") == "thought" and "M4 at 30 mm" in e.get("text", "")
          for e in rest))
check("the stage label reaches the app with its display name, not as a raw label",
      any(e.get("kind") == "stage" and e.get("label") == "Working on the part"
          and e.get("display") == "Build" for e in rest + before_pause))
states = [e for e in rest if e.get("kind") == "state"]
check("state events carry the feature delta",
      states and all("added" in e and "removed" in e for e in states))
check("the demo's rollback reaches the app as a removal",
      any(e.get("removed", 0) > 0 for e in states))
check("state events drop the full Fusion state (the app shows a summary)",
      all("state" not in e and "state_text" not in e for e in states))
check("render events carry the image paths",
      all("path" in e and "sheet" in e for e in rest if e.get("kind") == "render"))
finished = next((e for e in rest if e.get("kind") == "finished"), {})
check("finished hands the conversation history back",
      isinstance(finished.get("history"), list))

# ─────────────────────────────────────────────────────────────────────────────
section("one run at a time, and stop ends a run")

s.send({"cmd": "input", "session": "s2", "text": "a second bracket", "demo": True})
check("a second run starts", s.wait_for("run_state", timeout=10,
                                        state="running", session="s2") is not None)
s.send({"cmd": "input", "session": "s3", "text": "a third", "demo": True})
refused = s.wait_for("notice", timeout=10)
check("a run started while another holds Fusion is refused",
      refused is not None and "Another design is running" in refused.get("text", ""))
s.send({"cmd": "pause"})
check("pause is acknowledged", s.wait_for("run_state", timeout=10,
                                          state="paused") is not None)
s.send({"cmd": "resume"})
check("resume is acknowledged", s.wait_for("run_state", timeout=10,
                                           state="running") is not None)
s.send({"cmd": "stop"})
stopped = s.wait_for("failed", timeout=30, session="s2")
check("stop ends the run", stopped is not None)
check("as a cancellation, not an error", (stopped or {}).get("cancelled") is True)
check("and the bridge goes idle", s.wait_for("run_state", timeout=10,
                                              state="idle", session="s2") is not None)

s.send({"cmd": "input", "session": "s4", "text": "a bracket", "demo": True})
check("a run waiting on a question...",
      s.wait_for("pause", timeout=30, session="s4") is not None)
s.send({"cmd": "stop"})
stopped = s.wait_for("failed", timeout=30, session="s4")
check("...is stopped too, though it sits at no pipeline checkpoint",
      stopped is not None and stopped.get("cancelled") is True)

s.send({"cmd": "stop"})
idle_notice = s.wait_for("notice", timeout=10)
check("stop with nothing running says so",
      idle_notice is not None and "Nothing is running" in idle_notice.get("text", ""))

s.send({"cmd": "backend", "which": "plasticine"})
refused = s.wait_for("cad", timeout=10)
check("a CAD it has never heard of is answered as refused, naming the one still in use",
      refused is not None and refused.get("ok") is False
      and refused.get("backend") == "kernel", refused)
answer = s.wait_for("notice", timeout=10)
check("  and the reason is put in front of the user",
      answer is not None and "Unknown CAD" in answer.get("text", ""))
check("  and the status follows, so the picker is put back",
      s.wait_for("ready", timeout=30) is not None)
s.send({"cmd": "backend", "which": "fusion"})
gone = s.wait_for("cad", timeout=10)
check("asking for Fusion is answered as refused, the kernel still in use",
      gone is not None and gone.get("ok") is False
      and gone.get("backend") == "kernel", gone)
said = s.wait_for("notice", timeout=10)
check("  and the user is told Fusion was removed and how to take a part there",
      said is not None and "Fusion was removed" in said.get("text", "")
      and "STEP" in said.get("text", ""), said)
back = s.wait_for("ready", timeout=30)
check("  and with the status again",
      (back or {}).get("cad", {}).get("backend") == "kernel", back)

s.close()
not_json = [line for line in s.lines if not line.strip().startswith("{")]
check("every stdout line of the whole session was JSON", not not_json, not_json[:3])
check("the bridge exits when the app closes its stdin", s.proc.returncode is not None)

# ─────────────────────────────────────────────────────────────────────────────
section("on Intuition CAD's own kernel the app is sent the part to draw")

import kernel_client  # noqa: E402

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed: the mesh half is not driven")
    raise SystemExit(report(min_checks=55))

DRAW = (
    "import json, os, sys\n"
    "os.environ['AI_CAD_BACKEND'] = 'kernel'\n"
    "import gui_bridge, llm, kernel_client\n"
    "b = gui_bridge.Bridge()\n"
    "b.session = 'k1'\n"
    "llm.ensure_fusion_ready()\n"
    "llm.send_request_to_fusion('new_document')\n"
    "b.sink({'kind': 'state', 'state': llm.get_fusion_state()})\n"
    "llm.run_script_in_fusion(\"add_body('Cyl', Part.makeCylinder(10, 20))\")\n"
    "b.sink({'kind': 'state', 'state': llm.get_fusion_state()})\n"
    "kernel_client.stop_shared()\n")
mesh_file = ROOT / "latest_mesh.json"
done = subprocess.run([sys.executable, "-c", DRAW], cwd=str(ROOT),
                      capture_output=True, text=True, timeout=300)
events = [json.loads(line) for line in done.stdout.splitlines()
          if line.strip().startswith("{")]
kinds = [e["kind"] for e in events]
check("every state is followed by a mesh",
      kinds == ["state", "mesh", "state", "mesh"],
      (kinds, done.stderr[-400:]))
meshes = [e for e in events if e["kind"] == "mesh"]
check("an empty design is sent as an empty mesh, so the app can clear",
      bool(meshes) and meshes[0]["bodies"] == 0, meshes[:1])
last = meshes[-1] if meshes else {}
check("the mesh event names the session, the file and a rising version",
      last.get("session") == "k1" and last.get("path") == str(mesh_file)
      and [m["version"] for m in meshes] == [1, 2] and last.get("bodies") == 1,
      last)
drawn = json.loads(mesh_file.read_text()) if mesh_file.exists() else {}
solid = (drawn.get("bodies") or [{}])[0]
check("the file holds the body as triangles, with a colour to draw it in",
      solid.get("name") == "Cyl" and len(solid.get("triangles", [])) > 30
      and len(solid.get("colour", [])) == 3, list(solid)[:8])
check("the file was moved into place whole: no half-written copy is left",
      not (ROOT / "latest_mesh.writing.json").exists())
check("and stdout carried nothing but the events",
      all(line.strip().startswith("{") for line in done.stdout.splitlines()
          if line.strip()), done.stdout[:200])
mesh_file.unlink(missing_ok=True)

raise SystemExit(report(min_checks=67))
