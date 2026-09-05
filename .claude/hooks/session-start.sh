#!/bin/bash
# Installs Athena's Python dependencies so Claude Code can actually run the
# software (tests/run_tests.py, pipeline.py --demo) rather than only reading
# it. CLAUDE.md's own words: "A fresh clone must pip install -r
# requirements.txt first" — this hook is what makes that true automatically,
# on a local checkout as well as a fresh remote container, so a session never
# opens onto the 24-module ModuleNotFoundError pile the runner otherwise
# reports.
set -euo pipefail

cd "${CLAUDE_PROJECT_DIR:-.}"

PYTHON_BIN="$(command -v python3 || command -v python || true)"
if [ -z "$PYTHON_BIN" ]; then
  echo "session-start: no python3/python on PATH — Athena needs Python 3.11+, skipping dependency install." >&2
  exit 0
fi

if [ ! -f requirements.txt ]; then
  echo "session-start: no requirements.txt found, skipping." >&2
  exit 0
fi

# requirements.txt pins openai/python-dotenv/rich as required, and
# prompt_toolkit/pillow as optional enhancements the code already degrades
# without (per CLAUDE.md: tui.py's pinned input box, llm.py's review sheet).
# Installing everything anyway is what lets --demo run with the real TUI and
# lets test_review_sheet / test_tui_shell run instead of skip.
"$PYTHON_BIN" -m pip install --disable-pip-version-check -q -r requirements.txt

"$PYTHON_BIN" - <<'PYEOF'
import importlib.util
missing = [m for m in ("openai", "dotenv", "rich") if importlib.util.find_spec(m) is None]
if missing:
    raise SystemExit(f"session-start: still missing required modules after install: {missing}")
print("session-start: Athena's required dependencies (openai, python-dotenv, rich) are installed.")
for m in ("prompt_toolkit", "PIL"):
    if importlib.util.find_spec(m) is None:
        print(f"session-start: optional dependency {m!r} not installed — Athena degrades gracefully without it.")
PYEOF

echo "session-start: ready — run 'python3 tests/run_tests.py' or 'python3 pipeline.py --demo' to exercise Athena (no Fusion or NVIDIA_API_KEY needed for either)."
