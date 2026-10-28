"""`use_photo` — a photo the research found, adopted as the reference photo.

`research.fetch_reference_photo` is the one place an AGENT-named image URL
becomes a file the vision stages read, so the checks here are the refusals:
every one of them must leave the photo already attached exactly as it was.
They run against a real HTTP server on this machine (no network): the address
guard is switched off for the server's own host only, and a second block
leaves it ON to prove the same server is refused as a private address.

The lead's side is driven through `pipeline.lead_turn` with a scripted lead:
the photo reaches the session, the same turn's run is handed it, a
`start_design` keeps it (a new design used to forget the session's photo), the
source is shown through an event, and a refusal changes nothing.
"""

import http.server
import io
import json
import sys
import tempfile
import threading
from pathlib import Path

from _harness import check, report, section

import llm
import pipeline
import research
import session as S

try:
    from PIL import Image
except ImportError:
    Image = None

TMP = Path(tempfile.mkdtemp(prefix="athena-refphoto-"))


def png(size=(400, 300)) -> bytes:
    if Image is None:       # a 1x1 PNG: enough for the magic-byte cases
        import base64
        return base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/"
            "iZk9HQAAAABJRU5ErkJggg==")
    buf = io.BytesIO()
    Image.new("RGB", size, (120, 140, 160)).save(buf, format="PNG")
    return buf.getvalue()


def jpeg() -> bytes:
    if Image is None:
        return b"\xff\xd8\xff\xe0" + b"\0" * 64
    buf = io.BytesIO()
    Image.new("RGB", (300, 200), (200, 50, 50)).save(buf, format="JPEG")
    return buf.getvalue()


ROUTES = {
    "/ok.png": ("image/png", png()),
    "/ok.jpg": ("image/jpeg", jpeg()),
    "/page": ("text/html", b"<html>hello</html>"),
    "/fake.png": ("image/png", b"this is not an image at all, honest"),
    "/bad.png": ("image/png", b"\x89PNG\r\n\x1a\n" + b"garbage" * 20),
    "/big.png": ("image/png", png() + b"\0" * (research.REFERENCE_MAX_BYTES + 10)),
    "/huge.png": ("image/png", png((4000, 3000)) if Image is not None else png()),
}


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):               # noqa: N802
        if self.path == "/to-private":
            self.send_response(302)
            self.send_header("Location", "http://10.0.0.5/ok.png")
            self.end_headers()
            return
        if self.path == "/to-ok":
            self.send_response(302)
            self.send_header("Location", "/ok.png")
            self.end_headers()
            return
        hit = ROUTES.get(self.path)
        if hit is None:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", hit[0])
        self.send_header("Content-Length", str(len(hit[1])))
        self.end_headers()
        self.wfile.write(hit[1])

    def log_message(self, *a):      # quiet
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{server.server_address[1]}"

_real_check = research._check_address


def _allow_loopback(host):
    if host == "127.0.0.1":
        return
    _real_check(host)


SENTINEL = b"the photo the user attached"


def fresh_dest(name="ref.png") -> Path:
    dest = TMP / name
    dest.write_bytes(SENTINEL)
    return dest


def untouched(dest: Path) -> bool:
    return dest.read_bytes() == SENTINEL and not list(TMP.glob(dest.name + "*.part")) \
        and not dest.with_name(dest.name + ".part").exists()


# ═══════════════════════════════════════════════════════════════════════════
section("fetch_reference_photo — the guards are the page fetcher's")
# ═══════════════════════════════════════════════════════════════════════════
dest = fresh_dest("loopback.png")
shot = research.fetch_reference_photo(BASE + "/ok.png", dest)
check("a loopback server is refused as a private address (guard ON)",
      not shot.ok and "private address" in shot.error, shot.error)
check("  ...and the attached photo is untouched", untouched(dest))

