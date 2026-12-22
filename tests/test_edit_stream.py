"""The local edit stream: one JSONL row per edit event, and nothing leaves.

FRONTIER.md 6.8, MAX-33 part 1. `edit_record` holds each edit's status; this is
the file that records every change of it. Three properties run through the
cases. A ROW IS WRITTEN WHERE THE STATUS CHANGES, so the pipeline's four places
(propose, decide, undo, rebuild) are driven for real, with the part's replay
stubbed out: this module needs no kernel. A ROW CARRIES NO WORDS: not the
request, and not a text slot. AND THE USER CAN SEE AND DELETE IT, which is
what the last cases check, through the same CLI they would use. Nothing here
touches the network, and the last section pins that the module cannot.
"""
import io
import json
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

from _harness import check, report, section

import edit_record
import edit_stream
import pipeline
import session as design_session

TMP = Path(tempfile.mkdtemp(prefix="athena-edit-stream-"))

BEFORE = [{"action": "extrude_rectangle", "args": {"name": "Lid", "x_mm": 60, "y_mm": 40}},
          {"action": "hole", "args": {"body": "Lid", "x_mm": 20, "diameter_mm": 3.4}}]
AFTER = [BEFORE[0],
         {"action": "hole", "args": {"body": "Lid", "x_mm": 20, "diameter_mm": 5.0}},
         {"action": "fillet_edges", "args": {"body": "Lid", "edges": "top", "radius_mm": 1.5}}]
STATE_A = {"bodies": [{"name": "Lid", "volume_cm3": 9.0, "through_holes": 1,
                       "bounding_box_mm": {"min": [0, 0, 0], "max": [60, 40, 4]}}]}
STATE_B = {"bodies": [{"name": "Lid", "volume_cm3": 8.5, "through_holes": 1,
                       "bounding_box_mm": {"min": [0, 0, 0], "max": [60, 40, 4]}}]}
SECRET = "make it fit my SECRET-brief phone"


def session(sid: str) -> design_session.DesignSession:
    s = design_session.DesignSession(id=sid)
    pipeline._sessions[sid] = s
    return s


def propose(sess, kind="fast", request=SECRET):
    pipeline._record_edit(sess, kind, request, {"parameters": []}, BEFORE, AFTER,
                          STATE_A, STATE_B)


# The pipeline's side effects that are not under test.
pipeline._save_between_runs = lambda sess: None
pipeline.emit = lambda kind, **data: None
LOG = TMP / "logs"


def rows():
    return edit_stream.read(LOG)


import os  # noqa: E402
os.environ["AI_CAD_LOG_DIR"] = str(LOG)
edit_stream.llm.LOG_DIR = LOG

section("a proposal is one row, with the numbers and none of the words")
s1 = session("d1")
propose(s1)
r = rows()
check("one row written", len(r) == 1, r)
row = r[0] if r else {}
check("it is a proposal of e1", (row.get("event"), row.get("edit")) == ("proposed", "e1"), row)
check("it names the design, the kind and the level",
      (row.get("design"), row.get("kind"), row.get("level")) == ("d1", "fast", 2), row)
by = {(a["change"], a["action"]): a for a in row.get("actions") or []}
check("the actions are named by id",
      set(by) == {("changed", "hole"), ("added", "fillet_edges")}, sorted(by))
check("a changed slot carries from and to as numbers",
      by.get(("changed", "hole"), {}).get("slots")
      == [{"slot": "diameter_mm", "from": 3.4, "to": 5.0}], by)
check("an added action carries its slots, numbers kept and text redacted",
      by.get(("added", "fillet_edges"), {}).get("slots")
      == {"body": "<text>", "edges": "<text>", "radius_mm": 1.5}, by)
check("the measured size and volume are there",
      row.get("measured", {}).get("volume_cm3") == {"before": 9.0, "after": 8.5}, row)
check("the models and condition are recorded",
      {"model", "condition"} <= set(row.get("config") or {}), row.get("config"))
check("the request's words are nowhere in the file",
      SECRET.split()[3] not in edit_stream.path(LOG).read_text(encoding="utf-8"))

section("every status change is a row, including the implicit accept")
propose(s1, "rewind")
r = rows()
check("the second proposal also accepted the first, implicitly",
      [(x["edit"], x["event"], x["how"]) for x in r[1:]]
      == [("e1", "accepted", "implicit"), ("e2", "proposed", "")], r[1:])
out = pipeline.decide_edit("d1", "e2", "accept")
check("an explicit accept is a row", out.ok and
      [(x["edit"], x["event"], x["how"]) for x in rows()[3:]]
      == [("e2", "accepted", "explicit")], rows()[3:])
check("a refused decision writes nothing",
      not pipeline.decide_edit("d1", "e2", "accept").ok and len(rows()) == 4)

section("undo, reject, revert and a rebuild are rows")
s2 = session("d2")
propose(s2)
propose(s2)
n = len(rows())
real = pipeline._restore_design
pipeline._restore_design = lambda *a, **k: (True, "put back")
pipeline._sessions["d2"].previous = {"plan": {}, "recipe": []}
pipeline._run_undo(s2)
last = rows()[n:]
check("undo writes e2 as undone by the lead",
      [(x["edit"], x["event"], x["how"]) for x in last] == [("e2", "undone", "lead")], last)
s3 = session("d3")
propose(s3)
n = len(rows())
pipeline._direct_kernel_at = lambda sess: None
pipeline.sync_session = lambda sess: type("V", (), {
    "kind": design_session.MATCH, "detail": ""})()
