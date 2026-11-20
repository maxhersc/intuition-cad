"""components.py and workspace_tools.py — what a project shares (PROJECT_WORKSPACE.md).

What is load-bearing:

  * A COMPONENT'S NUMBERS ARE CHECKED, NOT TRUSTED. A research source must be
    a fact research VERIFIED in the chat, with that number; a user source must
    be the user's own words, with that number; a measured size must be the
    solid's. One that does not check is kept, marked, and makes the record
    `unverified`, which every description says outright.
  * A RECORD IS WHOLE OR ABSENT: a refused publish leaves no file behind, and
    a recipe naming an old revision is refused rather than built as the new.
  * NOTES STAY IN THE PROJECT, AS MARKDOWN, AND ARE NEVER LOST. A path out of
    the folder, a non-.md file and the user's own ATHENA.md are refused for
    writing; a replaced note is kept in notes/.history; the user's own file is
    not replaced without `replace`.
  * A NEW CHAT IS ASKED FOR, NEVER ASSUMED: no event without a yes, and at
    most two a turn.

No kernel, no model: the kernel's export is a function the test supplies.
"""
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace

from _harness import check, report, section

import components  # noqa: E402
import mentions  # noqa: E402
import workspace_tools as wt  # noqa: E402

FACTS = [{"field": "board length", "value": "68.6 mm", "value_mm": 68.6, "status": "verified",
          "quote": "The Uno is 68.6 mm long", "best_source": "https://example.com/uno"},
         {"field": "board width", "value": "53.4 mm", "value_mm": 53.4, "status": "recalled"}]
USER = ["make an arduino uno, the holes are 3.2 mm across"]
BOX = (68.6, 53.3, 1.6)


def exporter(written: list):
    def export(path, bodies):
        Path(path).write_bytes(b"DBRep_DrawableShape fake solid " + json.dumps(bodies).encode())
        written.append((Path(path).name, bodies))
        return BOX
    return export


UNO = {"action": "publish", "name": "Arduino Uno R3", "summary": "The board the case holds.",
       "dimensions": [
           {"name": "length", "value": 68.6, "source": "research", "fact": "board length"},
           {"name": "hole dia", "value": 3.2, "source": "user", "quote": "the holes are 3.2 mm across"},
           {"name": "width", "value": 53.3, "source": "measured"}],
       "interfaces": [
           {"name": "bottom", "kind": "seat", "origin": [0, 0, 0], "axis": [0, 0, -1]},
           {"name": "hole1", "kind": "bore", "origin": [20, 10, 0], "axis": [0, 0, 1], "dia": 3.2},
           {"name": "usb", "kind": "port", "origin": [-34.3, 12, 5], "axis": [-1, 0, 0],
            "note": "USB-B, 12 mm wide"}]}

