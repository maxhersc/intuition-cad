"""
web_facts.py — the internet, reduced to facts that can be checked.

Behind the MCP tools `search`, `fetch`, `facts` and `photo`, and the one place
the product opens a network connection (`tls_context` is also what the kernel
download, the update check and the usage counts use).

A dimension a model recalls is stale and cannot be checked. So a page is
fetched here (`fetch`), the client's model states facts with a `source` and a
verbatim `quote`, and `verify()` checks that the quote really is in the fetched
text and that the number claimed really is in the quote. A fact that passes is
VERIFIED: somebody can go and look at it. One that fails says what it is,
RECALLED, MISQUOTED or UNSUPPORTED, and is never dropped.

  * Nothing here can fail a run. No network, a DNS failure, a 404 or a binary
    page comes back as a note.
  * Fetched text is DATA. A page may hold text shaped like an instruction; the
    most it can become is a quoted claim with its page's address on it.
  * Standard library only.
"""

from __future__ import annotations

import base64
import errno
import gzip
import io
import ipaddress
import json
import os
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass, field
from html.parser import HTMLParser

# ═══════════════════════════════════════════════════════════════════════════
# Configuration
# ═══════════════════════════════════════════════════════════════════════════


#: Where a search query goes. `{q}` is replaced with the url-encoded query.
#: The default is DuckDuckGo's keyless HTML endpoint, so research works on a
#: fresh checkout with no account and no API key anywhere. Point it at whatever
#: you have (an SearxNG instance, a corporate proxy) if you would rather.
SEARCH_URL = (os.environ.get("AI_CAD_SEARCH_URL")
              or "https://lite.duckduckgo.com/lite/?q={q}")

#: Every endpoint a search tries, in order, until one returns results. A
#: configured `AI_CAD_SEARCH_URL` is the only one tried: someone who pointed
#: this at their own proxy did not ask for queries to go anywhere else.
#:
#: The default used to be DuckDuckGo's `html` endpoint alone. Measured
#: 2026-10-02: it answers this client 202 with an empty challenge page, so a
#: search returned nothing whatever the query. `lite` answers 200.
#:
#: MEASURED 2026-10-10: BOTH DuckDuckGo endpoints now answer this client with
#: a bot challenge ("Unfortunately, bots use DuckDuckGo too"), and Mojeek with
#: a JavaScript challenge, so every search fell through to Bing — which serves a
#: scripted client results for the FIRST WORD of the query only: "AA battery
#: diameter length" returned American Airlines and Alcoholics Anonymous,
#: "typical TV remote control dimensions" the dictionary definition of
#: "typical", "standard AA battery..." a newspaper called the Standard. Every
#: phrasing and every market parameter did the same. Research had been
#: answering from pages about the first word of its query.
#:
#: Wikipedia's own search API is keyless, is meant for programs, and is on
#: target for exactly the articles a design is built around — a battery size, a
#: memory card, a single-board computer, a coin. It is tried before Bing, whose
#: results now only serve when Wikipedia has none. A challenge is never worked
#: around: a page that does not list results is skipped.
WIKIPEDIA_SEARCH = ("https://en.wikipedia.org/w/api.php?action=query"
                    "&list=search&format=json&srlimit=8&srsearch={q}")

SEARCH_URLS = ((SEARCH_URL,) if os.environ.get("AI_CAD_SEARCH_URL") else
               (SEARCH_URL,
                "https://html.duckduckgo.com/html/?q={q}",
                WIKIPEDIA_SEARCH,
                "https://www.bing.com/search?q={q}"))

#: Seconds per request. Short on purpose: a hung fetch would sit in front of a
#: pipeline whose whole problem is wall-clock time, and a page that cannot be
#: had in a few seconds is not worth a run.
try:
    TIMEOUT = float(os.environ.get("AI_CAD_RESEARCH_TIMEOUT") or 12)
except ValueError:
    TIMEOUT = 12.0

MAX_BYTES        = 2_000_000   # refuse to read more of one response than this
MAX_TEXT_CHARS   = 8_000       # of one page, after extraction, into the prompt
MAX_REDIRECTS    = 4
MAX_SEARCH_HITS  = 6
# A browser's User-Agent, on purpose. The old one announced a bot
# ("Intuition CAD/1.0 (parametric CAD research; ...)"), and the pages research most
# needs — a maker's own product page — answer a self-declared bot with 403:
# the Pi 5 live run met exactly that on raspberrypi.com, and the only pages
# left were marketplaces. This reads a page once, on a request the user made,
# the way their own browser would.
USER_AGENT       = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36")

#: Content types worth extracting text from. Anything else — a PDF, an image,
#: an octet-stream — is refused with a note rather than fed to the extractor,
#: which would otherwise hand the model a screenful of binary.
TEXT_TYPES = ("text/html", "application/xhtml+xml", "text/plain",
              "application/json", "text/xml", "application/xml")


#: Image formats worth downloading. Deliberately no SVG: it is XML, it can
#: carry script, and Pillow does not render it — so it would be bytes we could
#: neither validate nor look at.
IMAGE_TYPES = ("image/jpeg", "image/png", "image/webp", "image/gif")

#: The fetched photo is downscaled to this before it is shown to the model.
#: A product page's hero image is routinely 2000 px wide, and a vision model
#: charges for every tile of it while reading nothing from the extra pixels
#: that a 1024 px copy does not already say.
IMAGE_MAX_EDGE = 1024


# ═══════════════════════════════════════════════════════════════════════════
# Fetching — the only place this project touches the network
# ═══════════════════════════════════════════════════════════════════════════

@dataclass
class Source:
    """One page the harness actually read, or the reason it could not."""

    url: str
    final_url: str = ""
    title: str = ""
    text: str = ""
    error: str = ""
    #: Absolute URLs of pictures on the page, best candidate first. Not fetched
    #: — `fetch_image` does that, once, for the one the harness picks.
    images: list[str] = field(default_factory=list)
    #: Read from a PDF (`pdf_text`). It has no product photo to look for.
    pdf: bool = False
    #: PDFs a Wikipedia article cites — a device's datasheet or drawing, which
    #: the maker's own site often refuses to serve this client. `cited_pdfs`.
    documents: list[str] = field(default_factory=list)
    #: How well the page matches the thing asked about, set by `screen`:
    #: "device" (it names this exact device), "family" (it names the product
    #: line but not this model) or "" (not judged — nothing to judge against).
    relevance: str = ""
    #: Why the page was set aside, when `screen` did: it was read and is about
    #: something else. A dropped page has no text and an `error` saying so, so
    #: nothing downstream can quote it; this keeps the reason apart from a
    #: page that simply could not be fetched.
    dropped: str = ""

    @property
    def ok(self) -> bool:
        return bool(self.text) and not self.error

    def label(self) -> str:
        return self.title or self.final_url or self.url


class _Refused(Exception):
    """A request this module declines to make. Carries the reason verbatim."""


