"""The checkable terms of a brief, found without a model (research arm
`freecad-plus`, CAD_RESEARCH.md exp2).

Every run in exp1 said `done`; 32 of 44 parts failed requirements the brief
stated in so many words ("points straight out along +X", "a strap passes
through", "0.2–0.5 mm"). So the harness lists the brief's numbers and
directions and tells the agent which of them none of its requirements
mentions yet. It decides nothing: the agent chooses what to do about each.
"""

from __future__ import annotations

import re

_NUM = r"\d+(?:\.\d+)?"
_UNIT = r"(?:mm|cm³|cm3|°|deg|degrees?|g|N|-inch|\s?inch)"
#: "80 × 60 × 45 mm", "16 × 3 mm", "230 mm", "90°", "0.2–0.5 mm", "110 cm³"
_TERM = re.compile(
    rf"(?:{_NUM}\s*[×x]\s*)*{_NUM}(?:\s*[–-]\s*{_NUM})?\s*{_UNIT}", re.I)
_DIR = re.compile(r"[+-][XYZ]\b")
_WORDS = re.compile(r"\b(parallel|perpendicular|vertical|horizontal|coaxial|flat)\b", re.I)


def terms(brief: str) -> list[str]:
    """The brief's numbers with units, directions and geometric words, in order,
    each once."""
    seen, out = set(), []
    for m in list(_TERM.finditer(brief)) + list(_DIR.finditer(brief)) + list(_WORDS.finditer(brief)):
        t = " ".join(m.group(0).split())
        key = t.lower()
        if key not in seen:
            seen.add(key)
            out.append((m.start(), t))
    return [t for _, t in sorted(out)]


def _numbers(t: str) -> list[str]:
    return re.findall(_NUM, t)


def uncovered(brief: str, requirement_texts: list[str]) -> list[str]:
    """The brief's terms that no requirement mentions. A numeric term counts as
    mentioned when all its numbers appear in one requirement's text; a word or
    direction when it appears in one."""
    texts = [t.lower() for t in requirement_texts]
    left = []
    for term in terms(brief):
        nums = _numbers(term)
        if nums:
            hit = any(all(re.search(rf"(?<![\d.]){re.escape(n)}(?![\d])", t) for n in nums)
                      for t in texts)
        else:
            hit = any(term.lower() in t for t in texts)
        if not hit:
            left.append(term)
    return left


if __name__ == "__main__":
    import sys
    text = sys.stdin.read()
    print(terms(text))
