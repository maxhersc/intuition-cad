"""Has a reviewer already made this objection? — what lets a redesign loop end.

Every loop here that sends a design back is driven by a REVIEWER'S OBJECTIONS,
and until now nothing compared one round's objections with the last round's.
So a reviewer that raises a fresh complaint every pass keeps every loop running
to its cap, and each pass costs a planner or builder call at a measured
60-1000 s. `20261002_145745` is the record: six reviews, six rejections, eleven
different objections, none repeated — and one of them the opposite of an
earlier one.

A reviewer is asked to say everything in its FIRST verdict. A later verdict is
for checking that what it asked for was done, and the question this module
answers is the one that tells the two apart: is this objection one it already
made (the fix did not take, so it earns another round), or a new one (which a
reviewer that was given the whole plan the first time could have raised then)?

Pure functions over strings. No model and no Fusion, like `design_checks.py`.

THE MATCH IS DELIBERATELY GENEROUS. A paraphrase is not reliably detectable,
and the two ways of being wrong are not equal: calling a repeat "new" drops an
objection the planner never fixed, while calling a new objection "a repeat"
spends one more round, which is exactly what happened before this module
existed. So when unsure, the objection counts as a repeat. A MEASURED finding
never goes through here at all — those are the harness's own text, compared
by the callers by exact equality, and they earn a round whatever else is true.
"""

from __future__ import annotations

import re

#: Words that carry no objection. Kept short on purpose: every word struck off
#: is a way for two different objections to look alike.
_STOP = frozenset("""
    that this with from have there their they them than then into onto over
    under should would could must does doesn been being were what when where
    which while about also more most some such only very just still plan part
    step steps design
""".split())

#: Share of the SHORTER objection's content stems that the other contains, for
#: the two to read as one objection. Measured nowhere: the logged record has no
#: repeated objection to calibrate against, because nothing ever recorded one.
#: Containment rather than overlap-over-union on purpose — it covers a
#: paraphrase AND "the same objection with a clause added", and a union-based
#: test was tried alongside it and is never the one that decides: it implies
#: this one for every pair of sizes an objection can have, so it only ever
#: duplicated it.
CONTAINMENT = 0.6
#: A stem set smaller than this is too thin to match on, and falls back to
#: comparing the words exactly.
MIN_STEMS = 3


def _stems(text: object) -> frozenset[str]:
    out = set()
    for word in re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", str(text or "").lower()):
        has_digit = any(c.isdigit() for c in word)
        if word in _STOP or (len(word) < 4 and not has_digit):
            continue
        # Five letters is enough to merge flute/fluted/flutes and open/opening
        # without merging unrelated words; a number is kept whole.
        out.add(word if has_digit else word[:5])
    return frozenset(out)


def same_objection(a: object, b: object) -> bool:
    """Are these two issue texts the same objection?"""
    sa, sb = _stems(a), _stems(b)
    if len(sa) < MIN_STEMS or len(sb) < MIN_STEMS:
        return " ".join(str(a or "").lower().split()) == \
               " ".join(str(b or "").lower().split())
    return len(sa & sb) / min(len(sa), len(sb)) >= CONTAINMENT


def repeated(issues: list[str], earlier: list[str]) -> list[str]:
    """The issues that restate something already said."""
    return [i for i in issues if any(same_objection(i, e) for e in earlier)]


def fresh(issues: list[str], earlier: list[str]) -> list[str]:
    """The issues that say something not said before."""
    return [i for i in issues if not any(same_objection(i, e) for e in earlier)]


def recurring(issues: list[str], history: list[list[str]],
              rounds: int) -> list[str]:
    """Issues present in each of the last *rounds* earlier rounds.

    The test for an objection a rebuild cannot fix: one that survived the
    attempt to fix it and survived the next one as well. *history* is one
    list of issues per earlier round, oldest first. With fewer than *rounds*
    rounds on record nothing has recurred yet.
    """
    if rounds < 1 or len(history) < rounds:
        return []
    window = history[-rounds:]
    return [i for i in issues
            if all(any(same_objection(i, e) for e in past) for past in window)]
