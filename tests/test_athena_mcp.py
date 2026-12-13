"""Intuition CAD's MCP server (MAX-46): what it offers, without a kernel.

`athena_mcp.py` puts the one agent's toolset in front of any MCP client. The
claim worth testing is that it is the SAME toolset: the specs are
`one_agent.tools()` and the handlers `one_agent._Run`, so a tool added to the
catalog, or a harness guard changed, reaches a client with no edit here. This
checks the list, the instructions, the protocol and the stdout rule. The
guards themselves, against real geometry, are `test_kernel_athena_mcp`.
"""
import io
import os
import json
import re
from pathlib import Path

from _harness import ROOT, check, report, section

# The TYPED authoring mode; the `program` default is tested in
# test_program_recipe.py (2026-11-27).
os.environ["AI_CAD_AUTHORING"] = "actions"

import athena_mcp
import athena_research
import fusion_actions
import mcp_stdio
import one_agent

server = athena_mcp.AthenaServer(session_id="mcp-test")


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
check("the only additions are the project tools `project`, `init`, `build`, the contract's "
      "`contract`, `interfaces`, `envelope`, `integrate`, `bom`, the electrical record's `electrical_show`, "
      "`electrical`, `power`, `harness`, `render`, `export`, `view` and `review`; `begin` (the run ceremony) is gone",
      set(offered) - set(agent) == {"project", "init", "build", "contract", "interfaces", "envelope",
                                    "integrate", "bom", "electrical_show", "electrical", "power",
                                    "harness", "render", "export", "view", "review"}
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
          | {"build", "project", "init", "render", "contract", "interfaces", "envelope", "integrate",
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
check("  ...and nothing else", dev_names - set(offered) == set(athena_research.NAMES))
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
      "render, export, view and review",
      [t["name"] for t in listed] == ["project", "init", "build", "contract", "interfaces", "envelope",
                                      "integrate", "bom", "electrical_show", "electrical", "power",
                                      "harness"] + [n for n in agent if n not in GONE]
      + ["render", "export", "view", "review"], [t["name"] for t in listed][:12])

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
               "component", "build", "init", "begin", "brief", "swarm", "tests",
               "interfaces", "envelope", "electrical")))
check("every catalog action is a change to the part",
      all(by_name[a.id]["readOnlyHint"] is False for a in fusion_actions.available()))
check("accept only adds (never destructive); a replacing tool does not claim it",
      by_name["accept"]["destructiveHint"] is False and "destructiveHint" not in by_name["program"])
check("the research reads are read-only and the writers are not",
      all(by_name[n]["readOnlyHint"] for n in ("briefs", "score", "runs", "run", "compare", "job"))
      and not by_name["brief"]["readOnlyHint"])
check("kernel-free tools are the ones a server answers without a run",
      set(athena_mcp.STATELESS) == {"part", "catalog", "search", "project", "init",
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

section("The protocol")
init = rpc("initialize", {"protocolVersion": "2025-06-18"})["result"]
check("initialize names the server and carries the instructions",
      init["serverInfo"]["name"] == "athena" and init["instructions"] == text)
check("  ...and offers tools", "tools" in init["capabilities"])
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

section("`view`: one interactive page, offline, opened only when asked")
view_tool = {t["name"]: t for t in athena_mcp.mcp_tools()}["view"]
check("`view` is read-only with a reason in ANNOTATIONS (it writes a page as `render` writes a picture)",
      view_tool["annotations"].get("readOnlyHint") is True
      and "destructiveHint" not in view_tool["annotations"])
check("  ...its description says where the page goes, that it needs no network, and how to refresh it",
      all(w in view_tool["description"] for w in ("build/view/", "self-contained", "no network",
                                                    "`build` again, then `view` again",
                                                    "changes nothing in the design")),
      view_tool["description"])
check("  ...and that a browser opens only with `open: true`",
      "`open: true`" in view_tool["description"]
      and view_tool["inputSchema"]["properties"]["open"]["type"] == "boolean")
import view_page  # noqa: E402
page = view_page.page(view_page.payload(
    {"deflection_mm": 0.1, "bodies": [{"name": "A</script><b>", "colour": [1, 2, 3],
                                        "vertices": [0, 0, 0, 1, 0, 0, 0, 1, 0],
                                        "normals": [0, 0, 1] * 3, "triangles": [0, 1, 2],
                                        "edges": [[0, 0, 0, 1, 0, 0]]}]},
    {"bodies": [{"name": "A</script><b>", "kind": "bought"}]},
    [{"name": "j", "axis": "-x", "origin_mm": [0, 0, 0]}], design="d", stale="(stale <x>)"))
check("the page builder never lets a body name end its script, and reads the triangle back",
      page.count("</script>") == 3 and view_page.triangles(page) == {"A</script><b>": 1})
check("  ...escapes the stale note at the top, and turns a named joint axis into a vector",
      "(stale &lt;x&gt;)" in page and '"axis":[-1,0,0]' in page)
check("  ...and loads no script from anywhere",
      not re.search(r"<script[^>]*\bsrc=", page, flags=re.I) and "<link" not in page)
check("three.js is vendored next to the viewer under its MIT licence",
      (ROOT / "viewer" / "LICENSE-three.txt").read_text().startswith("The MIT License")
      and (ROOT / "viewer" / "three-viewer.min.js").read_text()[:200].count("MIT License") == 1)
check("the wheel carries the viewer folder (hatch_build.FOLDERS)",
      "viewer" in (ROOT / "hatch_build.py").read_text().split("FOLDERS =")[1].splitlines()[0])

raise SystemExit(report(min_checks=36))
