#!/bin/bash
# Installs Intuition CAD's Python dependencies so Claude Code can actually run the
# software (tests/run_tests.py, athena_mcp.py) rather than only reading
# it. CLAUDE.md's own words: "A fresh clone must pip install -r
# requirements.txt first" — this hook is what makes that true automatically,
# on a local checkout as well as a fresh remote container, so a session never
# opens onto the 24-module ModuleNotFoundError pile the runner otherwise
# reports.
set -euo pipefail

cd "${CLAUDE_PROJECT_DIR:-.}"

PYTHON_BIN="$(command -v python3 || command -v python || true)"
if [ -z "$PYTHON_BIN" ]; then
  echo "session-start: no python3/python on PATH — Intuition CAD needs Python 3.11+, skipping dependency install." >&2
  exit 0
fi

if [ ! -f requirements.txt ]; then
  echo "session-start: no requirements.txt found, skipping." >&2
  exit 0
fi

# requirements.txt pins python-dotenv/rich as required, and pillow, certifi,
# mujoco and coacd as optional enhancements the code already degrades without.
# Installing everything anyway is what lets the tests that need them run
# instead of skip.
"$PYTHON_BIN" -m pip install --disable-pip-version-check -q -r requirements.txt

"$PYTHON_BIN" - <<'PYEOF'
import importlib.util
missing = [m for m in ("dotenv", "rich") if importlib.util.find_spec(m) is None]
if missing:
    raise SystemExit(f"session-start: still missing required modules after install: {missing}")
print("session-start: Intuition CAD's required dependencies (python-dotenv, rich) are installed.")
for m in ("PIL",):
    if importlib.util.find_spec(m) is None:
        print(f"session-start: optional dependency {m!r} not installed — Intuition CAD degrades gracefully without it.")
PYEOF

# No API key is needed: Intuition CAD is an MCP server on the person's own
# Claude login and calls no model itself (MCP_ONLY.md).

# Every design is built in Intuition CAD's own CAD kernel (Fusion was removed on
# 2026-11-11). It is a headless FreeCAD 1.1 that Intuition CAD starts itself; the
# kernel test modules skip when none is installed.
if [ "${CLAUDE_CODE_REMOTE:-}" != "true" ]; then
  "$PYTHON_BIN" -c "import kernel_client as k; f = k.find_kernel(); print('session-start: CAD kernel found at ' + str(f) if f else 'session-start: no CAD kernel found — ' + k.install_hint())" 2>/dev/null || true
fi

echo "session-start: ready — run 'python3 tests/run_tests.py' (no key or CAD needed); 'python3 athena_mcp.py doctor' says whether the server can run, and 'python3 athena_mcp.py install' registers it with Claude Code."
