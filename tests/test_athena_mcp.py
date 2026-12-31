"""Intuition CAD's MCP server (MAX-46): what it offers, without a kernel.

`athena_mcp.py` puts the one agent's toolset in front of any MCP client. The
claim worth testing is that it is the SAME toolset: the specs are
`one_agent.tools()` and the handlers `one_agent._Run`, so a tool added to the
catalog, or a harness guard changed, reaches a client with no edit here. This
checks the list, the instructions, the protocol and the stdout rule. The
guards themselves, against real geometry, are `test_kernel_athena_mcp`.
"""
import base64
import io
import os
import json
import re
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

# The TYPED authoring mode; the `program` default is tested in
# test_program_recipe.py (2026-11-27).
os.environ["AI_CAD_AUTHORING"] = "actions"

import athena_mcp
from benchmark import dev_tools
import runtime
import fusion_actions
import mcp_stdio
import one_agent

# Every tool (`--tools all`): the list below is the whole one; the core set a
# person's server lists by default is tested under "Tiers".
server = athena_mcp.AthenaServer(session_id="mcp-test", tools="all")


def rpc(method, params=None, msg_id=1):
    message = {"jsonrpc": "2.0", "method": method, "id": msg_id}
    if params is not None:
        message["params"] = params
    return server.handle(message)


section("One source of truth for the tools")
offered = {t["name"]: t for t in athena_mcp.mcp_tools()}
agent = {t["name"]: t for t in one_agent.tools()}
GONE = {"ask_user", "look", "start_chat", "git", "doc", "note"}
check("every one-agent tool is offered but ask_user, look (it is `render`), the app's "
      "start_chat and Claude Code's own git, doc and note",
      set(agent) - set(offered) == GONE, set(agent) - set(offered))
check("the only additions are the project tools `project`, `init`, `build`, `import`, the contract's "
      "`contract`, `interfaces`, `envelope`, `integrate`, `bom`, the electrical record's `electrical_show`, "
      "`electrical`, `power`, `harness`, `render`, `show`, `export` and `review`; `begin` (the run ceremony) is gone",
      set(offered) - set(agent) == {"project", "init", "build", "import", "contract", "interfaces", "envelope",
                                    "integrate", "bom", "electrical_show", "electrical", "power",
                                    "harness", "render", "show", "export", "page", "marks", "review"}
      and "begin" not in offered, set(offered) - set(agent))
check("git, doc and note stay in the app's one agent", GONE - {"ask_user", "look"} <= set(agent))


def _without_design(schema):
    schema = json.loads(json.dumps(schema))
    schema["properties"].pop("design", None)
    return schema


def _without_scope(schema):
    schema = _without_design(schema)
    schema["properties"].pop("scope", None)      # `check`'s project-level scope, MCP only
    return schema


check("a tool's schema is the one agent's, verbatim, bar the optional `design` (and `check`'s `scope`)",
      all(_without_scope(offered[n]["inputSchema"]) == agent[n]["input_schema"]
          for n in offered if n in agent)
      and "scope" in offered["check"]["inputSchema"]["properties"]
      and "scope" not in agent["check"]["input_schema"]["properties"]
      and "required" not in offered["check"]["inputSchema"])
check("a description is the one agent's unless the MCP server states it for a project: "
      "then it is stated whole, or prefixed",
      all(offered[n]["description"] == agent[n]["description"]
          or n in athena_mcp.MCP_DESCRIPTIONS
          or offered[n]["description"] == athena_mcp.MCP_PREFIX[n] + agent[n]["description"]
          for n in offered if n in agent))
check("every design-level tool takes an optional `design`, and none requires it",
      all("design" in t["inputSchema"]["properties"]
          and "design" not in t["inputSchema"].get("required", [])
          for n, t in offered.items() if n not in athena_mcp.PROJECT_LEVEL))
check("the project-level tools (project, init, part, catalog, search, contract, interfaces, "
      "envelope) take no `design`",
      all("design" not in offered[n]["inputSchema"]["properties"] for n in athena_mcp.PROJECT_LEVEL))
check("`session` is no longer in any schema (it is still accepted, below)",
      not any("session" in t["inputSchema"]["properties"] for t in offered.values()))
stated = (set(athena_mcp.MCP_DESCRIPTIONS) | set(athena_mcp.MCP_PREFIX)
          | {"build", "import", "project", "init", "render", "contract", "interfaces", "envelope", "integrate",
             "bom", "review"})
check("every tool the server describes for a project says what it acts on (a design, the "
      "project, the library or a file) and stands alone",
      all(any(w in offered[n]["description"].lower() for w in ("design", "project", "library", "file"))
          for n in stated if n in offered),
      [n for n in stated if n in offered and not any(
          w in offered[n]["description"].lower() for w in ("design", "project", "library", "file"))])
check("`integrate` names its design `assembly` (and, like every design-level tool, takes `design`); "
      "`interfaces` requires its `action`; `envelope` requires `part` and `box`",
      "assembly" in offered["integrate"]["inputSchema"]["properties"]
      and "design" in offered["integrate"]["inputSchema"]["properties"]
      and offered["interfaces"]["inputSchema"]["required"] == ["action"]
      and offered["envelope"]["inputSchema"]["required"] == ["part", "box"])
check("the contract tools say what they act on and what is read-only: `contract` reads, `interfaces` "
      "writes and says nothing checks `by`, `integrate` never refuses",
      all(w in offered["interfaces"]["description"] for w in ("interfaces.json", "ONE owner", "nothing checks it"))
      and "Reads only" in offered["contract"]["description"]
      and "Never refuses on a result" in offered["integrate"]["description"]
      and "NOT MEASURED" in offered["integrate"]["description"])