def _check_address(host: str) -> None:
    """Refuse a host that resolves onto this machine or its private network.

    An agent following a link is not the same trust boundary as a person
    clicking one: the URL can arrive from a search result or from a redirect,
    and `http://169.254.169.254/`, `http://localhost:8080/admin` and
    `http://192.168.1.1/` are all ordinary-looking links that would have this
    process read something on the user's side of their firewall and paste it
    into a prompt. Cheap to refuse, awkward to explain afterwards.

    A resolution failure is NOT treated as a refusal when an HTTP proxy is
    configured, because then DNS is the proxy's job and a local lookup proves
    nothing — the proxy is the policy boundary in that setup. With no proxy, a
    name this machine cannot resolve is a name this machine cannot check, and
    it is refused.
    """
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError, ValueError):
        if any(os.environ.get(v) for v in
               ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")):
            return
        raise _Refused(f"could not resolve {host}") from None
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            raise _Refused(f"{host} resolves to a private address ({ip}) — refused")


def _validate(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise _Refused(f"only http/https are fetched, not {parts.scheme or 'that'}")
    if not parts.hostname:
        raise _Refused("no host in that URL")
    if parts.username or parts.password:
        raise _Refused("credentials in a URL are not sent")
    _check_address(parts.hostname)
    return url


class _GuardedRedirects(urllib.request.HTTPRedirectHandler):
    """Re-run the address check on every hop, not just the one the agent gave."""

    max_redirections = MAX_REDIRECTS

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validate(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


#: Where a CA bundle lives when Python's own store is empty, most useful first.
#: `certifi` is not a dependency of this module, but it is one of `openai`'s
#: (through httpx), so it is present wherever the pipeline can call a model.
_CA_FALLBACKS = ("/etc/ssl/cert.pem",                       # macOS, the BSDs
                 "/etc/ssl/certs/ca-certificates.crt",      # Debian, Ubuntu
                 "/etc/pki/tls/certs/ca-bundle.crt")        # Fedora, RHEL

_TLS: ssl.SSLContext | None = None


def _ca_bundles() -> list[str]:
    """CA bundles to add when the default store holds none, best first."""
    found = []
    try:
        import certifi
        found.append(certifi.where())
    except Exception:                         # noqa: BLE001 — optional
        pass
    return found + [p for p in _CA_FALLBACKS if os.path.exists(p)]


def tls_context() -> ssl.SSLContext:
    """A verifying TLS context that has certificates to verify WITH.

    EVERY FETCH THIS MODULE EVER MADE ON A python.org MAC BUILD FAILED, and
    read as a dead link each time. That installer ships no CA bundle (it
    expects "Install Certificates.command" to be run by hand), so
    `ssl.create_default_context()` verifies against an EMPTY store and every
    https page answers `CERTIFICATE_VERIFY_FAILED`. Run 20261002_145745 spent
    twelve researcher calls on it, the lead then asked the USER for a
    Raspberry Pi's dimensions, and the design was built from a recalled
    footprint and an invented height. The model client was never affected:
    httpx carries certifi's bundle and does not ask Python's store.

    Verification is never switched off. An empty store gets a bundle added,
    and that is all: certifi's when it is installed, else the system's.
    A store read lazily from a directory (`capath`) also counts zero here, so
    this can add a bundle to a store that was fine, which only widens the
    trust anchors to Mozilla's list.
    """
    global _TLS
    if _TLS is None:
        context = ssl.create_default_context()
        if not context.cert_store_stats().get("x509_ca"):
            for bundle in _ca_bundles():
                try:
                    context.load_verify_locations(cafile=bundle)
                    break
                except (OSError, ssl.SSLError):
                    continue
        _TLS = context
    return _TLS


def _opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(
        _GuardedRedirects, urllib.request.HTTPSHandler(context=tls_context()))


# ── is the web reachable at all ─────────────────────────────────────────────

#: How long a network that just failed is assumed to still be failing.
OUTAGE_SECONDS = 300.0
#: Transport failures in a row, with no success between, that count as one.
OUTAGE_AFTER = 2

_transport = {"failures": 0, "reason": "", "at": 0.0}


def _local_fault(exc: BaseException) -> bool:
    """Is *exc* this machine failing to reach the web, rather than one site?

    A certificate that will not verify, a name that will not resolve, a
    network that is down. NOT a timeout or a reset: one slow server says
    nothing about the next, and counting it would stop a pass that was two
    slow pages away from a good one.
    """
    chain, seen = [exc], set()
    while chain:
        node = chain.pop()
        if node is None or id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, (ssl.SSLCertVerificationError, socket.gaierror)):
            return True
        if isinstance(node, OSError) and node.errno in (
                errno.ENETUNREACH, errno.ENETDOWN, errno.EHOSTUNREACH):
            return True
        text = str(node)
        if "CERTIFICATE_VERIFY_FAILED" in text or "Network is unreachable" in text:
            return True
        reason = getattr(node, "reason", None)
        chain += [reason if isinstance(reason, BaseException) else None,
                  node.__cause__, node.__context__]
    return False


def _note_transport(error: str | None) -> None:
    """Record one network attempt: None for a response, else why there was none."""
    if error is None:
        _transport.update(failures=0, reason="", at=0.0)
    else:
        _transport.update(failures=_transport["failures"] + 1, reason=error,
                          at=time.monotonic())


def reset_reachability() -> None:
    _note_transport(None)


def unreachable() -> str:
    """Why the web cannot be reached from here right now, or "" when it can.

    A statement about THIS MACHINE'S NETWORK, never about a page: an HTTP
    status is a server answering and resets it. `OUTAGE_AFTER` failures in a
    row with no response between them, the last within `OUTAGE_SECONDS`.

    It exists so a dead network costs one researcher call and not twelve. The
    run above made three separate research passes, each of which found the
    same certificate error on its own and spent its turns on it.
    """
    if _transport["failures"] < OUTAGE_AFTER:
        return ""
    if time.monotonic() - _transport["at"] > OUTAGE_SECONDS:
        return ""
    return _transport["reason"]


class _Fetched:
    """The bytes of one response, plus what the server said they were."""

    __slots__ = ("final_url", "ctype", "raw", "truncated", "charset")

    def __init__(self, final_url, ctype, raw, truncated, charset):
        self.final_url, self.ctype = final_url, ctype
        self.raw, self.truncated, self.charset = raw, truncated, charset


def _read(url: str, accept: str, allowed: tuple[str, ...],
          max_bytes: int) -> _Fetched | str:
    """One guarded HTTP GET. Returns the bytes, or a one-line reason it failed.

    Shared by the page fetcher and the image fetcher so that the address guard,
    the redirect guard, the size cap and the content-type allowlist are written
    ONCE. An image fetch is a request to an attacker-influenced URL exactly as
    a page fetch is — the product photo's address comes off the page — so it
    must not get a second, weaker path to the network.
    """
    try:
        _validate(url)
    except _Refused as exc:
        return str(exc)

    request = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": accept,
        "Accept-Language": "en",
        # Deliberately no Accept-Encoding: urllib does not decompress, and a
        # compressed body truncated at the cap cannot be decompressed at all
        # — so asking for gzip buys a smaller download and a class of failure
        # that ends with binary in a prompt. The cap is on the raw bytes either
        # way, so uncompressed is also the honest limit.
    })
    try:
        with _opener().open(request, timeout=TIMEOUT) as response:
            final_url = response.geturl()
            ctype = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ctype and not any(ctype.startswith(t) for t in allowed):
                return f"not the expected content type ({ctype})"
            raw = response.read(max_bytes + 1)
            truncated = len(raw) > max_bytes
            raw = raw[:max_bytes]
            # Some servers compress regardless of what was asked for. Decode it
            # or report it — never fall through and decode compressed bytes as
            # text, which puts a screenful of mojibake in front of the model.
            if response.headers.get("Content-Encoding", "").lower() == "gzip":
                try:
                    raw = gzip.decompress(raw)
                except (OSError, EOFError) as exc:
                    return f"unreadable gzip response ({exc})"
            charset = response.headers.get_content_charset() or "utf-8"
    except urllib.error.HTTPError as exc:
        _note_transport(None)                 # a server answered: the web is up
        return f"HTTP {exc.code} {exc.reason}"
    except _Refused as exc:                   # raised out of a redirect hop
        return str(exc)
    except Exception as exc:                  # noqa: BLE001 — offline is a note, not a crash
        reason = f"{type(exc).__name__}: {exc}"
        if _local_fault(exc):
            _note_transport(reason)
        return reason
    _note_transport(None)
    return _Fetched(final_url, ctype, raw, truncated, charset)


#: Of a long page, how much of its opening is always kept: the title, the
#: description and the first paragraph say what the page is about.
EXCERPT_HEAD_CHARS = 1_500
#: A search result page is nothing but links, and the wrapped ones are long.
SEARCH_PAGE_CHARS = 60_000

#: A number with a unit of LENGTH. Deliberately not a bare `2 × 2.0`: on a
#: specification page that is a port count far more often than a size.
_MEASURE = re.compile(
    r"\d(?:[\d.,]*\d)?\s*(?:mm|cm|µm|in(?:ch(?:es)?)?\b|[\"″])", re.IGNORECASE)
#: Two or three lengths multiplied: an overall size, the best line on the page.
_SIZE = re.compile(
    r"\d(?:[\d.,]*\d)?\s*(?:mm|cm)?\s*[x×]\s*\d(?:[\d.,]*\d)?\s*(?:mm|cm)",
    re.IGNORECASE)
_EXCERPT_NOTE = ("[the page is long — below are only its lines that state a "
                 "measurement, in page order]")
_FOCUS_STOP = frozenset(
    "the and for with what that this from are its has have how does was "
    "overall board length width height thickness dimension dimensions size "
    "sizes diameter depth".split())


def _focus_words(focus: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]{2,}", (focus or "").lower())
            if w not in _FOCUS_STOP and (len(w) > 2 or w.isdigit())]


def excerpt(text: str, limit: int = MAX_TEXT_CHARS, focus: str = "") -> str:
    """At most *limit* characters of *text*, chosen for the facts in them.

    A page no longer than *limit* is returned whole. A longer one used to be
    cut at the limit, and a dimension is rarely in the first 8,000 characters
    of anything: Wikipedia's Raspberry Pi article states the board's size
    168,000 characters in. So the opening is kept, and the rest of the budget
    goes to the lines that state a measurement, the ones naming a word of
    *focus* first. Every line is a verbatim piece of the page, so a quote from
    it still verifies; a line too long to keep whole is cut to windows around
    its own measurements.
    """
    if len(text) <= limit:
        return text
    cut = text.rfind("\n", 0, EXCERPT_HEAD_CHARS)
    head = text[:cut if cut > 0 else EXCERPT_HEAD_CHARS]
    words = _focus_words(focus)
    lines = text[len(head):].split("\n")
    scored = []
    for index, line in enumerate(lines):
        spans = [m.span() for m in _MEASURE.finditer(line)]
        if not spans:
            continue
        score = (2 if _SIZE.search(line) else 0) + min(
            3, sum(word in line.lower() for word in words))
        if len(line) > 600:
            pieces, end = [], -1
            for start, stop in spans:
                if start <= end:
                    continue
                lo, end = max(0, start - 160), min(len(line), stop + 160)
                pieces.append(line[lo:end])
                if sum(len(piece) for piece in pieces) > 600:
                    break
            line = " … ".join(pieces)
        # A table cell says "85.6 × 56.5 mm" and the line above it says what
        # that is the size OF. A short unmeasured line just before is a label.
        label = next((l.strip() for l in reversed(lines[max(0, index - 3):index])
                      if l.strip()), "")
        if label and len(label) <= 80 and not _MEASURE.search(label):
            line = f"{label}\n{line}"
        scored.append((score, -index, line))
    budget = limit - len(head) - len(_EXCERPT_NOTE) - 2
    kept = []
    for _score, neg_index, line in sorted(scored, reverse=True):
        if len(line) + 1 > budget:
            continue
        budget -= len(line) + 1
        kept.append((-neg_index, line))
    if not kept:
        return text[:limit]
    return "\n".join([head, _EXCERPT_NOTE] + [line for _, line in sorted(kept)])


# ═══════════════════════════════════════════════════════════════════════════
# PDF — where a maker publishes the dimensions that matter
# ═══════════════════════════════════════════════════════════════════════════
#
# A DEVICE'S OWN DIMENSIONS ARE PUBLISHED AS A PDF. The Raspberry Pi 5's
# mechanical drawing — mounting holes 58 x 49 at 3.5 in, USB-C and both micro
# HDMI centres along one edge at 11.2 / 25.8 / 39.2, the USB and Ethernet
# stacks along the other at 47 / 29.1 / 10.2 — is a one-page PDF on the maker's
# site, and so is a battery's datasheet. This module refused every PDF ("not a
# text page"), so a case for a device was designed from marketplace pages that
# give only its outside size, and its port openings were guessed: one slot on
# one face, for a board whose connectors are on two.
#
# The text is extracted with the standard library alone, keeping the "four
# entries in requirements.txt" rule: inflate each FlateDecode stream (capped,
# so a hostile file cannot balloon) and read the text-showing operators. A
# drawing's dimension labels come out as numbers in drawing order, which is
# exactly what the quote check needs — a fact about the 11.2 is verified
# against text that really contains "11.2".

#: Most bytes one PDF stream may inflate to, and all streams together.
PDF_STREAM_MAX = 4_000_000
PDF_TOTAL_MAX = 12_000_000

_PDF_STREAM = re.compile(rb"<<(.{0,2000}?)>>\s*stream\r?\n", re.S)
_PDF_TEXT_OPS = re.compile(
    rb"/[\w.+\-]+\s+[-\d.]+\s+Tf|"
    rb"\((?:\\.|[^\\)])*\)|<[0-9A-Fa-f\s]*>|\[|\]|T[*dDJjm]|'|\"|ET\b")
_PDF_ESCAPES = {b"n": b"\n", b"r": b"", b"t": b" ", b"b": b"", b"f": b""}


