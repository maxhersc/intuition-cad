"""Which CAD a run builds in.

Two backends sit behind the same bridge protocol, the same state dict and the
same action catalog:

    fusion   Autodesk Fusion 360, through the add-in. The default until the
             kernel has passed a live run.
    kernel   Athena's own hidden kernel (`kernel/`, `kernel_client.py`).

`AI_CAD_BACKEND` chooses, and it is read at CALL time, not at import: a test
switches it for one case and a front end may switch it between runs. See
CAD_BACKEND.md.

No model and no CAD, like `design_checks.py`.
"""
from __future__ import annotations

import os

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
