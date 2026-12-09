"""Intuition CAD as an installed package (PACKAGING.md).

The product's code is the flat modules of the repository (`athena_mcp.py`,
`llm.py`, ...), the kernel's code (`kernel/`), the parts library (`parts/`)
and `agents/`. The wheel carries that tree unchanged as package data in
`intuition_cad/app/`, and `cli.main` puts it on `sys.path`, so no module
changes its imports and none lands in site-packages under a generic name
(`session`, `paths`, `llm`). Run from a checkout, the checkout itself is
the tree.
"""
from pathlib import Path

__version__ = "0.3.0.dev0"

#: The tree inside an installed wheel.
APP = Path(__file__).resolve().parent / "app"


def source_root() -> Path:
    """The folder holding `athena_mcp.py`: the wheel's `app/`, else the
    checkout this package sits in."""
    if (APP / "athena_mcp.py").is_file():
        return APP
    return Path(__file__).resolve().parent.parent