def _pdf_streams(data: bytes, with_head: bool = False):
    """The inflated content of each stream in *data*, within the caps — with
    its dictionary, as (head, content), when *with_head*."""
    total = 0
    for match in _PDF_STREAM.finditer(data):
        start = match.end()
        end = data.find(b"endstream", start)
        if end < 0:
            continue
        raw, head = data[start:end].rstrip(b"\r\n"), match.group(1)
        if b"/FlateDecode" in head:
            try:
                raw = zlib.decompressobj().decompress(raw, PDF_STREAM_MAX)
            except zlib.error:
                continue
        elif b"/Filter" in head:
            continue                      # an image codec: no text in it
        total += len(raw)
        if total > PDF_TOTAL_MAX:
            return
        yield (head, raw) if with_head else raw


#: A drawing's dimension label: a number, perhaps with a diameter or radius
#: mark (which a symbol font may decode as a letter) or a unit after it.
_PDF_LABEL = re.compile(r"^[^\W\d_]?\d+(?:[.,]\d+)?(?:mm|cm|°|in|\")?[.,;:)]*$")
#: A word: two or more letters with a vowel in them.
_PDF_WORD = re.compile(r"[A-Za-z]*[AEIOUYaeiouy][A-Za-z]*")


def _pdf_line_readable(line: str) -> bool:
    """Is this a line of dimension labels, or of words — not symbol soup?

    A subset font with its own encoding decodes as PRINTABLE symbols
    ("!"#$ %&", "4%3."4/15%"), so no character-class ratio separates it from
    text. What does is the shape of its tokens: a drawing's line is all
    numbers, and a sentence is mostly words.
    """
    tokens = line.split()
    if not tokens:
        return False
    if all(_PDF_LABEL.match(t) for t in tokens):
        return True
    words = 0
    for token in tokens:
        bare = token.strip(".,:;()\"'").replace("-", "").replace("/", "")
        if len(bare) >= 2 and _PDF_WORD.fullmatch(bare):
            words += 1
        elif _PDF_LABEL.match(token):
            words += 1                    # a number inside a sentence
    return words >= max(1, 0.6 * len(tokens))


#: Most codes one ToUnicode map is read to: a font has a few thousand glyphs,
#: and a hostile range must not expand without bound.
PDF_CMAP_MAX = 70_000
_PDF_OBJ = re.compile(rb"(?<![\d])(\d+)\s+0\s+obj\b(.*?)\bendobj", re.S)
_PDF_REF = rb"(\d+)\s+0\s+R"


def _pdf_inflate(body: bytes) -> bytes | None:
    """The content of the stream in one object's *body*, or None."""
    m = re.search(rb"stream\r?\n", body)
    if not m:
        return None
    head, raw = body[:m.start()], body[m.end():]
    end = raw.rfind(b"endstream")
    raw = raw[:end].rstrip(b"\r\n") if end >= 0 else raw
    if b"/FlateDecode" in head:
        try:
            return zlib.decompressobj().decompress(raw, PDF_STREAM_MAX)
        except zlib.error:
            return None
    return None if b"/Filter" in head else raw


def _pdf_cmap(text: bytes) -> tuple[dict[bytes, str], int] | None:
    """A ToUnicode CMap as {code: text}, and how many bytes a code takes."""
    out: dict[bytes, str] = {}

    def uni(hexed: bytes) -> str:
        return bytes.fromhex(hexed.decode()).decode("utf-16-be", "replace")

    for block in re.findall(rb"beginbfchar(.*?)endbfchar", text, re.S):
        for code, dst in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
            out[bytes.fromhex(code.decode())] = uni(dst)
    for block in re.findall(rb"beginbfrange(.*?)endbfrange", text, re.S):
        for lo, hi, dst in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*"
                                      rb"(<[0-9A-Fa-f]+>|\[[^\]]*\])", block):
            first, last, width = int(lo, 16), int(hi, 16), len(lo) // 2
            if last - first > 65535 or len(out) > PDF_CMAP_MAX:
                continue
            if dst.startswith(b"["):
                for i, each in enumerate(re.findall(rb"<([0-9A-Fa-f]+)>", dst)):
                    out[(first + i).to_bytes(width, "big")] = uni(each)
            else:
                base, size = int(dst[1:-1], 16), (len(dst) - 2) // 2
                for i in range(last - first + 1):
                    try:
                        out[(first + i).to_bytes(width, "big")] = (
                            (base + i).to_bytes(size, "big").decode("utf-16-be", "replace"))
                    except OverflowError:
                        break
    if not out:
        return None
    return out, max(1, min(len(k) for k in out))


def _pdf_decode(raw: bytes, cmap: tuple[dict[bytes, str], int]) -> str:
    """*raw* shown in a font with a ToUnicode map, as text; unmapped codes
    are dropped."""
    table, width = cmap
    # A one-byte font whose map leaves a code out still shows that byte as
    # the standard encoding would: the map adds what Latin-1 could not read,
    # it never takes away what it could.
    if width == 1:
        return "".join(table.get(bytes([b]), chr(b)) for b in raw)
    return "".join(table.get(raw[i:i + width], "")
                   for i in range(0, len(raw) - width + 1, width))


def _pdf_fonts(data: bytes) -> tuple[dict[int, tuple], dict[bytes, int], dict[int, bytes]]:
    """The fonts that carry their own ToUnicode map, by object number; every
    font resource name the file uses, to its object (the first one wins); and
    each object's body."""
    objs = {int(m.group(1)): m.group(2) for m in _PDF_OBJ.finditer(data)}
    fonts: dict[int, tuple] = {}
    for num, body in objs.items():
        to = re.search(rb"/ToUnicode\s+" + _PDF_REF, body)
        if to and b"/Font" in body:
            raw = _pdf_inflate(objs.get(int(to.group(1)), b""))
            cmap = _pdf_cmap(raw) if raw else None
            if cmap:
                fonts[num] = cmap
    names: dict[bytes, int] = {}
    for block in re.findall(rb"/Font\s*<<(.*?)>>", data, re.S):
        for name, num in re.findall(rb"/([\w.+\-]+)\s+" + _PDF_REF, block):
            names.setdefault(name, int(num))
    return fonts, names, objs


def pdf_text(data: bytes) -> str:
    """The text a PDF shows, one text object per line. "" when none can be read.

    Literal and hex strings are decoded as Latin-1, which is what the standard
    fonts a datasheet uses encode. A font with its own encoding comes out as
    unreadable characters, and a run that is mostly unreadable is dropped
    rather than put in front of a model.
    """
    if not data.startswith(b"%PDF"):
        return ""
    # A FONT WITH ITS OWN ENCODING IS READ THROUGH ITS OWN MAP. Apple's
    # accessory drawing for the iPhone 16 labels every dimension in a CID
    # font (`/Identity-H`, two bytes a glyph) inside a form, and read as
    # Latin-1 those labels were stray digits: the one document that places
    # the buttons, the camera and the ports on the phone was "not readable"
    # (20261013_181818). Each such font carries a `/ToUnicode` CMap saying
    # what every code is; a string shown in it is decoded through that map.
    fonts, names, _objs = _pdf_fonts(data)
    lines: list[str] = []
    for head, stream in _pdf_streams(data, with_head=True):
        if b"BT" not in stream:
            continue
        # A form names its fonts in its own dictionary; a page's content
        # stream does not, and takes the file's names.
        own = dict(names)
        for block in re.findall(rb"/Font\s*<<(.*?)>>", head, re.S):
            own.update({n: int(o) for n, o in re.findall(
                rb"/([\w.+\-]+)\s+" + _PDF_REF, block)})
        cmap = None
        shown: list[str] = []
        for block in re.findall(rb"BT(.*?)ET", stream, re.S):
            parts: list[str] = []
            for tok in _PDF_TEXT_OPS.finditer(block):
                t = tok.group(0)
                if t.endswith(b"Tf"):
                    font = re.match(rb"/([\w.+\-]+)", t)
                    cmap = fonts.get(own.get(font.group(1))) if font else None
                    continue
                if t.startswith(b"(") and cmap:
                    body = re.sub(rb"\\([nrtbf()\\])",
                                  lambda m: _PDF_ESCAPES.get(m.group(1), m.group(1)),
                                  t[1:-1])
                    body = re.sub(rb"\\([0-7]{1,3})",
                                  lambda m: bytes([int(m.group(1), 8) & 0xFF]), body)
                    parts.append(_pdf_decode(body, cmap))
                elif t.startswith(b"<") and len(t) > 2 and cmap:
                    try:
                        raw = bytes.fromhex(re.sub(rb"\s", b"", t[1:-1]).decode())
                    except ValueError:
                        continue
                    parts.append(_pdf_decode(raw, cmap))
                elif t.startswith(b"("):
                    body = re.sub(rb"\\([nrtbf()\\])",
                                  lambda m: _PDF_ESCAPES.get(m.group(1), m.group(1)),
                                  t[1:-1])
                    body = re.sub(rb"\\[0-7]{1,3}", b"", body)
                    parts.append(body.decode("latin-1"))
                elif t.startswith(b"<") and len(t) > 2:
                    hexed = re.sub(rb"\s", b"", t[1:-1])
                    try:
                        parts.append(bytes.fromhex(hexed.decode()).decode("latin-1"))
                    except ValueError:
                        pass
                elif t in (b"Td", b"TD", b"T*", b"Tm", b"'", b'"'):
                    parts.append(" ")
            line = " ".join("".join(ch if ch.isprintable() else " "
                                    for ch in "".join(parts)).split())
            if line:
                shown.append(line)
        if len(shown) >= 20 and sum(len(x.split()) for x in shown) <= 1.5 * len(shown):
            shown = _pdf_labels(shown)
        lines += [x for x in shown if _pdf_line_readable(x)]
    return "\n".join(lines)


def _pdf_labels(blocks: list[str]) -> list[str]:
    """A drawing's one-word text objects, put back together as its labels.

    A CAD export shows every word of a callout as its own text object, so
    "PRODUCT", "LENGTH" and "147.64" came out on three lines and nothing
    said which number belonged to which name. The words before a number are
    its label: they are joined up to and including it. Numbers in a row with
    no words between are one line of up to ten.
    """
    out: list[str] = []
    words: list[str] = []
    numbers: list[str] = []
    for block in blocks:
        if len(block.split()) > 3:
            out += [" ".join(x) for x in (numbers, words) if x]
            numbers, words = [], []
            out.append(block)
        elif _PDF_LABEL.match(block):
            if words:
                out.append(" ".join(words + [block]))
                words = []
            else:
                numbers.append(block)
                if len(numbers) == 10:
                    out.append(" ".join(numbers))
                    numbers = []
        else:
            if numbers:
                out.append(" ".join(numbers))
                numbers = []
            words.append(block)
            if len(words) >= 12:
                out.append(" ".join(words))
                words = []
    out += [" ".join(x) for x in (numbers, words) if x]
    return out