check("the research tools are not offered without --dev",
      not ({"score", "runs", "tests", "swarm"} & set(offered)))
dev_names = {t["name"] for t in athena_mcp.mcp_tools(dev=True)}
check("--dev adds the research tools, and `brief`",
      {"briefs", "brief", "score", "runs", "run", "compare", "lessons",
       "script_shapes", "edit_summary", "swarm", "tests", "job"} <= dev_names)
check("  ...and nothing else", dev_names - set(offered) == set(dev_tools.NAMES))
# Defence in depth behind the tool list: a research tool called by name on a
# server not started with --dev is refused, not run. (Over the protocol the
# list already says "unknown tool", so only a direct call reaches this.)
plain = athena_mcp.AthenaServer(session_id="mcp-plain")
refused = plain.call_tool("runs", {})
check("a research tool called on a plain server is refused",
      refused[1] is True and "--dev" in refused[0][0]["text"], refused)
check("  ...and so is `brief`", plain.call_tool("brief", {"name": "vase"})[1] is True)
check("a bad session name (the deprecated alias) is refused before anything runs",
      plain.call_tool("state", {"session": "a b"})[1] is True and plain.state is None)
check("a design that leaves the project is refused before anything runs",
      plain.call_tool("state", {"design": "../x.py"})[1] is True and plain.state is None)
check("every catalog action is a tool",
      {a.id for a in fusion_actions.available()} <= set(offered),
      {a.id for a in fusion_actions.available()} - set(offered))
check("accept, script, check, rewind and done are all there",
      {"accept", "script", "check", "rewind", "done", "state"} <= set(offered))
check("every tool has an object input schema",
      all(t["inputSchema"].get("type") == "object" for t in offered.values()))
check("build takes no required argument: `design` names the file",
      "required" not in offered["build"]["inputSchema"] or not offered["build"]["inputSchema"]["required"])
listed = rpc("tools/list")["result"]["tools"]
check("tools/list serves the project tools first, then the one agent's tools in its order, then "
      "render, show, export and review",
      [t["name"] for t in listed] == ["project", "init", "build", "import", "contract", "interfaces", "envelope",
                                      "integrate", "bom", "electrical_show", "electrical", "power",
                                      "harness"] + [n for n in agent if n not in GONE]
      + ["render", "show", "export", "page", "marks", "review"], [t["name"] for t in listed][:12])

section("Every tool says whether it only reads (annotations)")
everything = athena_mcp.mcp_tools(dev=True)
check("every tool, research ones included, carries an explicit boolean readOnlyHint",
      all(isinstance(t.get("annotations", {}).get("readOnlyHint"), bool) for t in everything))
os.environ["AI_CAD_AUTHORING"] = "program"
program_tools = athena_mcp.mcp_tools(dev=True)
os.environ["AI_CAD_AUTHORING"] = "actions"
named = {t["name"] for t in program_tools + everything} - {a.id for a in fusion_actions.available()}
check("every non-action tool has its OWN entry in the table (a new tool must be decided)",
      named <= set(athena_mcp.ANNOTATIONS), sorted(named - set(athena_mcp.ANNOTATIONS)))
by_name = {t["name"]: t["annotations"] for t in program_tools + everything}
by_name["begin"] = athena_mcp.annotations_for("begin")     # only a research arm lists it
check("the reads are read-only",
      all(by_name[n]["readOnlyHint"] for n in ("state", "measure", "simulate", "render", "project",
                                                 "part", "catalog", "recipe", "search", "fetch", "facts",
                                                 "contract", "integrate", "bom", "electrical_show", "power",
                                                 "harness", "review")))
check("`check` is NOT read-only (with a scope it builds stale designs and writes build/check.md) "
      "but only adds: it never changes a design file, so it is not destructive; `bom` writes only its "
      "own report, as `integrate` does",
      by_name["check"]["readOnlyHint"] is False and by_name["check"]["destructiveHint"] is False
      and by_name["bom"]["readOnlyHint"] is True)
check("everything that changes the design, the project or the run is not",
      not any(by_name[n]["readOnlyHint"] for n in
              ("program", "program_edit", "rewind", "undo", "accept", "done", "photo",
               "component", "build", "import", "init", "begin", "brief", "swarm", "tests",
               "interfaces", "envelope", "electrical")))
check("every catalog action is a change to the part",
      all(by_name[a.id]["readOnlyHint"] is False for a in fusion_actions.available()))
check("accept only adds (never destructive); a replacing tool does not claim it",
      by_name["accept"]["destructiveHint"] is False and "destructiveHint" not in by_name["program"])
check("the research reads are read-only and the writers are not",
      all(by_name[n]["readOnlyHint"] for n in ("briefs", "score", "runs", "run", "compare", "job"))
      and not by_name["brief"]["readOnlyHint"])
check("kernel-free tools are the ones a server answers without a run",
      set(athena_mcp.STATELESS) == {"part", "catalog", "search", "project", "init", "page", "marks",
                                    "contract", "interfaces", "envelope", "electrical_show",
                                    "electrical", "power"}
      and all(by_name[n]["readOnlyHint"] for n in athena_mcp.STATELESS
              if n not in ("init", "interfaces", "envelope", "electrical"))
      and by_name["init"]["destructiveHint"] is False)

section("The instructions a client reads")
text = athena_mcp.instructions()
check("they fit under Claude Code's cap on server instructions (about 2,000 characters)",
      len(text) <= athena_mcp.MCP_LIMIT, len(text))
