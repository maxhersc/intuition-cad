"""`part(query)`: the lookup, what it returns, and the two places it is a tool (MAX-22).

No kernel, no model, no network. What is load-bearing:

  * THE LOOKUP NEVER PICKS BETWEEN PARTS SILENTLY. A size, a standard number or
    a revision in the query (any word with a digit in it) must appear in the
    entry, so an M4 is never answered with an M3 (a Pi 5 is not a Pi 4); two
    matches come back as candidates to ask about; no match says so and does not
    offer a number.
  * THE ANSWER IS NUMBERS WITH THEIR SOURCES: value, tolerance, status and the
    ids it was read from, then each source's kind, URL and retrieval date, and
    the notes where two sources disagreed.
  * IT IS READ-ONLY AND NEEDS NO MODEL. The lead calls it as a cheap tool and
    its result reaches the lead's next prompt; the one agent has it as a tool,
    with no `research` to point at. Both go through the same function.
  * A PROJECT'S OWN PARTS answer through the same tool, and only that project's.
"""

import json
import tempfile
import types
from pathlib import Path

from _harness import check, report, section

import agents
import one_agent
import parts_library as pl
import pipeline

LIB = pl.load()
# The lookup is held against the first slice's 33 entries (PARTS_LIBRARY.md,
# step 4): a family added later changes what "M3" or "M3 screw" matches, which
# is the library growing, not the lookup breaking. Each family's own test checks
# its own queries against the whole library. `part()` reads `_default`, so the
# lead's and the one agent's tools below see the same frozen set.
_FIRST_PREFIXES = ("iso-4762-m", "iso-4032-m", "iso-7089-m", "iso-7380-1-m", "iso-273-m")
_FIRST_SIZES = {"2", "2.5", "3", "4", "5", "6", "8"}
LIB.entries = {i: e for i, e in LIB.entries.items()
               if i.startswith(_FIRST_PREFIXES)
               and i.rsplit("-m", 1)[1].removesuffix("-holes") in _FIRST_SIZES}
pl._default = LIB
S_ = lambda q: pl.search(LIB, q)

# ═══════════════════════════════════════════════════════════════════════════
section("a query that names one part finds it")
r = S_("M3 socket head cap screw")
check("an alias finds its entry, exactly", r["status"] == "found" and r["entry"] == "iso-4762-m3"
      and r["exact"], r)
check("case, spacing and punctuation do not matter", S_("  m3   SOCKET-head, cap screw!")["entry"] == "iso-4762-m3")
check("a stop word is not a word: 'what is the M4 hex nut size' finds the nut",
      S_("what is the M4 hex nut size")["entry"] == "iso-4032-m4")
r = S_("ISO 4032 M5")
check("a standard and a size find the part", r["status"] == "found" and r["entry"] == "iso-4032-m5", r)
check("a thread size with a point stays one word: M2.5 is not M2",
      S_("M2.5 washer")["entry"] == "iso-7089-m2.5" and S_("M2 washer")["entry"] == "iso-7089-m2")
r = S_("M4x10 hex nut")
check("a length is set aside, not matched: 'M4x10' asks for the M4",
      r["status"] == "found" and r["entry"] == "iso-4032-m4" and r["ignored"] == ["length 10 mm"], r)
check("  with the spelling 'M4 x 10' too", S_("M4 x 10 nut")["ignored"] == ["length 10 mm"])
check("a longer query that contains the alias still finds it (extra words are ignored)",
      S_("I need an M3 stainless steel socket head cap screw for a lid")["entry"] == "iso-4762-m3")
check("a tap drill is found by its words", S_("M5 tap drill")["entry"] == "iso-273-m5-holes")
check("a hole sheet is found by its standard", S_("ISO 273 M8")["entry"] == "iso-273-m8-holes")

section("a query that names no single part asks, and never guesses")
r = S_("M3 screw")
check("'M3 screw' is the cap head and the button head: two candidates, no entry chosen",
      r["status"] == "ambiguous" and set(r["candidates"]) == {"iso-4762-m3", "iso-7380-1-m3"}
      and "entry" not in r, r)
r = S_("M3")
check("a size alone matches every M3 part, so it asks",
      r["status"] == "ambiguous" and len(r["candidates"]) == 5, r)
