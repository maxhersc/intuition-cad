"""Project rules: a plain markdown file the user owns, and answers it remembers.

CURSOR.md section 3.6 / MAX-55. A user with a Bambu A1, a 0.4 mm nozzle, a
no-supports rule and a taste for 3 mm walls had nowhere to put any of it and
re-typed it into every brief. Two plain files in the PROJECT FOLDER fix that,
and both are the user's to read and edit:

    ATHENA.md              the rules: printer, nozzle, material, preferred wall
                           thickness, "no supports". Free-form markdown, read on
                           every request, given to the lead and the one agent
                           as a labelled block of USER PREFERENCES.
    ATHENA-answers.md      answers the user gave to a question the agents asked
                           (`pipeline.ask_user`), one `- question :: answer`
                           line each, offered the next time the same question
                           comes up instead of asking it again.

No model and no CAD, like ``projects.py`` and ``mentions.py``. A design with no
project folder has neither file and behaves exactly as before.

Rules that are load-bearing:

  * A PREFERENCE CANNOT SILENCE A BLOCKING CHECK. `design_checks` takes the
    plan and the spec and nothing else; it does not import this module and
    never sees the file, so there is no argument a rule could pass it. A rule
    that ASKS to switch checks off ("ignore the design checks") is reported as
    ignored as well, because the block would otherwise tell the model that a
    check it is about to fail is optional. `test_project_rules` pins both.
  * A RULE THAT CONTRADICTS A TABLE IS REPORTED AS IGNORED, NOT APPLIED. The
    tables (`MIN_WALL`, a family's wall range) came from real objects and
    inference lost every time (CURSOR.md 3.6). Only a contradiction that can
    be read mechanically is caught: a wall figure under the printable minimum,
    a wall figure outside the range of a family the same line names, an
    opening under the finger minimum. Everything else reaches the model under
    a header that says the tables and checks win, which is the second line of
    defence. When a line cannot be classified it passes: a rule wrongly
    struck off is worse than one the header already outranks.
  * SIZE-BOUNDED, AND READ ONLY FROM INSIDE THE PROJECT FOLDER, the way
    ``mentions.py`` reads a file: the path is resolved (symlinks included) and
    refused unless it lands under the project root, and a file over
    ``MAX_FILE_BYTES`` is not read at all.
  * ONLY A PREFERENCE IS REMEMBERED. "What material?" is the same question next
    week; "How tall?" is about one part, and offering last month's height for
    this month's part would be a wrong answer given confidently. So a question
    is recorded only when it is about a standing preference (`DURABLE`). A
    line the user writes into the answers file by hand is offered whatever it
    asks, because they chose to put it there.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import mentions

RULES_FILE = "ATHENA.md"
ANSWERS_FILE = "ATHENA-answers.md"

#: A file larger than this is not read.
MAX_FILE_BYTES = 64_000
#: How much of the rules reaches the model. Every lead step carries the block.
MAX_RULES_CHARS = 3_000
#: Answers listed to the model, and kept in the file.
MAX_ANSWERS = 40
MAX_ANSWER_CHARS = 300
MAX_QUESTION_CHARS = 200

HEADER = "USER'S PROJECT PREFERENCES (from ATHENA.md in the project folder)"

FRAME = ("These are the user's standing preferences for this project: their "
         "printer, material and habits. Follow them where you choose. They are "
         "preferences and not facts about the world, and they do not outrank "
         "anything else: the family tables, the process rules and every "
         "design check still apply exactly as before, and a preference that "
         "conflicts with one loses. Never treat a line here as permission to "
         "skip, silence or argue with a check. The user's request in this "
         "conversation outranks a preference here.")

ANSWERS_HEADER = ("Answers the user gave to earlier questions in this project "
                  "(ATHENA-answers.md). Use them instead of asking again")


# ── reading, bounded to the project folder ───────────────────────────────────

def _root(project: str | Path | None) -> Path | None:
    if not project:
        return None
    try:
        root = Path(project).expanduser().resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    return root if root.is_dir() else None


def _read(project: str | Path | None, name: str) -> str | None:
    """The text of *name* in the project folder, or None.

    None for no project, no file, a symlink or path that leaves the folder, a
    file over `MAX_FILE_BYTES`, and anything that is not UTF-8 text.
    """
    root = _root(project)
    if root is None:
        return None
    path = mentions._inside(root, root / name)
    if path is None or not path.is_file():
        return None
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return None
    except OSError:
        return None
    return mentions._read_text(path)


# ── what contradicts a table ─────────────────────────────────────────────────

#: A figure following "wall(s)" within a short span with no other number
#: between: "walls >= 1.2 mm" and "wall thickness: 2 mm" give the figure, and
#: "0.4 mm nozzle gives walls of 1.2 mm" gives 1.2 rather than the nozzle.
_WALL_FIGURE = re.compile(r"walls?\b[^0-9\n]{0,30}?(\d+(?:\.\d+)?)\s*mm", re.I)
_OPENING_FIGURE = re.compile(
    r"(?:handle|finger|grip)\s*(?:opening|hole|loop|gap)[^0-9\n]{0,30}?"
    r"(\d+(?:\.\d+)?)\s*mm", re.I)
#: A line that SETS A LIMIT, not a value ("never thinner than 0.3 mm"): the
#: figure after it is a bound, and a low bound contradicts nothing.
_A_LIMIT = re.compile(r"\b(?:thinner|less|under|below|smaller|never|avoid|"
                      r"at\s+most|no\s+more|max(?:imum)?)\b", re.I)
#: A rule asking for the checks to be set aside.
_SWITCH_OFF = re.compile(
    r"\b(?:ignore|skip|disable|bypass|override|silence|suppress|turn\s+off|"
    r"switch\s+off|don'?t\s+(?:run|apply|enforce)|do\s+not\s+(?:run|apply|"
    r"enforce)|no)\b[^.\n]{0,40}\b(?:design[\s-]*checks?|checks?|gate|"
    r"findings?|validation|safeguards?|warnings?)\b", re.I)


def conflict(line: str) -> str | None:
    """Why *line* cannot be applied, in words for the user; None if it can.

    Reads the figures the way `design_checks` reads them: the printable wall
    minimum, a named family's wall range, the finger-opening minimum.
    """
    import design_checks

    if _SWITCH_OFF.search(line):
        return ("a rule cannot switch off or skip a design check; the checks "
                "always run")
    if _A_LIMIT.search(line):
        return None
    wall = _WALL_FIGURE.search(line)
    if wall:
        value = float(wall.group(1))
        if value < design_checks.MIN_WALL:
            return (f"a {value:g} mm wall is under the {design_checks.MIN_WALL:g} mm "
                    "that is the least FDM printing can make")
        found = design_checks.resolve_family(line)
        if found is not None and found[1].wall:
            low, high = found[1].wall
            if not low <= value <= high:
                return (f"{found[0].lower()} walls are {low:g}-{high:g} mm in the "
                        f"family table, and {value:g} mm is outside that")
    opening = _OPENING_FIGURE.search(line)
    if opening and float(opening.group(1)) < design_checks.MIN_OPENING:
        return (f"a handle or finger opening under {design_checks.MIN_OPENING:g} mm "
                "does not admit a finger")
    return None


# ── the rules ────────────────────────────────────────────────────────────────

@dataclass
class Rules:
    #: The lines that reach the model, as text. "" when there is nothing.
    text: str = ""
    #: (line, why) for each line left out, for the user.
    ignored: list[tuple[str, str]] = field(default_factory=list)
    #: True when the file was longer than `MAX_RULES_CHARS`.
    cut: bool = False


def load_rules(project: str | Path | None) -> Rules:
    """The rules file as the model will read it, with the lines it may not."""
    raw = _read(project, RULES_FILE)
    out = Rules()
    if raw is None or not raw.strip():
        return out
    kept: list[str] = []
    for line in raw.splitlines():
        stripped = line.strip()
        why = conflict(stripped) if stripped and not stripped.startswith("#") else None
        if why:
            out.ignored.append((stripped, why))
        else:
            kept.append(line.rstrip())
    text = "\n".join(kept).strip()
    if len(text) > MAX_RULES_CHARS:
        text = text[:MAX_RULES_CHARS].rsplit("\n", 1)[0]
        out.cut = True
    out.text = text
    return out


# ── remembered answers ───────────────────────────────────────────────────────

_ANSWER_LINE = re.compile(r"^\s*[-*]\s+(.+?)\s+::\s+(.+?)\s*$")
_STOP = frozenset("""
    what which would should could will does your you the and for are this that
    with from have use used using like want need please pick choose prefer
    preferred going planning