research._check_address = _allow_loopback
try:
    for label, url, want in (
            ("a file: URL", "file:///etc/passwd", "only http/https"),
            ("an ftp: URL", "ftp://example.com/a.png", "only http/https"),
            ("a URL with credentials", "http://u:p@127.0.0.1/a.png", "credentials"),
            ("a redirect onto a private address", BASE + "/to-private",
             "private address"),
            ("an HTML page", BASE + "/page", "not an image"),
            ("a missing image", BASE + "/nope.png", "404"),
            ("an image the server only claims to be", BASE + "/fake.png", "not an image"),
            ("an image past 5 MB", BASE + "/big.png", "larger than 5 MB")):
        dest = fresh_dest("refused.png")
        shot = research.fetch_reference_photo(url, dest)
        check(f"{label} is refused with a reason",
              not shot.ok and want in shot.error, shot.error)
        check(f"  ...and writes nothing ({label})", untouched(dest))

    check("the cap is about 5 MB", research.REFERENCE_MAX_BYTES == 5_000_000)

    dest = fresh_dest("good.png")
    shot = research.fetch_reference_photo(BASE + "/ok.png", dest)
    check("a real PNG is fetched and saved", shot.ok and Path(shot.path).exists(),
          shot.error)
    check("  ...as a PNG at the destination", Path(shot.path) == dest
          and dest.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n")
    check("  ...and it replaced the old file", dest.read_bytes() != SENTINEL)

    dest = fresh_dest("redir.png")
    shot = research.fetch_reference_photo(BASE + "/to-ok", dest)
    check("a redirect to a public-looking image is followed",
          shot.ok and shot.url.endswith("/ok.png"), shot.error)

    dest = fresh_dest("jpg.png")
    shot = research.fetch_reference_photo(BASE + "/ok.jpg", dest)
    check("a JPEG is accepted", shot.ok, shot.error)

    if Image is not None:
        dest = fresh_dest("huge.png")
        shot = research.fetch_reference_photo(BASE + "/huge.png", dest)
        check("with Pillow an oversized photo is downscaled",
              shot.ok and max(shot.width, shot.height) == research.IMAGE_MAX_EDGE,
              f"{shot.width}x{shot.height}")
        dest = fresh_dest("bad.png")
        shot = research.fetch_reference_photo(BASE + "/bad.png", dest)
        check("with Pillow a PNG header over garbage fails to decode",
              not shot.ok and "could not decode" in shot.error, shot.error)
        check("  ...and writes nothing", untouched(dest))

    # No Pillow: block the import the way a machine without it would.
    saved = {k: v for k, v in sys.modules.items() if k.startswith("PIL")}
    for name in list(saved):
        sys.modules[name] = None
    try:
        dest = fresh_dest("nopil.png")
        shot = research.fetch_reference_photo(BASE + "/ok.jpg", dest)
        check("without Pillow a JPEG is checked by its magic bytes and kept as is",
              shot.ok and shot.path.endswith(".jpg")
              and Path(shot.path).read_bytes()[:3] == b"\xff\xd8\xff", shot.error)
        shot = research.fetch_reference_photo(BASE + "/ok.png", fresh_dest("nopil2.png"))
        check("  ...and a PNG as a PNG", shot.ok and shot.path.endswith(".png"),
              shot.error)
        dest = fresh_dest("nopil3.png")
        shot = research.fetch_reference_photo(BASE + "/fake.png", dest)
        check("without Pillow, bad magic bytes behind an image content type are refused",
              not shot.ok and "not an image" in shot.error, shot.error)
        check("  ...and write nothing", untouched(dest))
    finally:
        sys.modules.update(saved)
finally:
    research._check_address = _real_check

check("the guard is still written once (this adds no second address check)",
      Path(research.__file__).read_text().count("_validate(url)") == 1)

# ═══════════════════════════════════════════════════════════════════════════
section("the lead's use_photo")
# ═══════════════════════════════════════════════════════════════════════════
llm.REFERENCE_PATH = TMP / "reference_photo.png"
EVENTS: list[dict] = []
pipeline.emit = lambda kind, **kw: EVENTS.append({"kind": kind, **kw})
pipeline._save_between_runs = lambda sess: None
research._check_address = _allow_loopback

LEAD: list = []
PROMPTS: list[str] = []
RUNS: list[dict] = []


def fake_decision(agent, prompt, image_path=None, status=None):
    if agent != "leadAgent":
        raise SystemExit(f"unexpected agent {agent}")
    PROMPTS.append(prompt)
    if not LEAD:
        raise SystemExit("the scripted lead ran out of answers")
    return pipeline.parse_agent_output(json.dumps(LEAD.pop(0)), agent)


def fake_run_pipeline(brief, reference_image=None, session=None):
    RUNS.append({"brief": brief, "image": reference_image,
                 "researched": (session.photo_is_researched if session else None)})
    return "built"


pipeline.get_agent_decision = fake_decision
REAL_RUN_PIPELINE = pipeline.run_pipeline
pipeline.run_pipeline = fake_run_pipeline
pipeline.sync_session = lambda sess: None
pipeline._heal_recipe_labels = lambda sess: None


def T(tool, **kw):
    return {"thought": "t", "tool": tool, **kw}


def fresh_session(sid):
    return pipeline.get_session(sid)


# Registered tool: the spec, the cheap list and the prompt agree (test_contracts
# checks the general rule; these pin this tool).
check("use_photo is a leadAgent tool that takes a url",
      pipeline.AGENT_TOOL_SPECS["leadAgent"].get("use_photo") == {"url": str})
check("  ...and a cheap tool, so it chains before the turn's run",
      "use_photo" in pipeline.LEAD_CHEAP_TOOLS)
import agents.leadAgent as lead_prompt  # noqa: E402
check("  ...and the lead's prompt describes it",
      '"tool": "use_photo"' in lead_prompt.INSTRUCTIONS)

sess = fresh_session("photo-1")
LEAD[:] = [T("use_photo", url=BASE + "/ok.png"), T("chat", message="done")]
PROMPTS.clear(); EVENTS.clear()
res = pipeline.lead_turn("make it look like that lamp", [], sess)
check("the turn ends in the chat that followed", res.kind == "chat")
check("the session holds the photo, at the /image path",
      sess.reference_image == str(llm.REFERENCE_PATH)
      and Path(sess.reference_image).exists(), str(sess.reference_image))
check("  ...flagged as researched, kind photo",
      sess.photo_is_researched is True and sess.image_kind == "photo")
check("the source URL is shown through an event",
      any(e["kind"] == "note" and BASE + "/ok.png" in e.get("text", "") for e in EVENTS),
      str(EVENTS))
check("the source URL is recorded beside the file",
      (TMP / "reference_photo.png.source").read_text().strip() == BASE + "/ok.png")
check("the lead is told what happened, in the next call",
      "using " + BASE + "/ok.png" in PROMPTS[1], PROMPTS[1][-300:])
check("the next call's design block says a reference photo is attached",
      "has attached a reference photo" in PROMPTS[1]
      and "has attached a reference photo" not in PROMPTS[0])

# The same turn's run gets it — and a new design keeps it.
sess = fresh_session("photo-2")
LEAD[:] = [T("use_photo", url=BASE + "/ok.png"),
           T("start_design", brief="a lamp like the one in the photo")]
RUNS.clear()
pipeline.lead_turn("a lamp like that", [], sess)
check("start_design in the same turn is handed the photo",
      len(RUNS) == 1 and RUNS[0]["image"] == Path(llm.REFERENCE_PATH), str(RUNS))
ctx = pipeline._context_from_session(sess, "x", Path(sess.reference_image))
check("a run from the session knows the photo is a found one",
      ctx.photo_is_researched is True and "research stage" in pipeline._photo_origin(ctx))
ctx2 = pipeline._context_from_session(sess, "x", TMP / "something-else.png")
check("a different photo the user attaches is not called researched",
      ctx2.photo_is_researched is False)

# The real run_pipeline: its context for a new design, stopped before any stage.
class _Stop(Exception):
    pass


CAPTURED: list = []


def capture_run(brief, reference_image, session=None, ctx=None, **kw):
    CAPTURED.append(ctx)
    raise _Stop


_real_metered = pipeline._metered_run
pipeline._metered_run = capture_run
photo_path = Path(sess.reference_image)
try:
    REAL_RUN_PIPELINE("a lamp", photo_path, session=sess)
except _Stop:
    pass
finally:
    pipeline._metered_run = _real_metered
check("a NEW design started with the found photo still calls it a found photo",
      len(CAPTURED) == 1 and CAPTURED[0].photo_is_researched is True
      and CAPTURED[0].reference_image == photo_path)

# Refusals change nothing and say why in one line.
sess = fresh_session("photo-3")
sess.reference_image = str(TMP / "users.png")
(TMP / "users.png").write_bytes(SENTINEL)
sess.photo_is_researched = False
before = dict(sess.__dict__)
LEAD[:] = [T("use_photo", url=BASE + "/page"), T("chat", message="sorry")]
PROMPTS.clear(); EVENTS.clear()
pipeline.lead_turn("use that page's picture", [], sess)
check("a refused photo comes back to the lead as one line",
      "REFUSED: not an image" in PROMPTS[1], PROMPTS[1][-300:])
check("  ...and the session is unchanged", sess.__dict__ == before)
check("  ...and no event announces a photo",
      not any("reference photo" in e.get("text", "") for e in EVENTS))
check("  ...and the user's own photo file is untouched",
      (TMP / "users.png").read_bytes() == SENTINEL)

research._check_address = _real_check
sess = fresh_session("photo-4")
LEAD[:] = [T("use_photo", url=BASE + "/ok.png"), T("chat", message="ok")]
PROMPTS.clear()
pipeline.lead_turn("x", [], sess)
check("with the address guard on, the lead cannot adopt a local server's image",
      "REFUSED: " in PROMPTS[1] and "private address" in PROMPTS[1]
      and sess.reference_image is None, PROMPTS[1][-200:])

server.shutdown()
raise SystemExit(report(min_checks=50 if Image is not None else 47))