check("  ...and still say how accept, check, done, script and rewind work (typed mode)",
      all(f"`{t}`" in text for t in ("accept", "check", "done", "script", "rewind")))
os.environ["AI_CAD_AUTHORING"] = "program"
program_text = athena_mcp.instructions()
os.environ["AI_CAD_AUTHORING"] = "actions"
check("  ...in program mode they fit too, and say a design is a file, to `build` it, that "
      "`done` only reports, and that designs run at once",
      len(program_text) <= athena_mcp.MCP_LIMIT
      and all(w in program_text for w in ("`build`", "`project`", "`accept`", "`check`", "`done`", "parts/<name>.py", "only REPORTS", "at once")),
      len(program_text))
check("  ...with nothing left that names ask_user", "ask_user" not in text, text[-600:])

section("The surface is described for a PROJECT (step 8 of ENGINEERING_MCP.md)")
REMOVED = re.compile(r"ten[- ]agent|pipeline|fusion|`begin`|\bsession\b|ask_user|`look`|leadAgent|"
                     r"geometryAgent|the plan\b|plan step", re.I)
os.environ["AI_CAD_AUTHORING"] = "program"
product = athena_mcp.mcp_tools(dev=False)
by_tool = {t["name"]: t for t in product}
check("the product lists every project family: files, contract, electrical, checks, bom",
      all(n in by_tool for n in ("project", "init", "build", "contract", "interfaces", "envelope",
                                 "integrate", "electrical_show", "electrical", "power", "harness",
                                 "check", "bom", "state", "measure", "simulate", "render", "part",
                                 "review")),
      sorted(by_tool))
check("every tool has a description of a sane length (100 to 5,200 characters: it is the only "
      "documentation a client has, and the longest is the list of acceptance kinds; the research "
      "tools of --dev at least 40)",
      all(100 <= len(t["description"]) <= 5200 for t in product)
      and all(40 <= len(t["description"]) <= 5200 for t in athena_mcp.mcp_tools(dev=True)),
      sorted((len(t["description"]), t["name"]) for t in product)[:3])
check("no description mentions a removed concept (the ten agents, the pipeline, Fusion, `begin`, "
      "`session`, ask_user, `look`, the plan)",
      not [(t["name"], REMOVED.findall(t["description"])) for t in product if REMOVED.search(t["description"])],
      [(t["name"], REMOVED.findall(t["description"])) for t in product if REMOVED.search(t["description"])])
check("every tool carries an explicit boolean readOnlyHint, and a read-only one does not claim to change anything",
      all(isinstance(t["annotations"].get("readOnlyHint"), bool) for t in product)
      and all("destructiveHint" not in t["annotations"] for t in product if t["annotations"]["readOnlyHint"]))
check("the tools that stand in front of a project say what they read or write and what they never do: "
      "NOT MEASURED / INCOMPLETE where they measure, `Reads only` or the file they write",
      all("NOT MEASURED" in by_tool[n]["description"] for n in ("integrate", "check", "simulate", "review"))
      and all("INCOMPLETE" in by_tool[n]["description"] for n in ("bom", "power"))
      and all("Reads only" in by_tool[n]["description"]
              for n in ("project", "contract", "electrical_show", "power", "harness", "review"))
      and "build/check.md" in by_tool["check"]["description"] and "build/bom.md" in by_tool["bom"]["description"],
      [n for n in ("integrate", "check", "simulate", "bom", "power") if "NOT MEASURED" not in by_tool[n]["description"]
       and "INCOMPLETE" not in by_tool[n]["description"]])
check("the descriptions say a stated figure is used and its source listed, never that a guess "
      "makes a result INCOMPLETE or NOT MEASURED (SOURCES_INFORM.md)",
      "used and listed in the answer" in by_tool["simulate"]["description"]
      and "your own estimate" in by_tool["electrical"]["description"]
      and "Every number given is used" in by_tool["power"]["description"]
      and "a guess makes" not in by_tool["electrical"]["description"]
      and "a rail with a guess" not in by_tool["power"]["description"].lower()
      and "guessed mass" not in by_tool["check"]["description"]
      and "a `guess` source" not in by_tool["simulate"]["description"],
      {n: by_tool[n]["description"][:120] for n in ("electrical", "power")})
check("rewind, undo and recipe stay, and say how they relate to a design that is a file",
      all(n in by_tool for n in ("rewind", "undo", "recipe"))
      and "file" in by_tool["rewind"]["description"] and "`build`" in by_tool["rewind"]["description"]
      and "git checkout" in by_tool["undo"]["description"] and "your own tools" in by_tool["recipe"]["description"])
check("`done` says over MCP it never refuses (and the one agent's refusal text is not shown)",
      "never refuses" in by_tool["done"]["description"] and "Refused" not in by_tool["done"]["description"])
os.environ["AI_CAD_AUTHORING"] = "actions"
typed = athena_mcp.mcp_tools(dev=False)
check("the typed-catalog mode (a research arm's list) mentions no removed concept either, but the plan's step",
      not [(t["name"]) for t in typed if re.search(REMOVED.pattern.replace("|the plan\\b", ""), t["description"], re.I)])
for mode in ("program", "actions"):
    os.environ["AI_CAD_AUTHORING"] = mode
    text = athena_mcp.instructions()
    names = {t["name"] for t in athena_mcp.mcp_tools(dev=False)}
    mentioned = set(re.findall(r"`([a-z_]+)`", text)) - {"design", "ops", "id", "length_mm", "at", "add_body",
                                                           "library_part", "scope", "why", "expect"}
    check(f"{mode}: every tool the instructions name is a tool this server offers, and they fit",
          mentioned <= names and len(text) <= athena_mcp.MCP_LIMIT, (mentioned - names, len(text)))