out = pipeline.decide_edit("d3", "e1", "reject")
last = rows()[n:]
check("a reject restores and writes e1 rejected, explicit",
      out.ok and [(x["edit"], x["event"], x["how"]) for x in last]
      == [("e1", "rejected", "explicit")], (out, last))
pipeline._restore_design = lambda *a, **k: (False, "boom")
s4 = session("d4")
propose(s4)
n = len(rows())
out = pipeline.decide_edit("d4", "e1", "reject")
check("a replay that fails leaves the edit pending and writes nothing",
      not out.ok and len(rows()) == n
      and s4.edits[0]["status"] == edit_record.PENDING, (out, len(rows()), n))
pipeline._restore_design = real
s5 = session("d5")
propose(s5)
n = len(rows())
was = edit_stream.statuses(s5.edits)
edit_record.supersede_all(s5.edits)
check("a rebuild's supersede is a row",
      edit_stream.log_changes(s5, was, log_dir=LOG) == 1
      and rows()[n]["event"] == "superseded" and rows()[n]["how"] == "newer", rows()[n:])

s7 = session("d7")
propose(s7)
n = len(rows())
ctx = pipeline._context_from_session(s7)
ctx.clean_start = True
pipeline._absorb(s7, ctx, "completed")
check("a rebuild through `_absorb` writes the superseded row",
      [(x["edit"], x["event"]) for x in rows()[n:]] == [("e1", "superseded")], rows()[n:])

section("demo edits, a disabled stream and a failure are quiet")
s6 = design_session.DesignSession(id="d6")
rec = edit_record.new_record(n=1, kind="fast", request="x", faces=[],
                             before_recipe=BEFORE, before_plan=None,
                             after_recipe=AFTER, before_state=STATE_A,
                             after_state=STATE_B)
rec["demo"] = True
s6.edits.append(rec)
n = len(rows())
check("a demo edit is not recorded",
      edit_stream.log_changes(s6, {}, log_dir=LOG) == 0 and len(rows()) == n)
rec.pop("demo")
os.environ["AI_CAD_EDIT_STREAM"] = "0"
check("record() itself refuses when disabled",
      edit_stream.record({"edit": "e9"}, LOG) is False and len(rows()) == n)
check("AI_CAD_EDIT_STREAM=0 writes nothing",
      edit_stream.log_changes(s6, {}, log_dir=LOG) == 0 and len(rows()) == n)
del os.environ["AI_CAD_EDIT_STREAM"]
check("an unwritable folder is a quiet 0, not a raise",
      edit_stream.log_changes(s6, {}, log_dir=Path(__file__) / "x") == 0)
check("a session that is not one is a quiet 0",
      edit_stream.log_changes(object(), {}) == 0)

section("the summary counts by action id, from each edit's last event")
table = edit_stream.summary(rows())
check("hole: e1 of d1 accepted, e2 d1 accepted, d2 e1 accepted + e2 undone, "
      "d3 rejected, d4 proposed, d5 and d7 superseded",
      table["hole"] == {"proposed": 1, "accepted": 3, "rejected": 1, "reverted": 0,
                        "undone": 1, "superseded": 2}, table.get("hole"))
check("an edit counts once however many rows it has",
      sum(table["fillet_edges"].values()) == 8, table["fillet_edges"])
check("an action nobody touched is absent", "extrude_rectangle" not in table)

section("the user can see and delete it")
buf = io.StringIO()
with redirect_stdout(buf):
    code = edit_stream.main(["--log-dir", str(LOG)])
check("the summary command shows the table and where the file is",
      code == 0 and "fillet_edges" in buf.getvalue() and str(LOG) in buf.getvalue(),
      buf.getvalue())
buf = io.StringIO()
with redirect_stdout(buf):
    edit_stream.main(["--log-dir", str(LOG), "--rows"])
check("--rows prints one JSON object per row",
      len(buf.getvalue().splitlines()) == len(rows())
      and all(json.loads(x) for x in buf.getvalue().splitlines()))
total = len(rows())
buf = io.StringIO()
with redirect_stdout(buf):
    edit_stream.main(["--log-dir", str(LOG), "--delete", "--design", "d1"])
d1 = [x for x in rows() if x["design"] == "d1"]
check("--delete --design removes only that design's rows",
      not d1 and len(rows()) == total - 4 and "Deleted 4" in buf.getvalue(),
      (len(rows()), total, buf.getvalue()))
check("delete() returns the count and --delete with no design removes the file",
      edit_stream.delete(log_dir=LOG) == total - 4
      and not edit_stream.path(LOG).exists() and rows() == [])
buf = io.StringIO()
with redirect_stdout(buf):
    code = edit_stream.main(["--log-dir", str(LOG)])
check("an empty stream says so", code == 0 and "No edits recorded" in buf.getvalue())
edit_stream.path(LOG).parent.mkdir(parents=True, exist_ok=True)
edit_stream.path(LOG).write_text('not json\n[1]\n{"edit": "e1", "design": "x", '
                                 '"event": "accepted", "actions": []}\n')
check("a damaged line is skipped, the rest is read", len(rows()) == 1)

section("nothing leaves the machine")
import ast  # noqa: E402
tree = ast.parse(Path(edit_stream.__file__).read_text(encoding="utf-8"))
imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)
            for a in n.names} | {n.module.split(".")[0] for n in ast.walk(tree)
                                 if isinstance(n, ast.ImportFrom) and n.module}
check("edit_stream imports no way to send anything",
      not imported & {"socket", "urllib", "http", "requests", "httpx", "openai",
                      "anthropic", "subprocess", "smtplib", "ftplib", "ssl"}, imported)
check("and it does import what it reads from", {"edit_record", "ledger", "llm"} <= imported,
      imported)

raise SystemExit(report(min_checks=30))
