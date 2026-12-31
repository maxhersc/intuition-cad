"""Raise the Claude plugin (`plugin/`) to a release that is on PyPI.

It runs AFTER a release is published: `uv lock` needs the package to exist.
    python3 tools/plugin_bump.py 0.8.7
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent / "plugin"


def bump(version: str, folder: Path = PLUGIN) -> None:
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise SystemExit(f"not a version: {version}")
    for name, pattern in (("pyproject.toml", r'(^version = "|intuition-cad==)\d+\.\d+\.\d+'),
                          (".claude-plugin/plugin.json", r'("version": ")\d+\.\d+\.\d+')):
        path = folder / name
        text, n = re.subn(pattern, rf"\g<1>{version}", path.read_text(), flags=re.M)
        if not n:
            raise SystemExit(f"no version found in {path}")
        path.write_text(text)


if __name__ == "__main__":
    bump(sys.argv[1])
    subprocess.run(["uv", "lock", "--project", str(PLUGIN), "--no-config",
                    "--refresh-package", "intuition-cad"], check=True)
