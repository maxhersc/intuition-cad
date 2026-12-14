"""The wheel's build hook (PACKAGING.md section 3): carry the product's tree
into `intuition_cad/app/` unchanged, and mark it INSTALLED so `paths.py`
sends what it writes to the support folder, never into the environment.

What goes in: every top-level module whose name is an importable identifier,
`kernel/`, `parts/`, `agents/` and `viewer/` (the `view` tool's page and its
vendored three.js). What stays out: everything else (tests,
benchmark, research, docs, tools, the design notes), bytecode, and files
whose names cannot be imported (`one_agent 2.py`, a Finder copy).
"""
import re
import tempfile
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

MODULE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\.py$")
#: Top-level files that are the build's own, not the product's.
NOT_PRODUCT = {"hatch_build.py", "setup.py", "conftest.py"}
FOLDERS = ("kernel", "parts", "agents", "viewer")
SKIP_PARTS = {"__pycache__", ".DS_Store"}


def product_files(root: Path):
    """(source, path inside app/) for every file the wheel carries."""
    for path in sorted(root.iterdir()):
        if path.is_file() and MODULE.match(path.name) and path.name not in NOT_PRODUCT:
            yield path, path.name
    for folder in FOLDERS:
        for path in sorted((root / folder).rglob("*")):
            rel = path.relative_to(root)
            if (path.is_file() and not SKIP_PARTS.intersection(rel.parts)
                    and path.suffix != ".pyc" and " " not in path.name):
                yield path, rel.as_posix()


class CustomBuildHook(BuildHookInterface):
    def initialize(self, version, build_data):
        if self.target_name != "wheel":
            return
        root = Path(self.root)
        include = build_data.setdefault("force_include", {})
        for src, rel in product_files(root):
            include[str(src)] = f"intuition_cad/app/{rel}"
        marker = Path(tempfile.mkdtemp(prefix="intuition-cad-build-")) / "INSTALLED"
        marker.write_text("This tree was installed from a wheel (PACKAGING.md).\n",
                          encoding="utf-8")
        include[str(marker)] = "intuition_cad/app/INSTALLED"