os.environ["AI_CAD_AUTHORING"] = "actions"

section("review: the packet is the product's, and can be hidden (DESIGN_REVIEW.md)")
review = by_tool["review"]
check("its description says the server judges nothing, what the packet leaves out, that it gates "
      "nothing and changes nothing",
      all(w in review["description"] for w in ("judges nothing", "did not build", "none of the program",
                                                "nothing here gates `done`", "no score")),
      review["description"])
check("it takes the request and whether to send pictures, and a design",
      {"brief", "pictures", "design"} == set(review["inputSchema"]["properties"])
      and "required" not in review["inputSchema"])
check("the app's one agent's tool list does not carry the MCP tool",
      "review" not in {t["name"] for t in one_agent.tools()})
check("the instructions name it when it is listed", "`review`" in athena_mcp.instructions())
os.environ["AI_CAD_REVIEWER"] = "0"
hidden = {t["name"] for t in athena_mcp.mcp_tools(dev=False)}
quiet_text = athena_mcp.instructions()
gone_reply = rpc("tools/call", {"name": "review", "arguments": {}})
direct = server.call_tool("review", {})
os.environ.pop("AI_CAD_REVIEWER")
check("AI_CAD_REVIEWER=0 takes it out of the list and the instructions",
      "review" not in hidden and "`review`" not in quiet_text, quiet_text[-300:])
check("  ...and a call by name is refused, over the protocol and directly",
      gone_reply.get("error", {}).get("code") == -32602 and direct[1] is True,
      (gone_reply, direct))
os.environ["ATHENA_ARM"] = "freecad-plus"
arm_tools = {t["name"] for t in athena_mcp.mcp_tools(dev=False)}
arm_text = athena_mcp.instructions()
os.environ.pop("ATHENA_ARM")
check("a research arm is never offered it: it keeps the list it was measured with",
      "review" not in arm_tools and "`review`" not in arm_text, sorted(arm_tools))

section("Tiers: a small default surface, the rest behind --tools all (TOOL_SURFACE.md)")
import athena_mcp_cli  # noqa: E402
import benchmark_launch  # noqa: E402
ALL, CORE = athena_mcp.ALL, athena_mcp.CORE
#: The product's tools on 2026-12-13, program mode, before tiers: every runner
#: (`--run-dir`), `--dev` and `--tools all` still lists each of them.
TODAY = {"project", "init", "build", "contract", "interfaces", "envelope", "integrate", "bom",
         "electrical_show", "electrical", "power", "harness", "state", "part", "measure",
         "simulate", "study", "accept", "check", "rewind", "done", "search", "fetch", "facts",
         "photo", "catalog", "recipe", "undo", "component", "program", "program_edit",
         "render", "review"}
ESSENTIAL = {"project", "build", "state", "render", "measure",
             "simulate", "check", "accept", "done", "part", "catalog", "bom", "review", "export", "page", "marks", "show"}
saved_env = {k: os.environ.pop(k, None) for k in ("AI_CAD_TOOLS", "ATHENA_RUN_DIR", "ATHENA_ARM")}
os.environ["AI_CAD_AUTHORING"] = "program"
all_list = athena_mcp.mcp_tools(dev=False, tools=ALL)
core_list = athena_mcp.mcp_tools(dev=False, tools=CORE)
all_names = [t["name"] for t in all_list]
core_names = [t["name"] for t in core_list]
check("every tool any mode lists has its OWN line in TOOL_TIER (a new tool is one line there), "
      "and each line is core or engineering",
      (named - {"begin"} - set(dev_tools.NAMES) | set(all_names)) <= set(athena_mcp.TOOL_TIER)
      and set(athena_mcp.TOOL_TIER.values()) == {"core", "engineering"},
      sorted((named | set(all_names)) - set(athena_mcp.TOOL_TIER) - {"begin"} - set(dev_tools.NAMES)))
check("`all` is today's list, in today's order: mcp_tools' default, and every tool of 2026-12-13",
      athena_mcp.mcp_tools() == all_list and TODAY <= set(all_names), sorted(TODAY - set(all_names)))
check("the core list is roughly 15: the essential tools, and none marked engineering",
      ESSENTIAL <= set(core_names) and len(core_names) <= 20
      and all(athena_mcp.TOOL_TIER.get(n, "core") == "core" for n in core_names),
      core_names)
check("  ...in the same order as `all`, each with the same schema and annotations",
      core_names == [n for n in all_names if n in core_names]
      and all(c["inputSchema"] == a["inputSchema"] and c["annotations"] == a["annotations"]
              for c in core_list for a in all_list if a["name"] == c["name"]))
check("  ...and the contract, electrical, study, rewind/undo/recipe and web tools are left out of it",
      not ({"contract", "interfaces", "envelope", "integrate", "electrical", "electrical_show", "power",
            "harness", "study", "rewind", "undo", "recipe", "search", "fetch", "facts"} & set(core_names)))
before = sum(len(t["description"]) for t in all_list)
after = sum(len(t["description"]) for t in core_list)
check("the core set carries well under two thirds of the description characters",
      after < 0.65 * before, (after, before))
core_by = {t["name"]: t for t in core_list}
check("every core description is 100 to 5,200 characters and names no removed concept",
      all(100 <= len(t["description"]) <= 5200 for t in core_list)
      and not [n for n, t in core_by.items() if REMOVED.search(t["description"])])