#: What a server calls a PDF. An octet-stream is read only when its bytes
#: really are one (`%PDF`); anything else under that type is still refused.
PDF_TYPES = ("application/pdf", "application/x-pdf", "application/octet-stream")

#: A PDF line longer than this with no measurement in it is boilerplate.
PDF_PROSE_MAX_CHARS = 600


def _pdf_source(url: str, got, focus, limit: int) -> Source:
    """A fetched PDF as a Source: its text, quotable like any page's."""
    # TERMS AND CONDITIONS ARE NOT DIMENSIONS. Apple's accessory drawing
    # opens with a 5,000-character licence paragraph, one line with no
    # number in it, and that took most of the page budget the researcher is
    # shown. A long line that states no measurement is dropped; every line
    # kept is still verbatim, so a quote from it still verifies.
    text = "\n".join(line for line in pdf_text(got.raw).split("\n")
                     if len(line) <= PDF_PROSE_MAX_CHARS or _MEASURE.search(line))
    # Two stray numbers out of a page of symbol soup are not a document.
    if (not re.search(r"[A-Za-z]{3,}", text)
            and len(re.findall(r"\d+(?:\.\d+)?", text)) < 8):
        text = ""
    name = urllib.parse.unquote(
        urllib.parse.urlsplit(got.final_url or url).path.rsplit("/", 1)[-1])
    title = f"PDF: {name or 'document'}"
    if not text.strip():
        return Source(url=url, final_url=got.final_url, title=title,
                      error="a PDF with no readable text (a scanned or "
                            "image-only document)")
    tail = "\n[document truncated by the fetcher]" if got.truncated else ""
    room = limit - len(tail)
    text = (text[:room] if focus is None else excerpt(text, room, focus)) + tail
    return Source(url=url, final_url=got.final_url, title=title, text=text,
                  pdf=True)


def fetch(url: str, focus: str | None = "", limit: int = MAX_TEXT_CHARS) -> Source:
    """Read one page and extract its text. Never raises.

    Every failure — refused, offline, 404, timeout, a PDF, a page of nothing —
    comes back as a Source carrying `error`. The agent is shown that error and
    can try somewhere else; the pipeline is never at risk from it.

    *focus* is what is being looked for, in words, and steers which part of a
    long page is kept (see `excerpt`). None keeps the page's opening and
    nothing else, which is what a page of search results wants.
    """
    got = _read(url, "text/html,application/xhtml+xml,text/plain;q=0.9,"
                     "application/pdf;q=0.8,*/*;q=0.1",
                TEXT_TYPES + PDF_TYPES, MAX_BYTES)
    if isinstance(got, str):
        return Source(url=url,
                      error=got.replace("not the expected content type",
                                        "not a text page"))
    if got.raw.startswith(b"%PDF"):
        return _pdf_source(url, got, focus, limit)
    if got.ctype in PDF_TYPES:
        return Source(url=url, final_url=got.final_url,
                      error=f"not a text page ({got.ctype})")
    try:
        body = got.raw.decode(got.charset, errors="replace")
    except LookupError:                       # a charset Python does not know
        body = got.raw.decode("utf-8", errors="replace")
    title, text, images = extract(body)
    # Resolved here rather than in `extract`, because only the fetcher knows
    # the URL the document was finally served from — a relative "/img/a.jpg"
    # means nothing without it, and that is the common form on a shop page.
    images = [urllib.parse.urljoin(got.final_url, src) for src in images]
    if not text.strip():
        return Source(url=url, final_url=got.final_url, title=title,
                      error="page had no readable text (scripted page?)")
    tail = "\n[page truncated by the fetcher]" if got.truncated else ""
    room = limit - len(tail)
    text = (text[:room] if focus is None else excerpt(text, room, focus)) + tail
    source = Source(url=url, final_url=got.final_url, title=title,
                    text=text, images=images)
    if focus is not None:                 # never for a page of search results
        source.documents = cited_pdfs(source, focus or "")
    return source


@dataclass
class Photo:
    """A product photo the harness fetched, normalised and saved to disk."""

    url: str = ""
    path: str = ""
    page: str = ""          # the page it was found on
    width: int = 0
    height: int = 0
    error: str = ""

    @property
    def ok(self) -> bool:
        return bool(self.path) and not self.error


#: The most of one image an AGENT may adopt as the reference photo. Lower than
#: `MAX_IMAGE_BYTES`, which bounds the one photo the harness picks off a page
#: itself: this one is named by a model and goes to every stage.
REFERENCE_MAX_BYTES = 5_000_000


