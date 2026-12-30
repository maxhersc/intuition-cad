"""What the usage counts say of REAL errors: the real server over the real
kernel, each way a `build` fails, and the payload it would send.

The claim under test is PRIVACY.md's: labels only. Every design here carries
words and numbers a person might (`SECRET`), and none of them may be anywhere
in what is posted.
"""
import json
import os
import tempfile
from pathlib import Path

from _harness import check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

for var in ("AI_CAD_TELEMETRY", "DO_NOT_TRACK", "CI", "ATHENA_RUN_DIR"):
    os.environ.pop(var, None)

TMP = Path(tempfile.mkdtemp(prefix="kernel-telemetry-"))
# `support_dir` is moved below, and on Windows the kernel is looked for inside it
os.environ["AI_CAD_KERNEL"] = str(kernel_client.find_kernel())
os.environ["AI_CAD_RUNTIME_DIR"] = str(TMP / "run")
os.environ["AI_CAD_LOG_DIR"] = str(TMP / "logs")
import athena_mcp  # noqa: E402
import paths  # noqa: E402
import telemetry  # noqa: E402

paths.is_installed = lambda root=None: True
paths.support_dir = lambda: TMP
project = TMP / "project"
(project / "parts").mkdir(parents=True)
os.chdir(project)
telemetry.show_notice()
posts = []
server = athena_mcp.AthenaServer()
server.usage = telemetry.Usage(post=posts.append, first_s=600)

SECRET = "AcmeNozzle"
ADD = f'add_body("{SECRET}", Part.makeBox(17.25, 4, 4))\n'
#: design -> (program, the (kind, code, stage) it must be counted as)
CASES = {
    "syntax": (f"{SECRET} = (\n", ("program", "SyntaxError", "parse")),
    "name": (ADD + f"{SECRET}_wall + 1\n", ("program", "NameError", "run")),
    "typeerr": (ADD + f'"{SECRET}" + 17\n', ("program", "TypeError", "run")),
    "own": (ADD + f'raise ValueError("{SECRET} 17.25 mm")\n', ("program", "ValueError", "run")),
    "made": (f"class {SECRET}(Exception):\n    pass\n" + ADD + f"raise {SECRET}()\n",
             ("other", "other", "run")),
    "fence": (ADD + f'open("/home/{SECRET}")\n', ("validation", "SandboxError", "fence")),
    "occ": (ADD + "Part.makeLine(V(0, 0, 0), V(0, 0, 0))\n", ("geometry", "OCCError", "run")),
    "cad": (ADD + "b = Part.makeBox(1, 1, 1)\nb.makeFillet(5, Part.makeBox(1, 1, 1).Edges)\n",
            ("geometry", "CADKernelError", "run")),
    # FreeCAD raises Python's own ValueError for this one: not guessed at
    "box": (ADD + "Part.makeBox(-1, 1, 1)\n", ("program", "ValueError", "run")),
    "kernel": (ADD + ADD, ("validation", "", "run")),
}


def call(name, **arguments):
    return server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                          "params": {"name": name, "arguments": arguments}})["result"]


def rows():
    server.usage.send()
    found = [e["properties"] for batch in posts for e in batch if e["event"] == "tool used"]
    posts_text.append(json.dumps(posts))
    posts.clear()
    return found


posts_text: list = []
section("each way a build fails")
for name, (code, want) in CASES.items():
    (project / "parts" / f"{name}.py").write_text(code)
    answer = call("build", design=f"parts/{name}.py")
    got = [(r.get("error_kind"), r.get("error_code"), r.get("error_stage"))
           for r in rows() if r["errors"]]
    ok = answer["isError"] and len(got) == 1 and got[0][0] == want[0] and got[0][2] == want[2] \
        and (got[0][1] == want[1] if want[1] else got[0][1] != "other")
    check(f"{name}: {want}", ok, (got, answer["content"][0]["text"][-300:]))

section("the harness's own refusals, and the operation")
call("build", design="parts/missing.py")
got = [r for r in rows() if r["errors"]]
check("a design that is not there is a `validation` at `input`",
      [(r["error_kind"], r["error_stage"]) for r in got] == [("validation", "input")], got)
(project / "parts" / "good.py").write_text(ADD)
call("build", design="parts/good.py")
good = rows()
check("the build that works recovers every one before it",
      sum(r.get("recovered", 0) for r in good) == len(CASES) + 1
      and sum(r["errors"] for r in good) == 0, good)
call("measure", design="parts/good.py", query="distance", args={"a": SECRET + "x", "b": "y"})
got = rows()
check("a kernel measurement's refusal: its operation, kind and stage",
      [(r["operation"], r["errors"], r["error_kind"], r["error_stage"]) for r in got]
      == [("distance", 1, "validation", "measure")], got)
call("measure", design="parts/good.py", query=SECRET)
got = rows()
check("an operation off the tool's list is `other`",
      [r["operation"] for r in got] == ["other"], got)

section("nothing of the design is in any of it")
everything = "".join(posts_text)
check("no name, message, path or number of the design",
      not any(w in everything for w in (SECRET, "17.25", "parts/", "Traceback", str(project))),
      everything[:2000])
server.close()
raise SystemExit(report(min_checks=15))
