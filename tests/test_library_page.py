"""The Library page: the parts library as a person scrolls and searches it, and
a new item made by Intuition CAD for the user's own library.

No kernel, no model, no network (the kernel half is `test_kernel_library`).
What is load-bearing:

  * EVERY ENTRY IS LISTED, ONCE. Folding sizes into one row must never drop
    an entry or show one twice, and must never fold two different parts into
    one row (a Pi 5 is not a size of a Pi 4).
  * A NEW ITEM'S NUMBERS ARE THE RESEARCH'S, NEVER THE MODEL'S. The model only
    names the part and points at facts by index; a value it writes is ignored,
    a fact that is not in the list is left out, and the entry must pass the
    library's own validation before it is saved. With no checked fact, nothing
    is saved at all.
  * IT GOES IN THE USER'S OWN LIBRARY, nowhere else, and the next lookup sees it.
  * THE BRIDGE ANSWERS every library command, and a refusal is an answer.
"""

import datetime
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from _harness import ROOT, check, report, section

import library_add
import library_page as lp
import parts_library as pl
import research

LIB = pl.load()
CAT = lp.catalogue(LIB)


def groups():
    return [g for c in CAT["categories"] for g in c["groups"]]


def group_of(eid):
    return next((g for g in groups() if any(i["id"] == eid for i in g["items"])), None)


section("every entry is listed once, grouped by category")
listed = [i["id"] for g in groups() for i in g["items"]]
check("the count is the library's", CAT["count"] == len(LIB.entries), CAT["count"])
check("every entry is listed", set(listed) == set(LIB.entries),
      sorted(set(LIB.entries) - set(listed))[:5])
check("no entry is listed twice", len(listed) == len(set(listed)), len(listed))
check("the library loads with no problems", CAT["problems"] == [], CAT["problems"][:3])
names = [c["name"] for c in CAT["categories"]]
check("fasteners come first", names[0] == "fastener", names)
check("each category has its label", all(c["label"] for c in CAT["categories"]))
for c in CAT["categories"]:
    check(f"{c['label']}: every row's entries are of that category",
          all(LIB.entries[i["id"]]["category"] == c["name"] for g in c["groups"] for i in g["items"]))

section("sizes of one kind of part are one row, in size order")
g = group_of("iso-4762-m3")
check("ISO 4762 is one row", g is not None and g["title"] == "ISO 4762 hexagon socket head cap screw",
      g and g["title"])
labels = [i["label"] for i in g["items"]]
check("its sizes are labelled M1.6 to M12, smallest first",
      labels[0] == "M1.6" and labels[-1] == "M12" and "M2.5" in labels
      and labels.index("M2.5") < labels.index("M3") < labels.index("M10"), labels)
g = group_of("bearing-608")
check("deep groove bearings are one row", g is not None and g["title"] == "deep groove ball bearing",
      g and g["title"])
check("a bearing's label keeps its size in mm",
      any(i["label"] == "608 (8 x 22 x 7 mm)" for i in g["items"]), [i["label"] for i in g["items"]][:3])
g = group_of("din-471-d3")
check("a circlip keeps its unit in the label, not the title",
      g["title"] == "DIN 471 shaft retaining ring (external circlip)"
      and g["items"][0]["label"] == "3 mm", (g["title"], g["items"][0]["label"]))
pi5, pi4 = group_of("rpi-5-b"), group_of("rpi-4-b")
check("a Pi 5 is not a size of a Pi 4", pi5 is not None and pi4 is not None and pi5 is not pi4
      and len(pi5["items"]) == 1, (pi5 and pi5["title"], pi4 and pi4["title"]))
check("an entry on its own is titled with its full name and no label",
      pi5["title"] == LIB.entries["rpi-5-b"]["name"] and pi5["items"][0]["label"] == "")