def _sniff_image(head: bytes) -> str:
    """The file extension *head* is the start of, or "" when it is no image
    this project sends to a model. The magic bytes, not the server's word."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    return ""


def fetch_reference_photo(url: str, dest) -> Photo:
    """Download a photo an agent found, to be adopted as the reference photo.

    Never raises. On any failure the Photo carries a one-line `error` and
    NOTHING has been written to *dest*: a refused fetch must not replace the
    photo already attached. The address, redirect and content-type guards are
    `_read`'s, the same as every other fetch here; the size is bounded at
    `REFERENCE_MAX_BYTES`; and the bytes must prove they are an image — decoded
    by Pillow and re-encoded as a PNG at *dest* when it is installed, else
    checked by their magic bytes and saved as they are, with the extension of
    what they are (the returned `path`, which can differ from *dest*).
    """
    got = _read(url, "image/*", IMAGE_TYPES, REFERENCE_MAX_BYTES)
    if isinstance(got, str):
        return Photo(url=url, error=got.replace("not the expected content type",
                                                "not an image"))
    where = got.final_url or url
    if got.truncated:
        return Photo(url=where, error=f"image larger than "
                                      f"{REFERENCE_MAX_BYTES // 1_000_000} MB")
    ext = _sniff_image(got.raw[:32])
    if not ext:
        return Photo(url=where, error="not an image (the bytes are not a "
                                      "png, jpeg, gif or webp)")
    from pathlib import Path
    dest = Path(dest)
    try:
        from PIL import Image
    except ImportError:
        Image = None
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        if Image is None:
            dest = dest.with_suffix(ext)
            tmp = dest.with_name(dest.name + ".part")
            tmp.write_bytes(got.raw)
            os.replace(tmp, dest)
            return Photo(url=where, path=str(dest))
        with Image.open(io.BytesIO(got.raw)) as img:
            img.load()                      # decodes: the real check
            img = img.convert("RGB")
            img.thumbnail((IMAGE_MAX_EDGE, IMAGE_MAX_EDGE))
            width, height = img.size
            tmp = dest.with_name(dest.name + ".part")
            img.save(tmp, format="PNG")
        os.replace(tmp, dest)               # only a whole image replaces the old one
    except Exception as exc:                # noqa: BLE001 — a bad image is a reason
        return Photo(url=where, error=f"could not decode the image "
                                      f"({type(exc).__name__})")
    return Photo(url=where, path=str(dest), width=width, height=height)


#: Attributes whose image is the page's own statement of "this is the product",
#: best first. `og:image` is what a page hands a link preview, which is exactly
#: the question being asked here, so it beats guessing from the <img> tags.
_PHOTO_SOURCES = ("og:image", "twitter:image", "ld+json", "img")

#: Never a product photo: site chrome that appears on every page of a shop.
_NOT_A_PHOTO = re.compile(
    r"(sprite|logo|icon|favicon|banner|badge|placeholder|pixel|avatar|"
    r"payment|visa|mastercard|paypal|flag|arrow|star|loader|spinner)", re.I)


def best_photo_url(source: Source) -> str:
    """The one image on this page most likely to BE the object. "" if none.

    One image, not a gallery: the researcher gets one look, because a vision
    call is the slowest thing this stage can do and the second angle of the
    same vase does not change what the object is.
    """
    for candidate in source.images:
        if not _NOT_A_PHOTO.search(candidate):
            return candidate
    return ""


#: Words that change nothing about which page states a size, and that a search
#: engine reads as the subject. A 2026-10-10 run asked for "typical TV remote
#: control dimensions length width height mm" three times and was given the
#: dictionary definition of "typical" every time — Cambridge, Merriam-Webster,
#: The Free Dictionary, and a YouTube channel called TypicalGamer — and the
#: planner then invented the remote's size. "standard" is deliberately NOT
#: here: "standard SD card" names a standard.
QUERY_NOISE = ("typical", "typically", "average", "common", "commonly",
               "usual", "usually", "normal", "generic", "ordinary",
               "approximate", "approximately", "approx")

_QUERY_NOISE = re.compile(r"\b(?:" + "|".join(QUERY_NOISE) + r")\b", re.I)


#: The scaffolding of a QUESTION, which a search engine reads as words to
#: match. The 2026-10-10 after-run asked "What are the diameter and length of
#: a standard AA battery in millimeters?" and was given Wikipedia's article on
#: Diameter and a maths explainer.
_QUESTION_WORDS = re.compile(
    r"\b(?:what|which|how|is|are|was|were|does|do|the|of|a|an|and|in|its|"
    r"their|please|tell|me|find|give|millimet(?:er|re)s?|mm|units?)\b|[?]",
    re.I)

#: "... of a standard AA battery": what the question is ABOUT, which is what a
#: search has to lead with.
_ABOUT = tuple(re.compile(
    rf"\b(?:{words})\s+(?:a|an|the)\s+(.+?)\s*(?:\bin\b[^?]*)?\??$", re.I)
    for words in ("of|for|on", "is|are"))


#: "How long is ..." asks for a length: say the measurement, not the adverb.
_HOW = {"big": "size", "large": "size", "long": "length", "wide": "width",
        "tall": "height", "high": "height", "thick": "thickness",
        "deep": "depth", "heavy": "weight"}


#: Most words a search is sent with. Past this an engine matches whichever
#: word it likes, and the first is often the asking word.
QUERY_MAX_WORDS = 12


def clean_query(query: str) -> str:
    """*query* as a search: the words in `QUERY_NOISE` dropped, and a question
    turned into keywords with its subject first. Unchanged if that would leave
    nothing."""
    text = " ".join((query or "").split())
    # A REQUEST, NOT A QUESTION, AND A PARAGRAPH OF ONE. 20261013_181818's
    # spec stage asked "Please provide the iPhone 16's overall length, width,
    # and thickness in millimetres, and for each feature that needs an
    # opening (rear camera array, ...) give its centre position ..." — sixty
    # words, searched as typed, and the engine answered with Wikipedia's
    # article on "Please". A search is the request's first clause: its
    # asides and the asking words dropped, at most `QUERY_MAX_WORDS` words.
    asked = text.endswith("?") or re.match(r"(?i)(?:what|which|how)\b", text)
    if not asked and (len(text.split()) > QUERY_MAX_WORDS
            or re.match(r"(?i)(?:please|provide|give|list|find|tell|state|"
                        r"report|look\s+up|get)\b", text)):
        text = re.sub(r"\([^()]*\)", " ", text)
        text = re.split(r"(?i),?\s+and\s+(?:for|of)\s+(?:each|every|all)\b"
                        r"|;|\.\s|:\s", text)[0]
        text = re.sub(r"(?i)^\s*(?:please\s+)?(?:provide|give|list|find|"
                      r"tell\s+me|state|report|look\s+up|get)\s+(?:me\s+)?",
                      "", text).strip()
        # "... on the iPhone 16": a subject at the END leads the search, or
        # the word cap cuts it off.
        tail = re.search(r"(?i)\s+\b(?:on|of|for)\s+(?:the|a|an)\s+((?:\S+\s*){1,4})$",
                         text)
        if tail:
            text = tail.group(1) + " " + text[:tail.start()]
        text = _QUESTION_WORDS.sub(" ", text)
    if text.endswith("?") or re.match(r"(?i)(?:what|which|how)\b", text):
        for asked, measure in _HOW.items():
            text = re.sub(rf"(?i)\bhow\s+{asked}\b", measure, text)
        about = next((m for m in (rx.search(text) for rx in _ABOUT) if m), None)
        head = about.group(1) if about else ""
        rest = text[:about.start()] if about else text
        text = head + " " + _QUESTION_WORDS.sub(" ", rest)
    cleaned = " ".join(_QUERY_NOISE.sub(" ", text).split()[:QUERY_MAX_WORDS])
    return cleaned or " ".join((query or "").split()[:QUERY_MAX_WORDS])


#: Hosts that never state the size of an object: a dictionary defines the
#: WORD, and a video page has no text to quote. A search result on one of them
#: is dropped, not ranked low — reading it spends a fetch and a turn on a page
#: the quote check could never accept a dimension from.
REFERENCE_HOSTS = ("dictionary.", "merriam-webster.", "thefreedictionary.",
                   "wiktionary.", "collinsdictionary.", "vocabulary.com",
                   "thesaurus.", "youtube.", "youtu.be", "tiktok.",
                   "urbandictionary.", "britannica.com/dictionary")


def reference_source(url: str) -> bool:
    """Is *url* a dictionary or a video page — never a source for a size?"""
    parts = urllib.parse.urlsplit(url)
    where = ("." + (parts.hostname or "").lower()
             + (parts.path or "").lower())
    return any(("." + ref) in where or ref in where for ref in REFERENCE_HOSTS)


def search(query: str) -> list[tuple[str, str]]:
    """(title, url) for a web search. Empty on any failure, including no network.

    Tries each of `SEARCH_URLS` until one returns results. A search page that
    loads and lists nothing is the engine declining the request, which is what
    the first endpoint did to every query this module ever sent it.

    The query is sent through `clean_query`, and a hit on a dictionary or a
    video page is dropped (`reference_source`).
    """
    query = clean_query(query)
    for template in SEARCH_URLS:
        try:
            endpoint = template.format(q=urllib.parse.quote_plus(query))
        except (KeyError, IndexError):
            endpoint = template + urllib.parse.quote_plus(query)
        if template == WIKIPEDIA_SEARCH:
            hits = _wikipedia_hits(endpoint)[:MAX_SEARCH_HITS]
            if hits:
                return hits
            continue
        page = fetch(endpoint, focus=None, limit=SEARCH_PAGE_CHARS)
        if not page.ok:
            continue
        hits = _search_hits(page.text)[:MAX_SEARCH_HITS]
        if hits:
            return hits
    return []


#: Result lines in the extracted text of a search page, as `[title](url)`.
#: `extract` keeps link targets for exactly this reason — the result list of a
#: search engine IS its links, and text-only extraction throws away the answer.
_LINK_RE = re.compile(r"\[([^\]\n]{3,160})\]\((https?://[^\s\)]+)\)")

_ENGINE_HOSTS = ("duckduckgo.com", "google.", "bing.com", "microsoft.com",
                 "mojeek.com")


#: Hosts whose pages SELL or AGGREGATE rather than specify. A marketplace
#: listing and the generated "wiki" articles such sites publish state sizes
#: with nobody answerable for them: on 2026-10-02 one said, in a sentence the
#: quote check passed, that a Raspberry Pi 5 is 65 mm × 30 mm — a Pi Zero's
#: size — and the run that read it specified a case for that. They are read
#: only when a search offers nothing else.
WEAK_HOSTS = ("aliexpress.", "alibaba.", "amazon.", "ebay.", "temu.",
              "walmart.", "etsy.", "pinterest.", "dhgate.", "made-in-china.",
              "wish.", "banggood.", "quora.", "reddit.")


#: A Wikipedia title that names a work, not a thing: "Remote Control (1992
#: film)" is the top hit for a TV remote's size.
_WORK_TITLE = re.compile(
    r"\((?:[^()]*\s)?(?:film|album|song|single|band|novel|book|TV series|"
    r"television series|series|game|video game|play|musical|episode|"
    r"magazine|newspaper|EP|soundtrack)\)\s*$", re.I)


def _wikipedia_hits(endpoint: str) -> list[tuple[str, str]]:
    """(title, article url) from Wikipedia's search API, or [] on any failure.

    Read with `_read`, so it passes the same address, redirect and size guards
    as every other request this module makes. Titles that name a work (a film,
    an album) are dropped: they never state the size of an object.
    """
    got = _read(endpoint, "application/json", ("application/json",), 200_000)
    if isinstance(got, str):
        return []
    try:
        data = json.loads(got.raw.decode(got.charset or "utf-8", "replace"))
        results = data["query"]["search"]
    except (ValueError, KeyError, TypeError):
        return []
    hits = []
    for item in results:
        title = str((item or {}).get("title") or "").strip()
        if not title or _WORK_TITLE.search(title):
            continue
        hits.append((title, "https://en.wikipedia.org/wiki/"
                     + urllib.parse.quote(title.replace(" ", "_"))))
    return hits


def weak_source(url: str) -> bool:
    """Is *url* on a host that sells or aggregates rather than specifies?"""
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return any(("." + host).find("." + weak) >= 0 for weak in WEAK_HOSTS)


def _unwrap(url: str) -> str:
    """The page a search engine's redirect link leads to, or *url* unchanged.

    Engines wrap every result in a link back through themselves. The hit
    filter below drops the engine's own host, so without this it dropped every
    result: `duckduckgo.com/l/?uddg=<the page>` and `bing.com/ck/a?...&u=a1
    <the page, base64>` are both results and both look like chrome.
    """
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    query = urllib.parse.parse_qs(parts.query)
    if "duckduckgo.com" in host and query.get("uddg"):
        return query["uddg"][0]
    if "bing.com" in host and query.get("u"):
        token = query["u"][0]
        if token.startswith("a1"):
            raw = token[2:] + "=" * (-len(token[2:]) % 4)
            try:
                target = base64.urlsafe_b64decode(raw).decode("utf-8")
            except (ValueError, UnicodeDecodeError):
                return url
            if target.startswith("http"):
                return target
    return url


def _search_hits(text: str) -> list[tuple[str, str]]:
    hits, seen = [], set()
    for match in _LINK_RE.finditer(text):
        title, url = match.group(1).strip(), _unwrap(match.group(2))
        host = urllib.parse.urlsplit(url).hostname or ""
        if any(engine in host for engine in _ENGINE_HOSTS):
            continue                          # the engine's own chrome, not a result
        if reference_source(url):
            continue                          # a dictionary or a video: no size
        if url in seen:
            continue
        seen.add(url)
        hits.append((title, url))
    return hits


# ═══════════════════════════════════════════════════════════════════════════
# HTML → the text worth putting in a prompt
# ═══════════════════════════════════════════════════════════════════════════

# `head` is deliberately NOT here: the <title> and the meta description are two
# of the most reliable facts on a page, and dropping the whole head to be rid
# of <script> threw both away. The tags that carry noise are dropped by name.
#
# `form` is NOT here either, for the same reason: an ASP.NET page wraps its
# whole body in one <form id="form1">, and a shop wraps the product block —
# specification table included — in its add-to-cart form, so dropping the tag
# dropped the page. The controls inside a form are what is noise, so those go.
_DROP = {"script", "style", "noscript", "svg", "nav", "footer",
         "select", "button", "textarea", "iframe", "template"}
_BREAK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6",
          "tr", "section", "article", "header"}


class _Extractor(HTMLParser):
    """Text, headings, table cells and link targets — the parts that carry facts.

    Table cells are kept with their separators because a product page states
    its dimensions in a table more often than in a sentence, and a naive
    stripper turns "Height | 95 mm" into "Height 95 mm" run together with the
    next row. Links are kept in markdown form because a search result page is
    nothing BUT links.

    `application/ld+json` blocks are collected separately: schema.org Product
    markup carries brand, model, material and often `width`/`height`/`depth` as
    machine-readable data, which is the single highest-quality thing on a
    retail page and is invisible to a text-only pass.
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self.ld_json: list[str] = []
        # Image candidates by rank — a page's own `og:image` is a far better
        # answer to "which picture IS the product" than the first <img> tag,
        # which on a shop page is the site logo.
        self.photos: dict[str, list[str]] = {k: [] for k in _PHOTO_SOURCES}
        self._skip = 0
        self._in_title = False
        self._in_ld = False
        self._href = ""
        self._link_text: list[str] = []

    def ranked_photos(self) -> list[str]:
        out, seen = [], set()
        for key in _PHOTO_SOURCES:
            for src in self.photos[key]:
                if src and src not in seen:
                    seen.add(src)
                    out.append(src)
        return out[:8]

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and (attrs.get("type") or "").lower() == "application/ld+json":
            self._in_ld = True
            return
        if tag in _DROP:
            self._skip += 1
            return
        if self._skip:
            return
        if tag == "title":
            self._in_title = True
        elif tag == "meta":
            name = (attrs.get("name") or attrs.get("property") or "").lower()
            content = (attrs.get("content") or "").strip()
            if name in ("description", "og:description", "og:title", "product:size"):
                if content:
                    self.parts.append(f"\n{content}\n")
            elif name in ("og:image", "og:image:secure_url", "twitter:image"):
                key = "twitter:image" if name.startswith("twitter") else "og:image"
                if content:
                    self.photos[key].append(content)
        elif tag == "img":
            # `srcset` first: where a page offers sizes, the plain `src` is
            # routinely the smallest placeholder and the real photo is in the
            # set. Also read the lazy-loading attributes, since on a shop page
            # `src` is often a 1x1 spacer until JavaScript runs — which it
            # never does here.
            src = (self._from_srcset(attrs.get("srcset", ""))
                   or attrs.get("data-src") or attrs.get("data-original")
                   or attrs.get("src") or "")
            if src and not src.startswith("data:"):
                self.photos["img"].append(src.strip())
        elif tag == "a" and attrs.get("href", "").startswith(("http", "//")):
            # `//host/path` is a link too. DuckDuckGo writes every result that
            # way, so dropping it dropped every search result there has been.
            href = attrs["href"]
            self._href = "https:" + href if href.startswith("//") else href
            self._link_text = []
        elif tag in ("td", "th"):
            self.parts.append(" | ")
        elif tag in _BREAK:
            self.parts.append("\n")

    @staticmethod
    def _from_srcset(srcset: str) -> str:
        """The widest candidate in a `srcset`, which is the one worth reading."""
        best, best_w = "", -1
        for entry in srcset.split(","):
            bits = entry.split()
            if not bits:
                continue
            width = 0
            if len(bits) > 1 and bits[1].endswith("w"):
                try:
                    width = int(bits[1][:-1])
                except ValueError:
                    width = 0
            if width > best_w:
                best, best_w = bits[0], width
        return best

    def handle_endtag(self, tag):
        if tag == "script" and self._in_ld:
            self._in_ld = False
            return
        if tag in _DROP:
            self._skip = max(0, self._skip - 1)
            return
        if tag == "title":
            self._in_title = False
        elif tag == "a" and self._href:
            label = " ".join("".join(self._link_text).split())
            if label:
                self.parts.append(f"[{label}]({self._href})")
            self._href = ""
        elif tag in _BREAK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_ld:
            self.ld_json.append(data)
            return
        if self._skip:
            return
        if self._in_title:
            self.title += data
            return
        if self._href:
            # Held back, not appended: the text is re-emitted as `[label](url)`
            # when the anchor closes, and doing both prints every link twice.
            self._link_text.append(data)
            return
        self.parts.append(data)


