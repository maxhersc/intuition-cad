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
check("every one-agent tool but ask_user, look and the app's start_chat is offered (look is render here)",
      set(agent) - set(offered) == {"ask_user", "look", "start_chat"}, set(agent) - set(offered))
check("the only additions are begin and render",
      set(offered) - set(agent) == {"begin", "render"}, set(offered) - set(agent))
def _without_session(schema):
    schema = json.loads(json.dumps(schema))
    schema["properties"].pop("session", None)
    return schema


check("descriptions and schemas are the one agent's, verbatim (bar the optional `session`)",
      all(offered[n]["description"] == agent[n]["description"]
          and _without_session(offered[n]["inputSchema"]) == agent[n]["input_schema"]
          for n in offered if n in agent))
check("every tool takes an optional `session`, and none requires it",
      all("session" in t["inputSchema"]["properties"]
          and "session" not in t["inputSchema"].get("required", [])
          for t in offered.values()))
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
check("a bad session name is refused before anything runs",
      plain.call_tool("state", {"session": "a b"})[1] is True and plain.state is None)
check("every catalog action is a tool",
      {a.id for a in fusion_actions.available()} <= set(offered),
      {a.id for a in fusion_actions.available()} - set(offered))
check("accept, script, check, rewind and done are all there",
      {"accept", "script", "check", "rewind", "done", "state"} <= set(offered))
check("every tool has an object input schema",
      all(t["inputSchema"].get("type") == "object" for t in offered.values()))
check("begin asks for the brief", offered["begin"]["inputSchema"]["required"] == ["brief"])
listed = rpc("tools/list")["result"]["tools"]
check("tools/list serves them in the one agent's order",
      [t["name"] for t in listed] == ["begin"] + [n for n in agent
                                                 if n not in ("ask_user", "look", "start_chat")]
      + ["render"], [t["name"] for t in listed][:8])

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
check("the reads are read-only",
      all(by_name[n]["readOnlyHint"] for n in ("state", "measure", "simulate", "render", "check",
                                                 "part", "catalog", "recipe", "search", "fetch", "facts")))
check("everything that changes the design, the project or the run is not",
      not any(by_name[n]["readOnlyHint"] for n in
              ("program", "program_edit", "script", "rewind", "undo", "accept", "done", "photo",
               "note", "doc", "git", "component", "begin", "brief", "swarm", "tests")))
check("every catalog action is a change to the part",
      all(by_name[a.id]["readOnlyHint"] is False for a in fusion_actions.available()))
check("accept only adds (never destructive); a replacing tool does not claim it",
      by_name["accept"]["destructiveHint"] is False and "destructiveHint" not in by_name["program"])
check("the research reads are read-only and the writers are not",
      all(by_name[n]["readOnlyHint"] for n in ("briefs", "score", "runs", "run", "compare", "job"))
      and not by_name["brief"]["readOnlyHint"])
check("kernel-free tools are the ones a server answers without a run",
      set(athena_mcp.STATELESS) == {"part", "catalog", "search"}
      and all(by_name[n]["readOnlyHint"] for n in athena_mcp.STATELESS))

section("The instructions a client reads")
text = athena_mcp.instructions()
check("they fit under Claude Code's cap on server instructions (about 2,000 characters)",
      len(text) <= athena_mcp.MCP_LIMIT, len(text))
check("  ...and still say how accept, check, done, script and rewind work",
      all(f"`{t}`" in text for t in ("accept", "check", "done", "script", "rewind")))
check("  ...with nothing left that names ask_user", "ask_user" not in text, text[-600:])

section("The protocol")
init = rpc("initialize", {"protocolVersion": "2025-06-18"})["result"]
check("initialize names the server and carries the instructions",
      init["serverInfo"]["name"] == "athena" and init["instructions"] == text)
check("  ...and offers tools", "tools" in init["capabilities"])
check("a notification gets no reply",
      server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None)
check("an unknown tool is a protocol error (ask_user is not offered)",
      rpc("tools/call", {"name": "ask_user", "arguments": {}})["error"]["code"] == -32602)
empty = rpc("tools/call", {"name": "begin", "arguments": {}})["result"]
check("begin without a brief is a tool error, and opens no run",
      empty["isError"] is True and server.state is None, empty)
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

raise SystemExit(report(min_checks=20))