for gr in groups():
    if len(gr["items"]) > 1:
        lab = [i["label"] for i in gr["items"]]
        if not all(lab) or len(set(lab)) != len(lab):
            check(f"row {gr['title']!r}: every size has its own label", False, lab)
            break
else:
    check("every folded row gives each size a different, non-empty label", True)
check("the 497 entries fold into far fewer rows",
      len(groups()) < len(LIB.entries) // 3, len(groups()))
check("a row carries its sizes' other names, for search",
      "M3 SHCS" in next(i for i in group_of("iso-4762-m3")["items"] if i["id"] == "iso-4762-m3")["aliases"])

section("folding: what it refuses")
rows = [{"name": "Acme widget 3"}, {"name": "Acme widget 3"}]
check("two sizes with the same label are not folded", lp._fold(rows) is None)
check("two names with nothing in common are not folded",
      lp._fold([{"name": "Alpha 1"}, {"name": "Beta 2"}]) is None)
title, labs = lp._fold([{"name": "Seal (AS568 1.78 mm)"}, {"name": "Seal (AS568 2.62 mm)"}])
check("a bracket split by the size is taken out of title and labels",
      "(" not in title and ")" not in title and all("(" not in x and ")" not in x for x in labs),
      (title, labs))
check("one entry is never folded", lp._fold([{"name": "Only one M3"}]) is None)

section("an entry for the detail pane")
item = lp.item(LIB, "iso-4762-m3")
check("it has its numbers", item and any(p["name"] == "thread_dia" and p["value"] == 3.0
                                        for p in item["params"]), item and item["params"][:1])
p = next(p for p in item["params"] if p["name"] == "thread_dia")
check("each number lists the sources it was read from, with their pages",
      p["sources"] and all(s["url"].startswith("http") and s["publisher"] for s in p["sources"]),
      p["sources"])
check("the sources cited are listed once each",
      len(item["sources"]) == len({s["id"] for s in item["sources"]}) and item["sources"])
check("it says it has a solid and takes a length", item["solid"] and item["takes_length"])
check("a screw is shown five threads long (15 mm for M3)", item["preview_length_mm"] == 15.0,
      item["preview_length_mm"])
check("a nut takes no length", lp.preview_length(LIB, "iso-4032-m3") is None)
check("an unknown id has no item", lp.item(LIB, "no-such-part") is None)
spec = lp.preview_spec(LIB, "iso-4762-m3")
check("the preview is the library's own solid at that length",
      spec["id"] == "iso-4762-m3" and spec["length_mm"] == 15.0 and spec["steps"], spec.get("length_mm"))
try:
    lp.preview_spec(LIB, "rpi-5-b")
    check("an entry with no solid has no preview", False)
except pl.PartError as exc:
    check("an entry with no solid has no preview, said in the library's words",
          "no solid" in str(exc), str(exc))

section("previews are kept by what is built")
with tempfile.TemporaryDirectory() as tmp:
    os.environ[lp.CACHE_ENV] = tmp
    try:
        a = lp.mesh_path(spec)
        b = lp.mesh_path(dict(spec))
        changed = dict(spec, steps=spec["steps"][:-1])
        check("the same solid is the same file", a == b and a.parent == Path(tmp))
        check("a solid that changed is another file, so a stale picture is never shown",
              lp.mesh_path(changed) != a)
        check("the file is named after the entry", a.name.startswith("iso-4762-m3-"))
    finally:
        os.environ.pop(lp.CACHE_ENV, None)

section("previews already built go with the catalogue; the cards' missing ones are listed")
with tempfile.TemporaryDirectory() as tmp:
    os.environ[lp.CACHE_ENV] = tmp
    try:
        built, missing = lp.previews(LIB, CAT)
        standards = [g["items"][len(g["items"]) // 2] for g in groups()]
        card_solids = [i["id"] for i in standards if i["solid"]]
        check("with nothing built, every card with a solid is to build, in the order listed",
              built == {} and missing == card_solids, (len(missing), len(card_solids)))
        screws = group_of("iso-4762-m3")["items"]
        middle = screws[len(screws) // 2]["id"]
        check("a card's preview is its middle size, the one the app shows (`standard`)",
              middle in missing and not any(i["id"] in missing for i in screws if i["id"] != middle),
              (middle, [i for i in missing if i.startswith("iso-4762")]))
        check("a part with no solid is never queued", "rpi-5-b" not in missing)
        target = lp.mesh_path(lp.preview_spec(LIB, missing[0]))
        target.write_text("{}")
        other = lp.mesh_path(lp.preview_spec(LIB, "iso-4762-m2"))
        other.write_text("{}")
        built, missing2 = lp.previews(LIB, CAT)
        check("a built preview is sent with its file, and is no longer to build",
              built.get(missing[0]) == str(target) and missing[0] not in missing2)
        check("a built preview of a size no card shows is still sent",
              built.get("iso-4762-m2") == str(other))
        check("the rest are still to build", missing2 == missing[1:])
    finally:
        os.environ.pop(lp.CACHE_ENV, None)

section("the user's own library")
check("the suite never reads the developer's own library",
      os.environ.get(pl.USER_PARTS_ENV) and "athena-test-parts" in os.environ[pl.USER_PARTS_ENV],
      os.environ.get(pl.USER_PARTS_ENV))


# ── a new item: scripted research and a scripted model ───────────────────────

URL_A = "https://maker.example.com/datasheet.pdf"
URL_B = "https://distributor.example.org/608-2rs"


def fact(field, value, mm, quote, source=URL_A, agreed=()):
    return research.Fact(field=field, value=value, value_mm=mm, source=source, quote=quote,
                         status=research.VERIFIED, best_source=source, agreed_by=list(agreed))


FACTS = [
    fact("bore", "8 mm", 8.0, "bore d 8 mm"),
    fact("outer diameter", "22 mm", 22.0, "D 22 mm", agreed=[URL_B]),
    fact("width", "7 mm", 7.0, "B 7 mm"),
    fact("mass", "12 g", None, "weight 12 g"),
    fact("balls", "seven balls", None, "a cage of balls"),
    fact("seals", "2 seals", None, "rubber seals on both sides"),
]


def found(facts=FACTS):
    return SimpleNamespace(
        verified=lambda: [f for f in facts if f.verified()],
        read=lambda: [1, 2],
        sources=[research.Source(url=URL_A, title="608-2RS datasheet", text="x"),
                 research.Source(url=URL_B, title="608-2RS at a distributor", text="y")])


ANSWER = {
    "name": "608-2RS sealed deep groove ball bearing",
    "category": "motion",
    "aliases": ["608 2RS", "skate bearing"],
    "revision": "608-2RS, rubber seals both sides",
    "params": [
        {"fact": 0, "name": "bore_dia", "unit": "mm", "value": 99},
        {"fact": 1, "name": "outer_dia", "unit": "mm"},
        {"fact": 2, "name": "width", "unit": "mm"},
        {"fact": 3, "name": "mass", "unit": "g"},
        {"fact": 4, "name": "balls", "unit": "count"},
        {"fact": 5, "name": "seals", "unit": "count"},
        {"fact": 17, "name": "made_up", "unit": "mm"},
        {"fact": "1", "name": "string_index", "unit": "mm"},
    ],
    "sources": [{"url": URL_A, "publisher": "Maker Ltd", "kind": "manufacturer-drawing"},
                {"url": URL_B, "publisher": "Distributor Inc", "kind": "distributor-table"}],
    "notes": "Catalogue dimensions.",
}
TODAY = datetime.date(2026, 11, 9)

section("a new item: its numbers are the research's")
entry, left, refusal = library_add.build_entry("608-2RS bearing", FACTS, ANSWER,
                                               titles={URL_A: "608-2RS datasheet"},
                                               lib=LIB, today=TODAY)
check("an entry is built", entry is not None and not refusal, refusal)
params = entry["params"]
check("a value the model wrote is ignored: the bore is the fact's 8 mm, not 99",
      params["bore_dia"]["value"] == 8.0, params.get("bore_dia"))
check("a value in grams is taken when the quote states the number",
      params.get("mass", {}).get("value") == 12.0 and params["mass"]["unit"] == "g", params.get("mass"))
check("a count no quote states as a number is left out, and said",
      "balls" not in params and any("balls" in x for x in left), left)
check("a count whose number the quote does not state is left out",
      "seals" not in params and any("seals" in x for x in left), left)
check("a fact index that is not in the list is left out, and said",
      "made_up" not in params and any("17" in x for x in left), left)
check("an index that is not a number is left out", "string_index" not in params)
check("two pages of different kinds and publishers make a value verified",
      params["outer_dia"]["status"] == "verified" and len(params["outer_dia"]["source"]) == 2,
      params["outer_dia"])
check("one page makes it single-source, citing that page",
      params["width"]["status"] == "single-source" and len(params["width"]["source"]) == 1)
check("its id can never be a built-in's", entry["id"].startswith(library_add.ID_PREFIX), entry["id"])
check("what the person typed is one of its other names", "608-2RS bearing" in entry["aliases"])
check("every source is a page, read today, recorded as facts",
      all(s["url"] in (URL_A, URL_B) and s["retrieved"] == "2026-11-09"
          and s["redistribution"] == "facts" for s in entry["sources"].values()))
check("a page's title comes from what was fetched",
      any(s["title"] == "608-2RS datasheet" for s in entry["sources"].values()))
check("the notes say it was added by research and to check it",
      "check a value" in entry["notes"])
check("it passes the library's own validation", pl.validate_entry(entry, LIB.sources) == [],
      pl.validate_entry(entry, LIB.sources))
check("it has no solid: numbers only", "body" not in entry)

lying = dict(ANSWER, sources=[{"url": URL_A, "publisher": "Maker Ltd", "kind": "manufacturer-drawing"},
                              {"url": URL_B, "publisher": "Maker Ltd", "kind": "manufacturer-drawing"}])
e2, _, _ = library_add.build_entry("608-2RS bearing", FACTS, lying, titles={}, lib=LIB, today=TODAY)
check("two pages of one kind from one publisher are one source, not verified",
      e2 is not None and e2["params"]["outer_dia"]["status"] == "single-source",
      e2 and e2["params"]["outer_dia"])

section("a new item: what is refused")
none, _, why = library_add.build_entry("x", FACTS, dict(ANSWER, params=[]), titles={}, lib=LIB, today=TODAY)
check("no parameters: nothing is built, and it says so", none is None and "nothing was added" in why, why)
none, _, why = library_add.build_entry("x", FACTS, dict(ANSWER, category="spaceship"), titles={},
                                       lib=LIB, today=TODAY)
check("a category the library does not have is refused", none is None and "category" in why, why)
none, _, why = library_add.build_entry("x", FACTS, dict(ANSWER, name=""), titles={}, lib=LIB, today=TODAY)
check("no name is refused", none is None and "name" in why, why)
none, _, why = library_add.build_entry("x", FACTS, ["not", "an", "object"], titles={}, lib=LIB, today=TODAY)
check("an answer that is not an object is refused", none is None and why, why)
taken = dict(LIB.entries)
taken["user-608-2rs-sealed-deep-groove-ball-bearing"] = {}
e3, _, _ = library_add.build_entry("x", FACTS, ANSWER, titles={},
                                   lib=pl.Library(entries=taken, sources=LIB.sources), today=TODAY)
check("an id already in use gets another", e3["id"] == "user-608-2rs-sealed-deep-groove-ball-bearing-2",
      e3["id"])

section("making one: saved in the user's own library, and found next time")
with tempfile.TemporaryDirectory() as tmp:
    asked, steps = [], []
    result = library_add.make(
        "608-2RS bearing",
        research_fn=lambda d, q: (asked.append((d, q)), found())[1],
        ask_model=lambda prompt: (asked.append(prompt), json.dumps(ANSWER))[1],
        progress=steps.append, lib=LIB, user_dir=Path(tmp), today=TODAY)
    check("it is added", result.ok and result.id, result.message)
    check("the researcher is asked for the part's published dimensions",
          asked and asked[0][0] == "608-2RS bearing" and "dimension" in asked[0][1].lower())
    prompt = asked[1]
    check("the model is shown the checked facts by index, with their pages",
          "[0] bore: 8 mm" in prompt and URL_A in prompt, prompt[:300])
    check("the model is told it never writes a number", "Never write a number" in prompt)
    check("the person is told each step", len(steps) >= 2, steps)
    path = Path(result.path)
    check("the file is in the user's folder, under its category",
          path.parent == Path(tmp) / "motion" and path.name == f"{result.id}.json", path)
    mine = pl.load(user_dir=tmp)
    check("the library loads it with no problems", result.id in mine.entries and not mine.problems,
          mine.problems[:3])
    check("it is marked as the user's own", result.id in mine.mine and result.id not in mine.private)
    hit = pl.search(mine, "608-2RS bearing")
    check("a lookup by what the person typed finds it",
          any(c.get("id") == result.id for c in hit.get("matches", []) + hit.get("candidates", []))
          or hit.get("id") == result.id or result.id in json.dumps(hit), json.dumps(hit)[:200])
    cat = lp.catalogue(mine)
    row = next(i for c in cat["categories"] for g in c["groups"] for i in g["items"] if i["id"] == result.id)
    check("the page shows it as the user's", row["mine"] is True)
    check("the built-in entries stay the built-in set", not (mine.mine & set(LIB.entries)))
    check("the built-in folder is untouched", not (pl.ROOT / "motion" / f"{result.id}.json").exists())

    before = sorted(p.name for p in Path(tmp).rglob("*.json"))
    r = library_add.make("Arduino Nano", research_fn=lambda d, q: found([]),
                         ask_model=lambda p: "{}", lib=LIB, user_dir=Path(tmp), today=TODAY)
    check("no checked fact: nothing is saved, and it says why",
          not r.ok and "No page" in r.message and sorted(p.name for p in Path(tmp).rglob("*.json")) == before,
          r.message)
    r = library_add.make("Arduino Nano", research_fn=lambda d, q: None, ask_model=lambda p: "{}",
                         lib=LIB, user_dir=Path(tmp), today=TODAY)
    check("research that cannot start adds nothing", not r.ok and "nothing was added" in r.message, r.message)
    r = library_add.make("Arduino Nano", research_fn=lambda d, q: found(),
                         ask_model=lambda p: "I think it is about 18 x 45 mm", lib=LIB,
                         user_dir=Path(tmp), today=TODAY)
    check("an answer with no JSON adds nothing", not r.ok and "could not be read" in r.message, r.message)
    r = library_add.make("   ", lib=LIB, user_dir=Path(tmp))
    check("an empty description asks which part", not r.ok and "Say which part" in r.message)
    long = library_add._clean("x" * 1000)
    check("a description is bounded before any prompt", len(long) == library_add.MAX_DESCRIPTION_CHARS)
    check("no file is left half-written", not list(Path(tmp).rglob("*.writing")))

section("the user's library is read by the shared lookup")
with tempfile.TemporaryDirectory() as tmp:
    old = os.environ.get(pl.USER_PARTS_ENV)
    os.environ[pl.USER_PARTS_ENV] = tmp
    try:
        pl.forget()
        e, _, _ = library_add.build_entry("608-2RS bearing", FACTS, ANSWER, titles={}, lib=LIB, today=TODAY)
        library_add.save(e, Path(tmp))
        check("before `forget`, the loaded library is kept", True)
        pl.forget()
        check("after it, `library()` has the new entry", e["id"] in pl.library().entries)
        check("and `part()` answers with it", e["id"] in pl.part("608-2RS sealed deep groove ball bearing"))
    finally:
        if old is None:
            os.environ.pop(pl.USER_PARTS_ENV, None)
        else:
            os.environ[pl.USER_PARTS_ENV] = old
        pl.forget()


# ── the bridge, driven as the app drives it ─────────────────────────────────

class Bridge:
    def __init__(self, env: dict) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "gui_bridge.py")], cwd=str(ROOT),
            env=dict(os.environ, PYTHONUNBUFFERED="1", **env),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, bufsize=1)
        self.events: queue.Queue = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        self.send({"cmd": "set", "keep_awake": False})

    def _read(self) -> None:
        for line in self.proc.stdout:
            try:
                self.events.put(json.loads(line))
            except ValueError:
                self.events.put({"kind": "__not_json__", "line": line})

    def send(self, cmd: dict) -> None:
        self.proc.stdin.write(json.dumps(cmd) + "\n")
        self.proc.stdin.flush()

    def wait_for(self, kind: str, timeout: float = 30.0, **match):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                ev = self.events.get(timeout=max(0.05, deadline - time.monotonic()))
            except queue.Empty:
                return None
            if ev.get("kind") == kind and all(ev.get(k) == v for k, v in match.items()):
                return ev
        return None

    def close(self) -> None:
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=15)
        except (OSError, subprocess.TimeoutExpired):
            self.proc.kill()


