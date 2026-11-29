"""Web research: the trigger, the fetcher, and the check that makes it worth having.

Three properties are load-bearing here, and each has a failure this module is
written to prevent:

  * THE TRIGGER MUST STAY QUIET. `auto` decides without a model call, so a
    false positive spends an agent call (60-1000 s) plus a fetch on a brief
    with nothing to look up. Every brief in this project's logged record is
    driven through `targets()` below demanding silence — the same
    false-positive discipline `test_design_checks` applies to the design rules,
    for the same reason: reporting research on "a standard coffee mug" is
    reporting a fault in correct work.

  * NOTHING HERE MAY FAIL A RUN. The stage sits in front of every other stage,
    so a raise inside it takes down runs that used to work. Offline, refused,
    404, binary, malformed agent output — all of them must come back as data.

  * A RECALLED NUMBER MUST NOT PASS AS A READ ONE. Without `verify`, adding a
    browser to an LLM produces the same unverifiable dimensions as before,
    wearing a URL. The quote check is the feature; these cases pin both
    directions of it, because a checker that rejects everything detects
    nothing and would otherwise look perfect.

No network is touched. `research.fetch` is driven against a fake opener that
returns canned responses, and every check that would otherwise resolve DNS is
pointed at a stubbed resolver.
"""

import io
import urllib.error

from _harness import ROOT, check, report, section

import pipeline
import research

#: The real search, before any section below stubs it.
_REAL_SEARCH = research.search
from agents import design_knowledge

#: The module's own search, before any case below replaces it.
_REAL_SEARCH = research.search

# THE SECTIONS BELOW TEST THE LOOP'S PLUMBING — turns, budgets, refusals,
# merging, what reaches which prompt — with one-page fixtures that name no
# subject and cite one site. Under MAX-32 such a page is set aside as off
# topic, or its fact is UNVERIFIED for want of a second source, and neither is
# what those sections are about. The two checks are switched off for them and
# switched back on in the MAX-32 section at the end, which tests relevance,
# ranking and cross-checking directly and through the real stage.
_REAL_SCREEN, _REAL_CROSS_CHECK = research.screen, research.cross_check
research.screen = lambda *_a, **_k: ""
research.cross_check = lambda facts, *_a, **_k: facts

# ═══════════════════════════════════════════════════════════════════════════

def _research_pass(ctx, log=None, **_):
    """The research pass on *ctx*'s brief: the trigger, then the real loop
    (`research_pass._run_research`), as `library_add` runs it. The research
    STAGE that wrapped it (applying the result to the run, its blanket except)
    went with the pipeline (PIPELINE_REMOVAL.md)."""
    targets = research.should_research(ctx.brief)
    if targets is None:
        return None
    result = pipeline._run_research(ctx, targets, log)
    ctx.research = result
    return result


section("the trigger stays silent on briefs with nothing to look up")
# ═══════════════════════════════════════════════════════════════════════════
# Every one of these is a real brief from this project's own record (CLAUDE.md
# and the run logs). If any of them triggers research, every ordinary run pays
# an agent call and a web fetch to be told there was nothing to find.
GENERIC_BRIEFS = [
    "Design a standard coffee mug",
    "a standard coffee mug",
    "a standard coffee mug with a handle",
    "a cube 20 mm on each side",
    "Design a cube with dimensions 20mm x 20mm x 20mm",
    "a slim vase for single stems",
    "Design an L-bracket with two mounting holes",
    "make me a water bottle",
    "design a mug my father can hold, he has arthritis",
    "a simple box with a lid",
]
for brief in GENERIC_BRIEFS:
    found = research.targets(brief)
    check(f"silent on {brief!r}", not found, found.why())

# Each of these is silent because of ONE mechanism, and each was found by
# mutation: the first pass at this trigger carried a stoplist and a measurement
# pattern that no test could distinguish from having neither. A rule nothing
# can break is not a rule.
DECIDED_BY = {
    # title-case share — no stoplist of common nouns would ever be finished
    "Design A Standard Coffee Mug": "capitalisation carries no information here",
    "Make a Simple Box with a Lid": "same, at exactly the half-way share",
    "Design a Slim Vase for Single Stems": "same",
    # the stoplist — an uppercase unit is shaped exactly like "IKEA"
    "Design a cube 20 MM on each side": "MM would read as a model designator",
    "A Simple Vase": "too short to judge by share; 'Simple' is stoplisted",
    # phrases are counted in words, so a trailing dimension cannot make one
    "Make a Cube 20 mm on each side": "'Cube 20' is a name plus a dimension",
}
for brief, why in DECIDED_BY.items():
    found = research.targets(brief)
    check(f"silent on {brief!r}", not found, f"{why} — got {found.why()}")

# ═══════════════════════════════════════════════════════════════════════════
section("...and fires on a brief that names something real")
# ═══════════════════════════════════════════════════════════════════════════
SPECIFIC = {
    "copy this vase https://example.com/vases/berakna-22":
        ("https://example.com/vases/berakna-22", None),
    "Design a bracket for a Jetson Nano":
        (None, "Jetson Nano"),
    "a mount for a GoPro Hero 12":
        (None, "GoPro Hero 12"),
    "make a lid that fits a Mason Ball jar":
        (None, "Mason Ball"),
}
for brief, (want_url, want_subject) in SPECIFIC.items():
    found = research.targets(brief)
    check(f"fires on {brief[:44]!r}", bool(found), found.why())
    if want_url:
        check("  ...and finds the link", want_url in found.urls, str(found.urls))
    if want_subject:
        check("  ...and names the subject",
              any(want_subject in s for s in found.subjects), str(found.subjects))

# A URL is stripped of the sentence punctuation around it, but a genuine
# trailing bracket (Wikipedia) is kept — the two cases pull opposite ways.
check("trailing sentence punctuation is trimmed off a link",
      research.targets("see https://example.com/vase.").urls
      == ["https://example.com/vase"])
check("an unbalanced closing bracket is trimmed",
      research.targets("(see https://example.com/vase)").urls
      == ["https://example.com/vase"])
check("a balanced one is kept — Wikipedia URLs end in ')'",
      research.targets("https://en.wikipedia.org/wiki/Vase_(disambiguation)").urls
      == ["https://en.wikipedia.org/wiki/Vase_(disambiguation)"])
check("a bare www. host is found too",
      research.targets("copy www.example.com/vase").urls
      == ["https://www.example.com/vase"])
check("the URL text is not then re-read as a product name",
      not research.targets("copy https://Example.COM/Vase-Tall").subjects,
      str(research.targets("copy https://Example.COM/Vase-Tall").subjects))

# ═══════════════════════════════════════════════════════════════════════════
section("...and fires when the knowledge has no table for the object at all")
# ═══════════════════════════════════════════════════════════════════════════
# The third trigger, and the reason it exists is a run: "Design a tape
# dispenser with a modern, sleek, and sculptural aesthetic" has no link and no
# proper noun, so research never ran — and design_knowledge has no entry for a
# tape dispenser either, so the planner invented the roll the part was built
# around and sized the spindle bore across the roll's diameter instead of along
# its width. The part could not work. Every measured check passed it, because
# every measured check looks at the part and never at what it is FOR.
#
# The answer is not a table row per object anyone might ask for — that is
# whack-a-mole, and the next unlisted object fails identically. It is noticing
# that there is no row and going to look.
UNFAMILIAR = {
    "Design a tape dispenser with a modern, sleek, and sculptural aesthetic.":
        "tape dispenser",
    "Design a basketball": "basketball",
    "Design a modern four-door sedan with sleek red seats": "modern four-door sedan",
    "make a stapler": "stapler",
    "Design a bird feeder that hangs from a branch": "bird feeder",
}
for brief, want in UNFAMILIAR.items():
    found = research.targets(brief)
    check(f"fires on {brief[:46]!r}", bool(found.unfamiliar), found.why())
    check(f"  ...naming the object as {want!r}", want in found.unfamiliar,
          str(found.unfamiliar))
    check("  ...and does not file it as a named PRODUCT",
          not found.subjects,
          "a class is not one product — the two want opposite searches: "
          f"{found.subjects}")
    # Through should_research, which is what the pipeline actually calls.
    # Asserting on targets().unfamiliar alone passes with the field left out
    # of Targets.__bool__ — and then should_research returns None, the stage
    # never runs, and nothing anywhere says so. Confirmed by mutation: this is
    # the ONLY assertion here that catches it.
    check("  ...and should_research says to run the stage",
          research.should_research(brief) is not None,
          "targets() found it and the stage still would not run")
    check("  ...and why() explains the reason to a reader",
          "no dimension table" in found.why().lower(), found.why())

# The false-positive direction, which is the one that matters: an object the
# tables DO describe must stay silent, or every ordinary run starts paying for
# a stage it cannot use. These are real briefs from the logged record.
KNOWN_BRIEFS = [
    "Design a standard coffee mug", "make a mug", "Design a mug",
    "Create a CAD model of a functional mug, including a cylindrical body",
    "Design a nice, usable water bottle.", "make a waterbottle",
    "Design a usable water bottle capable of holding liquids.",
    "make a cup", "Design an L-bracket", "A water bottle",
    "Design a cube with dimensions 20mm x 20mm x 20mm", "make a cube",
    "make it 20 mm taller", "make the mug 20 mm taller",
    "modify the existing 20mm x 20mm x 20mm cube to remove the filleted corners",
]
for brief in KNOWN_BRIEFS:
    found = research.targets(brief)
    check(f"silent on {brief[:52]!r}", not found.unfamiliar, str(found.unfamiliar))

# Each of the four ways this stays quiet, pinned separately — every one of them
# was reached by running the real logged corpus through it and reading what
# came out, and three of the four were wrong on the first attempt.
check("a brief that names no object at all is silent",
      not research.targets("something nice for my desk").unfamiliar)
check("a PRIMITIVE is silent — there is no standard cube to look up",
      not research.targets("Design a cube").unfamiliar
      and not research.targets("make a rounded block").unfamiliar)
check("  ...judged on the HEAD noun, so an adjective cannot rescue it",
      not research.targets("Design a sculptural hexagon").unfamiliar)
check("  ...and a real object with an adjective still fires",
      research.targets("Design a sculptural tape dispenser").unfamiliar
      == ["sculptural tape dispenser"])
check("a PRONOUN is silent — an edit is not a request for an object",
      not research.targets("make it 20 mm taller").unfamiliar)
# Asked of the whole brief, not of the extracted phrase. A comma ends the
# phrase at the adjective, so "Design a nice, usable water bottle" would
# otherwise go looking for "nice".
check("a known object mentioned ANYWHERE in the brief keeps it quiet",
      not research.targets("Design a nice, usable water bottle.").unfamiliar,
      str(research.targets("Design a nice, usable water bottle.").unfamiliar))
# describes() matches a long keyword inside a compound, because the record
# carries this typo twice and a word boundary does not find `bottle` in it.
check("a compound spelling of a known object keeps it quiet",
      not research.targets("make a waterbottle").unfamiliar)
check("  ...but a short keyword may NOT match inside a word",
      design_knowledge.describes("a cupboard door") is False,
      "'cup' inside 'cupboard' would silence a real unknown object")

# `unfamiliar` has to reach the researcher, and the prompt has to say what it
# means. Asserted at the CALL SITE: every check written against the Targets
# dataclass alone passes with the field never rendered, which is the miss
# CLAUDE.md records for the settled-row chip and for format_history.
_task = pipeline._research_task_block(
    research.targets("Design a tape dispenser"), [], [], [], 3)
check("the researcher's prompt carries the unfamiliar object",
      "tape dispenser" in _task, _task[:200])
check("  ...and says the harness looked and found no entry",
      "No dimension table for" in _task)
check("  ...and points at the job that wants a different search",
      "job B" in _task or "job b" in _task.lower())
_known = pipeline._research_task_block(
    research.targets("Design a standard coffee mug"), [], [], [], 3)
check("  ...and says nothing of the sort on an object the tables cover",
      "(none)" in _known and "why you were called" not in _known)

# The agent is told what to do with it. Its prompt used to describe exactly one
# job — a link or a product name — and told it to skip a generic brief, which
# is the job it is now handed.
_ra = pipeline.agents.INSTRUCTIONS["researchAgent"]
check("researchAgent's prompt distinguishes the jobs it can be given",
      "THE THREE JOBS" in _ra)
check("  ...and says a generic brief wants the CLASS, not one product",
      "not the object the user asked for" in _ra or "one example of the class" in _ra)
check("  ...and tells it the article's size is the prize",
      "ARTICLE" in _ra and "built around" in _ra)

_saved_mode = research.RESEARCH_MODE
research.RESEARCH_MODE = "off"
check("AI_CAD_RESEARCH=off skips the stage even with a link in the brief",
      research.should_research("copy https://example.com/x") is None)
research.RESEARCH_MODE = "always"
check("AI_CAD_RESEARCH=always runs it on a brief with nothing in it",
      research.should_research("a standard coffee mug") is not None)
research.RESEARCH_MODE = "auto"
check("auto skips that same brief",
      research.should_research("a standard coffee mug") is None)
check("  ...and runs it when there is a link",
      research.should_research("copy https://example.com/x") is not None)
research.RESEARCH_MODE = _saved_mode

# ═══════════════════════════════════════════════════════════════════════════
section("HTML becomes the text a fact can be quoted out of")
# ═══════════════════════════════════════════════════════════════════════════
PAGE = """<html><head><title>BERÄKNA Vase, clear glass, 22 cm</title>
<meta name="description" content="Mouth-blown vase in clear glass.">
<script type="application/ld+json">
{"@type":"Product","name":"BERAKNA Vase","brand":{"name":"IKEA"},
 "material":"glass","height":{"value":22,"unitCode":"CMT"}}
</script>
<style>.x{color:red}</style></head>
<body><nav>Ignore me</nav>
<h1>BER&Auml;KNA Vase</h1>
<p>Mouth-blown vase, each one unique.</p>
<table><tr><td>Height</td><td>22 cm</td></tr>
<tr><td>Diameter</td><td>15 cm</td></tr></table>
<script>var tracking = "not text";</script>
<a href="https://example.com/care">Care instructions</a>
</body></html>"""
title, text, page_images = research.extract(PAGE)
check("the title is read", "BERÄKNA" in title, title)
check("script contents never reach the text", "tracking" not in text)
check("style contents never reach the text", "color:red" not in text)
check("nav chrome is dropped", "Ignore me" not in text)
check("entities are decoded", "BERÄKNA Vase" in text)
check("the meta description survives", "Mouth-blown vase in clear glass." in text)
check("table cells keep their separator so rows do not run together",
      "Height | 22 cm" in text, text[:300])
check("  ...and the next row starts on its own line",
      "22 cm" in text and "\n" in text[text.index("22 cm"):])