check("a tightened core description keeps what the tests pin on the full one: NOT MEASURED / "
      "INCOMPLETE, `Reads only`, the files it writes, the kinds of a body",
      all("NOT MEASURED" in core_by[n]["description"] for n in ("check", "simulate", "review"))
      and "INCOMPLETE" in core_by["bom"]["description"]
      and all("Reads only" in core_by[n]["description"] for n in ("project", "review", "state"))
      and "build/check.md" in core_by["check"]["description"]
      and "build/bom.md" in core_by["bom"]["description"]
      and all(w in core_by["bom"]["description"] for w in ("MAKE", "BUY", "assumed made",
                                                          "MISSING, never a density-table guess",
                                                          "counted ONCE, in BUY"))
      and "SAY WHAT EACH BODY IS" in core_by["build"]["description"]
      and all(w in core_by["check"]["description"] for w in
              ("project.toml", "assembly:", "BUILT FIRST", "never refuses", "NOT MEASURED"))
      and "used and listed in the answer" in core_by["simulate"]["description"]
      and all(w in core_by["review"]["description"] for w in
              ("judges nothing", "did not build", "none of the program", "nothing here gates `done`",
               "no score")))
check("core `build` carries the program's names (no `program` in the core set) and drops "
      "the sentence that contradicted its own list of imports",
      "No imports beyond math" not in core_by["build"]["description"]
      and "`numpy`" in core_by["build"]["description"]
      and "add_body(" in core_by["build"]["description"]
      and not {"program", "program_edit", "init"} & set(core_by)
      and "program_edit" not in core_by["build"]["description"])
check("core `simulate` states each query, and every query it shortens answers its whole line to "
      "args {\"help\": true}",
      all(f"- {q}:" in core_by["simulate"]["description"] for q in ("sweep", "mass", "balance", "statics",
                                                                 "beam", "buckle", "stress"))
      and all(one_agent.SIMULATE_HELP.split(f"\n- {q}:", 1)[1].split("\n", 1)[0].strip()
              in one_agent.simulate_answer({"query": q, "args": {"help": True}})[0]
              for q in ("beam", "buckle", "stress"))
      and all(f" {q} (" in core_by["simulate"]["description"] for q in ("print", "wing", "propeller"))
      and "probes" not in core_by["simulate"]["description"]
      and 'For ANY query, args {"help": true}' in core_by["simulate"]["description"])
check("no `all` description is a core one: a runner reads exactly the text it was measured with",
      all(t["description"] != athena_mcp.CORE_DESCRIPTIONS[t["name"]]()
          for t in all_list if t["name"] in athena_mcp.CORE_DESCRIPTIONS))

for mode in ("program", "actions"):
    os.environ["AI_CAD_AUTHORING"] = mode
    core_text = athena_mcp.instructions(CORE)
    core_set = {t["name"] for t in athena_mcp.mcp_tools(dev=False, tools=CORE)}
    mentioned = set(re.findall(r"`([a-z_]+)`", core_text)) - {"design", "ops", "id", "length_mm", "at",
                                                              "add_body", "library_part", "scope", "why",
                                                              "expect"}
    check(f"{mode}: the core instructions fit, name only core tools, and say in one line how to "
          "have the rest",
          len(core_text) <= athena_mcp.MCP_LIMIT and mentioned <= core_set
          and core_text.count("--tools all") == 1,
          (len(core_text), sorted(mentioned - core_set)))
os.environ["AI_CAD_AUTHORING"] = "actions"
check("actions mode: `script` and `rewind` (how a typed design changes) are core there, every catalog "
      "action is too",
      {"script", "rewind"} | {a.id for a in fusion_actions.available()}
      <= {t["name"] for t in athena_mcp.mcp_tools(dev=False, tools=CORE)})
os.environ["AI_CAD_AUTHORING"] = "program"
check("program mode: `rewind` is not core", "rewind" not in core_names)

ts = athena_mcp.tool_set
check("the switch: a person's server lists core; `--tools` wins; AI_CAD_TOOLS when no flag",
      ts(None) == CORE and ts("all") == ALL and ts("core") == CORE)
os.environ["AI_CAD_TOOLS"] = "all"
env_all = ts(None)
os.environ["AI_CAD_TOOLS"] = "ALL "
env_case = ts(None)
os.environ["AI_CAD_TOOLS"] = "everything"
env_junk = ts(None)
os.environ["AI_CAD_TOOLS"] = "core"
runner_env = (ts(None, run_dir="/tmp/x"), ts(None, dev=True))
os.environ.pop("AI_CAD_TOOLS")
check("  ...AI_CAD_TOOLS=all lists all (read case-blind); a value that is no set leaves core",
      env_all == ALL and env_case == ALL and env_junk == CORE, (env_all, env_case, env_junk))
check("  ...--run-dir and --dev list all, and an inherited AI_CAD_TOOLS=core changes neither",
      runner_env == (ALL, ALL), runner_env)
check("  ...only an explicit --tools changes a runner's set",
      ts("core", run_dir="/tmp/x") == CORE)
os.environ["ATHENA_ARM"] = "freecad-plus"
arm_core = [t["name"] for t in athena_mcp.mcp_tools(dev=False, tools=CORE)]
arm_all = [t["name"] for t in athena_mcp.mcp_tools(dev=False, tools=ALL)]
arm_set = ts(None)
arm_text = (athena_mcp.instructions(CORE), athena_mcp.instructions(ALL))
os.environ.pop("ATHENA_ARM")
check("a research arm lists exactly what it listed, whatever the set, with its own prompt",
      arm_core == arm_all and arm_set == ALL and arm_text[0] == arm_text[1], (len(arm_core), len(arm_all)))

