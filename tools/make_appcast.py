#!/usr/bin/env python3
"""Write the appcast.xml that tells installed copies of the app a new version exists.

    python3 tools/make_appcast.py --version 0.3 --build 3 \\
        --url https://github.com/OWNER/REPO/releases/download/v0.3/Intuition-CAD.dmg \\
        --sign-update-output 'sparkle:edSignature="..." length="865000000"' \\
        --out build/upload/appcast.xml

`gui/make-release.sh` calls this with the output of Sparkle's `sign_update`,
which prints `sparkle:edSignature="<base64>" length="<bytes>"` for the file it
signed. The feed holds ONE item, the newest: an installed app only needs to know
whether something newer than itself exists. Upload it to the release as
`appcast.xml`; the app looks it up at `.../releases/latest/download/appcast.xml`.

Refuses what would publish a feed that cannot work: an address that is not
https, a build number that is not a whole number (Sparkle compares it), no
signature, a length that is not positive. Standard library only, so it runs on
the Python bundled in the app as well as anywhere else.
"""

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import format_datetime

SPARKLE = "http://www.andymatuschak.org/xml-namespaces/sparkle"
DC = "http://purl.org/dc/elements/1.1/"
ET.register_namespace("sparkle", SPARKLE)
ET.register_namespace("dc", DC)

#: What `sign_update` prints.
_SIGNED = re.compile(r'sparkle:edSignature="(?P<sig>[A-Za-z0-9+/]+={0,2})"\s+length="(?P<len>\d+)"')
_BASE64 = re.compile(r"^[A-Za-z0-9+/]+={0,2}$")


class AppcastError(ValueError):
    """The inputs cannot make a working feed; the message says which."""


def parse_sign_update(output: str) -> tuple[str, int]:
    """(signature, length) from `sign_update`'s output."""
    found = _SIGNED.search(output or "")
    if not found:
        raise AppcastError("sign_update's output has no sparkle:edSignature and length: "
                           f"{(output or '').strip()[:120]!r}")
    return found["sig"], int(found["len"])


def build(*, version: str, build_number: str, url: str, signature: str, length: int,
          min_macos: str = "26.0", notes: str = "", title: str = "Intuition CAD",
          date: datetime | None = None) -> bytes:
    """The appcast, as UTF-8 XML bytes."""
    if not re.fullmatch(r"[0-9]+(\.[0-9]+)*", version or ""):
        raise AppcastError(f"version {version!r} is not like 0.3 or 1.2.0")
    if not re.fullmatch(r"[0-9]+", str(build_number or "")):
        raise AppcastError(f"build number {build_number!r} must be a whole number: Sparkle "
                           "compares it to decide what is newer")
    if not (url or "").startswith("https://"):
        raise AppcastError(f"the download address must start with https://, not {url!r}")
    if not signature or not _BASE64.match(signature):
        raise AppcastError("the update has no valid EdDSA signature")
    if not isinstance(length, int) or length <= 0:
        raise AppcastError(f"the update's length must be a positive number of bytes, not {length!r}")
    if not re.fullmatch(r"[0-9]+(\.[0-9]+)*", min_macos or ""):
        raise AppcastError(f"minimum macOS {min_macos!r} is not like 26.0")

    when = date or datetime.now(timezone.utc)
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = title
    item = ET.SubElement(channel, "item")
    ET.SubElement(item, "title").text = f"Version {version}"
    ET.SubElement(item, "pubDate").text = format_datetime(when.astimezone(timezone.utc))
    ET.SubElement(item, f"{{{SPARKLE}}}version").text = str(build_number)
    ET.SubElement(item, f"{{{SPARKLE}}}shortVersionString").text = version
    ET.SubElement(item, f"{{{SPARKLE}}}minimumSystemVersion").text = min_macos
    if notes.strip():
        # Plain text, escaped by the XML writer; Sparkle shows it as the notes.
        paragraphs = "".join(f"<p>{_html(p)}</p>" for p in notes.strip().split("\n\n"))
        ET.SubElement(item, "description").text = paragraphs
    ET.SubElement(item, "enclosure", {
        "url": url,
        f"{{{SPARKLE}}}edSignature": signature,
        "length": str(length),
        "type": "application/octet-stream",
    })
    ET.indent(rss, space="  ")
    return b'<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(rss, encoding="utf-8") + b"\n"


def _html(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace("\n", "<br/>"))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--version", required=True, help="what a person sees, e.g. 0.3")
    ap.add_argument("--build", required=True, help="the build number; must go up every release")
    ap.add_argument("--url", required=True, help="where this release's disk image will be (https)")
    ap.add_argument("--sign-update-output", required=True,
                    help="what Sparkle's sign_update printed for that disk image")
    ap.add_argument("--min-macos", default="26.0")
    ap.add_argument("--notes", default="", help="release notes, plain text")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    try:
        signature, length = parse_sign_update(args.sign_update_output)
        data = build(version=args.version, build_number=args.build, url=args.url,
                     signature=signature, length=length, min_macos=args.min_macos,
                     notes=args.notes)
    except AppcastError as exc:
        print(f"make_appcast: {exc}", file=sys.stderr)
        return 1
    with open(args.out, "wb") as handle:
        handle.write(data)
    print(f"wrote {args.out}: version {args.version} (build {args.build}), {length} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
