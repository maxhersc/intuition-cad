"""The web tools' module: the fetcher, the text it reads, and the quote check.

  * NOTHING HERE MAY FAIL A RUN. Offline, refused, 404, binary, malformed
    facts: all of them must come back as data.
  * A RECALLED NUMBER MUST NOT PASS AS A READ ONE. The quote check is the
    feature; these cases pin both directions of it, because a checker that
    rejects everything detects nothing and would otherwise look perfect.

No network is touched: `web_facts.fetch` is driven against a fake opener that
returns canned responses, and DNS is a stubbed resolver.
"""

import io
import urllib.error

from _harness import check, report, section

import web_facts

#: The module's own search, before any case below replaces it.
_REAL_SEARCH = web_facts.search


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
title, text, page_images = web_facts.extract(PAGE)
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
      web_facts.extract("Height: 22 cm")[1] == "Height: 22 cm")
check("malformed markup does not raise", isinstance(
    web_facts.extract("<p>half a <b>tag")[1], str))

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
_ftitle, ftext, _fimages = web_facts.extract(FORM_PAGE)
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


_saved_opener = web_facts._opener
web_facts._opener = lambda: _CaptureOpener()
try:
    web_facts.fetch("https://93.184.216.34/product")
finally:
    web_facts._opener = _saved_opener
    web_facts.reset_reachability()
check("a page is requested with a browser's User-Agent, not a bot's",
      _sent.get("ua", "").startswith("Mozilla/5.0")
      and "Intuition CAD" not in _sent.get("ua", "")
      and "bot" not in _sent.get("ua", "").lower(), str(_sent))

