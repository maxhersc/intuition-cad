"""tools/make_appcast.py — the feed installed copies of the app read to learn of an update.

Sparkle compares the feed's build number to the app's, downloads the enclosure,
and refuses it unless the EdDSA signature is right. So what has to be true of
the file this writes is small and exact:

  * the item's build number is the one Sparkle compares, and is the integer
    given, so a release that forgets to raise it is caught at the script;
  * the enclosure has the https address, the signature and the byte length,
    all taken from what `sign_update` printed rather than typed;
  * the feed is well-formed XML whatever the release notes contain (`<`, `&`);
  * it refuses, with a sentence, everything that would publish a feed that
    cannot work: an http address, a build like "3.1", no signature, length 0.

Parsed back with a real XML parser, not matched as text.
"""

import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

from _harness import ROOT, check, report, section

import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location("make_appcast", ROOT / "tools" / "make_appcast.py")
mk = importlib.util.module_from_spec(_spec)
sys.modules["make_appcast"] = mk     # dataclass-free, but keeps tracebacks readable
_spec.loader.exec_module(mk)

NS = {"sparkle": mk.SPARKLE}
SIG = "dGVzdC1zaWduYXR1cmUtMDEyMzQ1Njc4OTAxMjM0NTY3ODkwMTIzNDU2Nzg5MDEyMzQ1Njc4OTAxMjM0NTY3OA=="
OUT = f'sparkle:edSignature="{SIG}" length="865000000"'
URL = "https://github.com/someone/releases/releases/download/v0.3/Intuition-CAD.dmg"
WHEN = datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc)


def feed(**over):
    args = dict(version="0.3", build_number="3", url=URL, signature=SIG, length=865000000, date=WHEN)
    args.update(over)
    return ET.fromstring(mk.build(**args))


section("what sign_update printed")
check("the signature and length are read from it", mk.parse_sign_update(OUT) == (SIG, 865000000))
check("with a trailing newline too", mk.parse_sign_update(OUT + "\n") == (SIG, 865000000))
for bad in ("", "Error: no key", 'sparkle:edSignature="" length="5"', 'length="5"'):
    try:
        mk.parse_sign_update(bad)
        check(f"{bad!r} is refused", False)
    except mk.AppcastError:
        check(f"{bad!r} is refused", True)

section("the feed")
root = feed()
item = root.find("channel/item")
check("it is an RSS 2.0 feed with one item", root.tag == "rss" and root.get("version") == "2.0"
      and len(root.findall("channel/item")) == 1)
check("the build number is what Sparkle compares",
      item.find("sparkle:version", NS).text == "3")
check("the version is what a person sees", item.find("sparkle:shortVersionString", NS).text == "0.3")
check("the title names the version", item.find("title").text == "Version 0.3")
check("the oldest Mac it is offered to", item.find("sparkle:minimumSystemVersion", NS).text == "26.0")
check("the date is RFC 822", item.find("pubDate").text == "Tue, 24 Nov 2026 12:00:00 +0000",
      item.find("pubDate").text)
enc = item.find("enclosure")
check("the enclosure is the https address", enc.get("url") == URL)
check("with the signature", enc.get(f"{{{mk.SPARKLE}}}edSignature") == SIG)
check("and the length in bytes", enc.get("length") == "865000000")

section("release notes")
check("no notes, no description", feed().find("channel/item/description") is None)
notes = feed(notes="Fixes <b>one</b> & more.\n\nSecond paragraph.").find("channel/item/description").text
check("notes are escaped and become paragraphs",
      notes == "<p>Fixes &lt;b&gt;one&lt;/b&gt; &amp; more.</p><p>Second paragraph.</p>", notes)

section("refusals")
cases = {
    "an http address": dict(url="http://example.com/a.dmg"),
    "a build that is not a whole number": dict(build_number="3.1"),
    "an empty build": dict(build_number=""),
    "a version with letters": dict(version="v0.3"),
    "no signature": dict(signature=""),
    "a signature that is not base64": dict(signature="not base64!"),
    "a zero length": dict(length=0),
    "a minimum macOS that is not a number": dict(min_macos="Tahoe"),
}
for label, over in cases.items():
    try:
        feed(**over)
        check(f"{label} is refused", False)
    except mk.AppcastError as exc:
        check(f"{label} is refused, with a sentence", len(str(exc)) > 15, str(exc))

section("the command")
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "appcast.xml"
    run = subprocess.run([sys.executable, str(ROOT / "tools" / "make_appcast.py"),
                          "--version", "0.3", "--build", "3", "--url", URL,
                          "--sign-update-output", OUT, "--out", str(out)],
                         capture_output=True, text=True)
    check("it writes the file", run.returncode == 0 and out.is_file(), run.stderr)
    parsed = ET.parse(out).getroot()
    check("that parses and holds the signature",
          parsed.find("channel/item/enclosure").get(f"{{{mk.SPARKLE}}}edSignature") == SIG)
    check("it is declared UTF-8", out.read_bytes().startswith(b'<?xml version="1.0" encoding="utf-8"?>'))
    bad = subprocess.run([sys.executable, str(ROOT / "tools" / "make_appcast.py"),
                          "--version", "0.3", "--build", "x", "--url", URL,
                          "--sign-update-output", OUT, "--out", str(Path(tmp) / "no.xml")],
                         capture_output=True, text=True)
    check("a bad input exits 1 with the reason and writes nothing",
          bad.returncode == 1 and "build number" in bad.stderr and not (Path(tmp) / "no.xml").exists(),
          bad.stderr)

raise SystemExit(report(min_checks=29))