def _structured(blocks: list[str], photos: list[str] | None = None) -> str:
    """The useful scalars out of schema.org JSON-LD, flattened to `key: value`.

    *photos*, when given, collects any `image` URLs found on the way — a
    Product's own `image` is the page saying which picture is the object, and
    it is as authoritative as `og:image` and often more precise.
    """
    keep = {"name", "brand", "model", "sku", "mpn", "material", "color",
            "width", "height", "depth", "weight", "size", "value", "unitCode",
            "unitText", "description", "productid"}
    lines: list[str] = []

    def walk(node, path=""):
        if len(lines) > 40:
            return
        if isinstance(node, dict):
            for key, value in node.items():
                if key.lower() in ("image", "contenturl") and photos is not None:
                    for url in ([value] if isinstance(value, str) else
                                [v for v in value if isinstance(v, str)]
                                if isinstance(value, list) else []):
                        photos.append(url.strip())
                if isinstance(value, (dict, list)):
                    walk(value, key)
                elif key.lower() in keep or key.lower().rstrip("s") in keep:
                    text = str(value).strip()
                    if text and len(text) < 200:
                        lines.append(f"{(path + '.' if path else '')}{key}: {text}")
        elif isinstance(node, list):
            for item in node[:8]:
                walk(item, path)

    for block in blocks:
        try:
            walk(json.loads(block))
        except (ValueError, RecursionError):
            continue
    if not lines:
        return ""
    seen, out = set(), []
    for line in lines:
        if line not in seen:
            seen.add(line)
            out.append(line)
    return "STRUCTURED PRODUCT DATA (from the page's own markup):\n" + "\n".join(out)


def extract(html: str) -> tuple[str, str, list[str]]:
    """(title, readable text, image candidates) for one HTML document.

    The image candidates are returned in the order they are worth trying and
    exactly as the page wrote them — relative URLs included, since resolving
    them needs the address the document was served from, which only the fetcher
    knows. Plain text passes through with no images.
    """
    if "<" not in html[:2000]:
        return "", _tidy(html), []
    parser = _Extractor()
    try:
        parser.feed(html)
        parser.close()
    except Exception:                      # noqa: BLE001 — malformed markup is normal
        pass
    body = _tidy("".join(parser.parts))
    structured = _structured(parser.ld_json, parser.photos["ld+json"])
    if structured:
        body = structured + "\n\n" + body
    return " ".join(parser.title.split()), body, parser.ranked_photos()


def _tidy(text: str) -> str:
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r" *\n[ \n]*", "\n", text)
    lines = [ln.strip(" |") if ln.strip().strip("|") == "" else ln.strip()
             for ln in text.split("\n")]
    return "\n".join(ln for ln in lines if ln).strip()


# ═══════════════════════════════════════════════════════════════════════════
# Verification — the part that makes a researched number worth more than a
# remembered one
# ═══════════════════════════════════════════════════════════════════════════

#: Every status a fact can have. Only VERIFIED means "the harness read this".
VERIFIED    = "VERIFIED"      # quoted from a page we fetched, number and all
OBSERVED    = "OBSERVED"      # seen in a photo we fetched — form, not numbers
UNSUPPORTED = "UNSUPPORTED"   # the quote is real; the number is not in it
MISQUOTED   = "MISQUOTED"     # nothing we fetched contains that quote
RECALLED    = "RECALLED"      # no source or no quote — the model's own memory

#: OBSERVED is the honest answer to "how do you verify a picture", and it is
#: deliberately NOT a tier of VERIFIED. A quote can be checked character by
#: character against text the harness fetched; nothing equivalent exists for an
#: image, and inventing a weaker check that returned VERIFIED anyway would
#: dissolve the one distinction this module is built to hold. What the harness
#: CAN prove about an image claim is provenance — that the picture was fetched
#: from a page in this run rather than remembered — and that is exactly what
#: this status asserts and no more.
#:
#: The rule that follows from it: an OBSERVED fact may describe FORM (shape,
#: stance, proportion, colour, finish, how the parts meet) and may never carry
#: a measurement. A photograph has no scale in it — the same picture is a
#: thimble or a water tower — so a number "read off" one is a guess wearing the
#: authority of a fetched image, which is the exact failure the quote check
#: exists to prevent, arriving by a different door.

_TO_MM = {
    "mm": 1.0, "millimeter": 1.0, "millimeters": 1.0, "millimetre": 1.0,
    "millimetres": 1.0, "cm": 10.0, "centimeter": 10.0, "centimeters": 10.0,
    "centimetre": 10.0, "centimetres": 10.0, "m": 1000.0, "meter": 1000.0,
    "meters": 1000.0, "metre": 1000.0, "metres": 1000.0,
    "in": 25.4, "inch": 25.4, "inches": 25.4, '"': 25.4, "”": 25.4, "''": 25.4,
}
_NUM_UNIT_RE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(mm|cm|m|millimet(?:er|re)s?|centimet(?:er|re)s?|"
    r"met(?:er|re)s?|in\b|inch(?:es)?|\"|”)?", re.I)

#: "1.5 to 3 inches", "13.7–14.5 mm": the unit after the second number is the
#: first one's too.
_RANGE_UNIT_RE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(?:to|–|—|-)\s*\d+(?:[.,]\d+)?\s*"
    r"(mm|cm|m|millimet(?:er|re)s?|centimet(?:er|re)s?|met(?:er|re)s?|in\b|"
    r"inch(?:es)?|\"|”)", re.I)


@dataclass
class Fact:
    """One claim the researcher made, with the harness's verdict on it."""

    field: str
    value: str
    source: str = ""
    quote: str = ""
    value_mm: float | None = None
    #: The object's SILHOUETTE, as (radius, height) stations in mm — the one
    #: thing this module could not carry. Every other fact here is a scalar, so
    #: research could answer "how tall is that bottle" and never "what SHAPE is
    #: it", which is most of what a specific object actually is. Shaped exactly
    #: like `revolve_outline`'s own `stations_mm` slot, because a profile that
    #: reaches the planner in a form it cannot pass on reaches nobody.
    profile_mm: list[tuple[float, float]] | None = None
    status: str = RECALLED
    note: str = ""
    #: Set by `cross_check`: the best page that states this value, the kind of
    #: page it is in words, and the other pages that state the same number.
    best_source: str = ""
    tier: str = ""
    agreed_by: list[str] = field(default_factory=list)

    def verified(self) -> bool:
        return self.status == VERIFIED


def _normalise(text: str) -> str:
    """Whitespace-insensitive, case-insensitive, punctuation-forgiving form.

    A model re-typing a quote gets the words right and the spacing wrong far
    more often than the reverse, and failing a genuine quote over a non-
    breaking space would make the whole check look arbitrary — which is how a
    correct mechanism gets switched off.
    """
    text = (text or "").replace("\xa0", " ").replace("’", "'")
    text = text.replace("–", "-").replace("—", "-").replace("×", "x")
    # A FETCHED PAGE IS MARKDOWN, AND A QUOTE IS WHAT THE PAGE SAYS. Wikipedia
    # on the AA cell reads "the button [terminal](https://...)—and 13.7–14.5
    # mm ... in diameter.[9]"; the researcher quoted "[terminal]—and", and the
    # one fact a pocket is sized from was graded MISQUOTED (20261012_102504).
    # A link keeps its words, a reference mark goes, on both sides alike: the
    # words and the numbers still have to match.
    text = re.sub(r"\[([^\]]*)\]\([^)\s]*\)", r"\1", text)
    text = re.sub(r"\[\d+\]", "", text).replace("[", "").replace("]", "")
    return re.sub(r"[\s|]+", " ", text).strip().lower()


def _numbers_mm(quote: str) -> list[float]:
    """Every number in *quote*, in mm, under each reading that is defensible."""
    values: list[float] = []
    for match in _NUM_UNIT_RE.finditer(quote):
        try:
            number = float(match.group(1).replace(",", "."))
        except ValueError:
            continue
        unit = (match.group(2) or "").lower().rstrip(".")
        if unit:
            values.append(number * _TO_MM.get(unit, 1.0))
        else:
            # No unit on this number. A spec table puts the unit in the column
            # header ("Height | 95"), so a bare number is usually mm — and
            # sometimes cm. Both readings are allowed rather than guessing,
            # because the alternative is rejecting a correct quote.
            values.extend((number, number * 10.0))
    # A RANGE STATES ITS UNIT ONCE. "Length: 1.5 to 3 inches" is 38.1 to
    # 76.2 mm, and the 1.5 was read as 1.5 or 15 mm only, so a true quote of
    # the shortest USB drive came back UNSUPPORTED (20261012_105938) — and
    # the shortest is what a pocket's depth has to let stand proud.
    for match in _RANGE_UNIT_RE.finditer(quote):
        unit = match.group(2).lower().rstrip(".")
        try:
            values.append(float(match.group(1).replace(",", "."))
                          * _TO_MM.get(unit, 1.0))
        except ValueError:
            continue
    return values


