"""library_add.py: a new item for the user's own parts library, made by Intuition CAD.

The Library page's + button and the `/part` command both come here with a
person's words ("608-2RS bearing", "Arduino Nano"). The library's one rule
holds for this too: NO DIMENSION COMES FROM MEMORY (`parts_library.py`). So
the model never writes a number:

1. **Research** (`pipeline._run_research`, the same pass a design run uses)
   fetches pages and has the researcher quote them; `research.verify` keeps a
   fact only when its quote is in a page the harness fetched and its number is
   in the quote.
2. **One model call** names the part and picks which VERIFIED facts are its
   parameters, by index. It chooses names, a category and the kind of each
   page; it cannot change a value.
3. **The harness writes the entry**: each value is the fact's own, each source
   is the page it was read from, a value is `verified` only when two pages of
   different kinds and publishers state it, and `parts_library.validate_entry`
   must pass before anything is saved.

It is saved in the user's own library (`parts_library.user_parts_dir`), never
in the built-in set and never in a project. A part with no fact a page states
is not saved at all: an entry with no numbers would only say a name exists.
No solid is written (`body`): a picture of an item comes later.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import parts_library as pl

#: The longest description taken in; the rest is dropped before any prompt.
MAX_DESCRIPTION_CHARS = 200
#: At most this many facts are offered to the model and so can become
#: parameters.
MAX_FACTS = 40
#: Every user entry's id starts with this, so it can never take the id of a
#: built-in entry added later.
ID_PREFIX = "user-"
LICENCE = ("Dimensions recorded as facts with this citation by Intuition CAD's research, "
           "which checked that the page states each one; no text of the page is "
           "reproduced.")


@dataclass
class Result:
    ok: bool
    message: str
    id: str = ""
    path: str = ""
    #: Facts the research found that are not in the entry, and why, one line each.
    left_out: list[str] = field(default_factory=list)


def _clean(description: str) -> str:
    return " ".join(str(description or "").split())[:MAX_DESCRIPTION_CHARS]


def _slug(text: str) -> str:
    out = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return out[:60].strip("-") or "part"


def _param_name(text: str) -> str:
    out = re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")
    if not out or not out[0].isalpha():
        out = "p_" + out
    return out[:40]


def _host(url: str) -> str:
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def _source_id(url: str) -> str:
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:8]
    return f"{_slug(_host(url))}-{digest}"


def question(description: str) -> str:
    """What the researcher is asked."""
    return (f"Every published dimension of the {description}: overall size, diameters, "
            f"thicknesses, hole positions and spacings, mass. Quote each one from the "
            f"maker's datasheet or drawing, a standard's table or a distributor's table.")


def prompt(description: str, facts: list, titles: dict[str, str]) -> str:
    """The one call: name the part and choose its parameters from *facts*."""
    lines = []
    for n, f in enumerate(facts):
        size = f"{f.value_mm:g} mm" if f.value_mm is not None else f.value
        lines.append(f"[{n}] {f.field}: {size}  (page: {f.best_source or f.source})")
    pages = sorted({u for f in facts for u in [f.best_source or f.source, *f.agreed_by] if u})
    page_lines = [f"- {u}  {titles.get(u, '')}".rstrip() for u in pages]
    return "\n".join([
        "You are adding one item to a parts library of real parts. A person asked for:",
        f"  {description}",
        "",
        "These facts were read from web pages and checked against the pages' text:",
        *lines,
        "",
        "The pages:",
        *page_lines,
        "",
        "Answer with one JSON object and nothing else:",
        '{"name": "the part\'s full name, with its standard or maker and size",',
        f' "category": one of {", ".join(pl.CATEGORIES)},',
        ' "aliases": ["other names a person would search for"],',
        ' "revision": "which exact part or version this is",',
        ' "params": [{"fact": <index above>, "name": "snake_case name", '
        '"unit": "mm" | "deg" | "g" | "count"}],',
        ' "sources": [{"url": "<a page above>", "publisher": "who published it", '
        f'"kind": one of {", ".join(k for k in pl.KINDS if k != "measured")}}}],',
        ' "notes": "one or two sentences on what the numbers are"}',
        "",
        "Use only facts that are about this exact part. Never write a number: a "
        "parameter is a fact's index, and its value is the fact's. Leave out a fact "
        "that is about another part, a range, or something you cannot name. Give a "
        "source entry for every page a chosen fact came from. If none of the facts "
        "are about this part, answer with an empty params list.",
    ])


def _number_in(value: str, quote: str) -> float | None:
    """The first number in *value*, when the quote states it too."""
    hit = re.search(r"-?\d+(?:\.\d+)?", str(value))
    if not hit:
        return None
    if hit.group() not in str(quote):
        return None
    return float(hit.group())


def build_entry(description: str, facts: list, answer: dict, *, titles: dict[str, str],
                lib: pl.Library, today: datetime.date) -> tuple[dict | None, list[str], str]:
    """(entry, left out, refusal) from the model's *answer* over *facts*.

    Every value and every page comes from *facts*; the answer only names and
    chooses. Returns a refusal sentence (and no entry) when nothing usable is
    left."""
    left_out: list[str] = []
    if not isinstance(answer, dict):
        return None, left_out, "The model's answer was not a JSON object."
    category = answer.get("category")
    if category not in pl.CATEGORIES:
        return None, left_out, f"The model gave no category Intuition CAD knows ({category!r})."
    name = " ".join(str(answer.get("name") or "").split())[:160]
    if not name:
        return None, left_out, "The model gave the part no name."
    pages = {}
    for row in answer.get("sources") or []:
        if not isinstance(row, dict) or not isinstance(row.get("url"), str):
            continue
        kind = row.get("kind") if row.get("kind") in pl.KINDS and row.get("kind") != "measured" \
            else "reference-table"
        publisher = " ".join(str(row.get("publisher") or "").split())[:120] or _host(row["url"])
        pages[row["url"]] = (kind, publisher)

    sources: dict[str, dict] = {}

    def cite(url: str) -> str:
        sid = _source_id(url)
        if sid not in sources:
            kind, publisher = pages.get(url, ("reference-table", _host(url)))
            sources[sid] = {
                "kind": kind, "publisher": publisher,
                "title": (titles.get(url) or _host(url))[:200], "url": url,
                "retrieved": today.isoformat(), "redistribution": "facts",
                "licence": LICENCE,
            }
        return sid

    params: dict[str, dict] = {}
    for row in answer.get("params") or []:
        if not isinstance(row, dict):
            continue
        index = row.get("fact")
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(facts):
            left_out.append(f"a parameter named a fact that is not in the list ({index!r})")
            continue
        fact = facts[index]
        unit = row.get("unit") if row.get("unit") in pl.UNITS else "mm"
        if unit == "mm":
            value = fact.value_mm
        else:
            value = _number_in(fact.value, fact.quote)
        if value is None:
            left_out.append(f"{fact.field}: no number in {unit} the page states")
            continue
        pname = _param_name(row.get("name") or fact.field)
        while pname in params:
            pname += "_2"
        url = fact.best_source or fact.source
        if not url.startswith(("https://", "http://")):
            left_out.append(f"{fact.field}: no page to cite")
            continue
        cited = [cite(url)]
        for other in fact.agreed_by:
            if other.startswith(("https://", "http://")) and _source_id(other) not in cited:
                cited.append(cite(other))
        kinds = {sources[s]["kind"] for s in cited}
        publishers = {sources[s]["publisher"] for s in cited}
        status = "verified" if len(kinds) >= 2 and len(publishers) >= 2 else "single-source"
        if status == "single-source":
            cited = cited[:1]
        params[pname] = {"value": round(float(value), 4), "unit": unit, "tol": None,
                         "source": cited, "status": status}
    if not params:
        return None, left_out, ("None of the facts the research found are about this "
                                "part, so nothing was added.")
    used = {s for p in params.values() for s in p["source"]}
    sources = {k: v for k, v in sources.items() if k in used}

    base = ID_PREFIX + _slug(name)
    eid, n = base, 2
    while eid in lib.entries:
        eid, n = f"{base}-{n}", n + 1
    aliases = [" ".join(str(a).split())[:120] for a in answer.get("aliases") or []
               if isinstance(a, str) and a.strip()]
    if description.lower() not in {a.lower() for a in aliases} and description.lower() != name.lower():
        aliases.insert(0, description)
    entry = {
        "id": eid,
        "name": name,
        "aliases": aliases[:12],
        "category": category,
        "status": "active",
        "revision": " ".join(str(answer.get("revision") or name).split())[:200],
        "variants": [],
        "frame": "Not modelled: numbers only, as read from the sources.",
        "params": params,
        "interfaces": [],
        "keepouts": [],
        "sources": sources,
        "notes": (" ".join(str(answer.get("notes") or "").split())[:600]
                  + " Added by Intuition CAD's research from the pages cited; check a value "
                    "against its page before relying on it.").strip(),
    }
    problems = pl.validate_entry(entry, lib.sources)
    if problems:
        return None, left_out, "The entry did not pass the library's checks: " + "; ".join(problems[:4])
    return entry, left_out, ""


def save(entry: dict, user_dir: Path) -> Path:
    """Write *entry* into the user's own library, atomically."""
    folder = Path(user_dir) / entry["category"]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{entry['id']}.json"
    tmp = path.with_suffix(".json.writing")
    tmp.write_text(json.dumps(entry, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def _parse(text: str) -> dict | None:
    text = str(text or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):] if "{" in text else text
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        out = json.loads(text[start:end + 1])
    except ValueError:
        return None
    return out if isinstance(out, dict) else None


def make(description: str, *, research_fn=None, ask_model=None, progress=None,
         lib: pl.Library | None = None, user_dir: Path | None = None,
         today: datetime.date | None = None) -> Result:
    """Research *description*, build an entry from what the pages state, and
    save it in the user's own library.

    *research_fn(description, question) -> research.Research | None* and
    *ask_model(prompt) -> str* default to the pipeline's research pass and
    its lead model; tests pass their own. *progress(text)* is told each step.
    """
    description = _clean(description)
    say = progress or (lambda _text: None)
    if not description:
        return Result(False, "Say which part to add, for example \"608-2RS bearing\".")
    lib = lib or pl.library()
    user_dir = Path(user_dir) if user_dir else pl.user_parts_dir()
    today = today or datetime.date.today()
    research_fn = research_fn or _research
    ask_model = ask_model or _ask_model

    say(f"Looking up {description}…")
    found = research_fn(description, question(description))
    if found is None:
        return Result(False, "Research is switched off or could not start, so nothing was "
                             "looked up and nothing was added.")
    facts = [f for f in found.verified() if f.field][:MAX_FACTS]
    if not facts:
        read = len(found.read())
        return Result(False, f"No page Intuition CAD could read states the dimensions of "
                             f"{description} ({read} page{'s' if read != 1 else ''} read), "
                             f"so nothing was added. Try the maker's part number.")
    titles = {s.url: s.title for s in found.sources if s.title}
    titles.update({s.final_url: s.title for s in found.sources if s.title and s.final_url})
    say(f"Found {len(facts)} checked number{'s' if len(facts) != 1 else ''}. Writing the entry…")
    answer = _parse(ask_model(prompt(description, facts, titles)))
    if answer is None:
        return Result(False, "The model's answer could not be read, so nothing was added.")
    entry, left_out, refusal = build_entry(description, facts, answer, titles=titles,
                                           lib=lib, today=today)
    if entry is None:
        return Result(False, refusal, left_out=left_out)
    path = save(entry, user_dir)
    pl.forget()
    count = len(entry["params"])
    return Result(True, f"Added {entry['name']} to your library with {count} "
                        f"number{'s' if count != 1 else ''}, each from the page it was read from.",
                  id=entry["id"], path=str(path), left_out=left_out)


def _research(description: str, ask: str):
    """The pipeline's own research pass, on *description*."""
    import pipeline
    import research
    import runtime
    targets = research.request(description, ask)
    if targets is None:
        return None
    ctx = runtime.PipelineContext(brief=description)
    with pipeline.llm.usage_scope("researchAgent"):
        return pipeline._run_research(ctx, targets)


def _ask_model(text: str) -> str:
    import pipeline
    with pipeline.llm.usage_scope("libraryAgent"):
        return pipeline.call_vision_model(text, None, text_model=pipeline.model_for("leadAgent"))
