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

__version__ = "0.6.25"

#: The package on PyPI, where every version is installed from since
#: 2026-12-16 (the GitHub release repository was folded into the source one,
#: `maxhersc/intuition-cad`, which also carries each release's wheel).
PACKAGE = "intuition-cad"


def wheel_name(version: str = __version__) -> str:
    return f"intuition_cad-{version}-py3-none-any.whl"


def pinned(version: str = __version__) -> str:
    """The requirement that installs exactly `version` from PyPI."""
    return f"{PACKAGE}=={version}"

#: The tree inside an installed wheel.
APP = Path(__file__).resolve().parent / "app"


def source_root() -> Path:
    """The folder holding `athena_mcp.py`: the wheel's `app/`, else the
    checkout this package sits in."""
    if (APP / "athena_mcp.py").is_file():
        return APP
    return Path(__file__).resolve().parent.parent


def command(sub: str, version: str | None = None) -> str:
    """The shell command that runs `intuition-cad <sub>` from PyPI: the
    latest version, or exactly `version` when one is given."""
    return f"uvx {PACKAGE}@{version} {sub}" if version else f"uvx {PACKAGE} {sub}"
