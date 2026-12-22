"""`use_photo` — a photo the research found, adopted as the reference photo.

`web_facts.fetch_reference_photo` is the one place an AGENT-named image URL
becomes a file the vision stages read, so the checks here are the refusals:
every one of them must leave the photo already attached exactly as it was.
They run against a real HTTP server on this machine (no network): the address
guard is switched off for the server's own host only, and a second block
leaves it ON to prove the same server is refused as a private address.

The lead's `use_photo` side went with the lead (PIPELINE_REMOVAL.md); the one
agent's `photo` tool is tested in `test_agent_tools.py`.
"""

import http.server
import io
import sys
import tempfile
import threading
from pathlib import Path

from _harness import check, report, section

import web_facts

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
    "/big.png": ("image/png", png() + b"\0" * (web_facts.REFERENCE_MAX_BYTES + 10)),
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

_real_check = web_facts._check_address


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
shot = web_facts.fetch_reference_photo(BASE + "/ok.png", dest)
check("a loopback server is refused as a private address (guard ON)",
      not shot.ok and "private address" in shot.error, shot.error)
check("  ...and the attached photo is untouched", untouched(dest))

web_facts._check_address = _allow_loopback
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
        shot = web_facts.fetch_reference_photo(url, dest)
        check(f"{label} is refused with a reason",
              not shot.ok and want in shot.error, shot.error)
        check(f"  ...and writes nothing ({label})", untouched(dest))

    check("the cap is about 5 MB", web_facts.REFERENCE_MAX_BYTES == 5_000_000)

    dest = fresh_dest("good.png")
    shot = web_facts.fetch_reference_photo(BASE + "/ok.png", dest)
    check("a real PNG is fetched and saved", shot.ok and Path(shot.path).exists(),
          shot.error)
    check("  ...as a PNG at the destination", Path(shot.path) == dest
          and dest.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n")
    check("  ...and it replaced the old file", dest.read_bytes() != SENTINEL)

    dest = fresh_dest("redir.png")
    shot = web_facts.fetch_reference_photo(BASE + "/to-ok", dest)
    check("a redirect to a public-looking image is followed",
          shot.ok and shot.url.endswith("/ok.png"), shot.error)

    dest = fresh_dest("jpg.png")
    shot = web_facts.fetch_reference_photo(BASE + "/ok.jpg", dest)
    check("a JPEG is accepted", shot.ok, shot.error)

    if Image is not None:
        dest = fresh_dest("huge.png")
        shot = web_facts.fetch_reference_photo(BASE + "/huge.png", dest)
        check("with Pillow an oversized photo is downscaled",
              shot.ok and max(shot.width, shot.height) == web_facts.IMAGE_MAX_EDGE,
              f"{shot.width}x{shot.height}")
        dest = fresh_dest("bad.png")
        shot = web_facts.fetch_reference_photo(BASE + "/bad.png", dest)
        check("with Pillow a PNG header over garbage fails to decode",
              not shot.ok and "could not decode" in shot.error, shot.error)
        check("  ...and writes nothing", untouched(dest))

    # No Pillow: block the import the way a machine without it would.
    saved = {k: v for k, v in sys.modules.items() if k.startswith("PIL")}
    for name in list(saved):
        sys.modules[name] = None
    try:
        dest = fresh_dest("nopil.png")
        shot = web_facts.fetch_reference_photo(BASE + "/ok.jpg", dest)
        check("without Pillow a JPEG is checked by its magic bytes and kept as is",
              shot.ok and shot.path.endswith(".jpg")
              and Path(shot.path).read_bytes()[:3] == b"\xff\xd8\xff", shot.error)
        shot = web_facts.fetch_reference_photo(BASE + "/ok.png", fresh_dest("nopil2.png"))
        check("  ...and a PNG as a PNG", shot.ok and shot.path.endswith(".png"),
              shot.error)
        dest = fresh_dest("nopil3.png")
        shot = web_facts.fetch_reference_photo(BASE + "/fake.png", dest)
        check("without Pillow, bad magic bytes behind an image content type are refused",
              not shot.ok and "not an image" in shot.error, shot.error)
        check("  ...and write nothing", untouched(dest))
    finally:
        sys.modules.update(saved)
finally:
    web_facts._check_address = _real_check

check("the guard is still written once (this adds no second address check)",
      Path(web_facts.__file__).read_text().count("_validate(url)") == 1)

server.shutdown()
# 19 checks of the lead's use_photo were deleted with the lead (PIPELINE_REMOVAL.md).
raise SystemExit(report(min_checks=31 if Image is not None else 28))