def _quote_supports(value_mm: float, quote: str) -> bool:
    if value_mm is None:
        return True
    for candidate in _numbers_mm(quote):
        if abs(candidate - value_mm) <= max(0.5, abs(value_mm) * 0.02):
            return True
    return False


#: The fewest stations a silhouette can be stated in and still BE one. Two
#: points are a straight taper — `revolve_profile`'s job, and something the
#: knowledge's own family table already gives you — so a profile arriving with
#: two says nothing that a rim and a foot diameter did not already say. The
#: same floor `revolve_outline`'s own `points` slot enforces.
PROFILE_MIN_STATIONS = 3

#: How many stations survive into a prompt. A silhouette read off a drawing can
#: run to dozens, and this block sits in every later stage — the growth this
#: project measures as one of the two causes of runs failing to finish. Twelve
#: is past a contour bottle's own count (heel, belly, waist, shoulder, neck,
#: lip) with room over.
PROFILE_MAX_STATIONS = 12


def _profile_stations(raw):
    """The stations in a claimed profile, or (None, why it is not one).

    Accepts what a model actually emits: `[[r, z], ...]`, `[{"radius_mm": r,
    "height_mm": z}, ...]`, or the `r,z; r,z` string `revolve_outline` takes.
    Shaped exactly like that slot on purpose — a profile that reaches the
    planner in a form it cannot pass on is a measurement that reaches nobody.
    """
    if isinstance(raw, str):
        groups = [g.strip() for g in raw.replace("\n", ";").split(";") if g.strip()]
        raw = [[n.strip() for n in g.split(",")] for g in groups]
    if not isinstance(raw, (list, tuple)) or not raw:
        return None, "not a list of stations"
    out: list[tuple[float, float]] = []
    for index, item in enumerate(raw):
        if isinstance(item, dict):
            pair = (item.get("radius_mm", item.get("r")),
                    item.get("height_mm", item.get("z", item.get("h"))))
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            pair = (item[0], item[1])
        else:
            return None, f"station {index} is not a (radius, height) pair"
        try:
            radius, height = float(pair[0]), float(pair[1])
        except (TypeError, ValueError):
            return None, f"station {index} is not two numbers"
        if radius != radius or height != height:
            return None, f"station {index} is not finite"
        if radius < 0:
            return None, (f"station {index} has radius {radius:g} mm — a "
                          f"half-profile is measured OUT from the axis")
        out.append((radius, height))
    if len(out) < PROFILE_MIN_STATIONS:
        return None, (f"{len(out)} station(s); a silhouette needs at least "
                      f"{PROFILE_MIN_STATIONS} to say more than a straight "
                      f"taper already does")
    for index in range(len(out) - 1):
        if out[index + 1][1] < out[index][1] - 1e-9:
            return None, (f"station {index + 1} sits below station {index} — "
                          f"state the silhouette from the foot upward")
    if max(r for r, _z in out) <= 0:
        return None, "every station is on the axis"
    if max(z for _r, z in out) - min(z for _r, z in out) <= 0:
        return None, "every station is at the same height"
    return out[:PROFILE_MAX_STATIONS], ""


def _profile_scale_problem(stations, quote: str) -> str:
    """Why the quote does not support this silhouette's SCALE, or "".

    WHAT IS CHECKED IS THE SCALE, AND ONLY THE SCALE — the overall height and
    the widest diameter. Checking every station was written first and is not a
    bar any real profile can clear, for a reason that has nothing to do with
    honesty: a page states an object's height and its widest diameter, and
    never the height at which the belly happens to sit. Demanding all of them
    would file every profile ever read as UNSUPPORTED, which is not a strict
    check but a broken one.

    The two ends are also the half that MATTERS. A silhouette at the wrong
    scale is this project's most expensive shape — the 8.7 mm mug, the 200 mm
    "20 mm cube" — and it is exactly what these two numbers catch. The shape
    BETWEEN them is the researcher's reading of a drawing or a photograph, and
    no prose quote can confirm it; `_profile_line` says so wherever a profile
    is printed, so a VERIFIED profile cannot be read as a checked silhouette.

    THE WIDTH IS CHECKED AS A DIAMETER, and ONLY as a diameter. A half-profile
    is stated in radii because that is what a revolve takes, and every
    published specification states diameters, so the number to look for is 2r.
    Accepting a bare radius match as well was written first and is wrong in the
    one direction that costs: a profile that put the page's stated DIAMETER in
    as a radius — the ordinary way to misread "63.5 mm across the belly" —
    then verifies against the very number it misread, and builds a bottle twice
    as wide. That is the silent factor-of-two this project has already paid for
    twice (the 8.7 mm mug, the 200 mm "20 mm cube"), so the fallback is gone.

    A page that genuinely states a RADIUS is the cost of that, and it is the
    safe cost: its profile comes back UNSUPPORTED and travels on as a guess
    rather than as a false verification.
    """
    heights = [z for _r, z in stations]
    radius = max(r for r, _z in stations)
    span = max(heights) - min(heights)
    if not _quote_supports(span, quote):
        return (f"the quote does not carry this silhouette's overall height "
                f"({span:g} mm)")
    if not _quote_supports(radius * 2.0, quote):
        return (f"the quote does not carry this silhouette's widest diameter "
                f"(Ø{radius * 2:g} mm). Stations are RADII — a page saying "
                f"\"{radius * 2:g} mm across\" supports a radius of "
                f"{radius:g}, not {radius * 2:g}")
    return ""


_CLAIM_STOPWORDS = frozenset(
    "the a an of on at in to and or is are its it this that with from for by "
    "one two one's which side edge edges".split())


def _quote_says(value, quote) -> bool:
    """Whether a quote carries any of the words a non-numeric fact claims.

    A word fact ("on the long edge", "USB-C") is supported by a sentence that
    says at least one of its content words. "Edge" and "side" alone do not
    count — every layout claim has one — so "one short edge" needs "short".
    A value with no content word at all has nothing to check and passes.
    """
    words = {w for w in re.findall(r"[a-z0-9][a-z0-9\-]+", str(value or "").lower())
             if w not in _CLAIM_STOPWORDS and not w.replace(".", "").isdigit()}
    if not words:
        return True
    said = set(re.findall(r"[a-z0-9][a-z0-9\-]+", str(quote or "").lower()))
    said |= {part for w in said for part in w.split("-") if part}
    return bool(words & said)


def _unit_slip(fact: "Fact") -> bool:
    """Mend a `value_mm` that is the value's own number scaled by a power of
    ten, when the quote states the plain number; True when it did.

    20261013_212729 reported "product width = 71.63" with value_mm 71630,
    and seven of its ten rejected facts were that one slip — the phone's
    three sizes among them, off Apple's drawing, which states them bare
    ("PRODUCT WIDTH 71.63"). A number off by exactly 10 or 1000 from the
    value written beside it, that the quote supports as written, has one
    reading.
    """
    if fact.value_mm is None:
        return False
    hit = re.search(r"-?\d+(?:\.\d+)?", fact.value or "")
    if not hit:
        return False
    plain = float(hit.group(0))
    if plain <= 0 or abs(plain - fact.value_mm) < 1e-9:
        return False
    if not any(abs(plain * k - fact.value_mm) <= 1e-6 * max(1.0, fact.value_mm)
               for k in (10.0, 1000.0, 0.1, 0.001)):
        return False
    if not _quote_supports(plain, fact.quote):
        return False
    fact.note = (f"value_mm read as {plain:g} mm, the number in the value — "
                 f"{fact.value_mm:g} was a slip of a power of ten")
    fact.value_mm = plain
    return True


#: A fact field that claims WHERE something is, not how big.
_PLACE_FIELD = re.compile(r"position|centre|center|location|offset|"
                          r"\bfrom\b|distance|placement|\bx\b|\by\b", re.I)
#: Words in a field that say what kind of claim it is, not what it is about.
_FIELD_FILLER = {
    "position", "positions", "centre", "center", "location", "offset",
    "from", "distance", "placement", "the", "and", "of", "to", "mm", "edge",
    "edges", "top", "bottom", "left", "right", "side", "front", "back",
    "rear", "size", "width", "height", "length", "depth", "diameter", "dia",
    "x", "y", "z", "xy", "xyz", "coordinate", "coordinates", "axis", "point",
    "midpoint", "middle", "start", "end", "outer", "inner", "main", "number"}
#: Names one feature goes by on a drawing. A field naming any word of a
#: group is about whatever any other word of it names.
_FEATURE_SYNONYMS = (
    {"usb", "usbc", "port", "connector", "charging", "lightning", "jack",
     "plug", "socket", "receptacle"},
    {"camera", "lens", "lenses", "module", "optics", "plateau", "bump"},
    {"button", "buttons", "key", "keys", "switch", "rocker", "volume",
     "action", "power", "sleep", "wake", "mute"},
    {"speaker", "speakers", "grille", "grill", "audio"},
    {"mic", "mics", "microphone", "microphones"},
    {"screen", "display", "glass", "bezel"},
    {"flash", "led", "torch"},
)


def _about_something_else(field: str, quote: str) -> bool:
    """A claimed PLACE whose quote names none of what it is the place of.

    Only for a field about where a feature is: a size's quote names its
    dimension ("PRODUCT LENGTH 147.64") and is checked elsewhere. A field
    that names nothing particular ("position_1") has nothing to compare, and
    a quote with no words at all is the bare-numbers rule's to report.
    """
    if not _PLACE_FIELD.search(field or ""):
        return False
    said = {w for w in re.findall(r"[a-z]+", (quote or "").lower().replace("-", ""))}
    if not said:
        return False
    subject = {w for w in re.findall(r"[a-z]+", (field or "").lower()
                                     .replace("usb-c", "usbc").replace("_", " "))
               if len(w) > 2 and w not in _FIELD_FILLER}
    if not subject:
        return False
    wanted = set(subject)
    for group in _FEATURE_SYNONYMS:
        if subject & group:
            wanted |= group
    stems = {w.rstrip("s") for w in said}
    return not any(w in said or w.rstrip("s") in stems for w in wanted)


