"""Which CAD a run builds in.

Two backends sit behind the same bridge protocol, the same state dict and the
same action catalog:

    fusion   Autodesk Fusion 360, through the add-in. The default until the
             kernel has passed a live run.
    kernel   Athena's own hidden kernel (`kernel/`, `kernel_client.py`).

`AI_CAD_BACKEND` chooses, and it is read at CALL time, not at import: a test
switches it for one case and a front end may switch it between runs. See
CAD_BACKEND.md.

`choose()` is that switch, and BOTH front ends go through it: the Mac app's
picker (by way of `gui_bridge.py`) and the terminal's `/cad`. The refusals
live here once, for the reason `tui.run_provider` exists: a rule written out
per front end is a rule the two will come to disagree about.

No model and no CAD, like `design_checks.py`.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

FUSION = "fusion"
KERNEL = "kernel"


def name() -> str:
    """`kernel` when asked for by name; anything else is `fusion`."""
    value = os.environ.get("AI_CAD_BACKEND", "").strip().lower()
    return KERNEL if value == KERNEL else FUSION


def is_kernel() -> bool:
    return name() == KERNEL


def label() -> str:
    """What to call the CAD in a message a person reads."""
    return "the CAD kernel" if is_kernel() else "Fusion"


# ── choosing ────────────────────────────────────────────────────────────────

#: What a person may type, or a front end may send, for each CAD. The first
#: word of each is the one the terminal shows.
WORDS: dict[str, tuple[str, ...]] = {
    KERNEL: ("athena", "kernel", "native", "own", "builtin", "built-in"),
    FUSION: ("fusion", "fusion360", "autodesk"),
}

#: What each CAD is called where a person chooses between them. `label()` is
#: for the middle of a sentence; this is for a menu.
TITLES: dict[str, str] = {
    KERNEL: "Athena's own CAD",
    FUSION: "Autodesk Fusion",
}


def resolve(word: object) -> str | None:
    """The backend *word* names, or None when it names neither."""
    wanted = str(word or "").strip().lower()
    for which, words in WORDS.items():
        if wanted in words:
            return which
    return None


def title(which: str | None = None) -> str:
    """What to call a CAD in a menu. The one in use when none is named."""
    return TITLES.get(which or name(), TITLES[FUSION])


def choices() -> list[dict]:
    """The rows of a CAD picker: id, title, and whether it is on this machine.

    Named here so the Mac app's menu, its Settings and the terminal's `/cad`
    call each CAD the same thing. Athena's own is listed FIRST and listed
    even when it is missing: a picker that hides it also hides that there is
    a choice. Fusion is always available as far as this can tell; whether
    its add-in is running is the run's own start-up check, not a probe here.
    """
    import kernel_client  # here, not at import: this module starts no CAD
    found = kernel_client.find_kernel() is not None
    return [{"id": which, "title": title(which),
             "available": found if which == KERNEL else True}
            for which in (KERNEL, FUSION)]


@dataclass(frozen=True)
class Choice:
    """What came of asking for a CAD.

    `backend` is the one in force AFTER the call, whether or not it changed,
    so a front end can redraw its picker from the answer alone. `changed` is
    separate from `ok` because asking for the CAD already in use is not a
    refusal and is not a switch either.
    """
    ok: bool
    backend: str
    message: str
    changed: bool = False


def choose(word: object, running: bool = False) -> Choice:
    """Build the next design in the CAD *word* names.

    Three refusals, and nothing is changed by any of them:

    * *running*. A run cannot move between CADs: the part it has half built
      is in one of them. And `ledger.row` stamps ONE configuration at the
      end, so the row would name a CAD half the run never used. The reason a
      model switch is refused mid-run.
    * a word that names neither CAD.
    * Athena's own CAD, on a machine that has none. Refused here with where
      to put one, rather than accepted and failed at the first build step.
      Fusion is not probed: whether its add-in is running is a question the
      run's own start-up check already answers, with a better message.
    """
    current = name()
    if running:
        return Choice(False, current, "Stop the run before switching the CAD.")
    which = resolve(word)
    if which is None:
        return Choice(False, current,
                      f"Unknown CAD {str(word or '').strip()!r}. "
                      f"Choose `{WORDS[KERNEL][0]}` or `{WORDS[FUSION][0]}`.")
    if which == current:
        return Choice(True, current, f"Already building in {title(current)}.")
    if which == KERNEL:
        import kernel_client  # here, not at import: this module starts no CAD
        if kernel_client.find_kernel() is None:
            return Choice(False, current, kernel_client.install_hint())
    os.environ["AI_CAD_BACKEND"] = which
    return Choice(True, which, f"Designs are now built in {title(which)}.",
                  changed=True)