was_notice = athena_mcp.updates.notice
athena_mcp.updates.notice = lambda: "Update: Intuition CAD 99.0.0 starts with the next session."
told = athena_mcp.AthenaServer(session_id="mcp-told")
said = [json.dumps(told.handle({"jsonrpc": "2.0", "id": i, "method": "tools/call",
                                "params": {"name": "catalog", "arguments": {}}})["result"])
        for i in (1, 2)]
athena_mcp.updates.notice = was_notice
check("the first answer of a session carries the update line and asks the agent to tell the "
      "person; the next does not", "99.0.0" in said[0] and "Tell the person" in said[0]
      and "99.0.0" not in said[1], said[0][-300:])
person = athena_mcp.AthenaServer(session_id="mcp-person")
listed_core = person.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
init_core = person.handle({"jsonrpc": "2.0", "id": 2, "method": "initialize",
                           "params": {"protocolVersion": "2025-06-18"}})["result"]
check("a person's server (no flag, no variable) lists the core set and gives the core instructions",
      person.tools == CORE and [t["name"] for t in listed_core] == core_names
      and init_core["instructions"] == athena_mcp.instructions(CORE), person.tools)
hidden = person.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                        "params": {"name": "power", "arguments": {}}})
check("  ...and a tool it does not list still answers a call by name (the set is what is LISTED)",
      "result" in hidden and "error" not in hidden, hidden)
check("  ...but a tool no set has is still a protocol error",
      person.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                     "params": {"name": "ask_user", "arguments": {}}})["error"]["code"] == -32602)
proj = Path(tempfile.mkdtemp(prefix="athena-tiers-"))
was_project = getattr(runtime, "_project_folder", None)
runtime.use_project(str(proj))
try:
    core_project = person._project()[0]
    all_project = athena_mcp.AthenaServer(session_id="mcp-everything", tools="all")._project()[0]
finally:
    runtime.use_project(was_project)
check("`project` says in ONE line that tools were left out and how to have them; `all` says nothing",
      core_project.count("--tools all") == 1 and f"core {len(core_names)} of {len(all_names)}" in core_project
      and "--tools all" not in all_project, core_project[:400])
everything = athena_mcp.AthenaServer(session_id="mcp-all", tools="all")
check("`--tools all` lists every tool of today, with today's instructions",
      [t["name"] for t in everything.tool_list()] == all_names
      and everything.INSTRUCTIONS == athena_mcp.instructions())
dev_server = athena_mcp.AthenaServer(session_id="mcp-dev", dev=True)
check("`--dev` lists exactly what it listed before tiers (all, and the research tools)",
      dev_server.tool_list() == athena_mcp.mcp_tools(dev=True)
      and set(dev_tools.NAMES) <= {t["name"] for t in dev_server.tool_list()})
os.environ["ATHENA_RUN_DIR"] = str(proj / "run")
runner = athena_mcp.AthenaServer(session_id="mcp-runner")
os.environ.pop("ATHENA_RUN_DIR")
check("a runner's server (`--run-dir`, as benchmark_launch starts it) lists exactly today's tools "
      "(all, without `export`, `import` and `show`, which a run is measured without) and instructions",
      runner.tools == ALL and runner.tool_list() == [t for t in all_list
                                                     if t["name"] not in ("export", "import", "page", "marks", "show")]
      and runner.INSTRUCTIONS == athena_mcp.instructions())
launch_args = benchmark_launch.mcp_config(proj / "run", model_id="m")["mcpServers"]
launch_args = next(iter(launch_args.values()))["args"]
check("  ...benchmark_launch passes --run-dir and no --tools, and the benchmark's prompt is the "
      "`all` instructions (`experiment.product_prompt` calls `instructions()`)",
      "--run-dir" in launch_args and "--tools" not in launch_args
      and athena_mcp.instructions() == athena_mcp.instructions(ALL))

section("Tiers: the command line")
entry = athena_mcp_cli._entry(None, False)
entry_all = athena_mcp_cli._entry(None, False, tools="all")
check("`install` registers the core set by default and `install --tools all` the full one",
      "--tools" not in entry["args"] and entry_all["args"][-2:] == ["--tools", "all"], entry_all)
check("the CLI's spelling of the sets is the server's", athena_mcp_cli.TOOL_SETS == athena_mcp.TOOL_SETS)
import contextlib  # noqa: E402
seen = {}
was_main = athena_mcp_cli.main_stdio
was_server = athena_mcp.AthenaServer
athena_mcp_cli.main_stdio = lambda srv: 0
athena_mcp.AthenaServer = lambda **kw: seen.update(kw) or object()
try:
    code = athena_mcp_cli.main(["serve", "--tools", "all"])
    flag_all = dict(seen)
    seen.clear()
    athena_mcp_cli.main(["serve"])
    flag_none = dict(seen)
    with contextlib.redirect_stderr(io.StringIO()):
        try:
            athena_mcp_cli.main(["serve", "--tools", "some"])
            bad_flag = False
        except SystemExit as exc:
            bad_flag = exc.code == 2
finally:
    athena_mcp_cli.main_stdio = was_main
    athena_mcp.AthenaServer = was_server
check("`serve --tools all` hands the set to the server; no flag leaves the choice to it; a set "
      "that does not exist is a usage error",
      code == 0 and flag_all.get("tools") == "all" and flag_none.get("tools") is None and bad_flag,
      (flag_all, flag_none))