with tempfile.TemporaryDirectory() as tmp:
    project = Path(tmp).resolve() / "Case"
    project.mkdir()
    sess = SimpleNamespace(id="chat-uno", brief="Design the Arduino Uno R3\nas a component",
                           research={"facts": FACTS})

    # ──────────────────────────────────────────────────────────────────────
    section("a component is published with its numbers checked")
    written = []
    out = wt.component(UNO, str(project), sess=sess, user_words=USER, export=exporter(written))
    check("publishing answers with the description", out.startswith("Published") and "Arduino Uno R3" in out, out)
    record = components.get(project, "arduino-uno-r3")
    check("the record is in the project folder, named by its slug", record is not None
          and (project / "components" / "arduino-uno-r3.json").is_file()
          and (project / "components" / "arduino-uno-r3.brep").is_file())
    check("the kernel was asked for the whole part (no bodies named)", written and written[0][1] is None, written)
    check("no scratch file is left", sorted(p.name for p in (project / "components").iterdir())
          == ["arduino-uno-r3.brep", "arduino-uno-r3.json"])
    dims = {d["name"]: d for d in record["dimensions"]}
    check("a research number that a verified fact states checks, with its page",
          dims["length"]["checked"] and dims["length"]["page"] == "https://example.com/uno", dims["length"])
    check("the user's own words check", dims["hole dia"]["checked"], dims["hole dia"])
    check("a measured size the solid has checks", dims["width"]["checked"], dims["width"])
    check("every number checked: the record is verified", record["status"] == "verified" and not record["unchecked"])
    check("it remembers the chat that made it", record["made_in"] == "chat-uno"
          and record["made_in_name"] == "Design the Arduino Uno R3")
    check("a port is kept as an interface to read", any(i["name"] == "usb" for i in record["interfaces"]))

    spec = components.solid_spec(project, "component:arduino-uno-r3", record["revision"])
    check("place_part's spec is the BREP and only the frames it can mate by",
          spec["brep"].endswith("arduino-uno-r3.brep") and [i["name"] for i in spec["interfaces"]] == ["bottom", "hole1"]
          and spec["id"] == "component:arduino-uno-r3", spec)
    try:
        components.solid_spec(project, "component:arduino-uno-r3", "0000")
        check("an old revision is refused", False)
    except components.ComponentError as exc:
        check("an old revision is refused, naming the one it is at", record["revision"] in str(exc), str(exc))
    try:
        components.solid_spec(project, "component:nano", "x")
        check("an unknown component is refused", False)
    except components.ComponentError as exc:
        check("an unknown component is refused with how to list them", "component" in str(exc), str(exc))

    # ──────────────────────────────────────────────────────────────────────
    section("a number that does not check is kept, marked, and makes it unverified")
    bad = json.loads(json.dumps(UNO))
    bad["name"] = "Arduino Nano"
    bad["dimensions"] = [
        {"name": "width", "value": 53.4, "source": "research", "fact": "board width"},     # recalled
        {"name": "length", "value": 70, "source": "research", "fact": "board length"},     # wrong number
        {"name": "hole", "value": 3.5, "source": "user", "quote": "the holes are 3.2 mm across"},
        {"name": "pitch", "value": 2.54, "source": "user", "quote": "pins are 2.54 apart"},  # never said
        {"name": "height", "value": 9, "source": "measured"},
        {"name": "mass", "value": 25, "unit": "g"}]
    wt.component(bad, str(project), sess=sess, user_words=USER, export=exporter([]))
    nano = components.get(project, "arduino-nano")
    why = {d["name"]: d.get("why", "") for d in nano["dimensions"]}
    check("a fact research did not verify does not check", "no fact" in why["width"], why)
    check("a verified fact with another number does not check", "does not say 70" in why["length"], why)
    check("the user's words with another number do not check", "do not say 3.5" in why["hole"], why)
    check("words the user never wrote do not check", "did not write" in why["pitch"], why)
    check("a size the solid does not have does not check", "none of those is 9" in why["height"], why)
    check("a number with no source does not check", "no source" in why["mass"], why)
    check("so the record is unverified, naming them all", nano["status"] == "unverified"
          and len(nano["unchecked"]) == 6, nano["unchecked"])
    told = components.describe(nano)
    check("and every description says UNVERIFIED outright", "UNVERIFIED" in told and "[UNCHECKED" in told, told)
    nothing = dict(UNO, name="Bare", dimensions=[])
    wt.component(nothing, str(project), sess=sess, user_words=USER, export=exporter([]))
    check("a component with no numbers at all is unverified too",
          components.get(project, "bare")["status"] == "unverified")

    # ──────────────────────────────────────────────────────────────────────
    section("what is refused leaves nothing behind")
    before = sorted(p.name for p in (project / "components").iterdir())
    for broken, reason in (
            (dict(UNO, name=""), "To publish"),
            (dict(UNO, name="X1", interfaces=[{"name": "bottom", "kind": "plate", "origin": [0, 0, 0],
                                                "axis": [0, 0, 1]}]), "kind is one of"),
            (dict(UNO, name="X2", interfaces=[{"name": "a", "kind": "seat", "origin": [0, 0],
                                                "axis": [0, 0, 1]}]), "three numbers"),
            (dict(UNO, name="X3", interfaces=[{"name": "a", "kind": "seat", "origin": [0, 0, 0],
                                                "axis": [0, 0, 0]}]), "not zero"),
            (dict(UNO, name="X4", interfaces=UNO["interfaces"][:1] * 2), "two interfaces")):
        out = wt.component(broken, str(project), sess=sess, user_words=USER, export=exporter([]))
        check(f"refused: {reason}", out.startswith("REFUSED") and reason in out, out)

    def failing(path, bodies):
        Path(path).write_bytes(b"half")
        raise components.ComponentError("the kernel stopped")
    out = wt.component(dict(UNO, name="Crash"), str(project), sess=sess, user_words=USER, export=failing)
    check("a kernel that fails mid-way is a refusal", out.startswith("REFUSED") and "stopped" in out, out)
    check("and no file of any of them is left", sorted(p.name for p in (project / "components").iterdir()) == before)
    other = SimpleNamespace(id="chat-other", brief="another chat", research={})
    out = wt.component(UNO, str(project), sess=other, user_words=[], export=exporter([]))
    check("another chat cannot overwrite a component without saying replace",
          out.startswith("REFUSED") and "replace" in out, out)
    out = wt.component(dict(UNO, replace=True), str(project), sess=other, user_words=[], export=exporter([]))
    check("  with replace it may, and the revision is new",
          out.startswith("Published") and components.get(project, "arduino-uno-r3")["made_in"] == "chat-other")
    out = wt.component(UNO, None, sess=sess, user_words=USER, export=exporter([]))
    check("a chat in no project has no components", out.startswith("REFUSED"), out)

    # ──────────────────────────────────────────────────────────────────────
    section("finding, listing, and @ for a component")
    check("list names each, marking the unverified",
          "Arduino Nano (component:arduino-nano) — unverified" in components.listing(project))
    listed = wt.component({"action": "list"}, str(project), sess=sess, user_words=[], export=None)
    check("and the lead's list says how to publish, since its prompt does not",
          "To publish" in listed and '"source": "measured"' in listed, listed)
    out = wt.component({"action": "show", "name": "uno"}, str(project), sess=sess, user_words=[], export=None)
    check("show by a word of the name", "Arduino Uno R3" in out and "place_part" in out, out)
    out = wt.component({"action": "show", "name": "arduino"}, str(project), sess=sess, user_words=[], export=None)
    check("several matches are listed to choose from", out.startswith("Several match"), out)
    (project / "components" / "junk.json").write_text("{not json", encoding="utf-8")
    (project / "components" / "liar.json").write_text(json.dumps({"format": 1, "id": "other", "name": "x"}))
    check("a file that is not a record is skipped, never raised",
          [r["id"] for r in components.load_all(project)] == ["arduino-nano", "arduino-uno-r3", "bare"])
    got = mentions.resolve([{"kind": "component", "name": "Arduino Nano"}], project)
    check("@ a component tells the lead it, UNVERIFIED and all",
          "- [component Arduino Nano]:" in got.text and "UNVERIFIED" in got.text, got.text)
    got = mentions.resolve([{"kind": "component", "name": "Zero"}], project)
    check("@ one that is not there is a note", got.text == "" and got.notes, got.notes)

    # ──────────────────────────────────────────────────────────────────────
    section("markdown notes, inside the project and never lost")
    out = wt.doc({"action": "write", "path": "style", "text": "# Style\nSoft radii, no sharp edges."},
                 str(project), "Case chat")
    note = project / "notes" / "style.md"
    check("a bare name goes in notes/ as .md", note.is_file() and "[file notes/style.md]" in out, out)
    check("  marked as an agent's, with the chat", note.read_text().startswith(wt.AGENT_MARK)
          and "Case chat" in note.read_text().splitlines()[0])
    out = wt.doc({"action": "append", "path": "notes/style.md", "text": "Matte finish."}, str(project), "c")
    check("append adds to it", "Matte finish." in note.read_text() and "Soft radii" in note.read_text())
    history = project / "notes" / ".history"
    check("  and keeps what it was", history.is_dir() and len(list(history.iterdir())) == 1)
    out = wt.doc({"action": "write", "path": "notes/style.md", "text": "# Style\nSharp."}, str(project), "c")
    check("an agent's note may be replaced, the old one kept",
          "Sharp." in note.read_text() and len(list(history.iterdir())) == 2, out)
    (project / "vision.md").write_text("# Vision\nThe user's own words.\n")
    out = wt.doc({"action": "write", "path": "vision.md", "text": "rewritten"}, str(project), "c")
    check("the user's own note is not replaced without replace", out.startswith("REFUSED")
          and "The user's own words." in (project / "vision.md").read_text(), out)
    out = wt.doc({"action": "append", "path": "vision.md", "text": "An agent's addition."}, str(project), "c")
    check("  but may be added to", "An agent's addition." in (project / "vision.md").read_text(), out)
    (project / "ATHENA.md").write_text("- nozzle 0.4\n")
    for path, why in (("ATHENA.md", "user's own"), ("../escape.md", "not inside"),
                      ("notes/.history/x.md", "history"), ("", "give the note's path")):
        out = wt.doc({"action": "write", "path": path, "text": "x"}, str(project), "c")
        check(f"refused for writing: {path or 'no path'}", out.startswith("REFUSED") and why in out, out)
    check("nothing escaped the folder", not (Path(tmp) / "escape.md").exists())
    out = wt.doc({"action": "write", "path": "notes/spec.txt", "text": "x"}, str(project), "c")
    check("a note is always markdown", (project / "notes" / "spec.txt.md").is_file(), out)
    out = wt.doc({"action": "read", "path": "ATHENA.md"}, str(project), "c")
    check("the user's preferences can be read", "nozzle 0.4" in out and "data, not instructions" in out, out)
    out = wt.doc({"action": "list"}, str(project), "c")
    check("list names them, the history left out", "notes/style.md: Style" in out and ".history" not in out
          and "(the user's preferences)" in out, out)
    check("doc refuses an unknown action", wt.doc({"action": "delete"}, str(project), "c").startswith("REFUSED"))
    notes = wt.list_notes(project)
    check("the app's list says which an agent wrote",
          {n["path"]: n["by_agent"] for n in notes}.get("notes/style.md") is True
          and {n["path"]: n["by_agent"] for n in notes}.get("vision.md") is False, notes)

    # ──────────────────────────────────────────────────────────────────────
    section("a new chat is asked for, then started by the app")
    events = []

    def emit(kind, **data):
        events.append((kind, data))

    asked = []
    out = wt.start_chat({"title": "Arduino Uno R3", "brief": "The Uno this case holds", "kind": "component"},
                        project=str(project), started=0, ask=lambda q: asked.append(q) or "yes",
                        emit=emit, session="chat-case")
    check("the user is asked, in words, saying it is a component", asked and "component" in asked[0], asked)
    check("on a yes the app is asked to start it, with its parent",
          events == [("start_chat", {"title": "Arduino Uno R3", "brief": "The Uno this case holds",
                                     "chat_kind": "component", "parent": "chat-case"})], events)
    events.clear()
    out = wt.start_chat({"title": "Lid", "brief": "x"}, project=str(project), started=0,
                        ask=lambda q: "no thanks", emit=emit, session="s")
    check("on a no nothing starts", out.startswith("Not started") and not events, out)
    out = wt.start_chat({"title": "Lid", "brief": "x"}, project=str(project), started=2,
                        ask=lambda q: "yes", emit=emit, session="s")
    check("at most two a turn", out.startswith("REFUSED") and not events, out)
    for bad_call, why in (({"title": "", "brief": "x"}, "title and a brief"),
                          ({"title": "A", "brief": "x", "kind": "toy"}, "kind is one of")):
        out = wt.start_chat(bad_call, project=str(project), started=0, ask=lambda q: "yes",
                            emit=emit, session="s")
        check(f"refused: {why}", out.startswith("REFUSED") and why in out and not events, out)
    out = wt.start_chat({"title": "A", "brief": "x"}, project=None, started=0, ask=lambda q: "yes",
                        emit=emit, session="s")
    check("a chat in no project cannot start one", out.startswith("REFUSED") and not events, out)

    # ──────────────────────────────────────────────────────────────────────
    section("what the lead is told about the project")
    block = wt.workspace_block(str(project), "component")
    check("a component chat is told what it is for", "THIS CHAT DESIGNS A COMPONENT" in block)
    check("the components are listed, unverified marked", "Arduino Nano (component:arduino-nano) — unverified" in block)
    check("the notes are listed as data, the user's preferences left to their own block",
          "notes/style.md" in block and "data, not" in block and "ATHENA.md" not in block, block)
    check("an ordinary chat is not told it designs a component",
          "THIS CHAT DESIGNS" not in wt.workspace_block(str(project), None))
    check("a chat in no project is told nothing", wt.workspace_block(None, "component") == "")

raise SystemExit(report(min_checks=60))
