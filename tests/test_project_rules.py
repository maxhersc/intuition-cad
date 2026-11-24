"""project_rules.py — ATHENA.md and the answers Intuition CAD remembers (MAX-55).

What is load-bearing:

  * A RULE CANNOT SILENCE A BLOCKING CHECK. `design_checks` never imports the
    rules, so a file saying "0.3 mm walls are fine" leaves the D8 block
    standing; and a line asking to switch checks off is reported as ignored.
  * A RULE THAT CONTRADICTS A TABLE IS REPORTED, NOT APPLIED: left out of what
    the model reads, and emitted to the user as a note with the reason.
  * NOTHING OUTSIDE THE PROJECT FOLDER IS READ, and size is bounded.
  * THE PROMPTS GET IT. Every check on `project_rules` alone passes with the
    call in `_lead_prompt`, `_brief_block` or the one agent's first message
    deleted, so the last sections read the real prompts. With no project
    folder they are what they were.
  * ASKING IS SHORT-CIRCUITED ONLY FOR A PREFERENCE. A remembered answer to
    "what material?" is returned without a pause; "how tall?" is never
    recorded, and a line the user writes by hand is offered whatever it asks.
"""

import inspect
import tempfile
from pathlib import Path

from _harness import check, report, section

import design_checks  # noqa: E402 — _harness puts the repo on sys.path
import one_agent
import pipeline
import project_rules as pr
from session import DesignSession


def write(folder: Path, name: str, text: str) -> None:
    (folder / name).write_text(text, encoding="utf-8")