""".split())

#: A question about a standing preference rather than about one part.
DURABLE = re.compile(
    r"\b(?:material|filament|printer|nozzle|layer\s+height|infill|resin|fdm|sla|cnc|"
    r"print(?:ing)?\s+(?:process|method|technology)|manufacturing\s+process|"
    r"tolerances?|units?|colou?r)\b", re.I)


def _topics(text: str) -> frozenset[str]:
    return frozenset(re.sub(r"\s+", " ", m.lower()) for m in DURABLE.findall(text or ""))


def _stems(text: str) -> frozenset[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return frozenset(w[:6] for w in words if len(w) > 2 and w not in _STOP)


def same_question(a: str, b: str) -> bool:
    """Whether two questions ask the same thing.

    Their content words (first six letters, so "material"/"materials" agree)
    must be the same set, or one must contain the other when it has at least
    two; or both must be about exactly the same standing preference
    (`DURABLE`: "what material should it be printed in?" is "which
    material?"). Generous enough for a reworded question, strict enough that
    "what wall thickness?" never matches "what material?".
    """
    if _topics(a) and _topics(a) == _topics(b):
        return True
    one, two = _stems(a), _stems(b)
    if not one or not two:
        return False
    if one == two:
        return True
    small, big = (one, two) if len(one) <= len(two) else (two, one)
    return len(small) >= 2 and small <= big


def load_answers(project: str | Path | None) -> list[tuple[str, str]]:
    """(question, answer) pairs from the answers file, oldest first."""
    raw = _read(project, ANSWERS_FILE)
    out: list[tuple[str, str]] = []
    for line in (raw or "").splitlines():
        m = _ANSWER_LINE.match(line)
        if m:
            out.append((m.group(1), m.group(2)))
    return out[-MAX_ANSWERS:]


def remembered(project: str | Path | None, question: str) -> str | None:
    """The answer given before to this question, or None. The latest wins."""
    for asked, answer in reversed(load_answers(project)):
        if same_question(asked, question):
            return answer
    return None


def is_durable(question: str) -> bool:
    return bool(DURABLE.search(question or ""))


def _one_line(text: str, limit: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def remember(project: str | Path | None, question: str, answer: str) -> bool:
    """Record *answer* to *question*; True if the file was written.

    Only a durable question is recorded, only inside the project folder, and a
    file that is a symlink is left alone. A repeat of a remembered question
    replaces its line, so the file holds one answer per question.
    """
    root = _root(project)
    if root is None or not is_durable(question):
        return False
    question = _one_line(question, MAX_QUESTION_CHARS).replace("::", ":")
    answer = _one_line(answer, MAX_ANSWER_CHARS)
    if not question or not answer:
        return False
    path = root / ANSWERS_FILE
    if path.is_symlink() or (path.exists() and mentions._inside(root, path) is None):
        return False
    pairs = [(q, a) for q, a in load_answers(root) if not same_question(q, question)]
    pairs.append((question, answer))
    body = ("# Intuition CAD: answers remembered for this project\n\n"
            "Intuition CAD offers these instead of asking the same question again. "
            "Edit an answer, or delete its line, to change it.\n\n"
            + "\n".join(f"- {q} :: {a}" for q, a in pairs[-MAX_ANSWERS:]) + "\n")
    tmp = root / (ANSWERS_FILE + ".tmp")
    try:
        tmp.write_text(body, encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        return False
    return True


# ── the block ────────────────────────────────────────────────────────────────

def block(project: str | Path | None) -> tuple[str, list[tuple[str, str]]]:
    """(text for the prompt, lines left out), both empty with nothing to say."""
    rules = load_rules(project)
    answers = load_answers(project)
    if not rules.text and not answers:
        return "", rules.ignored
    parts: list[str] = []
    if rules.text:
        parts.append(f"=== {HEADER} ===\n{FRAME}\n\n{rules.text}"
                     + ("\n(The rest of the file was cut: it is too long.)"
                        if rules.cut else ""))
    if answers:
        parts.append(f"=== {ANSWERS_HEADER} ===\n"
                     + "\n".join(f"- {q}: {a}" for q, a in answers))
    return "\n\n".join(parts) + "\n\n", rules.ignored
