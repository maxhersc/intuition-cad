"""The design page's server and its HTML, with no CAD kernel (`design_page.py`).

What the tests exist to keep true: another web site cannot reach it (the token,
the Host and the Origin are each enough to refuse), an error is an answer and
never a dead page, one server is found and reused per project, and it stops by
itself. The kernel's side is `test_kernel_design_page`.
"""
import json
import os
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="athena-page-test-"))
os.environ["AI_CAD_RUNTIME_DIR"] = str(TMP / "runtime")
os.environ["AI_CAD_LOG_DIR"] = str(TMP / "logs")

from _harness import check, report, section  # noqa: E402

import design_page  # noqa: E402


class Fake:
    def __init__(self):
        self.asked = []

    def listing(self, design=""):
        return {"project": "p", "designs": ["parts/a.py"]}

    def run(self, design):
        self.asked.append(design)
        raise ValueError("the part is upside down")

    def pose(self, design, pose, shapes):
        return {"ok": True, "pose": pose, "shapes": shapes}


def ask(url, data=None, **headers):
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=5) as got:
            return got.status, got.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def started(server):
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    return server


section("Who may ask")
fake = Fake()
server = started(design_page.Server(fake))
base = f"http://127.0.0.1:{server.server_port}/"
check("it listens on this machine only", server.server_address[0] == "127.0.0.1")
check("the page's own address answers", ask(server.url + "api/ping")[0] == 200)
check("without the token nothing does",
      [ask(base + p)[0] for p in ("", "api/ping", "x/api/ping", server.token[:-1] + "/api/ping")] == [404] * 4)
check("a name that leads here from elsewhere is refused (DNS rebinding)",
      ask(server.url + "api/ping", Host="evil.example")[0] == 404)
check("another site's page is refused, and so is a file's",
      [ask(server.url + "api/run", b"{}", Origin=o)[0] for o in ("https://evil.example", "null")] == [404, 404]
      and fake.asked == [])
check("the page's own origin is let in",
      ask(server.url + "api/pose", b'{"pose": {"j": 3}, "shapes": true}', Origin=base.rstrip("/"))[1]
      == b'{"ok": true, "pose": {"j": 3}, "shapes": true}')

section("An error is an answer")
code, body = ask(server.url + "api/run", b'{"design": "parts/a.py"}')
check("what went wrong is said in words", code == 200 and json.loads(body)
      == {"ok": False, "text": "ValueError: the part is upside down"}, body)
check("a body that is not an object is refused", ask(server.url + "api/run", b"[1]")[0] == 400)
check("an unknown question is not found", ask(server.url + "api/nope")[0] == 404)

section("The page")
code, body = ask(server.url + "?design=parts%2Fa.py")
text = body.decode()
check("it is one document with every placeholder filled", code == 200 and text.startswith("<!DOCTYPE html>")
      and not [p for p in ("__TITLE__", "__STYLE__", "__APP__", "__DATA__") if p in text]
      and "WebGLRenderer" in text)
check("it loads nothing from anywhere", "src=" not in text.split("<script>")[0] and "@import" not in text
      and "<link" not in text)
mean = design_page.page({"design": "</script><script>alert(1)", "bodies": []})
check("a design's name is never markup", mean.count("</script>") == 3 and "<script>alert(1)" not in mean,
      mean.count("</script>"))

section("One server for a project, and none when nobody uses it")
project = TMP / "project"
project.mkdir()
check("none runs yet", design_page.running(project) is None)
note = design_page._note(project)
note.parent.mkdir(parents=True, exist_ok=True)
note.write_text(json.dumps({"url": server.url, "pid": os.getpid(), "version": design_page._version()}))
check("a running one is found and used again", design_page.ensure(project) == server.url)
check("the link names the design", design_page.link(project, "parts/a b.py") == server.url + "?design=parts/a%20b.py")
note.write_text(json.dumps({"url": server.url, "pid": os.getpid(), "version": "0.0.1-older"}))
check("an older release's is told to stop", design_page.running(project) is None)
time.sleep(0.3)
done = started(design_page.Server(Fake()))
done.stop_when_idle(0.2)
check("it answers while it is used", ask(done.url + "api/ping")[0] == 200)
time.sleep(0.8)
try:
    ask(done.url + "api/ping", None)
    stopped = False
except (urllib.error.URLError, OSError):
    stopped = True
check("it stops when nobody has asked anything for a while", stopped)

section("Shown in a conversation (MCP Apps)")
talk = started(design_page.Server(Fake()))
note.write_text(json.dumps({"url": talk.url, "pid": os.getpid(), "version": design_page._version()}))
check("the client's question reaches the project's page server",
      json.loads(design_page.relay(project, "designs", {"design": "a"}))["designs"] == ["parts/a.py"])
check("only the page's own questions are passed on",
      not json.loads(design_page.relay(project, "quit", {}))["ok"] and ask(talk.url + "api/ping")[0] == 200)
design_page.PART_CHARS, was = 20, design_page.PART_CHARS
whole = design_page.relay(project, "pose", {"pose": {"Swing": 3}})
name, got, left = json.loads(whole)["parts"], "", 1
while left:
    part = json.loads(design_page.relay(project, "part", {"id": name}))
    got, left = got + part["part"], part["left"]
design_page.PART_CHARS = was
check("a long answer comes in parts that join to the whole", json.loads(got)["pose"] == {"Swing": 3}, got)
check("  ...and is then forgotten", not json.loads(design_page.relay(project, "part", {"id": name}))["ok"])

section("Whether there is code to run")
file = project / "one.py"
check("a file that is not there has none", design_page.has_code(file) is False)
told = {}
for text in ("", "# only a note\n", '"""A part, to come."""\npass\n', "add_body('A', Part.makeBox(1, 1, 1))\n", "P = {\n"):
    file.write_text(text)
    told[text] = design_page.has_code(file)
check("nor has an empty one, or one of comments; a line of code, or a broken one, is code",
      list(told.values()) == [False, False, False, True, True], told)

section("A joint's axis")
check("a name or a direction is a direction",
      [design_page._axis(v) for v in ("z", "-x", [0, 0, 2], "sideways", [0, 0, 0])]
      == [[0, 0, 1], [-1, 0, 0], [0, 0, 2], None, None])

raise SystemExit(report(min_checks=25))
