"""Which CAD a run builds in: Intuition CAD's own, and only that.

Intuition CAD builds every design in its own hidden kernel (`kernel/`,
`kernel_client.py`, CAD_BACKEND.md). Autodesk Fusion 360 was a second backend
behind the same bridge protocol until 2026-11-11, when it was removed
(CAD_BACKEND.md section 11): its add-in, templates and preflight are gone, and
a part reaches Fusion only as a STEP file.

Nothing it says changes the CAD: `name()` is always `kernel`, and the MCP
server sets `AI_CAD_BACKEND=kernel` itself. `choose()`, `choices()` and
`fusion_requested()` answered the two front ends (the terminal's `/cad`, the
Mac app's `backend` command); both went on 2026-12-08 (`MCP_ONLY.md`), and
only `tests/test_backend.py` calls them now.

No model and no CAD, like `design_checks.py`.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

KERNEL = "kernel"
#: Kept as a word so a request for it can be answered, never as a backend.
FUSION = "fusion"

#: When Fusion stopped being a backend, for the sentence that says so.
FUSION_REMOVED = "2026-11-11"

#: What a person may type, or a front end may send, for the CAD. The first
#: word is the one the terminal shows.
WORDS: dict[str, tuple[str, ...]] = {
    # The product's own name says its own CAD too; the rename to Intuition
    # CAD (426a3a9) changed the test and not this list.
    KERNEL: ("athena", "intuition", "intuition cad", "intuitioncad", "kernel",
             "native", "own", "builtin", "built-in"),
    FUSION: ("fusion", "fusion360", "autodesk"),
}

#: What the CAD is called in a menu. `label()` is for the middle of a sentence.
TITLES: dict[str, str] = {KERNEL: "Intuition CAD's own CAD"}

#: Said when anything asks for Fusion.
FUSION_GONE = (
    f"Fusion was removed as a CAD on {FUSION_REMOVED}: Intuition CAD builds every "
    f"design in its own CAD. A part reaches Fusion as a STEP file opened there; "
    f"the MCP server has no export tool yet (a benchmark run folder gets "
    f"part.step).")


def name() -> str:
    """Always `kernel`. See the module docstring."""
    return KERNEL


def is_kernel() -> bool:
    """Always True; kept so the callers that once asked still read plainly."""
    return True


def fusion_requested() -> bool:
    """Whether the environment still asks for Fusion (`AI_CAD_BACKEND=fusion`):
    a front end says `FUSION_GONE` once rather than ignoring it."""
    return resolve(os.environ.get("AI_CAD_BACKEND", "")) == FUSION


def label() -> str:
    """What to call the CAD in a message a person reads."""
    return "the CAD kernel"


def resolve(word: object) -> str | None:
    """The CAD *word* names (`kernel` or `fusion`), or None for neither."""
    wanted = str(word or "").strip().lower()
    for which, words in WORDS.items():
        if wanted in words:
            return which
    return None


def title(which: str | None = None) -> str:
    """What to call the CAD in a menu."""
    return TITLES[KERNEL]


def choices() -> list[dict]:
    """The rows of a CAD picker: one, Intuition CAD's own, and whether it is on this
    machine. Listed even when it is missing, so a front end can say so."""
    import kernel_client  # here, not at import: this module starts no CAD
    return [{"id": KERNEL, "title": title(KERNEL),
             "available": kernel_client.find_kernel() is not None}]


@dataclass(frozen=True)
class Choice:
    """What came of asking for a CAD. `backend` is always `kernel`."""
    ok: bool
    backend: str
    message: str
    changed: bool = False


def choose(word: object, running: bool = False) -> Choice:
    """Answer a request to build in the CAD *word* names.

    Intuition CAD's own is already in use; Fusion is refused with `FUSION_GONE`; a
    word naming neither is refused by name. Nothing is ever changed.
    """
    which = resolve(word)
    if which == FUSION:
        return Choice(False, KERNEL, FUSION_GONE)
    if which is None:
        return Choice(False, KERNEL,
                      f"Unknown CAD {str(word or '').strip()!r}. Intuition CAD builds "
                      f"in its own CAD (`{WORDS[KERNEL][0]}`).")
    if running:
        return Choice(True, KERNEL, f"Already building in {title()}.")
    import kernel_client  # here, not at import: this module starts no CAD
    if kernel_client.find_kernel() is None:
        return Choice(False, KERNEL, kernel_client.install_hint())
    return Choice(True, KERNEL, f"Already building in {title()}.")
