"""Raise the plugins (`plugin/` and `antigravity-plugin/`) to a release that is on PyPI.

It runs AFTER a release is published: `uv lock` needs the package to exist.
    python3 tools/plugin_bump.py 0.8.7
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugin"
ANTIGRAVITY = ROOT / "antigravity-plugin"


def bump(version: str, root: Path = ROOT) -> None:
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise SystemExit(f"not a version: {version}")
    for name, pattern in (
            ("plugin/pyproject.toml", r'(^version = "|intuition-cad==)\d+\.\d+\.\d+'),
            ("plugin/.claude-plugin/plugin.json", r'("version": ")\d+\.\d+\.\d+'),
            ("antigravity-plugin/plugin.json", r'("version": ")\d+\.\d+\.\d+'),
            ("antigravity-plugin/mcp_config.json", r'(intuition-cad@)\d+\.\d+\.\d+')):
        path = root / name
        text, n = re.subn(pattern, rf"\g<1>{version}", path.read_text(), flags=re.M)
        if not n:
            raise SystemExit(f"no version found in {path}")
        path.write_text(text)


if __name__ == "__main__":
    bump(sys.argv[1])
    subprocess.run(["uv", "lock", "--project", str(PLUGIN), "--no-config",
                    "--refresh-package", "intuition-cad"], check=True)