for key, value in saved_env.items():
    if value is not None:
        os.environ[key] = value
os.environ["AI_CAD_AUTHORING"] = "actions"

section("The protocol")
init = rpc("initialize", {"protocolVersion": "2025-06-18"})["result"]
check("initialize names the server and carries the instructions",
      init["serverInfo"]["name"] == "athena" and init["instructions"] == text)
check("  ...and offers tools", "tools" in init["capabilities"])
kinds = {"image/png": b"\x89PNG", "image/svg+xml": b"<svg"}
icons = init["serverInfo"].get("icons") or []
listed = rpc("tools/list")["result"]["tools"]
check("the server and every tool carry the logo, as data the app can show offline: PNG "
      "(what every client takes) first, under the desktop app's 128 KB",
      init["serverInfo"]["title"] == "Intuition CAD" and icons and listed
      and all(t["icons"][0]["mimeType"] == "image/png" for t in listed)
      and all(base64.b64decode(i["src"].partition("base64,")[2]).startswith(kinds[i["mimeType"]])
              and i["src"].startswith("data:" + i["mimeType"]) and len(i["src"]) < 131072
              for i in icons + listed[0]["icons"]), [i["mimeType"] for i in icons])
was_run_dir, server.run_dir = server.run_dir, Path("x")
check("  ...and a measured run (`--run-dir`) is sent as it was",
      "icons" not in rpc("initialize", {})["result"]["serverInfo"]
      and not any("icons" in t for t in rpc("tools/list")["result"]["tools"]))
server.run_dir = was_run_dir
check("a notification gets no reply",
      server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None)
check("an unknown tool is a protocol error (ask_user is not offered)",
      rpc("tools/call", {"name": "ask_user", "arguments": {}})["error"]["code"] == -32602)
check("`begin` (the run ceremony) is gone from the product: calling it is a protocol error",
      rpc("tools/call", {"name": "begin", "arguments": {"brief": "x"}})["error"]["code"] == -32602)
for gone in ("git", "doc", "note"):
    check(f"`{gone}` is Claude Code's own and is not offered",
          rpc("tools/call", {"name": gone, "arguments": {}})["error"]["code"] == -32602)
out = io.StringIO()
server.serve(io.StringIO('not json\n[1]\n{"jsonrpc":"2.0","id":9,"method":"ping"}\n'), out)
replies = [json.loads(line) for line in out.getvalue().splitlines()]
check("bad input is answered, and a ping after it still is",
      [r.get("error", {}).get("code") for r in replies[:2]] == [-32700, -32600]
      and replies[2]["result"] == {}, replies)

section("The server is the kernel's, and stdout is the protocol's")
import os  # noqa: E402
check("importing it selects the kernel backend", os.environ["AI_CAD_BACKEND"] == "kernel")
source = (ROOT / "athena_mcp.py").read_text(encoding="utf-8")
stray = [ln for ln in source.splitlines()
         if re.search(r"\bprint\(", ln) and "file=sys.stderr" not in ln]
check("it prints nothing to stdout", not stray, stray)
check("it reuses the one agent's handlers rather than copying them",
      "one_agent._Run(" in source and "def action(" not in source
      and "def rewind(" not in source)
check("the protocol lives in mcp_stdio, shared with condition K's server",
      "StdioServer" in (ROOT / "benchmark" / "kernel_mcp.py").read_text(encoding="utf-8")
      and issubclass(athena_mcp.AthenaServer, mcp_stdio.StdioServer))

section("render: views, a section, a pose, some bodies (DIAGNOSIS.md, 2026-12-04)")
import ast  # noqa: E402
kernel_render = (ROOT / "kernel" / "athena_kernel" / "render.py").read_text(encoding="utf-8")
directions = next(n.value for n in ast.parse(kernel_render).body
                  if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "DIRECTIONS")
check("the views render offers are exactly the kernel's",
      set(athena_mcp.RENDER_VIEWS) == {k.value for k in directions.keys}, athena_mcp.RENDER_VIEWS)
rr = athena_mcp.render_request
check("no arguments: the plain iso picture, no options (the old call)",
      rr({}) == (["iso"], None, ""))
check("a list of views is kept in order, names read case-blind",
      rr({"view": ["Front", "back"]})[:2] == (["front", "back"], None))
check("a view that does not exist is a sentence naming the views",
      "iso_below" in rr({"view": "sideways"})[2] and rr({"view": "sideways"})[0] == [])
check("more than four views is a sentence", "at most 4" in rr({"view": ["iso"] * 5})[2])
v, o, p = rr({"section": {"axis": "Y", "at": 12}})
check("a section with no view gives the iso and the flat view onto the cut",
      v == ["iso", "front"] and o == {"section": {"axis": "y", "at": 12}} and not p, (v, o, p))
check("`section: \"z=8\"` is {axis: z, at: 8}",
      rr({"section": "z=8"})[1] == {"section": {"axis": "z", "at": "8"}})
check("a section with no axis is a sentence", "axis" in rr({"section": {"at": 3}})[2])
check("pose, bodies, hide and labels pass through as options",
      rr({"pose": {"hinge": 90}, "bodies": "Lid", "hide": ["Box"], "labels": True})[1]
      == {"pose": {"hinge": 90}, "bodies": ["Lid"], "hide": ["Box"], "labels": True})
desc = athena_mcp.RENDER["description"]
check("the description names every view, the section, the pose, and that it reads only",
      all(v in desc for v in athena_mcp.RENDER_VIEWS) and "section" in desc
      and "pose" in desc and "Reads only" in desc)

