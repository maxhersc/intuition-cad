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

__version__ = "0.4.0"

#: Where a version's wheel is published: an asset of a GitHub release of the
#: public `maxhersc/intuition-cad` repository (no PyPI yet, the owner's choice
#: of 2026-12-09). `uvx --from <url>` installs from it.
RELEASES = "https://github.com/maxhersc/intuition-cad/releases/download"


def wheel_name(version: str = __version__) -> str:
    return f"intuition_cad-{version}-py3-none-any.whl"


def wheel_url(version: str = __version__) -> str:
    """The wheel of `version` as a release asset (tag `v<version>`)."""
    return f"{RELEASES}/v{version}/{wheel_name(version)}"

#: The tree inside an installed wheel.
APP = Path(__file__).resolve().parent / "app"


def source_root() -> Path:
    """The folder holding `athena_mcp.py`: the wheel's `app/`, else the
    checkout this package sits in."""
    if (APP / "athena_mcp.py").is_file():
        return APP
    return Path(__file__).resolve().parent.parent


def command(sub: str, version: str = __version__) -> str:
    """The shell command that runs `intuition-cad <sub>` from this version's
    release wheel. With no PyPI package, a bare `uvx intuition-cad` finds
    nothing, so every command a person is told carries `--from <url>`."""
    return f"uvx --from {wheel_url(version)} intuition-cad {sub}"