hits = web_facts._search_hits(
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
_real_getaddrinfo = web_facts.socket.getaddrinfo


def _fake_dns(mapping):
    def resolve(host, *a, **kw):
        if host in mapping:
            return [(2, 1, 6, "", (mapping[host], 80))]
        raise web_facts.socket.gaierror(f"unknown host {host}")
    return resolve


web_facts.socket.getaddrinfo = _fake_dns({
    "example.com": "93.184.216.34",
    "localhost": "127.0.0.1",
    "metadata.internal": "169.254.169.254",
    "nas.local": "192.168.1.10",
})
_saved_proxy = {v: web_facts.os.environ.pop(v, None) for v in
                ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")}

for url, why in (("http://localhost:8080/admin", "loopback"),
                 ("http://metadata.internal/latest/meta-data/", "link-local"),
                 ("http://nas.local/config", "private network")):
    source = web_facts.fetch(url)
    check(f"refuses {why}", not source.ok and "private address" in source.error,
          source.error)
check("refuses a non-http scheme",
      "only http/https" in web_facts.fetch("file:///etc/passwd").error)
check("refuses credentials embedded in a URL",
      "credentials" in web_facts.fetch("https://u:p@example.com/x").error)
check("refuses a host it cannot resolve, with no proxy configured",
      "could not resolve" in web_facts.fetch("https://nowhere.invalid/x").error)

# With a proxy configured, DNS is the proxy's job and a local lookup proves
# nothing — refusing there would break research on every proxied machine.
web_facts.os.environ["HTTPS_PROXY"] = "http://proxy:8080"
check("  ...but not when a proxy is configured — DNS is the proxy's job there",
      "could not resolve" not in web_facts.fetch("https://nowhere.invalid/x").error)
del web_facts.os.environ["HTTPS_PROXY"]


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
    web_facts._opener = lambda: _FakeOpener(response)


_real_opener = web_facts._opener

_with_response(_FakeResponse(PAGE.encode()))
source = web_facts.fetch("https://example.com/x")
check("a good page comes back readable", source.ok and "22 cm" in source.text)
check("  ...with its title", "BERÄKNA" in source.title)

_with_response(_FakeResponse(b"%PDF-1.4 binary", ctype="application/pdf"))
check("a PDF with no text in it is refused, never decoded into the prompt",
      "no readable text" in web_facts.fetch("https://example.com/x.pdf").error
      and not web_facts.fetch("https://example.com/x.pdf").text)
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
_pdf = web_facts.fetch("https://example.com/pi5-mechanical-drawing.pdf")
check("a PDF's text is read: a drawing's dimension labels come out as numbers",
      _pdf.ok and _pdf.pdf and "29 3.5 11.2 25.8 39.2 6" in _pdf.text
      and _pdf.title.startswith("PDF: "), (_pdf.error, _pdf.title))
# ...but a quote of bare numbers shows the figure, not what it measures. Live
# on 2026-10-10 "height = 10.2 mm" came back VERIFIED off the Pi 5 drawing —
# 10.2 is the Ethernet jack's offset — and a case was specified 11 mm deep.
_bare = web_facts.verify([{"field": "board_height", "value": "11.2 mm",
                          "value_mm": 11.2,
                          "source": "https://example.com/pi5-mechanical-drawing.pdf",
                          "quote": "11.2"}], [_pdf])[0]
check("  ...but a fact quoting BARE NUMBERS off it is not VERIFIED",
      _bare.status == web_facts.UNSUPPORTED and "only numbers" in _bare.note,
      (_bare.status, _bare.note))
check("  ...while a quote that says what the number is still verifies",
      web_facts.verify([{"field": "drawing", "value": "Raspberry Pi 5",
                        "value_mm": 5, "source": "https://example.com/pi5-mechanical-drawing.pdf",
                        "quote": "Drawing: Raspberry Pi 5"}],
                      [_pdf])[0].status == web_facts.VERIFIED)
# A WORD claim needs its words in the quote. 20261011_051812 came back
# "usb_ethernet_edge = one short edge" VERIFIED off the drawing's "6" — and
# "gpio_header_edge = the short edge opposite the HDMI", which is false.
_edge = web_facts.verify([{"field": "usb_ethernet_edge", "value": "one short edge",
                          "source": "https://example.com/pi5-mechanical-drawing.pdf",
                          "quote": "29 3.5"}], [_pdf])[0]
check("  ...and a WORD fact quoting bare numbers is not VERIFIED either",
      _edge.status == web_facts.UNSUPPORTED and "does not say it" in _edge.note,
      (_edge.status, _edge.note))
check("  ...while a word fact whose quote says it still verifies",
      web_facts.verify([{"field": "subject", "value": "the Raspberry Pi drawing",
                        "source": "https://example.com/pi5-mechanical-drawing.pdf",
                        "quote": "Drawing: Raspberry Pi 5"}],
                      [_pdf])[0].status == web_facts.VERIFIED)
check("  ...'edge' or 'side' alone is not saying which one",
      not web_facts._quote_says("one short edge", "on the edge of the board")
      and web_facts._quote_says("left", "on the left-hand side"))
_with_response(_FakeResponse(_PDF, ctype="application/octet-stream"))
check("  ...also when the server calls it an octet-stream",
      web_facts.fetch("https://example.com/d").ok)
_with_response(_FakeResponse(b"\x00\x01binary", ctype="application/octet-stream"))
check("  ...while an octet-stream that is NOT a PDF is still refused",
      "not a text page" in web_facts.fetch("https://example.com/d").error)
_bomb = (b"%PDF-1.6\n1 0 obj\n<< /Filter /FlateDecode >>\nstream\n"
         + _zlib.compress(b"BT (" + b"9" * 50_000_000 + b") Tj ET")
         + b"\nendstream\nendobj")
check("a stream that inflates past the cap is cut, not followed",
      len(web_facts.pdf_text(_bomb)) <= web_facts.PDF_STREAM_MAX)

_with_response(_FakeResponse(b"<html><body></body></html>"))
check("a page with no readable text says so",
      "no readable text" in web_facts.fetch("https://example.com/x").error)

_with_response(_FakeResponse(b"<p>x</p>" + b"y" * (web_facts.MAX_BYTES + 500)))
big = web_facts.fetch("https://example.com/x")
check("an oversized page is capped, not refused",
      big.ok and len(big.text) <= web_facts.MAX_TEXT_CHARS)

_with_response(urllib.error.HTTPError("https://example.com/x", 404, "Not Found", {}, None))
check("a 404 is a note, not a crash",
      web_facts.fetch("https://example.com/x").error.startswith("HTTP 404"))

_with_response(OSError("Network is unreachable"))
offline = web_facts.fetch("https://example.com/x")
check("being offline is a note, not a crash",
      not offline.ok and "unreachable" in offline.error)
check("  ...and search returns nothing rather than raising",
      web_facts.search("anything") == [])

check("  one such failure is not yet an outage", web_facts.unreachable() == "")
web_facts.fetch("https://example.com/y")
check("  ...two in a row are remembered as THIS MACHINE'S fault, so the next "
      "pass is not spent on it",
      "unreachable" in web_facts.unreachable(), web_facts.unreachable())
web_facts.reset_reachability()

web_facts._opener = _real_opener
web_facts.socket.getaddrinfo = _real_getaddrinfo
for var, value in _saved_proxy.items():
    if value is not None:
        web_facts.os.environ[var] = value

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
_t, _x, shop_images = web_facts.extract(SHOP)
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
      "logo" not in web_facts.best_photo_url(
          web_facts.Source(url="u", images=["/img/site-logo.png", "/img/vase.jpg"])))
check("  ...and the real photo is picked instead",
      web_facts.best_photo_url(
          web_facts.Source(url="u", images=["/img/sprite.png", "/img/vase.jpg"]))
      == "/img/vase.jpg")
check("a page with no images at all yields no candidate",
      web_facts.best_photo_url(web_facts.Source(url="u")) == "")

# Relative URLs are resolved against the page they came from — the common form
# on a shop page, and useless without the address the document was served from.
web_facts.socket.getaddrinfo = _fake_dns({"example.com": "93.184.216.34"})
_with_response(_FakeResponse(SHOP.encode(), url="https://example.com/shop/vase"))
resolved = web_facts.fetch("https://example.com/shop/vase")
check("relative image URLs are made absolute against the final page URL",
      "https://example.com/img/vase-hero.jpg" in resolved.images,
      str(resolved.images[:3]))

# Without Pillow the feature switches off rather than passing unvalidated bytes
# to a vision model — the same bargain the contact sheet already makes. Driven
# by blocking the import the way a machine without Pillow would.
import sys as _sys

_saved_pil = {k: v for k, v in _sys.modules.items() if k.startswith("PIL")}
for _mod in list(_saved_pil):
    _sys.modules[_mod] = None

web_facts._opener = _real_opener
web_facts.socket.getaddrinfo = _real_getaddrinfo
web_facts.reset_reachability()

# ═══════════════════════════════════════════════════════════════════════════
section("verification: a quote must really be on the page")
# ═══════════════════════════════════════════════════════════════════════════
SOURCE = web_facts.Source(
    url="https://example.com/vase",
    final_url="https://example.com/vase",
    title="BERÄKNA Vase",
    text="BERÄKNA Vase\nHeight | 22 cm\nDiameter | 15 cm\nMaterial | clear glass",
)


def grade(fact, sources=(SOURCE,)):
    return web_facts.verify([fact], list(sources))[0]

good = grade({"field": "height", "value": "220 mm", "value_mm": 220,
              "source": "https://example.com/vase", "quote": "Height | 22 cm"})
check("a real quote with a matching number is VERIFIED",
      good.status == web_facts.VERIFIED, f"{good.status}: {good.note}")

whitespace = grade({"field": "height", "value": "220 mm", "value_mm": 220,
                    "source": "https://example.com/vase",
                    "quote": "height    22 cm"})
check("  ...and whitespace, case and table pipes do not break it",
      whitespace.status == web_facts.VERIFIED, whitespace.note)

invented = grade({"field": "height", "value": "300 mm", "value_mm": 300,
                  "source": "https://example.com/vase",
                  "quote": "This vase stands 30 cm tall."})
check("a quote no fetched page contains is MISQUOTED",
      invented.status == web_facts.MISQUOTED, invented.note)

wrong_number = grade({"field": "height", "value": "150 mm", "value_mm": 150,
                      "source": "https://example.com/vase",
                      "quote": "Height | 22 cm"})
check("a real quote that does not contain the claimed number is UNSUPPORTED",
      wrong_number.status == web_facts.UNSUPPORTED, wrong_number.note)

recalled = grade({"field": "height", "value": "220 mm", "value_mm": 220})
check("a fact with no source at all is RECALLED",
      recalled.status == web_facts.RECALLED, recalled.note)

# A real quote cited against the wrong URL is re-attributed rather than failed:
# the number is evidence either way, and an agent copying a URL out of a prompt
# drops a query string often enough that failing on the citation alone would
# reject genuine reading. What must not survive is a citation nobody can follow.
other_page = grade({"field": "height", "value": "220 mm", "value_mm": 220,
                    "source": "https://somewhere.else/x", "quote": "Height | 22 cm"})
check("a real quote cited against the wrong page is re-attributed, not failed",
      other_page.status == web_facts.VERIFIED, other_page.note)
check("  ...to the page it was actually found on",
      other_page.source == "https://example.com/vase", other_page.source)
check("  ...and says so, so the citation cannot quietly stay wrong",
      "actually found on" in other_page.note, other_page.note)
check("a quote on NO page we fetched still fails",
      grade({"field": "height", "value_mm": 220, "source": "https://example.com/vase",
             "quote": "Stands 22 centimetres tall"}).status == web_facts.MISQUOTED)

no_number = grade({"field": "material", "value": "clear glass",
                   "source": "https://example.com/vase",
                   "quote": "Material | clear glass"})
check("a non-numeric fact needs only its quote",
      no_number.status == web_facts.VERIFIED, no_number.note)

inches = grade({"field": "height", "value": "220 mm", "value_mm": 220,
                "source": "https://example.com/vase",
                "quote": "Height | 22 cm"})
check("units are converted before comparing", inches.verified())
check("  ...for inches too",
      web_facts.verify(
          [{"field": "w", "value_mm": 85, "source": "u", "quote": "3.35 in wide"}],
          [web_facts.Source(url="u", text="3.35 in wide")])[0].verified())
check("  ...and a bare number reads as mm or cm, not as a rejection",
      web_facts.verify(
          [{"field": "h", "value_mm": 95, "source": "u", "quote": "Height 9.5"}],
          [web_facts.Source(url="u", text="Height 9.5")])[0].verified())
check("a wildly different number is still rejected",
      not web_facts.verify(
          [{"field": "h", "value_mm": 400, "source": "u", "quote": "Height 9.5"}],
          [web_facts.Source(url="u", text="Height 9.5")])[0].verified())

# ── a claim read off a picture ────────────────────────────────────────────
# OBSERVED is the honest answer to "how do you verify a photograph". It is
# deliberately NOT a tier of VERIFIED: a quote is checked character by
# character, and nothing equivalent exists for an image. What the harness CAN
# prove is provenance — that the picture was fetched in this run — and the rule
# that follows is that a photo may describe form and may never carry a number.
SHOT = web_facts.Photo(url="https://example.com/img/vase.jpg", path="/tmp/p.png",
                      page="https://example.com/vase", width=800, height=600)

form = web_facts.verify([{"field": "silhouette", "value": "straight-sided, flat rim",
                         "source": "https://example.com/img/vase.jpg"}],
                       [SOURCE], [SHOT])[0]
check("a description of form citing the fetched photo is OBSERVED",
      form.status == web_facts.OBSERVED, f"{form.status}: {form.note}")
check("  ...and is not filed as the model's own memory",
      form.status != web_facts.RECALLED,
      "the harness really did fetch that picture — RECALLED would be untrue")

sized = web_facts.verify([{"field": "height", "value": "220 mm", "value_mm": 220,
                          "source": "https://example.com/img/vase.jpg"}],
                        [SOURCE], [SHOT])[0]
check("a MEASUREMENT read off the photo is rejected",
      sized.status == web_facts.UNSUPPORTED, f"{sized.status}: {sized.note}")
check("  ...and the reason says why a picture cannot carry one",
      "no scale" in sized.note, sized.note)

ghost = web_facts.verify([{"field": "colour", "value": "cobalt",
                          "source": "https://example.com/img/never-fetched.jpg"}],
                        [SOURCE], [SHOT])[0]
check("a photo URL the harness never fetched is not OBSERVED",
      ghost.status != web_facts.OBSERVED, ghost.status)

failed_shot = web_facts.Photo(url="https://example.com/img/x.jpg",
                             error="could not decode the image (OSError)")
check("a photo that failed to load cannot be cited either",
      web_facts.verify([{"field": "colour", "value": "cobalt",
                        "source": "https://example.com/img/x.jpg"}],
                      [SOURCE], [failed_shot])[0].status != web_facts.OBSERVED)

both = web_facts.Research(facts=web_facts.verify(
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


# Degradation: malformed facts are reported, never dropped and never raised on.
messy = web_facts.verify(
    ["not an object", {"field": "x"}, None, 42], [SOURCE])
check("malformed facts are graded rather than crashing the stage", len(messy) == 4)
check("  ...and none of them come back verified",
      not any(f.verified() for f in messy))
check("verify with no sources at all still returns", web_facts.verify(
    [{"field": "h", "value_mm": 1, "source": "u", "quote": "q"}], []) != [])
check("verify(None) is empty, not an error", web_facts.verify(None, []) == [])
# 20261012_114328: the lead's rewrite of a Pi 4 case listed "USB, Ethernet,
# HDMI, audio/jack, power, GPIO"; "GPIO" was researched, as it had been on 20
# logged Pi 5 cases. The board table answers its own parts.
_PI4 = ("Design a protective enclosure for a Raspberry Pi 4 single-board "
        "computer that provides openings for all ports (USB, Ethernet, HDMI, "
        "audio/jack, power, GPIO, etc.) and includes a removable lid that is "
        "secured with screws.\n\nThe user's own words:\nmake a case for a "
        "raspberry pi 4 with every port reachable and a lid held on with screws")

# 20261012_105938: "Length: 1.5 to 3 inches" was on the page, and 38.1 mm
# came back UNSUPPORTED because the unit is written once, after the 3.
_USBPAGE = web_facts.Source(url="https://example.com/usb", final_url="https://example.com/usb",
                           title="USB drive sizes",
                           text="Length: 1.5 to 3 inches\nWidth: 0.4 to 1 inch")
_short = web_facts.verify([{"field": "length", "value": "1.5 to 3 inches",
                           "value_mm": 38.1, "source": "https://example.com/usb",
                           "quote": "Length: 1.5 to 3 inches"}], [_USBPAGE])[0]
check("a range's unit, written once, is the first number's unit too",
      _short.status == web_facts.VERIFIED, (_short.status, _short.note))
_wrong = web_facts.verify([{"field": "length", "value": "1.5 to 3 inches",
                           "value_mm": 45.0, "source": "https://example.com/usb",
                           "quote": "Length: 1.5 to 3 inches"}], [_USBPAGE])[0]
check("  ...and a number the range does not state is still unsupported",
      _wrong.status == web_facts.UNSUPPORTED, (_wrong.status, _wrong.note))

# 20261012_102504: Wikipedia's AA sentence, as the harness fetched it, holds
# a markdown link and a reference mark; the researcher quoted the link's words.
_WIKI = web_facts.Source(
    url="https://en.wikipedia.org/wiki/AA_battery",
    final_url="https://en.wikipedia.org/wiki/AA_battery", title="AA battery",
    text="An AA cell measures 49.5–50.5 mm (1.95–1.99 in) in length, "
         "including the button [terminal](https://en.wikipedia.org/wiki/"
         "Battery_terminal)—and 13.7–14.5 mm (0.54–0.57 in) in diameter.[9] "
         "The positive terminal button should be a minimum 1 mm high.")
_wq = web_facts.verify([{
    "field": "diameter_range_mm", "value": "13.7–14.5", "value_mm": 13.7,
    "source": "https://en.wikipedia.org/wiki/AA_battery",
    "quote": "AA cell measures 49.5–50.5 mm (1.95–1.99 in) in length, "
             "including the button [terminal]—and 13.7–14.5 mm (0.54–0.57 "
             "in) in diameter.[9]"}], [_WIKI])[0]
check("a quote across a markdown link on the page is the page's sentence",
      _wq.status == web_facts.VERIFIED, (_wq.status, _wq.note))
_wq2 = web_facts.verify([{
    "field": "diameter", "value": "13.7–14.5", "value_mm": 13.7,
    "source": "https://en.wikipedia.org/wiki/AA_battery",
    "quote": "the button terminal—and 13.7–14.5 mm (0.54–0.57 in) in diameter."}],
    [_WIKI])[0]
check("  ...and so is one without the brackets or the reference mark",
      _wq2.status == web_facts.VERIFIED, (_wq2.status, _wq2.note))
_wq3 = web_facts.verify([{
    "field": "diameter", "value": "14.9", "value_mm": 14.9,
    "source": "https://en.wikipedia.org/wiki/AA_battery",
    "quote": "the button [terminal]—and 13.7–14.9 mm (0.54–0.57 in) in diameter."}],
    [_WIKI])[0]
check("  ...but a changed number is still not the page's sentence",
      _wq3.status == web_facts.MISQUOTED, (_wq3.status, _wq3.note))

check("a failed source is never quotable",
      web_facts.verify([{"field": "h", "source": "u", "quote": "q"}],
                      [web_facts.Source(url="u", error="HTTP 404")])[0].status
      == web_facts.MISQUOTED)

section("a silhouette is the one thing research could not carry")
# Every fact this module could report was a SCALAR, so research could answer
# "how tall is that bottle" and never "what SHAPE is it" — which for a contour
# bottle, a curved vase or a shaped handle is most of what the object is. The
# stages downstream then had the object's height and its diameter and no
# description of its form at all.

_PAGE = ("The contour bottle stands 193 mm tall and 63.5 mm across the belly, "
         "waisting to 56 mm above it.")
_SPEC = [web_facts.Source(url="https://x/spec", final_url="https://x/spec", text=_PAGE)]
_QUOTE = "stands 193 mm tall and 63.5 mm across the belly"


def _profile_fact(profile, quote=_QUOTE, source="https://x/spec"):
    return web_facts.verify([{"field": "silhouette", "value": "the contour",
                             "source": source, "quote": quote,
                             "profile_mm": profile}], _SPEC)[0]


_good = _profile_fact("27,0; 31.75,60; 28,110; 13,193")
check("a silhouette whose scale the page carries is VERIFIED",
      _good.status == web_facts.VERIFIED, f"{_good.status}: {_good.note}")
check("  ...and the stations survive as numbers, not as prose",
      _good.profile_mm == [(27.0, 0.0), (31.75, 60.0), (28.0, 110.0),
                           (13.0, 193.0)], f"{_good.profile_mm}")
# THE SCALE IS THE HALF THAT MATTERS AND THE HALF THAT IS CHECKABLE. A page
# gives an object's height and widest diameter and never the height its belly
# happens to sit at, so demanding every station would file every profile ever
# read as UNSUPPORTED — a check that is broken rather than strict.
_tenth = _profile_fact("2.7,0; 3.175,6; 2.8,11; 1.3,19.3")
check("the same silhouette at a TENTH scale is refused",
      _tenth.status == web_facts.UNSUPPORTED
      and "overall height" in _tenth.note, f"{_tenth.status}: {_tenth.note}")
_wide = _profile_fact("27,0; 45,60; 28,110; 13,193")
check("a silhouette the page never says is that wide is refused",
      _wide.status == web_facts.UNSUPPORTED
      and "widest diameter" in _wide.note, f"{_wide.status}: {_wide.note}")
# THE FACTOR OF TWO, which is the whole reason the width is read as a DIAMETER
# and only as a diameter. "63.5 mm across the belly" is a RADIUS of 31.75, and
# a profile that puts 63.5 in as a radius verifies against the very number it
# misread — building a bottle twice as wide, cleanly, reporting success. That
# is the silent factor-of-two this project has paid for twice.
_doubled = _profile_fact("54,0; 63.5,60; 56,110; 26,193")
check("a page's DIAMETER put in as a radius is refused, not confirmed by it",
      _doubled.status == web_facts.UNSUPPORTED
      and "widest diameter" in _doubled.note,
      f"{_doubled.status}: {_doubled.note}")
check("  ...and the note says which reading the page actually supports",
      "supports a radius of 63.5, not 127" in _doubled.note, _doubled.note)

# A PROFILE OFF A PHOTOGRAPH IS REFUSED for the reason a `value_mm` off one is:
# a picture has no scale in it, and a table of numbers taken from one is a
# table of guesses wearing the authority of a fetched image.
_photo = web_facts.Photo(url="https://x/pic.jpg", path="/tmp/pic.jpg")
_from_photo = web_facts.verify(
    [{"field": "silhouette", "value": "the contour",
      "source": "https://x/pic.jpg", "profile_mm": "27,0; 31.75,60; 13,193"}],
    _SPEC, photos=[_photo])[0]
check("a silhouette sourced to a PHOTOGRAPH is refused",
      _from_photo.status == web_facts.UNSUPPORTED
      and "no scale" in _from_photo.note,
      f"{_from_photo.status}: {_from_photo.note}")
# ...while a shape claim with no numbers on it is still OBSERVED, which is the
# distinction that must survive: the photo is fetched precisely so the form can
# be described, and filing that with the guesses would tell every later stage
# to discount the object's actual shape.
_seen = web_facts.verify(
    [{"field": "silhouette", "value": "belly low, long shoulder into the neck",
      "source": "https://x/pic.jpg"}], _SPEC, photos=[_photo])[0]
check("  ...while a shape described in WORDS off the same photo is OBSERVED",
      _seen.status == web_facts.OBSERVED, f"{_seen.status}: {_seen.note}")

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
          _bad.status == web_facts.UNSUPPORTED and _why in _bad.note,
          f"{_bad.status}: {_bad.note}")

# BOUNDED, like everything else that reaches a prompt here.
_long = _profile_fact("; ".join(f"{20 + i},{i * 5}" for i in range(40)),
                      quote=_QUOTE)
check("a silhouette of forty stations is cut to the cap",
      _long.profile_mm is not None
      and len(_long.profile_mm) == web_facts.PROFILE_MAX_STATIONS,
      f"{len(_long.profile_mm or [])} stations")

# ── it has to REACH the planner, in the form the builder can pass on ────────


# ═══════════════════════════════════════════════════════════════════════════
section("research could not reach the web at all — 20261002_145745")
# ═══════════════════════════════════════════════════════════════════════════
# Three defects, each of which alone made every lookup return nothing, and the
# run that showed them spent twelve researcher calls finding that out three
# separate times before the lead asked the USER how big a Raspberry Pi is.
import ssl

context = web_facts.tls_context()
check("the TLS context verifies, and has certificates to verify WITH",
      context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
      and (context.cert_store_stats().get("x509_ca", 0) > 0
           or not web_facts._ca_bundles()),
      context.cert_store_stats())
check("  and the opener that fetches uses it",
      any(isinstance(h, web_facts.urllib.request.HTTPSHandler)
          and getattr(h, "_context", None) is context
          for h in _real_opener().handlers))

_DDG = ('<html><body><a rel="nofollow" href="//duckduckgo.com/l/?uddg=https%3A%2F%2F'
        'example.com%2Fpi5%2Dspec&amp;rut=abc" class="result-link">Pi 5 mechanical '
        'drawing</a><a href="//duckduckgo.com/about">About DuckDuckGo</a></body></html>')
_title, _text, _imgs = web_facts.extract(_DDG)
check("a protocol-relative link is still a link",
      "(https://duckduckgo.com/l/?uddg=" in _text, _text)
check("a search engine's redirect is unwrapped to the page it leads to",
      web_facts._search_hits(_text) == [("Pi 5 mechanical drawing",
                                        "https://example.com/pi5-spec")],
      web_facts._search_hits(_text))
import base64 as _b64
_bing = ("https://www.bing.com/ck/a?!&&p=1&u=a1"
         + _b64.urlsafe_b64encode(b"https://example.com/brief").decode().rstrip("=")
         + "&ntb=1")
check("  Bing's base64 form too", web_facts._unwrap(_bing) == "https://example.com/brief",
      web_facts._unwrap(_bing))
check("  and the engine's own chrome is still dropped",
      all("duckduckgo" not in url for _t, url in web_facts._search_hits(_text)))

_tried: list[str] = []


def _first_engine_declines(url, focus="", limit=0):
    _tried.append(url)
    if len(_tried) == 1:
        return web_facts.Source(url=url, final_url=url, text="DuckDuckGo")
    return web_facts.Source(url=url, final_url=url,
                           text="[A spec page](https://example.com/spec)")


_saved_fetch2, web_facts.fetch = web_facts.fetch, _first_engine_declines
try:
    _hits = _REAL_SEARCH("pi 5 dimensions")
finally:
    web_facts.fetch = _saved_fetch2
check("a search page that lists nothing is the engine declining: the next is tried",
      len(_tried) == 2 and _hits == [("A spec page", "https://example.com/spec")],
      f"{_tried} -> {_hits}")

_filler = "\n".join(f"Paragraph {i} about history and software." for i in range(900))
_long = ("Raspberry Pi\nA series of small computers.\n" + _filler
         + "\nSize\n| 85.6 × 56.5 mm (3.37 × 2.22 in)\nUSB\n| 2 × 2.0\n" + _filler)
_cut = web_facts.excerpt(_long, web_facts.MAX_TEXT_CHARS, "Raspberry Pi 5 dimensions")
check("a long page is cut to its measurements, not to its first 8,000 characters",
      len(_long) > 3 * web_facts.MAX_TEXT_CHARS and "85.6 × 56.5 mm" in _cut
      and len(_cut) <= web_facts.MAX_TEXT_CHARS, len(_cut))
check("  the label above a table cell travels with it", "Size\n| 85.6" in _cut)
check("  a port count is not a measurement", "| 2 × 2.0" not in _cut)
check("  the page's opening is kept", _cut.startswith("Raspberry Pi\nA series"))
check("  every kept line is verbatim page text, so a quote from it still verifies",
      all(line in _long for line in _cut.split("\n")
          if line and line != web_facts._EXCERPT_NOTE))
check("a short page is returned whole", web_facts.excerpt("a\nb", 100, "x") == "a\nb")

section("a vague word is not searched for, and a dictionary is not a source")
# 2026-10-10: the planner asked for "typical TV remote control dimensions
# length width height mm". The researcher sent it three times and read the
# dictionary definition of "typical" every time, and the planner invented the
# remote's size.
check("noise words are dropped from a query",
      web_facts.clean_query("typical TV remote control dimensions length width "
                           "height mm")
      == "TV remote control dimensions length width height mm")
check("  ...a query that is ONLY noise is left as it was",
      web_facts.clean_query("typical") == "typical")
check("  ...and 'standard' is kept: 'standard SD card' names a standard",
      web_facts.clean_query("standard SD card size") == "standard SD card size")
# The after-run of the same day asked "What are the diameter and length of a
# standard AA battery in millimeters?" and was given Wikipedia's "Diameter".
check("a QUESTION is searched as keywords, its subject first",
      web_facts.clean_query("What are the diameter and length of a standard AA "
                           "battery in millimeters?")
      == "standard AA battery diameter length")
check("  ...'how big is a X' asks for X's size",
      web_facts.clean_query("How big is a Raspberry Pi 5?") == "Raspberry Pi 5 size"
      and web_facts.clean_query("How long is a TV remote?") == "TV remote length")
check("  ...and a query already written as keywords is left alone",
      web_facts.clean_query("Raspberry Pi 5 board thickness")
      == "Raspberry Pi 5 board thickness")
check("dictionaries and video pages are never sources",
      all(web_facts.reference_source(u) for u in (
          "https://dictionary.cambridge.org/dictionary/english/typical",
          "https://www.merriam-webster.com/dictionary/typical",
          "https://www.thefreedictionary.com/typical",
          "https://www.youtube.com/@typicalgamer",
          "https://www.britannica.com/dictionary/typical")))
check("  ...while an encyclopaedia article or a maker's page is",
      not any(web_facts.reference_source(u) for u in (
          "https://en.wikipedia.org/wiki/Remote_control",
          "https://www.britannica.com/technology/remote-control",
          "https://www.raspberrypi.com/products/raspberry-pi-5/")))
_page = ("[typical | Cambridge](https://dictionary.cambridge.org/dictionary/"
         "english/typical)\n[TypicalGamer](https://www.youtube.com/@typicalgamer)\n"
         "[Remote control - Wikipedia](https://en.wikipedia.org/wiki/Remote_control)")
check("a search result page loses its dictionary and video hits",
      web_facts._search_hits(_page)
      == [("Remote control - Wikipedia",
           "https://en.wikipedia.org/wiki/Remote_control")],
      web_facts._search_hits(_page))
_sent: list[str] = []
_saved_fetch5 = web_facts.fetch
web_facts.fetch = lambda url, **_kw: (_sent.append(url) or web_facts.Source(
    url=url, final_url=url, title="results", text=_page))
try:
    _found = _REAL_SEARCH("typical TV remote control dimensions")
finally:
    web_facts.fetch = _saved_fetch5
check("search() sends the CLEANED query",
      _sent and "typical" not in _sent[0].lower()
      and "remote" in _sent[0].lower(), _sent[:1])
section("a PDF in a font with its own encoding is refused, not shown as soup")
# The Raspberry Pi 5 product brief decodes as '!"#$ %&' and '4%3."4/15%':
# printable, so no character-class test caught it.
for _soup in ('!"#$ %&', '4%3."4/15% 8,"4', "N"):
    check(f"  soup is not read: {_soup!r}", not web_facts._pdf_line_readable(_soup))
for _line in ("29 3.5 11.2 25.8 39.2 6", "u2.7", "Nominal Voltage:",
              "Zinc-Manganese Dioxide (Zn/MnO", "Scale: 1:1 @A4 Drawing: Raspberry Pi 5"):
    check(f"  a drawing's labels and real words are read: {_line!r}",
          web_facts._pdf_line_readable(_line))

section("a Wikipedia article lists the PDFs it cites — the maker's documents")
import json  # noqa: E402
_ext = json.dumps({"parse": {"externallinks": [
    "https://www.raspberrypi.com/news/introducing-raspberry-pi-5/",
    "https://datasheets.raspberrypi.com/pico/pico-product-brief.pdf",
    "https://datasheets.raspberrypi.com/rpi5/raspberry-pi-5-product-brief.pdf",
    "https://web.archive.org/web/2023/https://datasheets.raspberrypi.com/rpi5/raspberry-pi-5-product-brief.pdf"]}})
_saved_read2 = web_facts._read
web_facts._read = lambda url, accept, allowed, max_bytes: web_facts._Fetched(
    url, "application/json", _ext.encode(), False, "utf-8")
try:
    _cited = web_facts.cited_pdfs(web_facts.Source(
        url="https://en.wikipedia.org/wiki/Raspberry_Pi",
        final_url="https://en.wikipedia.org/wiki/Raspberry_Pi", text="x"),
        "raspberry pi 5 rpi5 drawing")
    _not_wiki = web_facts.cited_pdfs(web_facts.Source(
        url="https://example.com/x", text="x"), "rpi5")
finally:
    web_facts._read = _saved_read2
check("only PDFs, the device's own first, and no archive.org duplicate",
      _cited == ["https://datasheets.raspberrypi.com/rpi5/raspberry-pi-5-product-brief.pdf",
                 "https://datasheets.raspberrypi.com/pico/pico-product-brief.pdf"],
      _cited)
check("  ...and nothing for a page that is not a Wikipedia article",
      _not_wiki == [])

section("a request is searched as its first clause, not as a paragraph")
_req = ("Please provide the iPhone 16's overall length, width, and thickness in "
        "millimetres, and for each feature that needs an opening (rear camera "
        "array, front camera/sensor, speaker) give its centre position measured "
        "from the phone's bottom-left corner and its size.")
_q = web_facts.clean_query(_req)
check("the asking words and the asides go, the subject and the sizes stay",
      "iPhone 16" in _q and "length" in _q and "Please" not in _q
      and "(" not in _q and len(_q.split()) <= web_facts.QUERY_MAX_WORDS, _q)
_q2 = web_facts.clean_query("positions and sizes of the volume buttons, the action "
                           "button, the camera module and its lenses, the speaker "
                           "and microphone grilles on the iPhone 16")
check("  ...a subject named LAST leads, so the word cap cannot cut it off",
      _q2.startswith("iPhone 16") and len(_q2.split()) <= web_facts.QUERY_MAX_WORDS, _q2)
check("  ...and a short query is left as it was",
      web_facts.clean_query("iPhone 16 dimensions mm") == "iPhone 16 dimensions mm")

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
_drawn = web_facts.pdf_text(_cid_pdf)
check("the labels of a CID-font drawing come out as text",
      "PRODUCT LENGTH 147.64" in _drawn and "PRODUCT WIDTH 71.63" in _drawn,
      _drawn[:300])
check("  ...each value on the line of the words before it, the bare numbers grouped",
      "SIDE BUTTON 0.45" in _drawn.splitlines()
      and any(line.startswith("0.00 13.62 30.01") for line in _drawn.splitlines()),
      _drawn.splitlines()[:8])
check("  ...where read as Latin-1 the same bytes say nothing",
      "147.64" not in web_facts.pdf_text(_cid_pdf.replace(b"/ToUnicode 2 0 R", b"")))


section("the maker's own drawing is read before anything is searched")
_terms = (b"%PDF-1.4\n1 0 obj\n<< /Length 9999 >>\nstream\nBT ("
          + b"You agree to the following terms and conditions " * 40
          + b") Tj ET\nBT (PRODUCT LENGTH 147.64 mm) Tj ET\nendstream\nendobj")
_with_response(_FakeResponse(_terms))
# no real DNS: the suite once failed here offline ("could not resolve example.com")
web_facts.socket.getaddrinfo = _fake_dns({"example.com": "93.184.216.34"})
try:
    _tsrc = web_facts.fetch("https://example.com/drawing.pdf")
finally:
    web_facts.socket.getaddrinfo = _real_getaddrinfo
check("a long line of a PDF that states no measurement is dropped, a measured one kept",
      "PRODUCT LENGTH 147.64 mm" in _tsrc.text and "terms and conditions" not in _tsrc.text,
      _tsrc.text[:200] or _tsrc.error)


section("a value_mm off by a power of ten from its own value is mended")
# 20261013_212729: "product width = 71.63" with value_mm 71630 — seven of ten
# rejected facts were that slip, the phone's three sizes among them.
_drw = web_facts.Source(url="https://x/d.pdf", final_url="https://x/d.pdf",
                       title="d", text="PRODUCT WIDTH 71.63\nPRODUCT LENGTH 147.64")
_slips = web_facts.verify([
    {"field": "product width", "value": "71.63", "value_mm": 71630,
     "source": "https://x/d.pdf", "quote": "PRODUCT WIDTH 71.63"},
    {"field": "product length", "value": "147.64", "value_mm": 14.764,
     "source": "https://x/d.pdf", "quote": "PRODUCT LENGTH 147.64"},
    {"field": "bogus", "value": "71.63", "value_mm": 5000,
     "source": "https://x/d.pdf", "quote": "PRODUCT WIDTH 71.63"}], [_drw])
check("a value_mm 1000x or 1/10 its value, the quote stating the value, verifies as the value",
      [(f.status, f.value_mm) for f in _slips[:2]]
      == [(web_facts.VERIFIED, 71.63), (web_facts.VERIFIED, 147.64)]
      and "slip of a power of ten" in _slips[0].note, [(f.status, f.value_mm, f.note) for f in _slips])
check("  ...while a number with no such relation to it is still unsupported",
      _slips[2].status == web_facts.UNSUPPORTED)

check("a one-byte font's map adds to Latin-1 and never takes from it",
      web_facts._pdf_decode(b"AB\x01", ({b"\x01": "\u00d8"}, 1)) == "AB\u00d8")
_bomb_cmap = (b"begincmap " + b"1 beginbfrange " + b"<0000> <FFFF> <0041> endbfrange " * 3
              + b"endcmap")
_bc = web_facts._pdf_cmap(_bomb_cmap)
check("a CMap's ranges stop expanding at the cap",
      _bc is not None and len(_bc[0]) <= web_facts.PDF_CMAP_MAX + 65536)


raise SystemExit(report(min_checks=140))