r = S_("ISO 4762")
check("a standard alone asks which size, and says how many more there are",
      r["status"] == "ambiguous" and len(r["candidates"]) == pl.MAX_CANDIDATES and r["more"] == 1, r)
check("the candidates come in a stable order", S_("M3")["candidates"] == S_("M3")["candidates"])

section("a size or revision that is not in the library is not matched by its neighbour")
r = S_("M7 nut")
check("an M7 nut is NOT answered with an M6 or M8", r["status"] == "none", r)
check("  but the nearest parts by words are named, marked as not matching",
      {n["id"] for n in r["near"]} <= {e for e in LIB.entries if e.startswith("iso-4032")} and r["near"], r)
check("an M3 hex nut is not answered with an M4", S_("M3 hex nut")["entry"] == "iso-4032-m3")
r = S_("M10 clearance hole")
check("M10 is outside the shipped sizes: no match", r["status"] == "none", r)
check("a part nobody entered finds nothing at all", S_("Raspberry Pi 5")["status"] == "none"
      and S_("Raspberry Pi 5")["near"] == [])
check("an empty query finds nothing", S_("")["status"] == "none" and S_("the a of")["status"] == "none")
check("a name that shares only the size says nothing: 'M3 gizmo' finds nothing",
      S_("M3 gizmo")["status"] == "none", S_("M3 gizmo"))

# revisions and variants, with a fixture library: a Pi 5 is not a Pi 4
def board(i, n, name, aliases):
    return {"id": i, "name": name, "aliases": aliases, "category": "board", "revision": f"Rev {n}",
            "status": "active", "variants": [],
            "params": {"width": {"value": 85.0, "unit": "mm", "tol": None, "status": "single-source",
                                 "source": ["bench"]}},
            "sources": {"bench": {"kind": "measured", "publisher": "me", "title": "calipers",
                                  "url": "https://example.com/bench", "retrieved": "2026-10-28",
                                  "redistribution": "permitted", "licence": "mine"}}}


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp).resolve()
    parts = tmp / "proj" / "parts"
    parts.mkdir(parents=True)
    for n in ("4", "5"):
        (parts / f"b{n}.json").write_text(json.dumps(board(f"testboard-{n}", n, f"Test Board {n}",
                                                           [f"TB{n}", f"Test Board {n} B"])))
    lib = pl.load(tmp / "proj")
    check("the fixture library loads", not lib.problems, lib.problems)
    r = pl.search(lib, "test board")
    check("two revisions of one board: 'test board' asks, it does not pick the newer",
          r["status"] == "ambiguous" and set(r["candidates"]) == {"testboard-4", "testboard-5"}, r)
    check("'test board 5' finds the 5 and the 4 is not offered",
          pl.search(lib, "test board 5")["entry"] == "testboard-5")
    check("'test board 6' finds nothing: a revision that does not exist is not rounded",
          pl.search(lib, "test board 6")["status"] == "none")
    check("the project's parts answer through `part` for that project",
          "Test Board 5" in pl.part("test board 5", tmp / "proj")
          and "private to the project" in pl.part("test board 5", tmp / "proj"))
    check("  and not for the built-in library alone", pl.part("test board 5").startswith("No part"))
    check("  or for another project", pl.part("test board 5", tmp / "other").startswith("No part"))

# ═══════════════════════════════════════════════════════════════════════════
section("the answer is numbers with their sources")
text = pl.part("M3 socket head cap screw")
for needle, why in [("head_dia = 5.5 mm", "the value"), ("tol -0.18 / +0", "the tolerance"),
                    ("hex_socket_size = 2.5 mm, tol +0.02 / +0.08", "a tolerance above the value"),
                    ("[verified; fastenit-iso4762, torqbolt-iso4762]", "status and source ids"),
                    ("https://fasten.it/norms/norm/din_en_iso_4762", "the URL"),
                    ("retrieved 2026-10-28", "the retrieval date"),
                    ("reference-table", "the kind"), ("manufacturer-catalogue", "the other kind"),
                    ("Revision: ISO 4762", "the revision"),
                    ("Frame:", "the frame the numbers are in")]:
    check(f"the reply carries {why}", needle in text, needle)