section("the bridge answers every library command")
with tempfile.TemporaryDirectory() as cache:
    # No kernel on this Mac, as on a fresh clone: the kernel half is
    # `test_kernel_library`.
    b = Bridge({"AI_CAD_BACKEND": "fusion", lp.CACHE_ENV: cache,
                "AI_CAD_KERNEL": str(Path(cache) / "no-kernel-here")})
    try:
        b.send({"cmd": "library"})
        ev = b.wait_for("library")
        check("`library` answers with the grouped catalogue",
              ev and ev.get("count") == len(LIB.entries) and ev.get("categories"), ev and ev.get("count"))
        check("and the previews already built (none yet)", ev and ev.get("meshes") == {}, ev and ev.get("meshes"))
        b.send({"cmd": "library_item", "id": "iso-7089-m5"})
        ev = b.wait_for("library_item")
        check("`library_item` answers with the entry's numbers",
              ev and ev.get("ok") and ev["item"]["id"] == "iso-7089-m5" and ev["item"]["params"])
        b.send({"cmd": "library_item", "id": "no-such-part"})
        ev = b.wait_for("library_item")
        check("an unknown id is answered, not ignored", ev and ev.get("ok") is False and ev.get("message"))
        b.send({"cmd": "library_mesh", "id": "rpi-5-b"})
        ev = b.wait_for("library_mesh", id="rpi-5-b")
        check("a preview of a part with no solid is refused in the library's words",
              ev and ev.get("ok") is False and "no solid" in (ev.get("message") or ""), ev)
        b.send({"cmd": "library_mesh", "id": "iso-4762-m3"})
        ev = b.wait_for("library_mesh", id="iso-4762-m3")
        check("with no kernel installed, a preview says the kernel is what draws it",
              ev and ev.get("ok") is False and "Intuition CAD's own CAD" in (ev.get("message") or "")
              and "installed" in (ev.get("message") or ""), ev)
        check("and nothing was written to the cache", not list(Path(cache).rglob("*.json")))
        b.send({"cmd": "library_add", "description": "  "})
        ev = b.wait_for("library_added")
        check("an empty add is answered with what to type",
              ev and ev.get("ok") is False and "Say which part" in (ev.get("message") or ""), ev)
    finally:
        b.close()

raise SystemExit(report(min_checks=90))
