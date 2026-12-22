"""Project rules: a plain markdown file the user owns, and answers it remembers.

CURSOR.md section 3.6 / MAX-55. A user with a Bambu A1, a 0.4 mm nozzle, a
no-supports rule and a taste for 3 mm walls had nowhere to put any of it and
re-typed it into every brief. Two plain files in the PROJECT FOLDER fix that,
and both are the user's to read and edit:

    ATHENA.md              the rules: printer, nozzle, material, preferred wall
                           thickness, "no supports". Free-form markdown, read on
                           every request, and shown to the client by `project`
                           and the review packet as a labelled block of USER
                           PREFERENCES (the lead and the app's agent, which it
                           was first given to, are gone).
    ATHENA-answers.md      answers the user gave to a question the agent asked
                           (`runtime.ask_user`; over MCP the client asks instead), one `- question :: answer`
                           line each, offered the next time the same question
                           comes up instead of asking it again.

No model and no CAD, like ``projects.py``. A design with no
project folder has neither file and behaves exactly as before.

Rules that are load-bearing:

  * EVERY LINE REACHES THE MODEL, as the person wrote it. Until the ten-agent
    pipeline was removed (PIPELINE_REMOVAL.md) a line that contradicted one of
    its family tables (a wall under `design_checks.MIN_WALL`, say) was left out
    and reported; that was the harness overruling the person with a rule
    written for the pipeline, and the one agent reads the file as the person's
    preference. A line cannot reach the harness's own checks either way: the
    acceptance list (`acceptance.py`) and the `held` gate never read this file.
  * SIZE-BOUNDED, AND READ ONLY FROM INSIDE THE PROJECT FOLDER, the way
    the Mac app's ``mentions.py`` did: the path is resolved (symlinks included) and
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

import re
from dataclasses import dataclass
from pathlib import Path

import portable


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
         "printer, material and habits, in their own words. Follow them where "
         "you choose. They are preferences and not facts about the world: a "
         "number here is not a measurement of a real part, and the acceptance "
         "list and the measurements still decide whether the part is done. "
         "The user's request in this conversation outranks a preference here.")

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


def _inside(root: Path, candidate: Path) -> Path | None:
    """*candidate* resolved, if it is *root* or under it; otherwise None.

    (Moved here from `mentions.py`, which went with the Mac app, MCP_ONLY.md.)
    """
    try:
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(root)
    except (OSError, ValueError, RuntimeError):
        return None
    return resolved


def _read_text(path: Path) -> str | None:
    """The file's text, or None when it is too big, binary or unreadable."""
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in data[:4096]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _read(project: str | Path | None, name: str) -> str | None:
    """The text of *name* in the project folder, or None.

    None for no project, no file, a symlink or path that leaves the folder, a
    file over `MAX_FILE_BYTES`, and anything that is not UTF-8 text.
    """
    root = _root(project)
    if root is None:
        return None
    path = _inside(root, root / name)
    if path is None or not path.is_file():
        return None
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return None
    except OSError:
        return None
    return _read_text(path)


# ── the rules ────────────────────────────────────────────────────────────────

@dataclass
class Rules:
    #: The file's lines as the model reads them. "" when there is nothing.
    text: str = ""
    #: True when the file was longer than `MAX_RULES_CHARS`.
    cut: bool = False


def load_rules(project: str | Path | None) -> Rules:
    """The rules file as the model will read it: every line, bounded in size."""
    raw = _read(project, RULES_FILE)
    out = Rules()
    if raw is None or not raw.strip():
        return out
    text = "\n".join(line.rstrip() for line in raw.splitlines()).strip()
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
    if path.is_symlink() or (path.exists() and _inside(root, path) is None):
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
        portable.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        return False
    return True


# ── the block ────────────────────────────────────────────────────────────────

def block(project: str | Path | None) -> str:
    """The text for the prompt; "" with nothing to say."""
    rules = load_rules(project)
    answers = load_answers(project)
    if not rules.text and not answers:
        return ""
    parts: list[str] = []
    if rules.text:
        parts.append(f"=== {HEADER} ===\n{FRAME}\n\n{rules.text}"
                     + ("\n(The rest of the file was cut: it is too long.)"
                        if rules.cut else ""))
    if answers:
        parts.append(f"=== {ANSWERS_HEADER} ===\n"
                     + "\n".join(f"- {q}: {a}" for q, a in answers))
    return "\n\n".join(parts) + "\n\n"