check("the reply is under 4000 characters (it goes into a prompt)", len(text) < 4000, len(text))
holes = pl.part("M4 tap drill")
check("a derived value shows its formula and still its source",
      "tap_drill = 3.3 mm = thread_dia - pitch  [verified; optimas-tapping]" in holes, holes)
m6 = pl.part("M6 nut")
check("a disagreement between sources is in the reply, so it is not lost",
      "THICKNESS NOT RECORDED" in m6 and "thickness =" not in m6)
check("no number in a reply is one the library does not hold: every `= N mm` is a parameter",
      all(any(f"= {pl._g(p['value'])} {p['unit']}" in line for p in LIB.entries["iso-4762-m3"]["params"].values())
          for line in text.splitlines() if line.startswith("  ") and " = " in line and "[" in line))
amb = pl.part("M3 screw")
check("an ambiguous reply asks and lists ids and names, with no dimension in it",
      "Do not choose between them silently" in amb and "iso-4762-m3" in amb and "head_dia" not in amb)
none = pl.part("M7 nut")
check("a miss says so and forbids filling it in from memory",
      none.startswith('No part in the library matches "M7 nut"') and "from memory" in none)
check("  the lead is pointed at `research`, whose result is a proposed entry, never verified",
      "`research`" in none and "never verified" in none)
no_research = pl.part("M7 nut", research=False)
check("  the one agent, which has no `research`, is told to ask or to say it assumed",
      "`research`" not in no_research and "assumption" in no_research and "Ask the user" in no_research)
check("a length is said to have been set aside", "length 10 mm" in pl.part("M4x10 hex nut"))
check("an empty query is answered with how to ask, not an error",
      "needs a `query`" in pl.part("") and "needs a `query`" in pl.part(None))

PROP = {"id": "iso-7380-1-m2", "name": "ISO 7380-1 M2 button head screw", "category": "fastener",
        "revision": "ISO 7380-1", "status": "proposed", "aliases": ["M2 button head screw"]}
with tempfile.TemporaryDirectory() as tmp:
    (Path(tmp) / "parts").mkdir()
    (Path(tmp) / "parts" / "p.json").write_text(json.dumps(PROP))
    text = pl.part("M2 button head screw", tmp)
    check("a proposed part is found, and said to have NO numbers",
          "STATUS PROPOSED" in text and "NO numbers" in text and "Parameters" not in text, text)

# ═══════════════════════════════════════════════════════════════════════════
section("the lead has it as a cheap tool, and the result reaches its next prompt")
spec = pipeline.AGENT_TOOL_SPECS["leadAgent"]
check("`part` is in the lead's output contract, with a typed `query`", spec.get("part") == {"query": str})
check("  as a cheap tool: it changes nothing and may chain", "part" in pipeline.LEAD_CHEAP_TOOLS
      and "part" not in pipeline.LEAD_RUN_TOOLS)
lead = agents.AGENTS["leadAgent"].INSTRUCTIONS
check("the prompt documents it, with its field", '"tool": "part", "query"' in lead)
check("  and says never to write such a dimension from memory", "Never state such a dimension from memory" in lead)
try:
    pipeline.parse_agent_output(json.dumps({"thought": "t", "tool": "part", "query": 3}), "leadAgent")
    refused = False
except Exception:                                   # noqa: BLE001
    refused = True
check("a `part` call whose query is not text is refused at the boundary", refused)
ok = pipeline.parse_agent_output(json.dumps({"thought": "t", "tool": "part", "query": "M3 nut"}), "leadAgent")
check("  and one with a text query parses", ok["tool"] == "part" and ok["query"] == "M3 nut")

PROMPTS, CALLS, LEAD = [], [], []


def fake_decision(agent, prompt, image_path=None, status=None):
    CALLS.append(agent)
    if agent != "leadAgent":
        raise SystemExit(f"{agent} was called: `part` must not start a run")
    PROMPTS.append(prompt)
    return pipeline.parse_agent_output(json.dumps(LEAD.pop(0)), agent)


pipeline.get_agent_decision = fake_decision
pipeline.emit = lambda kind, **kw: None
pipeline.ensure_fusion_ready = lambda: None
pipeline.get_fusion_state = lambda *a, **k: {"state": {}}
T = lambda tool, **kw: {"thought": "t", "tool": tool, **kw}
LEAD[:] = [T("part", query="M3 socket head cap screw"), T("chat", message="Head 5.5 mm.")]
sess = pipeline.get_session("parts-tools")
result = pipeline.lead_turn("what is the head of an M3 cap screw?", [], sess)
check("the lead looked up the part, then answered: two lead calls and no run",
      CALLS == ["leadAgent", "leadAgent"] and result.kind == "chat", CALLS)