section("A reply is sized only by the server (FULL_ANSWERS.md §1)")
import llm  # noqa: E402
import project_files  # noqa: E402
was = llm.measure
huge = {"summary": "COLLISION: A meets B", "assumptions": ["positions only"],
        "bodies": [{"name": f"B{i}", "m": i} for i in range(300)]}
llm.measure = lambda q, **a: huge
import runtime  # noqa: E402
import tempfile  # noqa: E402
was_project = getattr(runtime, "_project_folder", None)
try:
    sized = athena_mcp.AthenaServer(session_id="mcp-sized")
    runtime.use_project(None)       # no project folder: the reply itself is cut
    blocks, bad = sized.call_tool("simulate", {"query": "sweep", "args": {}})
    text = blocks[0]["text"]
    check("a `simulate` answer over MCP is WHOLE: every number, nothing cut to the "
          "app's 1,700 characters", not bad and len(text) > one_agent.SIMULATE_CHARS
          and '"B299"' in text and "(numbers cut)" not in text
          and text.startswith("COLLISION: A meets B"), len(text))
    huge["bodies"] = [{"name": f"B{i}", "m": "x" * 80} for i in range(400)]
    blocks, bad = sized.call_tool("simulate", {"query": "sweep", "args": {}})
    text = blocks[0]["text"]
    check("  ...and one past the reply's limit is still never cut by its handler: with no "
          "project the server keeps its head and says where it cut",
          not bad and len(text) <= project_files.BIG_ANSWER_CHARS + 200
          and text.startswith("COLLISION: A meets B")
          and ("build/" in text[-300:]), text[-300:])
    folder = Path(tempfile.mkdtemp(prefix="athena-sized-"))
    runtime.use_project(str(folder))
    blocks, bad = sized.call_tool("simulate", {"query": "sweep", "args": {}})
    text, kept = blocks[0]["text"], list((folder / "build").glob("simulate-*.txt"))
    check("  ...and in a project the WHOLE answer is written under build/ and named",
          not bad and len(kept) == 1 and '"B399"' in kept[0].read_text()
          and kept[0].name in text, (text[-300:], kept))
finally:
    llm.measure = was
    runtime.use_project(was_project)

section("A client that shows a tool's page in the conversation gets the design page there (MCP Apps)")


def _client(**capabilities):
    server = athena_mcp.AthenaServer(session_id="mcp-view")

    def ask(method, **params):
        return server.handle({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})

    return ask, ask("initialize", capabilities=capabilities)["result"]["capabilities"]


_ask, _can = _client(extensions={"io.modelcontextprotocol/ui": {"mimeTypes": ["text/html;profile=mcp-app"]}})
_seen = {t["name"]: t for t in _ask("tools/list")["result"]["tools"]}
_uri = _seen["page"]["_meta"]["ui"]["resourceUri"]
_view = _ask("resources/read", uri=_uri)["result"]["contents"][0]
check("the page is its resource, whole, and asks the client instead of a server",
      "resources" in _can and _view["mimeType"] == "text/html;profile=mcp-app" and '"app": true' in _view["text"].replace('"app":true', '"app": true')
      and [r["uri"] for r in _ask("resources/list")["result"]["resources"]] == [_uri])
check("no other tool shows it, so it comes only when asked for",
      [n for n, t in _seen.items() if (t.get("_meta") or {}).get("ui", {}).get("resourceUri")] == ["page"])
check("the page's own tool is kept from the model", _seen["page_call"]["_meta"]["ui"]["visibility"] == ["app"])
_ask, _can = _client()
check("any other client sees none of it",
      "resources" not in _can and "error" in _ask("resources/read", uri=_uri)
      and "page_call" not in {t["name"] for t in _ask("tools/list")["result"]["tools"]}
      and "error" in _ask("tools/call", name="page_call", arguments={"what": "designs"}))

section("The design page opens only when a person opens it (the old viewer popped up, 2026-12-16)")
check("no tool is called `view`, in the core set or in all",
      "view" not in {t["name"] for t in athena_mcp.mcp_tools()}
      and "view" not in {t["name"] for t in athena_mcp.mcp_tools(dev=True)}
      and "view" not in athena_mcp.ANNOTATIONS and "view" not in athena_mcp.TOOL_TIER)
product_py = [f for f in ROOT.glob("*.py") if " " not in f.name] + list((ROOT / "kernel").rglob("*.py"))
check("  ...no product module imports webbrowser, and only the `open` command a person types opens one",
      not [f.name for f in product_py if "webbrowser" in f.read_text(encoding="utf-8")]
      and [f.name for f in product_py if "xdg-open" in f.read_text(encoding="utf-8")] == ["athena_mcp_cli.py"],
      [f.name for f in product_py if "webbrowser" in f.read_text(encoding="utf-8")])
check("  ...`page` says nothing opens by itself, and no other tool or the instructions offer it",
      "Nothing opens by itself" in next(t["description"] for t in athena_mcp.mcp_tools()
                                        if t["name"] == "page").replace("\n", " ")
      and not [t["name"] for t in athena_mcp.mcp_tools(dev=True)
               if "browser" in t["description"].lower() or "`page`" in t["description"]]
      and "browser" not in athena_mcp.instructions().lower())
check("  ...and a benchmark run is measured without it",
      "page" not in {t["name"] for t in athena_mcp.AthenaServer._for_runner(
          type("S", (), {"run_dir": Path("/x")})(), athena_mcp.mcp_tools())})

raise SystemExit(report(min_checks=112))
