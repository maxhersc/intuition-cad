"""The `script` tool's harness half: the declaration it takes, the sentence a
result is told in, and the log of script SHAPES (MAX-45).

No model and no CAD. The shape is what makes a recurring script visible: two
scripts that differ only in their numbers must share one, and two that do
different things must not.
"""
import json
import tempfile
from pathlib import Path

from _harness import check, report, section

import guarded_script as G

section("a declaration must say which way the volume moves")
check("nothing declared is refused", "required" in G.check_declaration(None))
check("an empty object is refused", G.check_declaration({}) != "")
check("an object with no volume is refused, naming volume",
      "expect.volume" in G.check_declaration({"bodies": 2}))
check("'any' is a declaration",
      G.check_declaration({"volume": "any"}) == "")
check("a declaration with a volume object is accepted here (the kernel reads it)",
      G.check_declaration({"volume": {"change": "decrease"}}) == "")
check("the tool text teaches every postcondition the kernel reads",
      all(k in G.EXPECT_HELP for k in ("volume", "bodies", "bbox", "lumps", "openings")))

section("a result is told with the numbers, as success or as a rollback")
text, bad = G.result_text({"status": "success", "stdout": "made it",
                           "postconditions": {"held": True, "measured": {
                               "volume_mm3": {"before": 1000, "after": 800, "delta": -200}}}})
check("a script that held says so, with the volume", not bad
      and "postcondition held" in text and "1000 -> 800" in text and "-200" in text, text)
check("  ...and what it printed", "made it" in text)
text, bad = G.result_text({"status": "failure", "error": "x", "postconditions": {
    "held": False, "violated": ["volume: declared a decrease, measured +0.000 mm3",
                                "lumps: 'A' went from 1 to 2 disjoint pieces"]}})
check("a rolled-back script lists each violation and says the part is as it was",
      bad and "ROLLED BACK" in text and "exactly as it was" in text
      and "+0.000 mm3" in text and "1 to 2" in text, text)
text, bad = G.result_text({"status": "failure", "error": "Traceback...\nValueError: boom"})
check("a script that raised is a failure with the error, and is not called a rollback",
      bad and "boom" in text and "ROLLED BACK" not in text and "unchanged" in text, text)
text, _ = G.result_text({"status": "failure", "error": "e" * 5000})
check("a very long error keeps its END, where the sentence is", len(text) < 2200
      and text.endswith("e" * 50))

section("the shape of a script is its calls, not its numbers")
a = G.shape("b = Part.makeBox(10, 20, 30)\nset_body('Plate', body('Plate').cut(b))\n")
b = G.shape("b = Part.makeBox(99, 1, 7)\nset_body('Other', body('Other').cut(b))\n")
c = G.shape("b = Part.makeCylinder(3, 9)\nset_body('Plate', body('Plate').fuse(b))\n")
check("two scripts that differ only in sizes and names share a shape", a["key"] == b["key"],
      f"{a} {b}")
check("a script that does something else has another", a["key"] != c["key"])
check("the calls are named in the order they run, namespaces in full",
      a["calls"] == ["Part.makeBox", "body", ".cut", "set_body"], str(a["calls"]))
check("a method on a value is named by the method alone",
      ".makeFillet" in G.shape("s = body('A')\nt = s.makeFillet(1, s.Edges)\n")["calls"])
check("repeats are counted, not listed",
      G.shape("a = Part.makeBox(1,1,1)\nb = Part.makeBox(2,2,2)\nc = Part.makeBox(3,3,3)\n")
      ["calls"] == ["Part.makeBox x3"])
check("a nested call through a namespace keeps the namespace",
      "ops.shell_body" in G.shape("ops.shell_body(body_name='A', wall_mm=2)")["calls"])
check("a script that does not parse has a shape of its own",
      G.shape("def (:")["key"] == "syntax")
check("the line count ignores blank lines", G.shape("a = 1\n\n\nb = 2\n")["lines"] == 2)

section("shapes are logged, and the ones that recur are the candidates")
with tempfile.TemporaryDirectory() as d:
    code = "b = Part.makeBox(1,1,1)\nset_body('A', body('A').cut(b))\n"
    other = "ops.shell_body(body_name='A', wall_mm=1)"
    for run in ("r1", "r2", "r3"):
        G.log(d, run=run, code=code, expect={"volume": "decrease"}, outcome="ok")
    G.log(d, run="r4", code=code, expect={"volume": {"change": "decrease"}},
          outcome="rolled_back", violated=["volume: declared...", "lumps: x"])
    G.log(d, run="r4", code=other, expect={"volume": "any"}, outcome="ok")
    rows = G.read(d)
    check("every call is a row", len(rows) == 5)
    check("a row carries the shape, the outcome and the declared direction",
          rows[0]["calls"][0] == "Part.makeBox" and rows[0]["outcome"] == "ok"
          and rows[0]["volume"] == "decrease")
    check("a declaration given as an object logs its direction",
          rows[3]["volume"] == "decrease")
    check("a rollback row names the kinds of postcondition missed",
          rows[3]["violated"] == ["lumps", "volume"])
    found = G.recurring(rows)
    check("only the shape used three times or more is a candidate",
          len(found) == 1 and found[0]["uses"] == 4 and found[0]["runs"] == 4, str(found))
    check("  ...and says how often it held and what it missed",
          found[0]["held"] == 3 and found[0]["violated"] == {"lumps": 1, "volume": 1})
    check("a lower bar lists the single use too", len(G.recurring(rows, minimum=1)) == 2)
    (Path(d) / G.LOG_NAME).write_text("not json\n[1]\n" + json.dumps(rows[0]) + "\n")
    check("a line that is not a row is skipped, not raised on", len(G.read(d)) == 1)
check("an unwritable log is a False, not an exception",
      G.log("/nonexistent/dir/for/sure", run="r", code="a=1", expect={}, outcome="ok") is False)
check("no file is no rows", G.read("/nonexistent/dir/for/sure") == [])

raise SystemExit(report(min_checks=29))