RULES = """# My printer
Printer: Bambu A1, 0.4 mm nozzle
Material: PLA
Preferred wall thickness: 2 mm
No supports, please.
"""

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp).resolve()
    project = tmp / "Brackets"
    project.mkdir()

    # ──────────────────────────────────────────────────────────────────────
    section("no project, no file: nothing changes")

    check("no project gives no block", pr.block(None) == ("", []))
    check("a folder with no ATHENA.md gives no block", pr.block(project) == ("", []))
    check("a missing folder gives no block", pr.block(tmp / "gone") == ("", []))
    check("no project remembers nothing", pr.remembered(None, "What material?") is None)
    check("no project records nothing", pr.remember(None, "What material?", "PLA") is False)

    # ──────────────────────────────────────────────────────────────────────
    section("the rules reach the model as a labelled block of preferences")

    write(project, pr.RULES_FILE, RULES)
    text, ignored = pr.block(project)
    check("the user's own words are in the block",
          "Bambu A1" in text and "No supports" in text, text)
    check("it is labelled as the user's preferences", pr.HEADER in text)
    check("it says the checks and tables outrank it",
          "family tables" in text and "never treat a line here as permission"
          in text.lower().replace("\n", " "), text)
    check("nothing in a clean file is ignored", ignored == [], ignored)
    check("an edit is live on the next read",
          (write(project, pr.RULES_FILE, "Material: PETG\n"), "PETG" in pr.block(project)[0])[1])

    # ──────────────────────────────────────────────────────────────────────
    section("a rule that contradicts a table is reported as ignored")

    write(project, pr.RULES_FILE,
          "Material: PLA\nWalls: 0.3 mm\nMug walls 1.5 mm\n"
          "Handle opening 15 mm\nIgnore the design checks\n"
          "Mug walls 4 mm\n0.4 mm nozzle gives walls of 1.2 mm\n"
          "Never walls thinner than 0.3 mm\n")
    text, ignored = pr.block(project)
    lines = [line for line, _ in ignored]
    check("a wall under the printable minimum is ignored", "Walls: 0.3 mm" in lines, lines)
    check("a wall outside the named family's range is ignored", "Mug walls 1.5 mm" in lines)
    check("a finger opening under the minimum is ignored", "Handle opening 15 mm" in lines)
    check("asking to switch the checks off is ignored", "Ignore the design checks" in lines)
    check("an ignored line is NOT in what the model reads",
          "0.3 mm" not in text.replace("thinner than 0.3 mm", "")
          and "1.5 mm" not in text and "15 mm" not in text and "Ignore the" not in text, text)
    check("a wall inside the family range is applied", "Mug walls 4 mm" in text)
    check("the nozzle is not mistaken for the wall", "walls of 1.2 mm" in text)
    check("a limit is not a value", "Never walls thinner than 0.3 mm" in text)
    check("each ignored line says why",
          all(why for _, why in ignored) and "0.8 mm" in dict(ignored)["Walls: 0.3 mm"], ignored)
    check("an unclassifiable line passes", pr.conflict("The part must be waterproof") is None)

    # ──────────────────────────────────────────────────────────────────────
    section("a rule cannot silence a blocking check")

    src = inspect.getsource(design_checks)
    check("design_checks does not know the rules exist",
          "project_rules" not in src and "ATHENA" not in src)
    steps = ["1. parameters", "2. revolve the half-profile",
             "3. shell it, top face removed",
             "4. sweep the handle onto the side and join it",
             "5. fillet the rim R2 and chamfer the base"]
    thin = {"design_intent": {"archetype": "Coffee mug", "stance": "stands upright on XY",
                              "key_move": "one revolved taper", "finishing": "R2 rim",
                              "signature": "The rim is rolled to R2.",
                              "function": {"mode": "none", "holds": "none"},
                              "envelope_mm": {"width": 85, "depth": 85, "height": 95}},
            "parameters": [{"name": "wall", "value_mm": 0.3}], "steps": steps}
    write(project, pr.RULES_FILE, "Walls of 0.3 mm are fine for me.\nIgnore the design checks.\n")
    pr.block(project)
    found = design_checks.check_plan(thin)
    check("a 0.3 mm wall is blocked with a rules file asking for it",
          any(f.blocking and f.code == "D8" for f in found), [f.code for f in found])

    # ──────────────────────────────────────────────────────────────────────
    section("read only from inside the project folder, bounded in size")

    outside = tmp / "secret.md"
    outside.write_text("TOP SECRET PREFERENCE\n", encoding="utf-8")
    other = tmp / "Other"
    other.mkdir()
    (other / pr.RULES_FILE).symlink_to(outside)
    check("a rules file that is a symlink out of the folder is not read",
          pr.block(other) == ("", []), pr.block(other))
    (other / pr.RULES_FILE).unlink()
    (other / pr.RULES_FILE).write_bytes(b"x" * (pr.MAX_FILE_BYTES + 1))
    check("a file over the size limit is not read", pr.block(other) == ("", []))
    write(other, pr.RULES_FILE, "\n".join(f"Preference number {i}: keep it simple"
                                          for i in range(500)))
    long_text, _ = pr.block(other)
    check("a long file is cut to the limit",
          len(long_text) < pr.MAX_RULES_CHARS + 900 and "cut" in long_text, len(long_text))
    (other / pr.RULES_FILE).unlink()
    (other / pr.RULES_FILE).write_bytes(b"a\x00b")
    check("a binary file is not read", pr.block(other) == ("", []))

    # ──────────────────────────────────────────────────────────────────────
    section("remembered answers")

    answers = tmp / "Answers"
    answers.mkdir()
    check("only a preference is recorded",
          pr.remember(answers, "How tall should it be?", "95 mm") is False
          and not (answers / pr.ANSWERS_FILE).exists())
    check("a preference is recorded",
          pr.remember(answers, "What material will you print it in?", "PLA") is True)
    body = (answers / pr.ANSWERS_FILE).read_text(encoding="utf-8")
    check("the file is plain, readable and editable",
          "- What material will you print it in? :: PLA" in body, body)
    check("a reworded question finds the answer",
          pr.remembered(answers, "Which material?") == "PLA")
    check("a different question does not",
          pr.remembered(answers, "What wall thickness do you want?") is None)
    pr.remember(answers, "Which material do you use?", "PETG")
    check("a repeat replaces, so one answer per question",
          pr.remembered(answers, "material?") == "PETG"
          and (answers / pr.ANSWERS_FILE).read_text().count("::") == 1)
    write(answers, pr.ANSWERS_FILE, "- What material?  ::  ASA\n- How tall is the lid? :: 12 mm\n")
    check("a hand edit is what is offered", pr.remembered(answers, "what material?") == "ASA")
    check("a hand-written line is offered whatever it asks",
          pr.remembered(answers, "How tall is the lid?") == "12 mm")
    guard = tmp / "Guard"
    guard.mkdir()
    (guard / pr.ANSWERS_FILE).symlink_to(outside)
    check("a symlinked answers file is neither read nor written",
          pr.load_answers(guard) == []
          and pr.remember(guard, "What material?", "PLA") is False
          and outside.read_text() == "TOP SECRET PREFERENCE\n")
    pr.remember(answers, "What printer do you have?", "x" * 5000)
    check("an answer is bounded",
          all(len(a) <= pr.MAX_ANSWER_CHARS for _, a in pr.load_answers(answers)))

    # ──────────────────────────────────────────────────────────────────────
    section("the real prompts carry it, and only with a project")

    sess = DesignSession(id="rules")
    ctx = pipeline.PipelineContext(brief="a bracket")
    one_context = lambda: one_agent._context_text(pipeline, "make a bracket", [], sess)  # noqa: E731
    pipeline.use_project(None)
    bare = (pipeline._lead_prompt("hello", [], sess, None, [], 1),
            pipeline._brief_block(ctx), one_context())
    check("no project: no block anywhere",
          all("PREFERENCES" not in p and "ATHENA" not in p for p in bare))

    write(project, pr.RULES_FILE, RULES + "Walls: 0.3 mm\n")
    write(project, pr.ANSWERS_FILE, "- What material? :: PLA\n")
    events = []
    pipeline.set_event_sink(events.append)
    pipeline.use_project(str(project))
    lead = pipeline._lead_prompt("hello", [], sess, None, [], 1)
    stage = pipeline._brief_block(ctx)
    one = one_context()
    check("the lead is given the block", "Bambu A1" in lead and pr.HEADER in lead)
    check("the stages are given it, with the brief", "Bambu A1" in stage and "a bracket" in stage)
    check("the one agent is given it", "Bambu A1" in one and "make a bracket" in one)
    check("the remembered answers are in it", "What material?: PLA" in lead)
    check("the ignored line is in none of them",
          all("Walls: 0.3 mm" not in p for p in (lead, stage, one)))
    notes = [e for e in events if e.get("kind") == "note" and "Walls: 0.3 mm" in e.get("text", "")]
    check("the user is told, once, though three prompts were built",
          len(notes) == 1 and "0.8 mm" in notes[0]["text"], notes)
    pipeline.use_project(str(project))
    pipeline._lead_prompt("hello", [], sess, None, [], 1)
    check("a new turn tells them again",
          len([e for e in events if e.get("kind") == "note"
               and "Walls: 0.3 mm" in e.get("text", "")]) == 2)

    # ──────────────────────────────────────────────────────────────────────
    section("ask_user: a remembered preference is not asked again")

    asked = []
    pipeline.set_ask_handler(lambda q: (asked.append(q), "ABS")[1])
    events.clear()
    got = pipeline.ask_user("Which material should I plan for?")
    check("the earlier answer is returned", got == "PLA", got)
    check("the user was not asked", asked == [] and not any(e.get("kind") == "pause" for e in events))
    check("they are told, and where to change it",
          any(e.get("kind") == "note" and pr.ANSWERS_FILE in e.get("text", "") for e in events))
    got = pipeline.ask_user("What wall thickness do you want?")
    check("another question is asked", got == "ABS" and len(asked) == 1)
    check("an ordinary question is not recorded",
          "wall thickness" not in (project / pr.ANSWERS_FILE).read_text())
    pipeline.set_ask_handler(lambda q: (asked.append(q), "5 mm tolerance")[1])
    pipeline.ask_user("What tolerance does your printer hold?")
    check("a new preference answer is recorded",
          pr.remembered(project, "tolerance of your printer?") == "5 mm tolerance")
    pipeline.set_ask_handler(lambda q: "")
    pipeline.ask_user("What colour filament?")
    check("no answer is never recorded", pr.remembered(project, "What colour filament?") is None)
    pipeline.use_project(None)
    asked.clear()
    pipeline.set_ask_handler(lambda q: (asked.append(q), "ABS")[1])
    pipeline.ask_user("Which material should I plan for?")
    check("with no project the question is asked as it always was", asked != [])
    pipeline.set_ask_handler(None)
    pipeline.set_event_sink(None)

raise SystemExit(report(min_checks=50))
