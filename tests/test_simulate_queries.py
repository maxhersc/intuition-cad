"""The agent's `simulate` tool and the kernel's query table agree.

The six queries of SIMULATION_DYNAMICS.md (motion, drive, modal, buckling,
thrust, drag) were built in four sessions that could not edit the agent's tool
text; they were wired in afterwards. Pinned here, with no kernel:

* every query the agent may name is a key of `mechanics.QUERIES` (read from the
  source with `ast`, since `mechanics` imports FreeCAD), so the tool never offers
  a query the kernel would answer with "unknown query";
* the description names each new query and says how to get its arguments, and
  stays inside the 5,200 characters `test_athena_mcp` allows;
* `args: {"help": true}` answers the query's full arguments and calls nothing.
"""
import ast
import re

from _harness import ROOT, check, report, section

import acceptance
import athena_mcp
import llm
import one_agent

NEW = ("motion", "drive", "modal", "buckling", "thrust", "drag", "thermal", "cooling", "flow", "coupled",
       "airfoil", "wing", "propeller")

section("The agent's list is the kernel's")
tree = ast.parse((ROOT / "kernel" / "athena_kernel" / "mechanics.py").read_text())
kernel = set()
for node in ast.walk(tree):
    if (isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "QUERIES"
                                             for t in node.targets)):
        kernel = {k.value for k in node.value.keys}
check("mechanics.QUERIES was found and holds the new queries",
      set(NEW) <= kernel, sorted(kernel))
check("every query the agent may name is one the kernel answers",
      set(one_agent.SIMULATE_QUERIES) <= kernel,
      set(one_agent.SIMULATE_QUERIES) - kernel)
lifting = {f.name: {a.arg for a in f.args.args + f.args.kwonlyargs}
           for f in ast.parse((ROOT / "kernel" / "athena_kernel" / "lifting.py").read_text()).body
           if isinstance(f, ast.FunctionDef) and f.name in acceptance.LIFTING_ARGS}
for name, takes in acceptance.LIFTING_ARGS.items():
    check(f"an acceptance item takes every argument of `{name}` but `detail`, and no other",
          set(takes) - {"limits"} == lifting[name] - {"detail"}, set(takes) ^ lifting[name])
    told = one_agent.SIMULATE_DETAIL[name]
    left = {a for a in lifting[name] if not re.search(rf"\b{a}\b", told)}
    check(f"...and `{name}`'s help names them all", left <= {"n", "source", "time_limit_s"}, left)
check("a script is a tool of its own, not marked read-only, that says it runs with no fence",
      "script" not in one_agent.SIMULATE_QUERIES
      and athena_mcp.ANNOTATIONS[one_agent.RUN_CODE] == {"readOnlyHint": False}
      and "NO FENCE" in one_agent.RUN_CODE_HELP and "delete files" in one_agent.RUN_CODE_HELP)
check("`simulate` says which of its queries run the project's own Python, and the tool they go through",
      "so they go through `run_code` with the same query and args" in one_agent.SIMULATE_HELP)
CODE = [("motion", {"controller": {"file": "x.py"}}), ("coupled", {"code": {"a": {"file": "x.py"}}}),
        ("coupled", {"motion": {"controller": {"file": "x.py"}}})]
PLAIN = [("motion", {}), ("coupled", {"motion": {"duration_s": 1}}), ("stress", {"controller": {}})]
check("a controller and a code link are known for code, and nothing else is",
      all(llm.runs_code(q, a) for q, a in CODE) and not any(llm.runs_code(q, a) for q, a in PLAIN))
said = []
for q, a in CODE:
    with llm.read_only_call():
        try:
            llm.measure(q, **a)
        except llm.PipelineError as exc:
            said.append("`run_code`" in str(exc) and "only reads" in str(exc))
check("...so a tool marked read-only never runs one, and names `run_code`", said == [True] * 3, said)
check("the new queries are offered to the agent",
      all(q in one_agent.SIMULATE_QUERIES for q in NEW))

section("The description names them and fits")
for q in NEW:
    check(f"{q} is named in the description", f"{q} (" in one_agent.SIMULATE_HELP)
    check(f"{q} has its full arguments", q in one_agent.SIMULATE_DETAIL
          and one_agent.SIMULATE_DETAIL[q].startswith(q + ":"))
check("the description says how to get them", '{"help": true}' in one_agent.SIMULATE_HELP)
check("it fits the 5,200 characters a tool description may have",
      len(one_agent.SIMULATE_HELP) <= 5200, len(one_agent.SIMULATE_HELP))
check("stress's new arguments are named", all(
    w in one_agent.SIMULATE_HELP for w in ("bodies", "supports", "print_frame", "thermal")))
check("the motion text says an incomplete mass or a cut-short run is not "
      "`measured`, and an own estimate is used and named, not a status",
      all(w in one_agent.SIMULATE_DETAIL["motion"]
          for w in ("INCOMPLETE", "CUT SHORT", "own estimate is used and named"))
      and "GUESSED" not in one_agent.SIMULATE_DETAIL["motion"])
check("the description says a stated figure is used and listed, and no longer "
      "that a guess source is NOT MEASURED",
      "they are used and listed in the answer" in one_agent.SIMULATE_HELP
      and "A figure you are unsure of can be a range" in one_agent.SIMULATE_HELP
      and "a `guess` source" not in one_agent.SIMULATE_HELP
      and "NOT MEASURED" not in one_agent.SIMULATE_DETAIL["modal"])
check("the thrust text never extrapolates", "never extrapolated"
      in one_agent.SIMULATE_DETAIL["thrust"])

section("Help answers without calling the kernel")
called = []
real = llm.measure
llm.measure = lambda *a, **k: called.append(a) or {}
try:
    for q in NEW:
        text, error = one_agent.simulate_answer({"query": q, "args": {"help": True}})
        check(f"help for {q} is its text, not an error", not error
              and text == one_agent.SIMULATE_DETAIL[q])
    text, error = one_agent.simulate_answer({"query": "mass", "args": {"help": True}})
    check("help for an older query answers its own line of the description (so a shorter "
          "description, the MCP core set's, can point there; TOOL_SURFACE.md)", not error
          and text.startswith("mass: pose, masses") and text in one_agent.SIMULATE_HELP, text)
finally:
    llm.measure = real
check("no help call reached the kernel", called == [], called)

raise SystemExit(report(min_checks=24))