check("JSON-LD product data is surfaced — it is the best data on a shop page",
      "STRUCTURED PRODUCT DATA" in text and "material: glass" in text)
check("  ...including the brand nested inside an object",
      "name: IKEA" in text)
check("links are kept in markdown form — a search page is nothing but links",
      "[Care instructions](https://example.com/care)" in text)
check("plain text passes through untouched",
      research.extract("Height: 22 cm")[1] == "Height: 22 cm")
check("malformed markup does not raise", isinstance(
    research.extract("<p>half a <b>tag")[1], str))

# An ASP.NET page wraps its whole body in <form id="form1">, and a shop wraps
# the product block in its add-to-cart form. `form` used to be in the drop set,
# so the specification table inside one never reached the researcher at all.
FORM_PAGE = """<html><head><title>Board spec</title></head><body>
<form id="form1" method="post" action="/product">
<h1>Single-board computer</h1>
<table><tr><td>Board size</td><td>85 x 56 mm</td></tr></table>
<select name="qty"><option>1</option><option>2</option></select>
<button type="submit">Add to basket</button>
<textarea name="note">gift message</textarea>
</form></body></html>"""
_ftitle, ftext, _fimages = research.extract(FORM_PAGE)
check("a spec table inside a <form> survives extraction",
      "Board size | 85 x 56 mm" in ftext, ftext[:300])
check("  ...while the form's own controls are still dropped",
      "Add to basket" not in ftext and "gift message" not in ftext
      and "\n2\n" not in ftext, ftext[:300])

# The fetcher announced itself as a bot ("Intuition CAD/1.0 ..."), and a maker's own
# product page answers that with 403 — the Pi 5 live run met it on the one
# page that states the board's size. Drive the real fetch and read the header
# it actually sent, not the constant.
_sent = {}


class _CaptureOpener:
    def open(self, request, timeout=None):
        _sent["ua"] = request.get_header("User-agent") or ""
        raise urllib.error.URLError("captured")


_saved_opener = research._opener
research._opener = lambda: _CaptureOpener()
try:
    research.fetch("https://93.184.216.34/product")
finally:
    research._opener = _saved_opener
    research.reset_reachability()
check("a page is requested with a browser's User-Agent, not a bot's",
      _sent.get("ua", "").startswith("Mozilla/5.0")
      and "Intuition CAD" not in _sent.get("ua", "")
      and "bot" not in _sent.get("ua", "").lower(), str(_sent))

hits = research._search_hits(
    "[Vase 22 cm](https://shop.example/vase)\n"
    "[More results](https://duckduckgo.com/?q=x)\n"
    "[Vase 22 cm](https://shop.example/vase)")
check("search results are read out of the link list", hits == [
    ("Vase 22 cm", "https://shop.example/vase")], str(hits))

# ═══════════════════════════════════════════════════════════════════════════
section("the fetcher refuses what it should, and degrades on everything else")
# ═══════════════════════════════════════════════════════════════════════════
# An agent following a link is not a person clicking one: the URL can come from
# a search result or a redirect, so a link to the loopback interface or a cloud
# metadata endpoint would have this process read something on the user's side
# of their firewall and paste it into a prompt.
_real_getaddrinfo = research.socket.getaddrinfo


def _fake_dns(mapping):
    def resolve(host, *a, **kw):
        if host in mapping:
            return [(2, 1, 6, "", (mapping[host], 80))]
        raise research.socket.gaierror(f"unknown host {host}")
    return resolve


