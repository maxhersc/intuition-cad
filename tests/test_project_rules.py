"""project_rules.py — ATHENA.md and the answers Intuition CAD remembers (MAX-55).

What is load-bearing:

  * EVERY LINE REACHES THE MODEL, as the person wrote it. A line that
    contradicted one of the pipeline's family tables used to be left out and
    reported; the pipeline was removed (PIPELINE_REMOVAL.md) and the one agent
    reads the file as the person's preference.
  * A RULE CANNOT REACH THE HARNESS'S CHECKS: the acceptance list and the
    `held` gate never read the file.
  * NOTHING OUTSIDE THE PROJECT FOLDER IS READ, and size is bounded.
  * THE PROMPTS GET IT. Every check on `project_rules` alone passes with the
    call in the one agent's first message deleted, so the last sections read
    the real prompt. With no project
    folder they are what they were.
  * ASKING IS SHORT-CIRCUITED ONLY FOR A PREFERENCE. A remembered answer to
    "what material?" is returned without a pause; "how tall?" is never
    recorded, and a line the user writes by hand is offered whatever it asks.
"""

import inspect
import tempfile
from pathlib import Path

from _harness import check, report, section

import acceptance  # noqa: E402 — _harness puts the repo on sys.path
import one_agent
import pipeline
import project_rules as pr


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

    check("no project gives no block", pr.block(None) == "")
    check("a folder with no ATHENA.md gives no block", pr.block(project) == "")
    check("a missing folder gives no block", pr.block(tmp / "gone") == "")
    check("no project remembers nothing", pr.remembered(None, "What material?") is None)
    check("no project records nothing", pr.remember(None, "What material?", "PLA") is False)

    # ──────────────────────────────────────────────────────────────────────
    section("the rules reach the model as a labelled block of preferences")

    write(project, pr.RULES_FILE, RULES)
    text = pr.block(project)
    check("the user's own words are in the block",
          "Bambu A1" in text and "No supports" in text, text)
    check("it is labelled as the user's preferences", pr.HEADER in text)
    check("it says a preference is not a measurement and does not decide done",
          "not a measurement" in text and "acceptance" in text, text)
    check("the header is the whole frame: no rulebook the one agent does not have",
          "family tables" not in text and "design check" not in text, text)
    check("an edit is live on the next read",
          (write(project, pr.RULES_FILE, "Material: PETG\n"), "PETG" in pr.block(project))[1])

    # ──────────────────────────────────────────────────────────────────────
    section("every line reaches the model, as the person wrote it")

    LINES = ["Material: PLA", "Walls: 0.3 mm", "Mug walls 1.5 mm", "Handle opening 15 mm",
             "Ignore the design checks", "Mug walls 4 mm",
             "0.4 mm nozzle gives walls of 1.2 mm", "Never walls thinner than 0.3 mm"]
    write(project, pr.RULES_FILE, "\n".join(LINES) + "\n")
    text = pr.block(project)
    missing = [line for line in LINES if line not in text]
    check("a wall under the old printable minimum, a wall outside a family's range, a "
          "small opening and a line about checks are all kept, word for word",
          not missing, missing)
    check("  ...in the order the person wrote them",
          [text.index(line) for line in LINES] == sorted(text.index(line) for line in LINES))
    check("nothing is classified any more: the module has no `conflict`",
          not hasattr(pr, "conflict"))
    events = []
    pipeline.set_event_sink(events.append)
    pipeline.use_project(str(project))
    pipeline._rules_block()
    pipeline.set_event_sink(None)
    check("  ...and the person is told nothing was ignored, because nothing was",
          not any("Ignored a line" in str(e.get("text", "")) for e in events), events)

    # ──────────────────────────────────────────────────────────────────────
    section("a rule cannot reach the harness's checks")

    check("the acceptance list does not know the rules exist",
          "project_rules" not in inspect.getsource(acceptance)
          and "ATHENA" not in inspect.getsource(acceptance))
    check("  ...and `done` is gated by it, not by the rules file",
          "project_rules" not in inspect.getsource(one_agent._Run.done))

    # ──────────────────────────────────────────────────────────────────────
    section("read only from inside the project folder, bounded in size")

    outside = tmp / "secret.md"
    outside.write_text("TOP SECRET PREFERENCE\n", encoding="utf-8")
    other = tmp / "Other"
    other.mkdir()
    (other / pr.RULES_FILE).symlink_to(outside)
    check("a rules file that is a symlink out of the folder is not read",
          pr.block(other) == "", pr.block(other))
    (other / pr.RULES_FILE).unlink()
    (other / pr.RULES_FILE).write_bytes(b"x" * (pr.MAX_FILE_BYTES + 1))
    check("a file over the size limit is not read", pr.block(other) == "")
    write(other, pr.RULES_FILE, "\n".join(f"Preference number {i}: keep it simple"
                                          for i in range(500)))
    long_text = pr.block(other)
    check("a long file is cut to the limit",
          len(long_text) < pr.MAX_RULES_CHARS + 900 and "cut" in long_text, len(long_text))
    (other / pr.RULES_FILE).unlink()
    (other / pr.RULES_FILE).write_bytes(b"a\x00b")
    check("a binary file is not read", pr.block(other) == "")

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
    section("the block carries it, and only with a project")
    # It was the one agent's context (`one_agent._context_text`), which went
    # with the app's model loop (MCP_ONLY.md); the block it put there is
    # `runtime._rules_block`, and over MCP `project` and `review` read the file.

    one_context = pipeline._rules_block
    pipeline.use_project(None)
    check("no project: no block", "PREFERENCES" not in one_context()
          and "ATHENA" not in one_context())

    write(project, pr.RULES_FILE, RULES + "Walls: 0.3 mm\n")
    write(project, pr.ANSWERS_FILE, "- What material? :: PLA\n")
    events = []
    pipeline.set_event_sink(events.append)
    pipeline.use_project(str(project))
    one = one_context()
    check("the one agent is given the block", "Bambu A1" in one
          and pr.HEADER in one)
    check("the remembered answers are in it", "What material?: PLA" in one)
    check("the line the pipeline would have dropped is in it", "Walls: 0.3 mm" in one)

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

# 21 checks of the dropped-line rule, the rulebook and the lead and stage prompts
# were deleted with them, and 10 added for the one agent (PIPELINE_REMOVAL.md).
raise SystemExit(report(min_checks=39))