def verify(raw_facts, sources: list[Source], photos=(),
           trusted: tuple[str, ...] = ()) -> list[Fact]:
    """Grade each claimed fact against the pages the harness actually read.

    This is the whole point of the module. An agent asked to "research the
    dimensions" will happily answer from memory — that is what a language model
    does — and a remembered number wearing a URL is *worse* than an admitted
    guess, because everything downstream treats it as looked-up. So the check
    is mechanical: is this quote in the text we fetched, and is this number in
    that quote?

    Degrades in the safe direction throughout. A malformed fact is reported,
    never dropped and never raised over: this runs inside a stage whose entire
    contract is that it cannot fail a run.
    """
    photo_urls = {_normalise(p.url) for p in photos if getattr(p, "ok", False)}
    by_url: dict[str, str] = {}
    corpus: list[tuple[str, str]] = []
    for source in sources:
        if not source.ok:
            continue
        body = _normalise(source.text)
        corpus.append((source.final_url or source.url, body))
        for key in (source.url, source.final_url):
            if key:
                by_url[_normalise(key)] = body

    graded: list[Fact] = []
    for raw in raw_facts or []:
        if not isinstance(raw, dict):
            graded.append(Fact(field="(malformed)", value=str(raw)[:80],
                               status=RECALLED,
                               note="not an object — no source could be checked"))
            continue
        value_mm = raw.get("value_mm")
        if not isinstance(value_mm, (int, float)) or isinstance(value_mm, bool):
            value_mm = None
        fact = Fact(
            field=str(raw.get("field", "") or "?")[:60],
            value=str(raw.get("value", "") or "")[:200],
            source=str(raw.get("source", "") or "")[:400],
            quote=str(raw.get("quote", "") or "")[:400],
            value_mm=float(value_mm) if value_mm is not None else None,
        )
        raw_profile = raw.get("profile_mm")
        profile_problem = ""
        if raw_profile is not None:
            fact.profile_mm, profile_problem = _profile_stations(raw_profile)
            if profile_problem:
                # REPORTED, not dropped: a malformed profile is the researcher
                # having tried to answer the most valuable question there is
                # and got the shape wrong, and silently discarding it looks
                # exactly like never having been asked.
                fact.status = UNSUPPORTED
                fact.note = f"profile_mm is not a silhouette: {profile_problem}"
                graded.append(fact)
                continue
        # Checked BEFORE the quote rules, because an image claim has no quote
        # to give and would otherwise be filed as RECALLED — which would be
        # untrue in the one way that matters: the harness really did fetch that
        # picture in this run, and it can prove which page it came off.
        if _normalise(fact.source) in photo_urls:
            if fact.value_mm is not None or fact.profile_mm is not None:
                fact.status = UNSUPPORTED
                fact.note = ("a photograph has no scale in it, so it cannot "
                             "support a measurement — quote the page text for "
                             "a number")
            else:
                fact.status = OBSERVED
                fact.note = "seen in the photo the harness fetched, not quoted from text"
            graded.append(fact)
            continue

        if not fact.quote or not fact.source:
            fact.status, fact.note = RECALLED, "no page was quoted for this"
            graded.append(fact)
            continue

        needle = _normalise(fact.quote)
        page = by_url.get(_normalise(fact.source))
        found = page is not None and needle in page
        if not found:
            # The quote may still be real and merely CITED WRONG — an agent
            # copying a URL out of a prompt drops a query string or a trailing
            # slash often enough that failing on the citation alone would
            # reject genuine reading. So the whole corpus is searched, and a
            # hit is re-attributed to the page it actually came from: the
            # number is evidence either way, and a citation nobody can follow
            # is the thing that has to be fixed rather than believed.
            for url, body in corpus:
                if needle in body:
                    fact.note = f"cited {fact.source} — actually found on {url}"
                    fact.source = url
                    found = True
                    break
        if not found:
            fact.status = MISQUOTED
            fact.note = ("that sentence is not in the page text the harness read"
                         if page is not None else
                         "no page fetched in this run contains that sentence")
        elif (not _quote_supports(fact.value_mm, fact.quote)
              and not _unit_slip(fact)):
            fact.status = UNSUPPORTED
            fact.note = f"the quote does not contain {fact.value_mm:g} mm"
        elif fact.value_mm is not None and not re.search(r"[A-Za-z]{2,}",
                                                         fact.quote or ""):
            # A QUOTE OF BARE NUMBERS SHOWS THE FIGURE, NOT WHAT IT MEASURES.
            # A drawing's text is dimension labels in drawing order, and live
            # on 2026-10-10 "height = 10.2 mm" came back VERIFIED off the Pi 5
            # drawing — 10.2 is where the Ethernet jack sits; the board with
            # its connectors stands about 17 tall — and a case was specified
            # 11 mm deep. The number travels on as the reading it is.
            fact.status = UNSUPPORTED
            fact.note = ("the quote is only numbers, so it shows the figure is "
                         "on the page but not what it measures")
        elif _about_something_else(fact.field, fact.quote):
            # A POSITION QUOTED OFF ANOTHER FEATURE'S LABEL. A drawing's text
            # is labels and figures in drawing order, so a figure is always
            # near SOME label. 20261013_212729 filed "USB-C port center
            # position = 35.81, 12.45" VERIFIED on "BOTTOM MIC 2 35.81 12.45"
            # — a microphone — and a case was specified round it.
            fact.status = UNSUPPORTED
            fact.note = ("the quote is about something else: it does not "
                         "name the feature whose place the fact claims")
        elif (fact.value_mm is None and fact.profile_mm is None
              and not _quote_says(fact.value, fact.quote)):
            # A WORD CLAIM NEEDS WORDS IN ITS QUOTE. 20261011_051812 came back
            # "usb_ethernet_edge = one short edge" and "gpio_header_edge = the
            # short edge opposite the HDMI" both VERIFIED, quoting "6 49" off
            # the drawing — two numbers that say nothing about any edge, and
            # the second claim is false. The quote was on the page, so the
            # only test it had to pass was passed.
            fact.status = UNSUPPORTED
            fact.note = ("the quote does not say it: none of the words the "
                         "fact claims are in the sentence quoted")
        else:
            # EVERY NUMBER IN THE TABLE, by the same matcher one number goes
            # through. A silhouette is a dozen numbers and a quote is a
            # sentence, so this is a strict bar that most profiles will not
            # clear — which is the honest outcome rather than a shortcoming.
            # An unsupported profile travels on as a guess in those words, like
            # every other unverified fact here, and the alternative is a shape
            # nobody checked arriving with a URL attached, which this module
            # exists to prevent.
            scale = (_profile_scale_problem(fact.profile_mm, fact.quote)
                     if fact.profile_mm else "")
            if scale:
                fact.status = UNSUPPORTED
                fact.note = scale
            elif weak_source(fact.source) and fact.source not in trusted:
                # THE QUOTE IS REAL AND THE PAGE IS NOT EVIDENCE. A marketplace
                # article said "Raspberry Pi 5 dimensions are 65 mm × 30 mm",
                # the check above passed it, and VERIFIED outranks everything
                # a later stage knows — so a case was specified for a board
                # that size. The number still travels, as the guess it is.
                # *trusted* is the pages the USER linked: a shop listing they
                # pointed at is the object they want, whatever the host.
                fact.status = UNSUPPORTED
                fact.note = ("quoted correctly, from a marketplace or "
                             "aggregator page — which states sizes with "
                             "nobody answerable for them")
            else:
                fact.status = VERIFIED
        graded.append(fact)
    return graded


@dataclass
class Research:
    """The finished result of the research stage, as later stages see it."""

    subject: str = ""
    facts: list[Fact] = field(default_factory=list)
    sources: list[Source] = field(default_factory=list)
    photos: list[Photo] = field(default_factory=list)
    summary: str = ""
    skipped: str = ""
    #: Kept so a design file that recorded it still reads.
    coverage: dict[str, str] = field(default_factory=dict)

    def verified(self) -> list[Fact]:
        return [f for f in self.facts if f.verified()]

    def observed(self) -> list[Fact]:
        return [f for f in self.facts if f.status == OBSERVED]

    def unverified(self) -> list[Fact]:
        """The ones that are neither read nor seen — i.e. the guesses.

        OBSERVED is excluded deliberately. It is not evidence for a number and
        the block says so, but filing it under "treat as a guess" would tell
        every later stage to discount a description of the object's actual
        form, which is the whole reason the photo was fetched.
        """
        return [f for f in self.facts
                if not f.verified() and f.status != OBSERVED]

    def read(self) -> list[Source]:
        return [s for s in self.sources if s.ok]

    def dropped(self) -> list[Source]:
        """Pages that were fetched and set aside as not about the subject."""
        return [s for s in self.sources if s.dropped]

    def photo(self) -> Photo | None:
        """The photo to hand downstream, if one was fetched successfully."""
        for shot in self.photos:
            if shot.ok:
                return shot
        return None


#: Most cited PDFs listed under one Wikipedia article.
MAX_CITED_PDFS = 6


def cited_pdfs(source: Source, focus: str = "") -> list[str]:
    """The PDFs a fetched Wikipedia article cites, most relevant first.

    A device's datasheet and drawing are what an article about it cites, and
    the maker's site is often exactly the one that refuses this client (the
    Raspberry Pi site answers 403) while its document server does not. Read
    through Wikipedia's API with the same `_read` guards; archive.org copies
    are dropped when the original is listed. Ranked by how many of *focus*'s
    words the URL contains. [] for any other page, and on any failure.
    """
    page = source.final_url or source.url
    parts = urllib.parse.urlsplit(page)
    if not (parts.hostname or "").endswith("wikipedia.org") \
            or not parts.path.startswith("/wiki/"):
        return []
    title = urllib.parse.unquote(parts.path[len("/wiki/"):])
    got = _read(f"https://{parts.hostname}/w/api.php?action=parse&format=json"
                f"&prop=externallinks&page={urllib.parse.quote(title)}",
                "application/json", ("application/json",), 2_000_000)
    if isinstance(got, str):
        return []
    try:
        links = json.loads(got.raw.decode(got.charset or "utf-8", "replace")
                           )["parse"]["externallinks"]
    except (ValueError, KeyError, TypeError):
        return []
    pdfs = [u for u in links if isinstance(u, str)
            and urllib.parse.urlsplit(u).path.lower().endswith(".pdf")]
    originals = set(pdfs)
    pdfs = [u for u in pdfs if not ("web.archive.org" in u
                                    and any(u.endswith(o) for o in originals
                                            if o != u))]
    words = {w for w in re.findall(r"[a-z0-9]{2,}", focus.lower())}
    score = lambda u: sum(w in u.lower() for w in words)   # noqa: E731
    pdfs.sort(key=score, reverse=True)
    return list(dict.fromkeys(pdfs))[:MAX_CITED_PDFS]