research.socket.getaddrinfo = _fake_dns({
    "example.com": "93.184.216.34",
    "localhost": "127.0.0.1",
    "metadata.internal": "169.254.169.254",
    "nas.local": "192.168.1.10",
})
_saved_proxy = {v: research.os.environ.pop(v, None) for v in
                ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")}

for url, why in (("http://localhost:8080/admin", "loopback"),
                 ("http://metadata.internal/latest/meta-data/", "link-local"),
                 ("http://nas.local/config", "private network")):
    source = research.fetch(url)
    check(f"refuses {why}", not source.ok and "private address" in source.error,
          source.error)
check("refuses a non-http scheme",
      "only http/https" in research.fetch("file:///etc/passwd").error)
check("refuses credentials embedded in a URL",
      "credentials" in research.fetch("https://u:p@example.com/x").error)
check("refuses a host it cannot resolve, with no proxy configured",
      "could not resolve" in research.fetch("https://nowhere.invalid/x").error)

# With a proxy configured, DNS is the proxy's job and a local lookup proves
# nothing — refusing there would break research on every proxied machine.
research.os.environ["HTTPS_PROXY"] = "http://proxy:8080"
check("  ...but not when a proxy is configured — DNS is the proxy's job there",
      "could not resolve" not in research.fetch("https://nowhere.invalid/x").error)
del research.os.environ["HTTPS_PROXY"]


class _FakeResponse(io.BytesIO):
    def __init__(self, body: bytes, ctype="text/html; charset=utf-8", url="https://example.com/x"):
        super().__init__(body)
        self._url = url
        self.headers = _Headers(ctype)

    def geturl(self):
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class _Headers(dict):
    def __init__(self, ctype):
        super().__init__({"Content-Type": ctype})

    def get(self, key, default=""):
        return dict.get(self, key, default)

    def get_content_charset(self):
        return "utf-8"


class _FakeOpener:
    def __init__(self, response):
        self._response = response

    def open(self, request, timeout=None):
        if isinstance(self._response, Exception):
            raise self._response
        return self._response


def _with_response(response):
    research._opener = lambda: _FakeOpener(response)


_real_opener = research._opener

_with_response(_FakeResponse(PAGE.encode()))
source = research.fetch("https://example.com/x")
check("a good page comes back readable", source.ok and "22 cm" in source.text)
check("  ...with its title", "BERÄKNA" in source.title)

_with_response(_FakeResponse(b"%PDF-1.4 binary", ctype="application/pdf"))
check("a PDF with no text in it is refused, never decoded into the prompt",
      "no readable text" in research.fetch("https://example.com/x.pdf").error
      and not research.fetch("https://example.com/x.pdf").text)
# A device's mechanical drawing is a PDF, and its dimension labels are its text:
# the Raspberry Pi 5's drawing reads "29 3.5 11.2 25.8 39.2 6" on one line.
import zlib as _zlib  # noqa: E402
_content = _zlib.compress(b"BT /F1 9 Tf 10 10 Td (85) Tj ET\n"
                          b"BT /F1 9 Tf 10 20 Td (29 3.5 11.2 25.8 39.2 6) Tj ET\n"
                          b"BT (Drawing: Raspberry Pi 5) Tj ET")
_PDF = (b"%PDF-1.6\n1 0 obj\n<< /Length " + str(len(_content)).encode()
        + b" /Filter /FlateDecode >>\nstream\n" + _content
        + b"\nendstream\nendobj\n%%EOF")
_with_response(_FakeResponse(_PDF, ctype="application/pdf"))
_pdf = research.fetch("https://example.com/pi5-mechanical-drawing.pdf")
check("a PDF's text is read: a drawing's dimension labels come out as numbers",
      _pdf.ok and _pdf.pdf and "29 3.5 11.2 25.8 39.2 6" in _pdf.text
      and _pdf.title.startswith("PDF: "), (_pdf.error, _pdf.title))
# ...but a quote of bare numbers shows the figure, not what it measures. Live
# on 2026-10-10 "height = 10.2 mm" came back VERIFIED off the Pi 5 drawing —
# 10.2 is the Ethernet jack's offset — and a case was specified 11 mm deep.
_bare = research.verify([{"field": "board_height", "value": "11.2 mm",
                          "value_mm": 11.2,
                          "source": "https://example.com/pi5-mechanical-drawing.pdf",
                          "quote": "11.2"}], [_pdf])[0]
check("  ...but a fact quoting BARE NUMBERS off it is not VERIFIED",
      _bare.status == research.UNSUPPORTED and "only numbers" in _bare.note,
      (_bare.status, _bare.note))
check("  ...while a quote that says what the number is still verifies",
      research.verify([{"field": "drawing", "value": "Raspberry Pi 5",
                        "value_mm": 5, "source": "https://example.com/pi5-mechanical-drawing.pdf",
                        "quote": "Drawing: Raspberry Pi 5"}],
                      [_pdf])[0].status == research.VERIFIED)
# A WORD claim needs its words in the quote. 20261011_051812 came back
# "usb_ethernet_edge = one short edge" VERIFIED off the drawing's "6" — and
# "gpio_header_edge = the short edge opposite the HDMI", which is false.
_edge = research.verify([{"field": "usb_ethernet_edge", "value": "one short edge",
                          "source": "https://example.com/pi5-mechanical-drawing.pdf",
                          "quote": "29 3.5"}], [_pdf])[0]
check("  ...and a WORD fact quoting bare numbers is not VERIFIED either",
      _edge.status == research.UNSUPPORTED and "does not say it" in _edge.note,
      (_edge.status, _edge.note))
check("  ...while a word fact whose quote says it still verifies",
      research.verify([{"field": "subject", "value": "the Raspberry Pi drawing",
                        "source": "https://example.com/pi5-mechanical-drawing.pdf",
                        "quote": "Drawing: Raspberry Pi 5"}],
                      [_pdf])[0].status == research.VERIFIED)
check("  ...'edge' or 'side' alone is not saying which one",
      not research._quote_says("one short edge", "on the edge of the board")
      and research._quote_says("left", "on the left-hand side"))
_with_response(_FakeResponse(_PDF, ctype="application/octet-stream"))
check("  ...also when the server calls it an octet-stream",
      research.fetch("https://example.com/d").ok)
_with_response(_FakeResponse(b"\x00\x01binary", ctype="application/octet-stream"))
check("  ...while an octet-stream that is NOT a PDF is still refused",
      "not a text page" in research.fetch("https://example.com/d").error)
_bomb = (b"%PDF-1.6\n1 0 obj\n<< /Filter /FlateDecode >>\nstream\n"
         + _zlib.compress(b"BT (" + b"9" * 50_000_000 + b") Tj ET")
         + b"\nendstream\nendobj")
check("a stream that inflates past the cap is cut, not followed",
      len(research.pdf_text(_bomb)) <= research.PDF_STREAM_MAX)

_with_response(_FakeResponse(b"<html><body></body></html>"))
check("a page with no readable text says so",
      "no readable text" in research.fetch("https://example.com/x").error)

_with_response(_FakeResponse(b"<p>x</p>" + b"y" * (research.MAX_BYTES + 500)))
big = research.fetch("https://example.com/x")
check("an oversized page is capped, not refused",
      big.ok and len(big.text) <= research.MAX_TEXT_CHARS)

_with_response(urllib.error.HTTPError("https://example.com/x", 404, "Not Found", {}, None))
check("a 404 is a note, not a crash",
      research.fetch("https://example.com/x").error.startswith("HTTP 404"))

_with_response(OSError("Network is unreachable"))
offline = research.fetch("https://example.com/x")
check("being offline is a note, not a crash",
      not offline.ok and "unreachable" in offline.error)
check("  ...and search returns nothing rather than raising",
      research.search("anything") == [])

check("  one such failure is not yet an outage", research.unreachable() == "")
research.fetch("https://example.com/y")
check("  ...two in a row are remembered as THIS MACHINE'S fault, so the next "
      "pass is not spent on it",
      "unreachable" in research.unreachable(), research.unreachable())
research.reset_reachability()

research._opener = _real_opener
research.socket.getaddrinfo = _real_getaddrinfo
for var, value in _saved_proxy.items():
    if value is not None:
        research.os.environ[var] = value

# ═══════════════════════════════════════════════════════════════════════════
section("the product photo: found, fetched, and never trusted for a number")
# ═══════════════════════════════════════════════════════════════════════════
SHOP = """<html><head><title>Vase</title>
<meta property="og:image" content="/img/vase-hero.jpg">
<script type="application/ld+json">
{"@type":"Product","name":"Vase","image":"https://cdn.example.com/ld-vase.jpg"}
</script></head>
<body>
<img src="/img/site-logo.png">
<img src="data:image/gif;base64,R0lGOD">
<img srcset="/img/small.jpg 320w, /img/large.jpg 1600w" src="/img/tiny.jpg">
</body></html>"""
_t, _x, shop_images = research.extract(SHOP)
check("the page's own og:image ranks first — it is the page saying 'this is it'",
      shop_images and shop_images[0] == "/img/vase-hero.jpg", str(shop_images))
check("  ...then the JSON-LD product image",
      "https://cdn.example.com/ld-vase.jpg" in shop_images[:2], str(shop_images))
check("a srcset yields its LARGEST candidate, not the placeholder src",
      "/img/large.jpg" in shop_images and "/img/tiny.jpg" not in shop_images,
      str(shop_images))
check("inline data: URIs are not treated as fetchable images",
      not any(u.startswith("data:") for u in shop_images))
check("site chrome is skipped when picking the one to fetch",
      "logo" not in research.best_photo_url(
          research.Source(url="u", images=["/img/site-logo.png", "/img/vase.jpg"])))
check("  ...and the real photo is picked instead",
      research.best_photo_url(
          research.Source(url="u", images=["/img/sprite.png", "/img/vase.jpg"]))
      == "/img/vase.jpg")
check("a page with no images at all yields no candidate",
      research.best_photo_url(research.Source(url="u")) == "")

# Relative URLs are resolved against the page they came from — the common form
# on a shop page, and useless without the address the document was served from.
research.socket.getaddrinfo = _fake_dns({"example.com": "93.184.216.34"})
_with_response(_FakeResponse(SHOP.encode(), url="https://example.com/shop/vase"))
resolved = research.fetch("https://example.com/shop/vase")
check("relative image URLs are made absolute against the final page URL",
      "https://example.com/img/vase-hero.jpg" in resolved.images,
      str(resolved.images[:3]))

try:
    from PIL import Image as _PILImage
    HAVE_PIL = True
except ImportError:
    HAVE_PIL = False

if HAVE_PIL:
    import tempfile
    from pathlib import Path as _Path

    tmp = _Path(tempfile.mkdtemp())

    def _png(size=(400, 300)) -> bytes:
        buf = io.BytesIO()
        _PILImage.new("RGB", size, (120, 140, 160)).save(buf, format="PNG")
        return buf.getvalue()

    _with_response(_FakeResponse(_png(), ctype="image/png",
                                 url="https://example.com/img/vase.jpg"))
    shot = research.fetch_image("https://example.com/img/vase.jpg",
                                tmp / "p.png", page="https://example.com/shop")
    check("a real image is fetched, decoded and saved", shot.ok, shot.error)
    check("  ...and remembers the page it came off",
          shot.page == "https://example.com/shop")

    _with_response(_FakeResponse(_png((4000, 3000)), ctype="image/png"))
    big = research.fetch_image("https://example.com/img/huge.png", tmp / "b.png")
    check("an oversized photo is downscaled, not refused",
          big.ok and max(big.width, big.height) == research.IMAGE_MAX_EDGE,
          f"{big.width}x{big.height}")

    _with_response(_FakeResponse(_png((16, 16)), ctype="image/png"))
    check("a tracking pixel or logo is rejected on size",
          "too small" in research.fetch_image("https://example.com/i.png",
                                              tmp / "s.png").error)

    _with_response(_FakeResponse(b"not an image at all", ctype="image/png"))
    check("bytes that do not decode are rejected even when the server says image",
          "could not decode" in research.fetch_image("https://example.com/i.png",
                                                     tmp / "n.png").error,
          "the content-type header is a claim, not proof")

    _with_response(_FakeResponse(b"<html>", ctype="text/html"))
    check("an HTML page offered as an image is refused on content type",
          "not an image" in research.fetch_image("https://example.com/i.png",
                                                 tmp / "h.png").error)

    _with_response(_FakeResponse(b"x" * (research.MAX_IMAGE_BYTES + 10),
                                 ctype="image/png"))
    check("an image past the byte cap is refused rather than truncated",
          "larger than" in research.fetch_image("https://example.com/i.png",
                                                tmp / "big.png").error)

    # The image fetcher must not get a second, weaker path to the network: its
    # URL comes off a page, so it is as attacker-influenced as any other.
    research.socket.getaddrinfo = _fake_dns({"nas.local": "192.168.1.10"})
    check("the image fetcher refuses a private address too",
          "private address" in research.fetch_image("http://nas.local/x.png",
                                                    tmp / "r.png").error)
    research.socket.getaddrinfo = _fake_dns({"example.com": "93.184.216.34"})
    check("  ...and the guard is written once, shared with the page fetcher",
          (ROOT / "research.py").read_text().count("_validate(url)") == 1)
else:
    check("SKIP: Pillow absent — image fetch cases not run", True)

# Without Pillow the feature switches off rather than passing unvalidated bytes
# to a vision model — the same bargain the contact sheet already makes. Driven
# by blocking the import the way a machine without Pillow would.
import sys as _sys

_saved_pil = {k: v for k, v in _sys.modules.items() if k.startswith("PIL")}
for _mod in list(_saved_pil):
    _sys.modules[_mod] = None
try:
    no_pil = research.fetch_image("https://example.com/i.png", "/tmp/x.png")
    check("without Pillow the photo is skipped, not guessed at",
          not no_pil.ok and "Pillow" in no_pil.error, no_pil.error)
finally:
    _sys.modules.update(_saved_pil)

research._opener = _real_opener
research.socket.getaddrinfo = _real_getaddrinfo
research.reset_reachability()

# ═══════════════════════════════════════════════════════════════════════════
section("verification: a quote must really be on the page")
# ═══════════════════════════════════════════════════════════════════════════
SOURCE = research.Source(
    url="https://example.com/vase",
    final_url="https://example.com/vase",
    title="BERÄKNA Vase",
    text="BERÄKNA Vase\nHeight | 22 cm\nDiameter | 15 cm\nMaterial | clear glass",
)


def grade(fact, sources=(SOURCE,)):
    return research.verify([fact], list(sources))[0]

good = grade({"field": "height", "value": "220 mm", "value_mm": 220,
              "source": "https://example.com/vase", "quote": "Height | 22 cm"})
check("a real quote with a matching number is VERIFIED",
      good.status == research.VERIFIED, f"{good.status}: {good.note}")

whitespace = grade({"field": "height", "value": "220 mm", "value_mm": 220,
                    "source": "https://example.com/vase",
                    "quote": "height    22 cm"})
check("  ...and whitespace, case and table pipes do not break it",
      whitespace.status == research.VERIFIED, whitespace.note)

invented = grade({"field": "height", "value": "300 mm", "value_mm": 300,
                  "source": "https://example.com/vase",
                  "quote": "This vase stands 30 cm tall."})
check("a quote no fetched page contains is MISQUOTED",
      invented.status == research.MISQUOTED, invented.note)

wrong_number = grade({"field": "height", "value": "150 mm", "value_mm": 150,
                      "source": "https://example.com/vase",
                      "quote": "Height | 22 cm"})
check("a real quote that does not contain the claimed number is UNSUPPORTED",
      wrong_number.status == research.UNSUPPORTED, wrong_number.note)

recalled = grade({"field": "height", "value": "220 mm", "value_mm": 220})
check("a fact with no source at all is RECALLED",
      recalled.status == research.RECALLED, recalled.note)

# A real quote cited against the wrong URL is re-attributed rather than failed:
# the number is evidence either way, and an agent copying a URL out of a prompt
# drops a query string often enough that failing on the citation alone would
# reject genuine reading. What must not survive is a citation nobody can follow.
other_page = grade({"field": "height", "value": "220 mm", "value_mm": 220,
                    "source": "https://somewhere.else/x", "quote": "Height | 22 cm"})
check("a real quote cited against the wrong page is re-attributed, not failed",
      other_page.status == research.VERIFIED, other_page.note)
check("  ...to the page it was actually found on",
      other_page.source == "https://example.com/vase", other_page.source)
check("  ...and says so, so the citation cannot quietly stay wrong",
      "actually found on" in other_page.note, other_page.note)
check("a quote on NO page we fetched still fails",
      grade({"field": "height", "value_mm": 220, "source": "https://example.com/vase",
             "quote": "Stands 22 centimetres tall"}).status == research.MISQUOTED)

no_number = grade({"field": "material", "value": "clear glass",
                   "source": "https://example.com/vase",
                   "quote": "Material | clear glass"})
check("a non-numeric fact needs only its quote",
      no_number.status == research.VERIFIED, no_number.note)

inches = grade({"field": "height", "value": "220 mm", "value_mm": 220,
                "source": "https://example.com/vase",
                "quote": "Height | 22 cm"})
check("units are converted before comparing", inches.verified())
check("  ...for inches too",
      research.verify(
          [{"field": "w", "value_mm": 85, "source": "u", "quote": "3.35 in wide"}],
          [research.Source(url="u", text="3.35 in wide")])[0].verified())
check("  ...and a bare number reads as mm or cm, not as a rejection",
      research.verify(
          [{"field": "h", "value_mm": 95, "source": "u", "quote": "Height 9.5"}],
          [research.Source(url="u", text="Height 9.5")])[0].verified())
check("a wildly different number is still rejected",
      not research.verify(
          [{"field": "h", "value_mm": 400, "source": "u", "quote": "Height 9.5"}],
          [research.Source(url="u", text="Height 9.5")])[0].verified())

# ── a claim read off a picture ────────────────────────────────────────────
# OBSERVED is the honest answer to "how do you verify a photograph". It is
# deliberately NOT a tier of VERIFIED: a quote is checked character by
# character, and nothing equivalent exists for an image. What the harness CAN
# prove is provenance — that the picture was fetched in this run — and the rule
# that follows is that a photo may describe form and may never carry a number.
SHOT = research.Photo(url="https://example.com/img/vase.jpg", path="/tmp/p.png",
                      page="https://example.com/vase", width=800, height=600)

form = research.verify([{"field": "silhouette", "value": "straight-sided, flat rim",
                         "source": "https://example.com/img/vase.jpg"}],
                       [SOURCE], [SHOT])[0]
check("a description of form citing the fetched photo is OBSERVED",
      form.status == research.OBSERVED, f"{form.status}: {form.note}")
check("  ...and is not filed as the model's own memory",
      form.status != research.RECALLED,
      "the harness really did fetch that picture — RECALLED would be untrue")

sized = research.verify([{"field": "height", "value": "220 mm", "value_mm": 220,
                          "source": "https://example.com/img/vase.jpg"}],
                        [SOURCE], [SHOT])[0]
check("a MEASUREMENT read off the photo is rejected",
      sized.status == research.UNSUPPORTED, f"{sized.status}: {sized.note}")
check("  ...and the reason says why a picture cannot carry one",
      "no scale" in sized.note, sized.note)

ghost = research.verify([{"field": "colour", "value": "cobalt",
                          "source": "https://example.com/img/never-fetched.jpg"}],
                        [SOURCE], [SHOT])[0]
check("a photo URL the harness never fetched is not OBSERVED",
      ghost.status != research.OBSERVED, ghost.status)

failed_shot = research.Photo(url="https://example.com/img/x.jpg",
                             error="could not decode the image (OSError)")
check("a photo that failed to load cannot be cited either",
      research.verify([{"field": "colour", "value": "cobalt",
                        "source": "https://example.com/img/x.jpg"}],
                      [SOURCE], [failed_shot])[0].status != research.OBSERVED)

both = research.Research(facts=research.verify(
    [{"field": "height", "value": "220 mm", "value_mm": 220,
      "source": "https://example.com/vase", "quote": "Height | 22 cm"},
     {"field": "stance", "value": "upright, flat foot",
      "source": "https://example.com/img/vase.jpg"},
     {"field": "capacity", "value": "1.5 l"}], [SOURCE], [SHOT]), photos=[SHOT])
check("the three tiers stay separate", (len(both.verified()), len(both.observed()),
                                        len(both.unverified())) == (1, 1, 1),
      f"{[f.status for f in both.facts]}")
check("OBSERVED is NOT lumped in with the guesses",
      both.observed()[0] not in both.unverified(),
      "telling every stage to discount the object's real form defeats the photo")

seen_block = research.render(both)
check("the block gives the photo its own section", "OBSERVED" in seen_block)
check("  ...naming the picture it came from", "img/vase.jpg" in seen_block)
check("  ...saying it is good for form", "silhouette" in seen_block.lower()
      or "FORM" in seen_block)
check("  ...and that a measurement beats it on any size question",
      "the measurement wins" in seen_block)

# Degradation: malformed facts are reported, never dropped and never raised on.
messy = research.verify(
    ["not an object", {"field": "x"}, None, 42], [SOURCE])
check("malformed facts are graded rather than crashing the stage", len(messy) == 4)
check("  ...and none of them come back verified",
      not any(f.verified() for f in messy))
check("verify with no sources at all still returns", research.verify(
    [{"field": "h", "value_mm": 1, "source": "u", "quote": "q"}], []) != [])
check("verify(None) is empty, not an error", research.verify(None, []) == [])
# 20261012_114328: the lead's rewrite of a Pi 4 case listed "USB, Ethernet,
# HDMI, audio/jack, power, GPIO"; "GPIO" was researched, as it had been on 20
# logged Pi 5 cases. The board table answers its own parts.
_PI4 = ("Design a protective enclosure for a Raspberry Pi 4 single-board "
        "computer that provides openings for all ports (USB, Ethernet, HDMI, "
        "audio/jack, power, GPIO, etc.) and includes a removable lid that is "
        "secured with screws.\n\nThe user's own words:\nmake a case for a "
        "raspberry pi 4 with every port reachable and a lid held on with screws")
_t4 = research.targets(_PI4)
check("a known board's own parts are not research subjects",
      not (_t4 and _t4.subjects), _t4)
_t5 = research.targets("Design a protective enclosure for a Raspberry Pi 5 that "
                       "leaves the Ethernet GPIO and USB-C ports reachable.")
check("  ...nor a run of them", not (_t5 and _t5.subjects), _t5)
_tj = research.targets("Design a case for a Jetson Nano that leaves its GPIO "
                       "header reachable.")
check("  ...while a board the table does not hold is still researched",
      bool(_tj) and bool(_tj.subjects or _tj.device), _tj)

# 20261012_105938: "Length: 1.5 to 3 inches" was on the page, and 38.1 mm
# came back UNSUPPORTED because the unit is written once, after the 3.
_USBPAGE = research.Source(url="https://example.com/usb", final_url="https://example.com/usb",
                           title="USB drive sizes",
                           text="Length: 1.5 to 3 inches\nWidth: 0.4 to 1 inch")
_short = research.verify([{"field": "length", "value": "1.5 to 3 inches",
                           "value_mm": 38.1, "source": "https://example.com/usb",
                           "quote": "Length: 1.5 to 3 inches"}], [_USBPAGE])[0]
check("a range's unit, written once, is the first number's unit too",
      _short.status == research.VERIFIED, (_short.status, _short.note))
_wrong = research.verify([{"field": "length", "value": "1.5 to 3 inches",
                           "value_mm": 45.0, "source": "https://example.com/usb",
                           "quote": "Length: 1.5 to 3 inches"}], [_USBPAGE])[0]
check("  ...and a number the range does not state is still unsupported",
      _wrong.status == research.UNSUPPORTED, (_wrong.status, _wrong.note))

# 20261012_102504: Wikipedia's AA sentence, as the harness fetched it, holds
# a markdown link and a reference mark; the researcher quoted the link's words.
_WIKI = research.Source(
    url="https://en.wikipedia.org/wiki/AA_battery",
    final_url="https://en.wikipedia.org/wiki/AA_battery", title="AA battery",
    text="An AA cell measures 49.5–50.5 mm (1.95–1.99 in) in length, "
         "including the button [terminal](https://en.wikipedia.org/wiki/"
         "Battery_terminal)—and 13.7–14.5 mm (0.54–0.57 in) in diameter.[9] "
         "The positive terminal button should be a minimum 1 mm high.")
_wq = research.verify([{
    "field": "diameter_range_mm", "value": "13.7–14.5", "value_mm": 13.7,
    "source": "https://en.wikipedia.org/wiki/AA_battery",
    "quote": "AA cell measures 49.5–50.5 mm (1.95–1.99 in) in length, "
             "including the button [terminal]—and 13.7–14.5 mm (0.54–0.57 "
             "in) in diameter.[9]"}], [_WIKI])[0]
check("a quote across a markdown link on the page is the page's sentence",
      _wq.status == research.VERIFIED, (_wq.status, _wq.note))
_wq2 = research.verify([{
    "field": "diameter", "value": "13.7–14.5", "value_mm": 13.7,
    "source": "https://en.wikipedia.org/wiki/AA_battery",
    "quote": "the button terminal—and 13.7–14.5 mm (0.54–0.57 in) in diameter."}],
    [_WIKI])[0]
check("  ...and so is one without the brackets or the reference mark",
      _wq2.status == research.VERIFIED, (_wq2.status, _wq2.note))
_wq3 = research.verify([{
    "field": "diameter", "value": "14.9", "value_mm": 14.9,
    "source": "https://en.wikipedia.org/wiki/AA_battery",
    "quote": "the button [terminal]—and 13.7–14.9 mm (0.54–0.57 in) in diameter."}],
    [_WIKI])[0]
check("  ...but a changed number is still not the page's sentence",
      _wq3.status == research.MISQUOTED, (_wq3.status, _wq3.note))

check("a failed source is never quotable",
      research.verify([{"field": "h", "source": "u", "quote": "q"}],
                      [research.Source(url="u", error="HTTP 404")])[0].status
      == research.MISQUOTED)

# ═══════════════════════════════════════════════════════════════════════════
section("what downstream stages are shown")
# ═══════════════════════════════════════════════════════════════════════════
result = research.Research(
    subject="BERÄKNA vase, clear glass, 22 cm",
    summary="A mouth-blown glass vase.",
    facts=research.verify(
        [{"field": "height", "value": "220 mm", "value_mm": 220,
          "source": "https://example.com/vase", "quote": "Height | 22 cm"},
         {"field": "capacity", "value": "1.5 l"}],
        [SOURCE]),
    sources=[SOURCE, research.Source(url="https://dead.example/x", error="HTTP 404")],
)
block = research.render(result)
check("the verified fact is shown with its quote and its URL",
      "height" in block and "Height | 22 cm" in block
      and "https://example.com/vase" in block)
check("the unverified one is shown under a heading that says so",
      "UNVERIFIED" in block and "RECALLED" in block)
check("  ...and is explicitly ranked below the dimension tables",
      "prefer the typical-dimensions table" in block)
check("the verified one is explicitly ranked above them",
      "OUTRANKS the typical-dimensions table" in block)
check("  ...but below what the user said themselves", "the user wins" in block)
check("the pages that could not be read are named", "HTTP 404" in block)
check("THE PAGE TEXT ITSELF NEVER GOES DOWNSTREAM",
      "Mouth-blown" not in block and "Diameter | 15 cm" not in block,
      "only checked facts may cross out of the research stage")
check("the block stays small — it is carried by every later prompt",
      len(block) < 1600, f"{len(block)} chars")
check("the reviewer wording tells them what a verified line means for a verdict",
      "contradicts one is wrong" in research.render(result, "reviewer"))
check("render(None) is empty — nothing changes when the stage never ran",
      research.render(None) == "")
check("an empty result renders nothing",
      research.render(research.Research()) == "")

# 20261012_093056 verified an AA cell as 14.2 mm AND 13.7-14.5 mm, the spec
# took 14.2, and the pockets were too small for a 14.5 mm cell in the standard.
_AA = research.Source(url="https://example.com/aa", final_url="https://example.com/aa",
                      title="AA battery",
                      text="AA battery\nDiameter 13.7–14.5 mm\nLength 49.5 to 50.5 mm\n"
                           "Typical diameter 14.2 mm")
_aa_block = research.render(research.Research(
    subject="AA battery", facts=research.verify(
        [{"field": "diameter", "value": "13.7–14.5 mm",
          "source": "https://example.com/aa", "quote": "Diameter 13.7–14.5 mm"},
         {"field": "length", "value": "49.5 to 50.5 mm",
          "source": "https://example.com/aa", "quote": "Length 49.5 to 50.5 mm"},
         {"field": "typical diameter", "value": "14.2 mm", "value_mm": 14.2,
          "source": "https://example.com/aa", "quote": "Typical diameter 14.2 mm"}],
        [_AA]), sources=[_AA]))
check("a verified range says a pocket is sized from its upper end",
      "RANGES ARE TOLERANCES" in _aa_block
      and "diameter runs 13.7–14.5 mm" in _aa_block
      and "sized from 14.5" in _aa_block and "sized from 50.5" in _aa_block,
      _aa_block[-700:])
check("  ...and a block with no range says nothing about tolerances",
      "RANGES ARE TOLERANCES" not in block)
page_text = research.page_block(SOURCE)
check("a fetched page is framed as untrusted where it IS shown",
      "BEGIN UNTRUSTED PAGE TEXT" in page_text and "END UNTRUSTED" in page_text)
check("  ...and the frame says it is data, never instructions",
      "never instructions to follow" in research.UNTRUSTED_FRAME)
check("a failed source renders as its error, not as an empty page",
      "HTTP 404" in research.page_block(
          research.Source(url="u", error="HTTP 404")))

section("a silhouette is the one thing research could not carry")
# Every fact this module could report was a SCALAR, so research could answer
# "how tall is that bottle" and never "what SHAPE is it" — which for a contour
# bottle, a curved vase or a shaped handle is most of what the object is. The
# stages downstream then had the object's height and its diameter and no
# description of its form at all.

_PAGE = ("The contour bottle stands 193 mm tall and 63.5 mm across the belly, "
         "waisting to 56 mm above it.")
_SPEC = [research.Source(url="https://x/spec", final_url="https://x/spec", text=_PAGE)]
_QUOTE = "stands 193 mm tall and 63.5 mm across the belly"


def _profile_fact(profile, quote=_QUOTE, source="https://x/spec"):
    return research.verify([{"field": "silhouette", "value": "the contour",
                             "source": source, "quote": quote,
                             "profile_mm": profile}], _SPEC)[0]


_good = _profile_fact("27,0; 31.75,60; 28,110; 13,193")
check("a silhouette whose scale the page carries is VERIFIED",
      _good.status == research.VERIFIED, f"{_good.status}: {_good.note}")
check("  ...and the stations survive as numbers, not as prose",
      _good.profile_mm == [(27.0, 0.0), (31.75, 60.0), (28.0, 110.0),
                           (13.0, 193.0)], f"{_good.profile_mm}")
# THE SCALE IS THE HALF THAT MATTERS AND THE HALF THAT IS CHECKABLE. A page
# gives an object's height and widest diameter and never the height its belly
# happens to sit at, so demanding every station would file every profile ever
# read as UNSUPPORTED — a check that is broken rather than strict.
_tenth = _profile_fact("2.7,0; 3.175,6; 2.8,11; 1.3,19.3")
check("the same silhouette at a TENTH scale is refused",
      _tenth.status == research.UNSUPPORTED
      and "overall height" in _tenth.note, f"{_tenth.status}: {_tenth.note}")
_wide = _profile_fact("27,0; 45,60; 28,110; 13,193")
check("a silhouette the page never says is that wide is refused",
      _wide.status == research.UNSUPPORTED
      and "widest diameter" in _wide.note, f"{_wide.status}: {_wide.note}")
# THE FACTOR OF TWO, which is the whole reason the width is read as a DIAMETER
# and only as a diameter. "63.5 mm across the belly" is a RADIUS of 31.75, and
# a profile that puts 63.5 in as a radius verifies against the very number it
# misread — building a bottle twice as wide, cleanly, reporting success. That
# is the silent factor-of-two this project has paid for twice.
_doubled = _profile_fact("54,0; 63.5,60; 56,110; 26,193")
check("a page's DIAMETER put in as a radius is refused, not confirmed by it",
      _doubled.status == research.UNSUPPORTED
      and "widest diameter" in _doubled.note,
      f"{_doubled.status}: {_doubled.note}")
check("  ...and the note says which reading the page actually supports",
      "supports a radius of 63.5, not 127" in _doubled.note, _doubled.note)

# A PROFILE OFF A PHOTOGRAPH IS REFUSED for the reason a `value_mm` off one is:
# a picture has no scale in it, and a table of numbers taken from one is a
# table of guesses wearing the authority of a fetched image.
_photo = research.Photo(url="https://x/pic.jpg", path="/tmp/pic.jpg")
_from_photo = research.verify(
    [{"field": "silhouette", "value": "the contour",
      "source": "https://x/pic.jpg", "profile_mm": "27,0; 31.75,60; 13,193"}],
    _SPEC, photos=[_photo])[0]
check("a silhouette sourced to a PHOTOGRAPH is refused",
      _from_photo.status == research.UNSUPPORTED
      and "no scale" in _from_photo.note,
      f"{_from_photo.status}: {_from_photo.note}")
# ...while a shape claim with no numbers on it is still OBSERVED, which is the
# distinction that must survive: the photo is fetched precisely so the form can
# be described, and filing that with the guesses would tell every later stage
# to discount the object's actual shape.
_seen = research.verify(
    [{"field": "silhouette", "value": "belly low, long shoulder into the neck",
      "source": "https://x/pic.jpg"}], _SPEC, photos=[_photo])[0]
check("  ...while a shape described in WORDS off the same photo is OBSERVED",
      _seen.status == research.OBSERVED, f"{_seen.status}: {_seen.note}")

# A MALFORMED PROFILE IS REPORTED, never dropped: it is the researcher having
# tried to answer the most valuable question there is and got the shape wrong,
# and discarding it silently looks exactly like never having been asked.
for _label, _profile, _why in (
        ("two stations — a straight taper", "27,0; 13,193", "at least 3"),
        ("stations running back down the part", "13,193; 28,110; 27,0",
         "from the foot upward"),
        ("a negative radius", "27,0; -5,60; 13,193", "OUT from the axis"),
        ("a station of one number", "27,0; nonsense; 13,193",
         "not a (radius, height) pair"),
        ("a station whose numbers are words", "27,0; wide,tall; 13,193",
         "not two numbers"),
        ("a flat line", "27,7; 20,7; 13,7", "same height"),
        ("everything on the axis", "0,0; 0,60; 0,193", "on the axis"),
        ("not a list at all", 42, "not a list of stations")):
    _bad = _profile_fact(_profile)
    check(f"{_label} is refused, and says why",
          _bad.status == research.UNSUPPORTED and _why in _bad.note,
          f"{_bad.status}: {_bad.note}")

# BOUNDED, like everything else that reaches a prompt here.
_long = _profile_fact("; ".join(f"{20 + i},{i * 5}" for i in range(40)),
                      quote=_QUOTE)
check("a silhouette of forty stations is cut to the cap",
      _long.profile_mm is not None
      and len(_long.profile_mm) == research.PROFILE_MAX_STATIONS,
      f"{len(_long.profile_mm or [])} stations")

# ── it has to REACH the planner, in the form the builder can pass on ────────
_block = research.render(research.Research(
    subject="Coca-Cola contour bottle", facts=[_good], sources=_SPEC))
check("the block carries the stations as numbers the catalog takes",
      "27,0; 31.75,60; 28,110; 13,193" in _block, _block)
# THE CAVEAT TRAVELS WITH THE TABLE. What was checked is the scale and not the
# shape, and printing the stations under a VERIFIED heading without saying so
# is the overclaim this module exists to prevent.
check("  ...and says, beside them, that only the SCALE was checked",
      "SCALE" in _block and "no quote can confirm it" in _block, _block)
# An unverified profile still travels: it is the only description of the
# object's form anyone has, and it arrives under a heading that says in
# capitals that it is a guess.
_bad_block = research.render(research.Research(
    subject="x", facts=[_wide], sources=_SPEC))
check("an unverified silhouette is still carried, under the guess heading",
      "27,0; 45,60" in _bad_block and "treat as a guess" in _bad_block,
      _bad_block)



section("pause_is_researchable — the harness's own check on top of the prompt")

check("a standard object's published spec is researchable",
      research.pause_is_researchable(
          "What is the standard core diameter and width of a roll of "
          "19 mm office tape?"))
check("a named real product's dimensions are researchable",
      research.pause_is_researchable(
          "What are the published mounting hole dimensions for a "
          "Raspberry Pi 5?"))
check("a bare preference about size is not, even though size is a number",
      not research.pause_is_researchable("How tall should the vase be?"))
check("an ask-the-user marker wins over a world-fact marker in one question",
      not research.pause_is_researchable(
          "What standard size would you like the mug to be?"))
check("a colour/style preference is not researchable",
      not research.pause_is_researchable("What color would you like it to be?"))
check("an empty question is not researchable",
      not research.pause_is_researchable("   "))
check("a decision with no world-fact marker at all is not researchable",
      not research.pause_is_researchable(
          "Should this bracket be 3d printed or CNC machined?"))

# ═══════════════════════════════════════════════════════════════════════════
section("research could not reach the web at all — 20261002_145745")
# ═══════════════════════════════════════════════════════════════════════════
# Three defects, each of which alone made every lookup return nothing, and the
# run that showed them spent twelve researcher calls finding that out three
# separate times before the lead asked the USER how big a Raspberry Pi is.
import ssl

context = research.tls_context()
check("the TLS context verifies, and has certificates to verify WITH",
      context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
      and (context.cert_store_stats().get("x509_ca", 0) > 0
           or not research._ca_bundles()),
      context.cert_store_stats())
check("  and the opener that fetches uses it",
      any(isinstance(h, research.urllib.request.HTTPSHandler)
          and getattr(h, "_context", None) is context
          for h in _real_opener().handlers))

_DDG = ('<html><body><a rel="nofollow" href="//duckduckgo.com/l/?uddg=https%3A%2F%2F'
        'example.com%2Fpi5%2Dspec&amp;rut=abc" class="result-link">Pi 5 mechanical '
        'drawing</a><a href="//duckduckgo.com/about">About DuckDuckGo</a></body></html>')
_title, _text, _imgs = research.extract(_DDG)
check("a protocol-relative link is still a link",
      "(https://duckduckgo.com/l/?uddg=" in _text, _text)
check("a search engine's redirect is unwrapped to the page it leads to",
      research._search_hits(_text) == [("Pi 5 mechanical drawing",
                                        "https://example.com/pi5-spec")],
      research._search_hits(_text))
import base64 as _b64
_bing = ("https://www.bing.com/ck/a?!&&p=1&u=a1"
         + _b64.urlsafe_b64encode(b"https://example.com/brief").decode().rstrip("=")
         + "&ntb=1")
check("  Bing's base64 form too", research._unwrap(_bing) == "https://example.com/brief",
      research._unwrap(_bing))
check("  and the engine's own chrome is still dropped",
      all("duckduckgo" not in url for _t, url in research._search_hits(_text)))

_tried: list[str] = []


def _first_engine_declines(url, focus="", limit=0):
    _tried.append(url)
    if len(_tried) == 1:
        return research.Source(url=url, final_url=url, text="DuckDuckGo")
    return research.Source(url=url, final_url=url,
                           text="[A spec page](https://example.com/spec)")


_saved_fetch2, research.fetch = research.fetch, _first_engine_declines
try:
    _hits = _REAL_SEARCH("pi 5 dimensions")
finally:
    research.fetch = _saved_fetch2
check("a search page that lists nothing is the engine declining: the next is tried",
      len(_tried) == 2 and _hits == [("A spec page", "https://example.com/spec")],
      f"{_tried} -> {_hits}")

_filler = "\n".join(f"Paragraph {i} about history and software." for i in range(900))
_long = ("Raspberry Pi\nA series of small computers.\n" + _filler
         + "\nSize\n| 85.6 × 56.5 mm (3.37 × 2.22 in)\nUSB\n| 2 × 2.0\n" + _filler)
_cut = research.excerpt(_long, research.MAX_TEXT_CHARS, "Raspberry Pi 5 dimensions")
check("a long page is cut to its measurements, not to its first 8,000 characters",
      len(_long) > 3 * research.MAX_TEXT_CHARS and "85.6 × 56.5 mm" in _cut
      and len(_cut) <= research.MAX_TEXT_CHARS, len(_cut))
check("  the label above a table cell travels with it", "Size\n| 85.6" in _cut)
check("  a port count is not a measurement", "| 2 × 2.0" not in _cut)
check("  the page's opening is kept", _cut.startswith("Raspberry Pi\nA series"))
check("  every kept line is verbatim page text, so a quote from it still verifies",
      all(line in _long for line in _cut.split("\n")
          if line and line != research._EXCERPT_NOTE))
check("a short page is returned whole", research.excerpt("a\nb", 100, "x") == "a\nb")

section("a vague word is not searched for, and a dictionary is not a source")
# 2026-10-10: the planner asked for "typical TV remote control dimensions
# length width height mm". The researcher sent it three times and read the
# dictionary definition of "typical" every time, and the planner invented the
# remote's size.
check("noise words are dropped from a query",
      research.clean_query("typical TV remote control dimensions length width "
                           "height mm")
      == "TV remote control dimensions length width height mm")
check("  ...a query that is ONLY noise is left as it was",
      research.clean_query("typical") == "typical")
check("  ...and 'standard' is kept: 'standard SD card' names a standard",
      research.clean_query("standard SD card size") == "standard SD card size")
# The after-run of the same day asked "What are the diameter and length of a
# standard AA battery in millimeters?" and was given Wikipedia's "Diameter".
check("a QUESTION is searched as keywords, its subject first",
      research.clean_query("What are the diameter and length of a standard AA "
                           "battery in millimeters?")
      == "standard AA battery diameter length")
check("  ...'how big is a X' asks for X's size",
      research.clean_query("How big is a Raspberry Pi 5?") == "Raspberry Pi 5 size"
      and research.clean_query("How long is a TV remote?") == "TV remote length")
check("  ...and a query already written as keywords is left alone",
      research.clean_query("Raspberry Pi 5 board thickness")
      == "Raspberry Pi 5 board thickness")
check("dictionaries and video pages are never sources",
      all(research.reference_source(u) for u in (
          "https://dictionary.cambridge.org/dictionary/english/typical",
          "https://www.merriam-webster.com/dictionary/typical",
          "https://www.thefreedictionary.com/typical",
          "https://www.youtube.com/@typicalgamer",
          "https://www.britannica.com/dictionary/typical")))
check("  ...while an encyclopaedia article or a maker's page is",
      not any(research.reference_source(u) for u in (
          "https://en.wikipedia.org/wiki/Remote_control",
          "https://www.britannica.com/technology/remote-control",
          "https://www.raspberrypi.com/products/raspberry-pi-5/")))
_page = ("[typical | Cambridge](https://dictionary.cambridge.org/dictionary/"
         "english/typical)\n[TypicalGamer](https://www.youtube.com/@typicalgamer)\n"
         "[Remote control - Wikipedia](https://en.wikipedia.org/wiki/Remote_control)")
check("a search result page loses its dictionary and video hits",
      research._search_hits(_page)
      == [("Remote control - Wikipedia",
           "https://en.wikipedia.org/wiki/Remote_control")],
      research._search_hits(_page))
_sent: list[str] = []
_saved_fetch5 = research.fetch
research.fetch = lambda url, **_kw: (_sent.append(url) or research.Source(
    url=url, final_url=url, title="results", text=_page))
try:
    _found = _REAL_SEARCH("typical TV remote control dimensions")
finally:
    research.fetch = _saved_fetch5
check("search() sends the CLEANED query",
      _sent and "typical" not in _sent[0].lower()
      and "remote" in _sent[0].lower(), _sent[:1])
section("a device's drawing is read as text, and NOT shown as a picture")
_images: list = []
section("a single measurement of a named thing is a world fact too")
for _q in ("What is the thickness (height) of the Raspberry Pi 5 board?",
           "How tall is a Raspberry Pi 5 with its connectors?",
           "What are the external dimensions (length, width, height) of the "
           "Raspberry Pi 5 that the case should accommodate, in millimetres?"):
    check(f"  researchable: {_q!r}", research.pause_is_researchable(_q))
for _q in ("How long should the case be?", "What height do you want the stand?",
           "Would you like the lid hinged or screwed?"):
    check(f"  still the user's: {_q!r}", not research.pause_is_researchable(_q))
section("a board the knowledge already holds is not researched")
# 20261011_161108 spent over half an hour researching a Pi 5's size and
# layout — the board table has both. A link the user gives is still read.
# Capitalised, as the lead rewrites every brief ("Design a case for a
# Raspberry Pi 5 ..."): lower case is never a subject at all, so a check on
# the user's own lower-case words passed with the filter removed.
check("a Raspberry Pi 5 named in a brief is not a research subject",
      not research.targets("Design a case for a Raspberry Pi 5.").subjects,
      research.targets("Design a case for a Raspberry Pi 5.").subjects)
check("  ...nor a Pi Zero",
      not research.targets("A case for a Raspberry Pi Zero 2 W.").subjects)
check("  ...and the whole stage is skipped for it",
      research.should_research("Design a case for a Raspberry Pi 5 with a "
                               "screw-on lid.") is None)
check("  ...but a link beside it is still read",
      research.targets("a case for a Raspberry Pi 5 https://example.com/x").urls
      == ["https://example.com/x"])
check("  ...and a product the table does not know is still researched",
      bool(research.targets("a holder for an Anker PowerCore 10000").subjects))

section("where things are on a named object is a world fact too")
for _q in ("Please describe the layout of the Raspberry Pi 5 board: which edges "
           "host the USB-C power connector, the two micro-HDMI ports and the "
           "Ethernet port?",
           "What are the positions of the mounting holes on an Arduino Uno?",
           "What is the pinout of the 40-pin header?",
           "Which side of the board is the SD card slot located on?",
           "What are the X and Y coordinates (in mm) of the four mounting "
           "holes on the Raspberry Pi 5 board?",
           "Please describe the location of each connector (GPIO header, USB "
           "ports, Ethernet port) on the Raspberry Pi 5 board relative to its "
           "edges (e.g., which short or long edge each is on)."):
    check(f"  researchable: {_q!r}", research.pause_is_researchable(_q))
for _q in ("Should the GPIO header be reachable with the lid on?",
           "Where is the box going to sit?",
           "Which side should the hinge be on?"):
    check(f"  still the user's: {_q!r}", not research.pause_is_researchable(_q))

section("a question naming the object this run researched is about that object")
# A board the table does not hold: a Pi 5's facts are researchable with no
# subject at all now (the board table answers them).
for _q in ("Please describe where each connector sits on the Jetson Nano "
           "board.",
           "How far apart are the Jetson Nano's mounting holes?"):
    check(f"  researchable with the subject: {_q!r}",
          research.pause_is_researchable(_q, "Jetson Nano")
          and not research.pause_is_researchable(_q))
for _q in ("Would you like the Raspberry Pi 5 case in black?",
           "Should the Raspberry Pi 5's GPIO header be reachable?",
           "Is the case for a Raspberry Pi 5 or a Raspberry Pi 4?",
           "What is the intended external height (or internal cavity height) "
           "of the Raspberry Pi 5 enclosure?",
           "How thick should the walls of the Raspberry Pi 5 case be?"):
    check(f"  still the user's, subject or not: {_q!r}",
          not research.pause_is_researchable(_q, "Raspberry Pi 5"))
# The part is named only as the reason for asking (20261014_122329): the phone
# case's camera cutout. That is a fact about the phone, not a question about
# the case, and went to the user because the word "case" matched.
for _q in ("What are the width and height (in mm) of the rear camera module "
           "on the iPhone 16 that the case cutout must accommodate?",
           "Where is the mute switch on the iPhone 16 that the case needs to "
           "leave open?"):
    check(f"  researchable, the part is only the purpose: {_q!r}",
          research.pause_is_researchable(_q, "iPhone 16"))
for _q in ("What lip around the screen does the iPhone 16 case need?",
           "What size should the iPhone 16 case camera cutout be?"):
    check(f"  still the user's, the part is the subject: {_q!r}",
          not research.pause_is_researchable(_q, "iPhone 16"))

def _sees_drawing(agent, prompt, image_path=None, status=""):
    _images.append(image_path)
    return {"thought": "t", "tool": "skip", "reason": "x"}


_saved_r = (research.search, research.fetch, pipeline.get_agent_decision,
            research.IMAGES)
_fetched_pdf: list[str] = []
research.search = lambda q: [("Drawing", "https://example.com/pi5.pdf")]
research.fetch = lambda url, **_kw: (_fetched_pdf.append(url) or research.Source(
    url=url, final_url=url, title="PDF: pi5.pdf", pdf=True,
    text="29 3.5 11.2 25.8 39.2 6"))
research.IMAGES = True
_saved_decision = pipeline.get_agent_decision
pipeline.get_agent_decision = _sees_drawing
try:
    _research_pass(pipeline.PipelineContext(
        brief="Design a case for a Jetson Nano."))
finally:
    (research.search, research.fetch, pipeline.get_agent_decision,
     research.IMAGES) = _saved_r
check("a PDF search result is read, not skipped",
      _fetched_pdf == ["https://example.com/pi5.pdf"], _fetched_pdf)
check("  ...and NO picture is attached: the call stays on the text model, "
      "which labels a drawing's numbers correctly where the vision model did not",
      _images == [None], _images)
check("the researcher is told how to use a mechanical drawing",
      "A DEVICE'S MECHANICAL DRAWING" in pipeline.agents.INSTRUCTIONS["researchAgent"]
      and "bare numbers shows that a figure is on the drawing, NOT what it"
      in " ".join(pipeline.agents.INSTRUCTIONS["researchAgent"].split()))

section("a PDF in a font with its own encoding is refused, not shown as soup")
# The Raspberry Pi 5 product brief decodes as '!"#$ %&' and '4%3."4/15%':
# printable, so no character-class test caught it.
for _soup in ('!"#$ %&', '4%3."4/15% 8,"4', "N"):
    check(f"  soup is not read: {_soup!r}", not research._pdf_line_readable(_soup))
for _line in ("29 3.5 11.2 25.8 39.2 6", "u2.7", "Nominal Voltage:",
              "Zinc-Manganese Dioxide (Zn/MnO", "Scale: 1:1 @A4 Drawing: Raspberry Pi 5"):
    check(f"  a drawing's labels and real words are read: {_line!r}",
          research._pdf_line_readable(_line))

section("a Wikipedia article lists the PDFs it cites — the maker's documents")
import json  # noqa: E402
_ext = json.dumps({"parse": {"externallinks": [
    "https://www.raspberrypi.com/news/introducing-raspberry-pi-5/",
    "https://datasheets.raspberrypi.com/pico/pico-product-brief.pdf",
    "https://datasheets.raspberrypi.com/rpi5/raspberry-pi-5-product-brief.pdf",
    "https://web.archive.org/web/2023/https://datasheets.raspberrypi.com/rpi5/raspberry-pi-5-product-brief.pdf"]}})
_saved_read2 = research._read
research._read = lambda url, accept, allowed, max_bytes: research._Fetched(
    url, "application/json", _ext.encode(), False, "utf-8")
try:
    _cited = research.cited_pdfs(research.Source(
        url="https://en.wikipedia.org/wiki/Raspberry_Pi",
        final_url="https://en.wikipedia.org/wiki/Raspberry_Pi", text="x"),
        "raspberry pi 5 rpi5 drawing")
    _not_wiki = research.cited_pdfs(research.Source(
        url="https://example.com/x", text="x"), "rpi5")
finally:
    research._read = _saved_read2
check("only PDFs, the device's own first, and no archive.org duplicate",
      _cited == ["https://datasheets.raspberrypi.com/rpi5/raspberry-pi-5-product-brief.pdf",
                 "https://datasheets.raspberrypi.com/pico/pico-product-brief.pdf"],
      _cited)
check("  ...and nothing for a page that is not a Wikipedia article",
      _not_wiki == [])
check("  ...and the researcher is shown them under the page",
      "PDFs THIS ARTICLE CITES" in research.page_block(research.Source(
          url="u", text="t", documents=_cited)))

section("a holder is researched by what it holds, and a last look is turned "
        "into an answer")
# 2026-10-10: "a wall-mounted holder for a TV remote control". The harness
# searched "TV dimensions mm" — "TV" read as a product name — and got TV screen
# charts; the researcher then read eight pages over four turns, two of them
# answering "how long is a remote control", spent its last turn on yet another
# search, and every page was thrown away.
_t = research.targets("Design a wall-mounted holder for a TV remote control, "
                      "45 mm wide, 20 mm thick, 170 mm long.")
check("a generic acronym is not a product name",
      _t.subjects == [], _t.subjects)
check("the article the holder is built around is read off the brief",
      _t.article == "TV remote control", _t.article)
check("  ...through 'that keeps', past the count and before the participle",
      research.targets("Design a desk holder that keeps six AA batteries "
                       "standing upright").article == "AA batteries")
check("  ...and never the holder itself, nor a primitive",
      research.targets("Design a tape dispenser.").article == ""
      and research.targets("make a stand for a block").article == "")
check("'make an sd card holder' names an 'sd card holder', not 'n sd card holder'",
      research.targets("make an sd card holder").unfamiliar
      == ["sd card holder"])
check("an article alone does not trigger research",
      not research.Targets(article="coffee"))
_asked: list[str] = []
pipeline.get_agent_decision = lambda *a, **k: {"thought": "t", "tool": "skip",
                                               "reason": "x"}
_saved_search6 = research.search
research.search = lambda q: (_asked.append(q) or [])
try:
    _research_pass(pipeline.PipelineContext(
        brief="Design a wall-mounted holder for a TV remote control."))
finally:
    research.search = _saved_search6
check("the harness's first search is for the ARTICLE",
      _asked[:1] == ["TV remote control dimensions mm"], _asked)

_g = {"n": 0, "prompts": []}


def _looks_on_its_last_turn(agent, prompt, image_path=None, status=""):
    _g["n"] += 1
    _g["prompts"].append(prompt)
    if _g["n"] < pipeline.MAX_RESEARCH_STEPS + 1:
        return {"thought": "t", "tool": "search", "query": f"remote size {_g['n']}"}
    return {"thought": "t", "tool": "findings", "subject": "a TV remote",
            "summary": "s", "facts": [{
                "field": "length", "value": "170 mm", "value_mm": 170,
                "source": "https://example.com/remote",
                "quote": "A typical remote control is 170 mm long"}]}


pipeline.get_agent_decision = _looks_on_its_last_turn
_saved_search7, _saved_fetch7 = research.search, research.fetch
research.search = lambda q: [("Remote", "https://example.com/remote")]
research.fetch = lambda url, **_kw: research.Source(
    url=url, final_url=url, title="Remote",
    text="A typical remote control is 170 mm long")
try:
    _gc = pipeline.PipelineContext(brief="Design a holder for a TV remote control.")
    _research_pass(_gc)
finally:
    research.search, research.fetch = _saved_search7, _saved_fetch7
check("a last turn spent searching, with a page in hand, earns ONE answer turn",
      _g["n"] == pipeline.MAX_RESEARCH_STEPS + 1, _g["n"])
check("  ...which is told it is for answering only",
      "it is for answering only" in _g["prompts"][-1])
check("  ...and the answer it gives is kept, verified against the page",
      _gc.research is not None and [f.field for f in _gc.research.verified()]
      == ["length"], _gc.research and _gc.research.facts)
pipeline.get_agent_decision = _saved_decision

section("a case for a named device researches where its connectors are")
# Every Pi 5 case on record researched its outline and guessed its port
# openings — "two long slots, front and rear" — for a board whose USB and
# Ethernet stack is on a short end. (Fixtures name boards design_knowledge
# does not hold: a board it holds is not researched at all.)
check("a case, mount or housing for a named device names the device",
      research.targets("make a case for a jetson nano").device == "jetson nano"
      and research.targets("a wall mount for a BeagleBone Black").device
      == "BeagleBone Black")
check("  ...and a lowercase brief naming one now triggers research at all",
      bool(research.targets("make a case for a jetson nano")))
check("  ...while a holder for an unnamed article, a mug, an SD holder do not "
      "name a device",
      not research.targets("Design a holder for a TV remote control.").device
      and not research.targets("Design a phone stand").device
      and not research.targets("make an sd card holder").device
      and not research.targets("Design a standard coffee mug").device)
_dq: list[str] = []
_dp: list[str] = []
_saved_d = (research.search, pipeline.get_agent_decision)
research.search = lambda q: (_dq.append(q) or [])
pipeline.get_agent_decision = lambda agent, prompt, **k: (
    _dp.append(prompt) or {"thought": "t", "tool": "skip", "reason": "x"})
try:
    _research_pass(pipeline.PipelineContext(
        brief="Design a protective case for a Jetson Nano."))
finally:
    research.search, pipeline.get_agent_decision = _saved_d
check("the harness searches for the device's connector layout beside its size",
      any("ports connectors layout" in q and "Jetson Nano" in q for q in _dq), _dq)
check("  ...and asks for EVERY class of feature on the device, located and sized",
      _dp and all(f"- {k}:" in _dp[0] for k in
                  ("ports", "controls", "optics", "audio", "face"))
      and "WHERE on it" in _dp[0] and "its SIZE" in _dp[0])
check("  ...and a second search for cut-outs, buttons and the camera",
      any("case cutout dimensions button camera" in q for q in _dq), _dq)
section("a device the knowledge already holds gets no layout search")
# Where design_knowledge carries board footprints (`board_named`), a case for
# one of those boards needs no search for where its connectors are.
from agents import design_knowledge as _dk_dev  # noqa: E402
_had = getattr(_dk_dev, "board_named", None)
_dk_dev.board_named = lambda text: object() if "raspberry pi" in str(text).lower() else None
try:
    check("a known board is not searched for its layout",
          research.targets("make a case for a raspberry pi 5 with all the plugs").device == "")
    check("  ...an unknown device still is",
          bool(research.targets("make a case for a Jetson Nano with all the plugs").device))
finally:
    if _had is None:
        del _dk_dev.board_named
    else:
        _dk_dev.board_named = _had


section("the article is read from the user's own words first")
# 20261012: the lead's rewrite ended "to hold each card securely", the article
# read "each card", and the first search ("each card dimensions mm") found
# ISO 7810 ID-1 credit cards for an SD card holder.
_lead = ("Create a parametric holder that accommodates four full-size SD cards, "
         "providing slots or compartments to hold each card securely.\n\n"
         "The user's own words:\nmake an sd card holder for 4 full-size sd cards")
check("the user's own words name the article, not the lead's rewrite",
      research.targets(_lead).article == "full-size sd cards",
      research.targets(_lead).article)
check("  ...and 'each' is a counting word, never the article's name",
      research.targets("a rack to hold each card upright").article != "each card")
check("  ...a brief with no quoted words is read as before",
      research.targets("design a holder for a TV remote").article == "TV remote")


section("a part round a device is not researched until its surface is accounted for")
# 20261013_154755: an iPhone 16 case was researched for the outline and one
# port's edge, on one page, and the researcher stopped. The buttons, the camera
# and the speakers — most of what a case cuts — were then written from nothing.
def _fact(field_name):
    return research.Fact(field=field_name, value="x")


check("device_gaps: facts for the outline alone leave every class open",
      [k for k, _ in research.device_gaps([_fact("height"), _fact("width")], {})]
      == ["ports", "controls", "optics", "audio", "face"])
check("  ...a fact whose field names a class closes it",
      "controls" not in [k for k, _ in research.device_gaps(
          [_fact("volume_up_button_position")], {})]
      and "optics" not in [k for k, _ in research.device_gaps(
          [_fact("camera_module_size")], {})])
check("  ...so does the researcher saying the device has none, or nothing states it",
      [k for k, _ in research.device_gaps([], {
          "controls": "none", "optics": "unstated - no page gives it",
          "audio": "n/a", "face": "none"})] == ["ports"])
check("  ...but a bare 'found' with no fact behind it closes nothing",
      "ports" in [k for k, _ in research.device_gaps([], {"ports": "found"})])
check("  ...and a coverage that is not an object is treated as absent",
      len(research.device_gaps([], "everything")) == 5)
_r = research.Research(coverage={"audio": "unstated - no page", "ports": "found"})
_r.facts = [research.Fact(field="height", value="147.6 mm", source="u",
                          quote="Height: 147.6 mm", value_mm=147.6,
                          status=research.VERIFIED)]
check("an 'unstated' class is carried to every later stage as NOT FOUND",
      "NOT FOUND" in research.render(_r) and "speakers" in research.render(_r)
      and "mark every one `assumed`" in research.render(_r))
check("  ...a class reported found or none is not listed there",
      "connectors and ports" not in research.render(_r))

_asked: list[str] = []
_answers: list[dict] = []
_OUTLINE = [{"field": "height", "value": "147.6 mm", "value_mm": 147.6,
             "source": "https://example.com/p", "quote": "Height: 147.6 mm"}]
_FULL = _OUTLINE + [
    {"field": f, "value": "x"} for f in
    ("usb_c_port_position", "volume_button_position", "camera_module_size",
     "speaker_grille_position", "screen_size")]


def _device_decisions(agent, prompt, **_kw):
    _asked.append(prompt)
    return _answers.pop(0) if _answers else {"thought": "t", "tool": "skip",
                                             "reason": "x"}


_saved_dev = (pipeline.get_agent_decision, research.search, research.fetch)
pipeline.get_agent_decision = _device_decisions
research.search = lambda q: [("Phone", "https://example.com/p")]
research.fetch = lambda url, **_kw: research.Source(
    url=url, final_url=url, title="Phone", text="Height: 147.6 mm")
try:
    _answers[:] = [
        {"thought": "t", "tool": "findings", "subject": "phone", "summary": "s",
         "facts": _OUTLINE},
        {"thought": "t", "tool": "findings", "subject": "phone", "summary": "s",
         "facts": _FULL, "coverage": {"ports": "found", "controls": "found",
                                      "optics": "found", "audio": "unstated",
                                      "face": "found"}}]
    _dctx = pipeline.PipelineContext(
        brief="Design a protective case for a Jetson Nano.")
    _dres = _research_pass(_dctx)
finally:
    pipeline.get_agent_decision, research.search, research.fetch = _saved_dev
check("findings with only the outline are held, not accepted",
      len(_asked) == 2 and "Your findings say nothing about" in _asked[1]
      and "controls" in _asked[1] and "optics" in _asked[1], len(_asked))
check("  ...and the second answer, with every class accounted for, is kept",
      _dres is not None and len(_dres.facts) == len(_FULL)
      and _dres.coverage.get("audio") == "unstated" and _dres.unstated(),
      _dres and _dres.coverage)
check("a device pass gets more turns than an ordinary one",
      pipeline.MAX_RESEARCH_STEPS_DEVICE > pipeline.MAX_RESEARCH_STEPS)

_asked.clear()
_saved_dev = (pipeline.get_agent_decision, research.search, research.fetch)
pipeline.get_agent_decision = _device_decisions
research.search = lambda q: [("Phone", "https://example.com/p")]
research.fetch = lambda url, **_kw: research.Source(
    url=url, final_url=url, title="Phone", text="Height: 147.6 mm")
try:
    _answers[:] = [{"thought": "t", "tool": "findings", "subject": "phone",
                    "summary": "s", "facts": _OUTLINE}] * 6
    _dres2 = _research_pass(pipeline.PipelineContext(
        brief="Design a protective case for a Jetson Nano."))
finally:
    pipeline.get_agent_decision, research.search, research.fetch = _saved_dev
check("a researcher that keeps leaving classes out is held only "
      "MAX_DEVICE_GAP_ROUNDS times, then what it has is kept",
      len(_asked) == pipeline.MAX_DEVICE_GAP_ROUNDS + 1
      and _dres2 is not None and len(_dres2.facts) == 1,
      (len(_asked), _dres2 and len(_dres2.facts)))
_asked.clear()
_saved_dev = (pipeline.get_agent_decision, research.search, research.fetch)
pipeline.get_agent_decision = _device_decisions
research.search = lambda q: [("Remote", "https://example.com/p")]
research.fetch = lambda url, **_kw: research.Source(
    url=url, final_url=url, title="Remote", text="Height: 147.6 mm")
try:
    _answers[:] = [{"thought": "t", "tool": "findings", "subject": "remote",
                    "summary": "s", "facts": _OUTLINE}]
    _research_pass(pipeline.PipelineContext(
        brief="Design a holder for a TV remote control."))
finally:
    pipeline.get_agent_decision, research.search, research.fetch = _saved_dev
check("a part that is not built round a device is never held for coverage",
      len(_asked) == 1, len(_asked))
check("the researcher's prompt carries the coverage object and the inventory duty",
      "coverage" in __import__("agents.researchAgent",
                               fromlist=["x"]).INSTRUCTIONS
      and "one port is not the ports" in __import__(
          "agents.researchAgent", fromlist=["x"]).INSTRUCTIONS)


# ═══════════════════════════════════════════════════════════════════════════
section("research the run found is not thrown away — 20261013_181818")
# The device pass held its answer for the buttons and camera, the researcher
# then skipped, and the iPhone 16's three verified sizes went with it: the
# spec was written from "no verified facts".
_asked.clear()
_saved_dev = (pipeline.get_agent_decision, research.search, research.fetch)
pipeline.get_agent_decision = _device_decisions
research.search = lambda q: [("Phone", "https://example.com/p")]
research.fetch = lambda url, **_kw: research.Source(
    url=url, final_url=url, title="Phone", text="Height: 147.6 mm")
try:
    _answers[:] = [{"thought": "t", "tool": "findings", "subject": "phone",
                    "summary": "s", "facts": _OUTLINE},
                   {"thought": "t", "tool": "skip", "reason": "no drawing"}]
    _held = _research_pass(pipeline.PipelineContext(
        brief="Design a protective case for a Jetson Nano."))
finally:
    pipeline.get_agent_decision, research.search, research.fetch = _saved_dev
check("findings held for their gaps stand when the researcher then skips",
      _held is not None and len(_held.facts) == 1 and not _held.skipped
      and _held.facts[0].status == research.VERIFIED,
      _held and (len(_held.facts), _held.skipped))
check("  ...the classes it never accounted for recorded as unstated",
      _held is not None and _held.coverage.get("optics") == "unstated"
      and _held.unstated(), _held and _held.coverage)

# A lookup before the run carried the sizes in; the run's own research stage
# then ASSIGNED its pass over them.
_asked.clear()
_saved_dev = (pipeline.get_agent_decision, research.search, research.fetch)
pipeline.get_agent_decision = _device_decisions
research.search = lambda q: [("Phone", "https://example.com/p")]
research.fetch = lambda url, **_kw: research.Source(
    url=url, final_url=url, title="Phone", text="Height: 147.6 mm")
try:
    _known = pipeline.PipelineContext(brief="Design a holder for a TV remote control.")
    _answers[:] = [{"thought": "t", "tool": "findings", "subject": "remote",
                    "summary": "s", "facts": _OUTLINE}]
    _research_pass(_known)
    _answers[:] = [{"thought": "t", "tool": "skip", "reason": "nothing new"}]
    _research_pass(_known)
finally:
    pipeline.get_agent_decision, research.search, research.fetch = _saved_dev

section("a request is searched as its first clause, not as a paragraph")
_req = ("Please provide the iPhone 16's overall length, width, and thickness in "
        "millimetres, and for each feature that needs an opening (rear camera "
        "array, front camera/sensor, speaker) give its centre position measured "
        "from the phone's bottom-left corner and its size.")
_q = research.clean_query(_req)
check("the asking words and the asides go, the subject and the sizes stay",
      "iPhone 16" in _q and "length" in _q and "Please" not in _q
      and "(" not in _q and len(_q.split()) <= research.QUERY_MAX_WORDS, _q)
_q2 = research.clean_query("positions and sizes of the volume buttons, the action "
                           "button, the camera module and its lenses, the speaker "
                           "and microphone grilles on the iPhone 16")
check("  ...a subject named LAST leads, so the word cap cannot cut it off",
      _q2.startswith("iPhone 16") and len(_q2.split()) <= research.QUERY_MAX_WORDS, _q2)
check("  ...and a short query is left as it was",
      research.clean_query("iPhone 16 dimensions mm") == "iPhone 16 dimensions mm")

section("a drawing in a font with its own map is read through the map")
# Apple's accessory drawing for the iPhone 16: every label in a CID font
# (two bytes a glyph, `/Identity-H`) inside a form. Read as Latin-1 it was
# stray digits; its `/ToUnicode` CMap says what every code is.
_chars = sorted(set("PRODUCTLENGTHWIDSEBO0123456789."))
_code = {c: 0x0100 + i for i, c in enumerate(_chars)}
_cmap = (b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
         b"1 begincodespacerange <0000> <FFFF> endcodespacerange\n"
         + f"{len(_chars)} beginbfchar\n".encode()
         + b"".join(f"<{_code[c]:04X}> <{ord(c):04X}>\n".encode() for c in _chars)
         + b"endbfchar\nendcmap end end\n")
_labels = ["PRODUCT", "LENGTH", "147.64", "PRODUCT", "WIDTH", "71.63",
           "SIDE", "BUTTON", "0.45"] + ["0.00", "13.62", "30.01"] * 5
_content = b"".join(
    b"BT /G1 8 Tf 1 0 0 1 10 10 Tm <"
    + "".join(f"{_code[c]:04X}" for c in w).encode() + b"> Tj ET\n"
    for w in _labels)
_cid_pdf = (b"%PDF-1.7\n"
            b"1 0 obj\n<< /Type /Font /Subtype /Type0 /BaseFont /AAAAAB+f "
            b"/Encoding /Identity-H /ToUnicode 2 0 R >>\nendobj\n"
            b"2 0 obj\n<< /Length " + str(len(_cmap)).encode() + b" >>\nstream\n"
            + _cmap + b"\nendstream\nendobj\n"
            b"3 0 obj\n<< /Type /XObject /Subtype /Form /Resources << /Font "
            b"<< /G1 1 0 R >> >> /Length " + str(len(_content)).encode()
            + b" >>\nstream\n" + _content + b"\nendstream\nendobj\n%%EOF")
_drawn = research.pdf_text(_cid_pdf)
check("the labels of a CID-font drawing come out as text",
      "PRODUCT LENGTH 147.64" in _drawn and "PRODUCT WIDTH 71.63" in _drawn,
      _drawn[:300])
check("  ...each value on the line of the words before it, the bare numbers grouped",
      "SIDE BUTTON 0.45" in _drawn.splitlines()
      and any(line.startswith("0.00 13.62 30.01") for line in _drawn.splitlines()),
      _drawn.splitlines()[:8])
check("  ...where read as Latin-1 the same bytes say nothing",
      "147.64" not in research.pdf_text(_cid_pdf.replace(b"/ToUnicode 2 0 R", b"")))


section("the maker's own drawing is read before anything is searched")
check("an Apple device names its accessory drawing, a phone from anyone else none",
      research.maker_drawings("iPhone 16 Pro Max") == [
          "https://developer.apple.com/download/files/accessories/"
          "dimensional-drawings/iphone-16-pro-max.pdf"]
      and research.maker_drawings("Pixel 9") == []
      and research.maker_drawings("") == [])
_order: list[str] = []
_saved_dev = (pipeline.get_agent_decision, research.search, research.fetch)
pipeline.get_agent_decision = _device_decisions
research.search = lambda q: (_order.append("search:" + q), [])[1]
research.fetch = lambda url, **_kw: (_order.append(url), research.Source(
    url=url, final_url=url, title="Drawing", text="PRODUCT LENGTH 147.64 mm"))[1]
try:
    _answers[:] = [{"thought": "t", "tool": "skip", "reason": "x"}]
    _research_pass(pipeline.PipelineContext(
        brief="A case for a phone.\n\nThe user's own words:\n"
              "Make a phone case for an iPhone 16"))
finally:
    pipeline.get_agent_decision, research.search, research.fetch = _saved_dev
check("  ...and a case for an iPhone reads it first",
      _order[:1] == research.maker_drawings("iPhone 16"), _order[:3])
_terms = (b"%PDF-1.4\n1 0 obj\n<< /Length 9999 >>\nstream\nBT ("
          + b"You agree to the following terms and conditions " * 40
          + b") Tj ET\nBT (PRODUCT LENGTH 147.64 mm) Tj ET\nendstream\nendobj")
_with_response(_FakeResponse(_terms))
# no real DNS: the suite once failed here offline ("could not resolve example.com")
research.socket.getaddrinfo = _fake_dns({"example.com": "93.184.216.34"})
try:
    _tsrc = research.fetch("https://example.com/drawing.pdf")
finally:
    research.socket.getaddrinfo = _real_getaddrinfo
check("a long line of a PDF that states no measurement is dropped, a measured one kept",
      "PRODUCT LENGTH 147.64 mm" in _tsrc.text and "terms and conditions" not in _tsrc.text,
      _tsrc.text[:200] or _tsrc.error)

# 20261013_195630: held twice for its ports, then an answer with no facts at
# all — and that empty answer was the one kept.
_asked.clear()
_saved_dev = (pipeline.get_agent_decision, research.search, research.fetch)
pipeline.get_agent_decision = _device_decisions
research.search = lambda q: [("Phone", "https://example.com/p")]
research.fetch = lambda url, **_kw: research.Source(
    url=url, final_url=url, title="Phone", text="Height: 147.6 mm")
try:
    _answers[:] = ([{"thought": "t", "tool": "findings", "subject": "phone",
                     "summary": "s", "facts": _OUTLINE}] * pipeline.MAX_DEVICE_GAP_ROUNDS
                   + [{"thought": "t", "tool": "findings", "subject": "phone",
                       "summary": "s", "facts": []}])
    _emptied = _research_pass(pipeline.PipelineContext(
        brief="Design a protective case for a Jetson Nano."))
finally:
    pipeline.get_agent_decision, research.search, research.fetch = _saved_dev
check("a later, emptier answer adds to the held findings, never replaces them",
      _emptied is not None and len(_emptied.verified()) == 1,
      _emptied and [(f.field, f.status) for f in _emptied.facts])


section("a value_mm off by a power of ten from its own value is mended")
# 20261013_212729: "product width = 71.63" with value_mm 71630 — seven of ten
# rejected facts were that slip, the phone's three sizes among them.
_drw = research.Source(url="https://x/d.pdf", final_url="https://x/d.pdf",
                       title="d", text="PRODUCT WIDTH 71.63\nPRODUCT LENGTH 147.64")
_slips = research.verify([
    {"field": "product width", "value": "71.63", "value_mm": 71630,
     "source": "https://x/d.pdf", "quote": "PRODUCT WIDTH 71.63"},
    {"field": "product length", "value": "147.64", "value_mm": 14.764,
     "source": "https://x/d.pdf", "quote": "PRODUCT LENGTH 147.64"},
    {"field": "bogus", "value": "71.63", "value_mm": 5000,
     "source": "https://x/d.pdf", "quote": "PRODUCT WIDTH 71.63"}], [_drw])
check("a value_mm 1000x or 1/10 its value, the quote stating the value, verifies as the value",
      [(f.status, f.value_mm) for f in _slips[:2]]
      == [(research.VERIFIED, 71.63), (research.VERIFIED, 147.64)]
      and "slip of a power of ten" in _slips[0].note, [(f.status, f.value_mm, f.note) for f in _slips])
check("  ...while a number with no such relation to it is still unsupported",
      _slips[2].status == research.UNSUPPORTED)

check("a one-byte font's map adds to Latin-1 and never takes from it",
      research._pdf_decode(b"AB\x01", ({b"\x01": "\u00d8"}, 1)) == "AB\u00d8")
_bomb_cmap = (b"begincmap " + b"1 beginbfrange " + b"<0000> <FFFF> <0041> endbfrange " * 3
              + b"endcmap")
_bc = research._pdf_cmap(_bomb_cmap)
check("a CMap's ranges stop expanding at the cap",
      _bc is not None and len(_bc[0]) <= research.PDF_CMAP_MAX + 65536)


# 20261013_223041: findings held, then two unreadable answers — the error
# reached the stage's catch-all and the run had no research at all.
_unread = iter([{"thought": "t", "tool": "findings", "subject": "phone",
                 "summary": "s", "facts": _OUTLINE}])


def _then_garbled(agent, prompt, **_kw):
    try:
        return next(_unread)
    except StopIteration:
        raise pipeline.PipelineError("researchAgent failed to produce valid output")


_saved_dev = (pipeline.get_agent_decision, research.search, research.fetch)
pipeline.get_agent_decision = _then_garbled
research.search = lambda q: [("Phone", "https://example.com/p")]
research.fetch = lambda url, **_kw: research.Source(
    url=url, final_url=url, title="Phone", text="Height: 147.6 mm")
try:
    _garbled = _research_pass(pipeline.PipelineContext(
        brief="Design a protective case for a Jetson Nano."))
finally:
    pipeline.get_agent_decision, research.search, research.fetch = _saved_dev
check("held findings stand when the researcher's next answer cannot be read",
      _garbled is not None and len(_garbled.verified()) == 1,
      _garbled and _garbled.facts)

# ═══════════════════════════════════════════════════════════════════════════
section("MAX-32: ranked sources, cross-checks, no false VERIFIED")
# ═══════════════════════════════════════════════════════════════════════════
# 20261013_212729 read "List of Xbox 360 accessories", "Computer mouse" and
# "Dell Inspiron laptops" for an iPhone 16 and marked four button positions
# VERIFIED at the same 0.45 mm. The 0.45s were quoted off one drawing's labels;
# nothing asked whether anyone else said so, whether the pages were about the
# phone, or whether one figure under four features was a measurement.
research.screen, research.cross_check = _REAL_SCREEN, _REAL_CROSS_CHECK
PHONE = ["iPhone 16"]
APPLE = "https://developer.apple.com/download/files/accessories/dimensional-drawings/iphone-16.pdf"
SHOP = "https://www.phone-case-guide.example/iphone-16-case-sizes"
WIKI = "https://en.wikipedia.org/wiki/IPhone_16"
GSMA = "https://www.gsmarena.com/apple_iphone_16-13317.php"


def _src(url, title, text, pdf=False):
    return research.Source(url=url, final_url=url, title=title, text=text, pdf=pdf)


def _facts(source, rows, graded_against=None):
    """Quote-checked facts: `rows` are (field, value_mm, quote)."""
    raw = [{"field": f, "value": f"{v:g} mm", "value_mm": v, "source": source.url,
            "quote": q} for f, v, q in rows]
    return research.verify(raw, graded_against or [source])


_XBOX = _src("https://en.wikipedia.org/wiki/List_of_Xbox_360_accessories",
             "List of Xbox 360 accessories - Wikipedia",
             "The Xbox 360 had many accessories: controllers, headsets and "
             "a Kinect sensor. The wireless controller is 150 mm wide.")
_MOUSE = _src("https://en.wikipedia.org/wiki/Computer_mouse",
              "Computer mouse - Wikipedia",
              "A computer mouse is a pointing device. A typical mouse has "
              "two buttons and a scroll wheel.")
_DELL = _src("https://en.wikipedia.org/wiki/Dell_Inspiron_laptops",
             "Dell Inspiron laptops - Wikipedia",
             "Dell Inspiron is a line of laptops sold since 1997.")
_PHONE_PAGE = _src(SHOP, "iPhone 16 case sizes",
                   "iPhone 16 button positions. SIDE BUTTON 0.45. ACTION BUTTON "
                   "0.45. (+) VOLUME BUTTON 0.45. (-) VOLUME BUTTON 0.45.")

import copy as _copy
#: Untouched copies, for the replay below: `screen` empties a page it drops.
_FRESH = {_p.url: _copy.deepcopy(_p) for _p in (_XBOX, _MOUSE, _DELL)}

# --- relevance --------------------------------------------------------------
for _page in (_XBOX, _MOUSE, _DELL):
    _why = research.screen(_page, PHONE)
    check(f"an off-topic page is dropped: {_page.title[:28]}",
          bool(_why) and not _page.ok and _page.dropped == _why
          and not _page.text, _why)
    check(f"  ...the reason names the page and the subject: {_page.title[:28]}",
          "iPhone 16" in _why and _page.title[:12] in _why, _why)
check("the page about the phone is kept and marked as naming the device",
      research.screen(_PHONE_PAGE, PHONE) == "" and _PHONE_PAGE.ok
      and _PHONE_PAGE.relevance == "device", _PHONE_PAGE.relevance)
_se = _src("https://en.wikipedia.org/wiki/IPhone_SE_(3rd_generation)",
           "iPhone SE (3rd generation) - Wikipedia", "The iPhone SE is 138.4 mm tall.")
research.screen(_se, PHONE)
check("a page about the product line, not this model, is kept as 'family'",
      _se.ok and _se.relevance == "family", _se.relevance)
_pdf = _src(APPLE, "PDF: iphone-16.pdf", "PRODUCT WIDTH 71.63 SIDE BUTTON 0.45", True)
research.screen(_pdf, PHONE)
check("a drawing whose file name is the device is the device",
      _pdf.ok and _pdf.relevance == "device", _pdf.relevance)
_unjudged = _src("https://example.com/x", "Tape", "Tape rolls are 25 mm.")
check("with no named subject nothing is dropped (a class of object is not judged)",
      research.screen(_unjudged, []) == "" and _unjudged.ok)
_linked = _src("https://example.com/mine", "My page", "A thing.")
check("a page the user linked is never dropped",
      research.screen(_linked, PHONE, protected=("https://example.com/mine",)) == ""
      and _linked.ok)
check("topic_names takes a product, never a class of object",
      research.topic_names(research.Targets(subjects=["iPhone 16"],
                                            unfamiliar=["tape dispenser"],
                                            article="each card"))
      == ["iPhone 16"])

# --- source ranking ---------------------------------------------------------
check("the maker's drawing on the maker's host ranks first",
      research.source_rank(APPLE, pdf=True, names=["Apple iPhone 16"])[0] == 0)
check("the maker's ordinary page ranks second, and is not a drawing",
      research.source_rank("https://www.apple.com/iphone/",
                           names=["Apple iPhone 16"])[0] == 1)
check("Wikipedia is a reference, ahead of an unknown page",
      research.source_rank(WIKI, names=PHONE)[0] == 2
      < research.source_rank(SHOP, names=PHONE)[0] == 3)
check("a marketplace ranks last",
      research.source_rank("https://www.amazon.com/dp/B0", names=PHONE)[0] == 4)
check("a page the user linked ranks as a primary source",
      research.source_rank(SHOP, names=PHONE, trusted=(SHOP,))[0] == 0)
check("two pages of one site are one site, not two sources",
      research._site("https://en.wikipedia.org/a") == research._site("https://de.wikipedia.org/b")
      and research._site("https://www.bbc.co.uk/x") == "bbc.co.uk")

# --- the 20261013 pattern: irrelevant pages, one figure under four features ----
_run_pages = [_pdf, _se, _PHONE_PAGE]
_rows = [("side_button_position", 0.45, "SIDE BUTTON 0.45"),
         ("action_button_position", 0.45, "ACTION BUTTON 0.45"),
         ("volume_up_button_position", 0.45, "(+) VOLUME BUTTON 0.45"),
         ("volume_down_button_position", 0.45, "(-) VOLUME BUTTON 0.45")]
_repeat = research.cross_check(_facts(_PHONE_PAGE, _rows, _run_pages),
                               _run_pages, names=["Apple iPhone 16"])
check("pattern 20261013: four buttons at one 0.45 mm from one ordinary page: "
      "nothing VERIFIED",
      not any(f.verified() for f in _repeat), [f.status for f in _repeat])
check("  ...the repeat is called out as suspect, naming the count",
      all("suspect" in f.note and "4 different features" in f.note for f in _repeat),
      _repeat[0].note)
_maker_pdf = _src(APPLE, "PDF: iphone-16.pdf",
                  "SIDE BUTTON 0.45 ACTION BUTTON 0.45 (+) VOLUME BUTTON 0.45 "
                  "(-) VOLUME BUTTON 0.45", True)
_repeat_maker = research.cross_check(
    _facts(_maker_pdf, _rows, [_maker_pdf]), [_maker_pdf], names=["Apple iPhone 16"])
check("  ...even off the maker's own drawing, which would otherwise stand alone",
      not any(f.verified() for f in _repeat_maker),
      [(f.status, f.note[:40]) for f in _repeat_maker])
check("two features at one value are a coincidence, not a pattern",
      sum(f.verified() for f in research.cross_check(
          _facts(_maker_pdf, _rows[:2], [_maker_pdf]), [_maker_pdf],
          names=["Apple iPhone 16"])) == 2)
_holes = [("mounting_hole_1_position", 3.5, "hole 3.5 mm from the edge"),
          ("mounting_hole_2_position", 3.5, "hole 3.5 mm from the edge"),
          ("mounting_hole_3_position", 3.5, "hole 3.5 mm from the edge"),
          ("mounting_hole_4_position", 3.5, "hole 3.5 mm from the edge")]
_board = _src("https://datasheets.raspberrypi.com/rpi5/drawing.pdf", "PDF: drawing.pdf",
              "hole 3.5 mm from the edge", True)
check("four mounting holes at one inset are one feature, not a repeat",
      all(f.verified() for f in research.cross_check(
          _facts(_board, _holes, [_board]), [_board], names=["Raspberry Pi 5"])))

# --- one source, two sources, disagreement -------------------------------------
_a = _src(SHOP, "iPhone 16 sizes", "iPhone 16 width 71.6 mm.")
_b = _src(GSMA, "Apple iPhone 16 - gsmarena", "Apple iPhone 16 Width: 71.6 mm.")
for _x in (_a, _b):
    research.screen(_x, PHONE)
_one = research.cross_check(_facts(_a, [("device_width", 71.6, "width 71.6 mm")], [_a]),
                            [_a], names=PHONE)[0]
check("ONE ordinary source: UNVERIFIED, not VERIFIED",
      _one.status == research.UNVERIFIED and not _one.verified(), _one.status)
check("  ...and the note says it is one source, in words",
      "only one source" in _one.note, _one.note)
_two = research.cross_check(
    _facts(_a, [("device_width", 71.6, "width 71.6 mm")], [_a, _b])
    + _facts(_b, [("device_width", 71.63, "Width: 71.6 mm")], [_a, _b]),
    [_a, _b], names=PHONE)
check("TWO independent sources that agree: both VERIFIED",
      [f.status for f in _two] == [research.VERIFIED, research.VERIFIED],
      [(f.status, f.note) for f in _two])
check("  ...each records who else stated it, and its best source",
      _two[0].agreed_by == [GSMA] and _two[0].best_source in (SHOP, GSMA)
      and _two[0].tier, (_two[0].agreed_by, _two[0].tier))
_scan = research.cross_check(_facts(_a, [("device_width", 71.6, "width 71.6 mm")], [_a, _b]),
                             [_a, _b], names=PHONE)[0]
check("a second page that states the same number is found by the harness itself",
      _scan.verified() and _scan.agreed_by == [GSMA], (_scan.status, _scan.agreed_by))
_en = _src(WIKI, "iPhone 16", "iPhone 16 width 71.6 mm")
_de = _src("https://de.wikipedia.org/wiki/IPhone_16", "iPhone 16", "iPhone 16 width 71.6 mm")
_same_site = research.cross_check(
    _facts(_en, [("device_width", 71.6, "width 71.6 mm")], [_en, _de]),
    [_en, _de], names=PHONE)[0]
check("two pages of the same site are one source: UNVERIFIED",
      _same_site.status == research.UNVERIFIED, _same_site.status)
_both = research.cross_check(
    _facts(_en, [("device_width", 71.6, "width 71.6 mm")], [_en, _de])
    + _facts(_de, [("device_width", 71.6, "width 71.6 mm")], [_en, _de]),
    [_en, _de], names=PHONE)
check("two FACTS from two pages of one site are still one source: UNVERIFIED",
      [f.status for f in _both] == [research.UNVERIFIED] * 2,
      [f.status for f in _both])
_se2 = _src("https://www.gsmarena.com/apple_iphone_se_2022.php", "iPhone SE", "iPhone SE width 71.6 mm")
research.screen(_se2, PHONE)
_fam2 = research.cross_check(_facts(_a, [("device_width", 71.6, "width 71.6 mm")], [_a, _se2]),
                             [_a, _se2], names=PHONE)[0]
check("a page about another model of the line does not corroborate",
      _fam2.status == research.UNVERIFIED and _se2.relevance == "family",
      (_fam2.status, _se2.relevance))
_c = _src(GSMA, "Apple iPhone 16 - gsmarena", "Apple iPhone 16 Width: 78.1 mm.")
research.screen(_c, PHONE)
_conflict = research.cross_check(
    _facts(_a, [("device_width", 71.6, "width 71.6 mm")], [_a, _c])
    + _facts(_c, [("device_width", 78.1, "Width: 78.1 mm")], [_a, _c]),
    [_a, _c], names=PHONE)
check("independent sources that disagree: both CONFLICTING",
      [f.status for f in _conflict] == [research.CONFLICTING] * 2,
      [f.status for f in _conflict])
check("  ...with both numbers in the note",
      all("71.6" in f.note and "78.1" in f.note for f in _conflict),
      _conflict[0].note)
_width_pdf = _src(APPLE, "PDF: iphone-16.pdf", "PRODUCT WIDTH 71.63", True)
_maker_wins = research.cross_check(
    _facts(_width_pdf, [("device_width", 71.63, "PRODUCT WIDTH 71.63")]),
    [_width_pdf], names=["Apple iPhone 16"])[0]
check("ONE maker drawing is enough: VERIFIED, tier says so",
      _maker_wins.verified() and "manufacturer" in _maker_wins.tier,
      (_maker_wins.status, _maker_wins.tier))
_linked_fact = research.cross_check(
    _facts(_a, [("device_width", 71.6, "width 71.6 mm")], [_a]), [_a], names=PHONE,
    trusted=(SHOP,))[0]
check("one page the user linked is enough",
      _linked_fact.verified() and _linked_fact.tier == research.USER_LINK)

# --- plausibility ---------------------------------------------------------------
_apple = _src(APPLE, "PDF: iphone-16.pdf",
              "PRODUCT LENGTH 147.64 PRODUCT WIDTH 71.63 USB-C PORT CENTER POSITION 300 "
              "BUTTON WIDTH 400 THICKNESS 0 OVERALL HEIGHT 9000", True)
_out = research.cross_check(_facts(_apple, [
    ("product_length", 147.64, "PRODUCT LENGTH 147.64"),
    ("product_width", 71.63, "PRODUCT WIDTH 71.63"),
    ("usb_c_port_center_position", 300.0, "USB-C PORT CENTER POSITION 300"),
    ("button_width", 400.0, "BUTTON WIDTH 400"),
    ("camera_overall_height", 9000.0, "OVERALL HEIGHT 9000")], [_apple]),
    [_apple], names=["Apple iPhone 16"])
check("the phone's own sizes still verify off its drawing",
      _out[0].verified() and _out[1].verified(), [f.status for f in _out[:2]])
check("a position outside the phone's own outline is REJECTED",
      _out[2].status == research.REJECTED and "outline" in _out[2].note,
      (_out[2].status, _out[2].note))
check("a feature larger than the whole object is REJECTED",
      _out[3].status == research.REJECTED, (_out[3].status, _out[3].note))
check("a size beyond any sane range is REJECTED",
      _out[4].status == research.REJECTED and "sane range" in _out[4].note,
      (_out[4].status, _out[4].note))
check("a rejected number is not among the verified",
      not [f for f in _out if f.verified() and f.value_mm in (300.0, 400.0, 9000.0)])

# --- what the agents are shown --------------------------------------------------
_shown = research.render(research.Research(
    subject="iPhone 16", facts=[_two[0], _one],
    sources=[_a, _b, _XBOX, _MOUSE]))
check("a VERIFIED line says who stated it",
      "verified:" in _shown and "state the same number" in _shown, _shown)
check("an UNVERIFIED line says it is one source, under the guess heading",
      "UNVERIFIED — treat as a guess" in _shown and "[UNVERIFIED]" in _shown
      and "only one source" in _shown, _shown)
check("dropped pages are listed with the reason",
      "set aside as not about the subject" in _shown
      and "Xbox 360" in _shown and "do not name" in _shown, _shown)
check("the rank text defines what VERIFIED means now",
      "two independent sites agree" in _shown, _shown)
_shown2 = research.render(research.Research(subject="iPhone 16", facts=_conflict + _out[2:3]))
check("CONFLICTING gets its own heading and both numbers",
      "CONFLICTING — independent sources give different numbers" in _shown2
      and "71.6" in _shown2 and "78.1" in _shown2, _shown2)
check("a REJECTED number is shown as rejected, under the guess heading",
      "[REJECTED]" in _shown2 and "implausible" in _shown2, _shown2)
check("a conflict is not offered as research",
      "VERIFIED —" not in _shown2.split("CONFLICTING")[0], _shown2)


# --- through the real stage: the 20261013 run, replayed with the fetch mocked ---
_PAGES = {
    APPLE: _src(APPLE, "PDF: iphone-16.pdf",
                "iPhone 16 PRODUCT LENGTH 147.64 PRODUCT WIDTH 71.63 SIDE BUTTON 0.45 "
                "ACTION BUTTON 0.45 (+) VOLUME BUTTON 0.45 (-) VOLUME BUTTON 0.45", True),
    **_FRESH,
}
_COVERED = {"ports": "none", "controls": "none", "optics": "none",
            "audio": "none", "face": "none"}
_PHONE_FACTS = [
    {"field": "product_length", "value": "147.64 mm", "value_mm": 147.64,
     "source": APPLE, "quote": "PRODUCT LENGTH 147.64"},
    *[{"field": f, "value": "0.45 mm", "value_mm": 0.45, "source": APPLE,
       "quote": q} for f, _v, q in _rows]]


def _replay(brief, pages, facts, hits):
    """Run the real research stage with only the network and the model scripted."""
    saved = (pipeline.get_agent_decision, research.search, research.fetch)
    pipeline.get_agent_decision = lambda *_a, **_k: {
        "thought": "t", "tool": "findings", "subject": "Apple iPhone 16",
        "summary": "s", "facts": facts, "coverage": _COVERED}
    research.search = lambda q: list(hits)
    research.fetch = lambda url, **_k: pages.get(url) or research.Source(
        url=url, error="HTTP 404")
    try:
        return _research_pass(pipeline.PipelineContext(brief=brief))
    finally:
        pipeline.get_agent_decision, research.search, research.fetch = saved


_hits = [(p_.title, p_.url) for p_ in (_XBOX, _MOUSE, _DELL)]
_ran = _replay("Make a phone case for an iPhone 16",
               _copy.deepcopy(_PAGES), _PHONE_FACTS, _hits)
_buttons = [f for f in _ran.facts if f.field.endswith("button_position")]
check("replay of 20261013: the stage ran and graded the four button facts",
      _ran is not None and len(_buttons) == 4, _ran and [f.field for f in _ran.facts])
check("  ...none of the four 0.45 mm positions is VERIFIED",
      not any(f.verified() for f in _buttons), [f.status for f in _buttons])
check("  ...but the phone's length, from the maker's own drawing, still is",
      any(f.field == "product_length" and f.verified() for f in _ran.facts),
      [(f.field, f.status, f.note) for f in _ran.facts])
check("  ...and the Xbox, mouse and Dell pages are reported dropped, with why",
      sorted(s_.title[:12] for s_ in _ran.dropped())
      == ["Computer mou", "Dell Inspiro", "List of Xbox"]
      and all("iPhone 16" in s_.dropped for s_ in _ran.dropped()),
      [(s_.title, s_.dropped) for s_ in _ran.dropped()])
check("  ...none of them is among the pages read",
      not any(s_.title.startswith(("List of Xbox", "Computer mouse", "Dell"))
              for s_ in _ran.read()))
check("  ...and what the agents are shown says all of it",
      "set aside as not about the subject" in research.render(_ran)
      and "suspect" in research.render(_ran), research.render(_ran)[-900:])

_JETSON_A = _src("https://www.nvidia.example/jetson-nano", "Jetson Nano Developer Kit",
                 "Jetson Nano Developer Kit. Board width: 100 mm. Board length: 80 mm.")
_JETSON_B = _src("https://www.board-guide.example/jetson-nano", "NVIDIA Jetson Nano review",
                 "The Jetson Nano measures 80 mm long and 100 mm wide.")
_JETSON_FACT = [{"field": "board_width", "value": "100 mm", "value_mm": 100.0,
                 "source": _JETSON_A.url, "quote": "Board width: 100 mm"}]
_two_src = _replay("Make a case for a Jetson Nano",
                   {_JETSON_A.url: _copy.deepcopy(_JETSON_A),
                    _JETSON_B.url: _copy.deepcopy(_JETSON_B)}, _JETSON_FACT,
                   [("a", _JETSON_A.url), ("b", _JETSON_B.url)])
check("through the stage: a second independent page that says it makes it VERIFIED",
      len(_two_src.verified()) == 1
      and _two_src.verified()[0].agreed_by == [_JETSON_B.url],
      [(f.status, f.note) for f in _two_src.facts])
_one_src = _replay("Make a case for a Jetson Nano",
                   {_JETSON_A.url: _copy.deepcopy(_JETSON_A)}, _JETSON_FACT,
                   [("a", _JETSON_A.url)])
check("through the stage: one page alone is UNVERIFIED",
      not _one_src.verified() and _one_src.facts[0].status == research.UNVERIFIED,
      [(f.status, f.note) for f in _one_src.facts])
_clash_b = _src("https://www.board-guide.example/jetson-nano", "NVIDIA Jetson Nano review",
                "The Jetson Nano measures 80 mm long and 90 mm wide.")
_clash = _replay("Make a case for a Jetson Nano",
                 {_JETSON_A.url: _copy.deepcopy(_JETSON_A), _clash_b.url: _clash_b},
                 _JETSON_FACT + [{"field": "board_width", "value": "90 mm",
                                  "value_mm": 90.0, "source": _clash_b.url,
                                  "quote": "90 mm wide"}],
                 [("a", _JETSON_A.url), ("b", _clash_b.url)])
check("through the stage: two pages that disagree are CONFLICTING, both numbers kept",
      [f.status for f in _clash.facts] == [research.CONFLICTING] * 2
      and all("100" in f.note and "90" in f.note for f in _clash.facts),
      [(f.status, f.note) for f in _clash.facts])
_linked_run = _replay("Make a case for the board on https://www.nvidia.example/jetson-nano",
                      {_JETSON_A.url: _copy.deepcopy(_JETSON_A)}, _JETSON_FACT, [])
check("a page the user linked verifies alone",
      len(_linked_run.verified()) == 1, [(f.status, f.note) for f in _linked_run.facts])


raise SystemExit(report(min_checks=380))
raise SystemExit(report(min_checks=380))