check("the second prompt carries the sourced numbers the first call returned",
      "head_dia = 5.5 mm" in PROMPTS[1] and "fastenit-iso4762" in PROMPTS[1])
check("  next to the call that asked for them", 'part {"query": "M3 socket head cap screw"}' in PROMPTS[1])
check("the first prompt did not have them", "head_dia = 5.5 mm" not in PROMPTS[0])
LEAD[:] = [T("part", query="M7 nut"), T("chat", message="Not in the library.")]
CALLS.clear(), PROMPTS.clear()
pipeline.lead_turn("an M7 nut?", [], pipeline.get_session("parts-tools-2"))
check("a miss reaches the lead as a miss, with `research` offered",
      "No part in the library matches" in PROMPTS[1] and "`research`" in PROMPTS[1])

pipeline.use_project(None)
with tempfile.TemporaryDirectory() as tmp:
    (Path(tmp) / "parts").mkdir()
    (Path(tmp) / "parts" / "b.json").write_text(json.dumps(board("testboard-9", "9", "Test Board 9", ["TB9"])))
    pipeline.use_project(tmp)
    LEAD[:] = [T("part", query="test board 9"), T("chat", message="ok")]
    CALLS.clear(), PROMPTS.clear()
    pipeline.lead_turn("test board 9?", [], pipeline.get_session("parts-tools-3"))
    check("the lead reads the project's own parts through the folder the app set",
          "Test Board 9" in PROMPTS[1] and "private to the project" in PROMPTS[1])
    pipeline.use_project(None)
    LEAD[:] = [T("part", query="test board 9"), T("chat", message="ok")]
    CALLS.clear(), PROMPTS.clear()
    pipeline.lead_turn("test board 9?", [], pipeline.get_session("parts-tools-4"))
    check("  and no longer once the project is gone", "No part in the library matches" in PROMPTS[1])

# ═══════════════════════════════════════════════════════════════════════════
section("the one agent has it as a tool, and cannot be told to research")
tools = {t["name"]: t for t in one_agent.tools()}
check("`part` is in the one agent's tool list with a required `query`",
      "part" in tools and tools["part"]["input_schema"]["required"] == ["query"])
check("  and the tool list is still deterministic",
      json.dumps(one_agent.tools(), sort_keys=True) == json.dumps(one_agent.tools(), sort_keys=True))
check("the system prompt tells it to use `part` and never write the dimension from memory",
      "`part`" in one_agent.SYSTEM and "from memory" in one_agent.SYSTEM)
check("the tool description says it is read-only", "Read-only" in tools["part"]["description"])
fake = types.SimpleNamespace(pl=pipeline)
out, is_error = one_agent._Run.part(fake, {"query": "M3 hex nut"})
check("the handler returns the sourced numbers and is not an error",
      not is_error and "across_flats = 5.5 mm" in out and "torqbolt-iso4032" in out, out[:200])
out, is_error = one_agent._Run.part(fake, {"query": "M7 nut"})
check("a miss tells the one agent to ask the user, not to research",
      not is_error and "Ask the user" in out and "`research`" not in out)
out, _ = one_agent._Run.part(fake, {})
check("a call with no query says what it needs", "needs a `query`" in out)
call = types.SimpleNamespace(name="part", input={"query": "M5 washer"})
dispatched = types.SimpleNamespace(pl=pipeline, part=lambda a: one_agent._Run.part(fake, a))
dispatched.state = dispatched.check = dispatched.accept = dispatched.script = None
dispatched.rewind = dispatched.ask_user = dispatched.done = dispatched.delegate = None
dispatched.measure = dispatched.look = dispatched.simulate = None
dispatched.program = dispatched.program_edit = dispatched.intent_ = dispatched.critique = None
out, is_error = one_agent._Run.dispatch(dispatched, call)
check("`dispatch` routes a `part` call to the handler",
      not is_error and "ISO 7089 M5 plain washer" in out, out[:120])

raise SystemExit(report(min_checks=68))
