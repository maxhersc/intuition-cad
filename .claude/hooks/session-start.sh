#!/bin/bash
# Installs Intuition CAD's Python dependencies so Claude Code can actually run the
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
  echo "session-start: no python3/python on PATH — Intuition CAD needs Python 3.11+, skipping dependency install." >&2
  exit 0
fi

if [ ! -f requirements.txt ]; then
  echo "session-start: no requirements.txt found, skipping." >&2
  exit 0
fi

# requirements.txt pins anthropic/openai/python-dotenv/rich as required, and
# prompt_toolkit/pillow as optional enhancements the code already degrades
# without (per CLAUDE.md: tui.py's pinned input box, llm.py's review sheet).
# Installing everything anyway is what lets --demo run with the real TUI and
# lets test_review_sheet / test_tui_shell run instead of skip.
"$PYTHON_BIN" -m pip install --disable-pip-version-check -q -r requirements.txt

"$PYTHON_BIN" - <<'PYEOF'
import importlib.util
missing = [m for m in ("anthropic", "openai", "dotenv", "rich") if importlib.util.find_spec(m) is None]
if missing:
    raise SystemExit(f"session-start: still missing required modules after install: {missing}")
print("session-start: Intuition CAD's required dependencies (anthropic, openai, python-dotenv, rich) are installed.")
for m in ("prompt_toolkit", "PIL"):
    if importlib.util.find_spec(m) is None:
        print(f"session-start: optional dependency {m!r} not installed — Intuition CAD degrades gracefully without it.")
PYEOF

# .env is gitignored (it holds ANTHROPIC_API_KEY) so it never exists on a
# fresh checkout, local or remote. .env.example is written to be copied
# verbatim — scaffold it once so the only thing left to do is paste in a real
# key, never overwriting one that's already there.
if [ ! -f .env ] && [ -f .env.example ]; then
  cp .env.example .env
  echo "session-start: created .env from .env.example — add your ANTHROPIC_API_KEY to it (https://console.anthropic.com)."
fi

if [ -f .env ] && grep -qE '^ANTHROPIC_API_KEY=sk-ant-your-key-here\s*$' .env; then
  echo "session-start: ANTHROPIC_API_KEY in .env is still the placeholder — python3 pipeline.py will run but can't call any model until a real key is set."
elif [ -n "${ANTHROPIC_API_KEY:-}" ] || { [ -f .env ] && grep -qE '^ANTHROPIC_API_KEY=sk-ant-' .env; }; then
  echo "session-start: ANTHROPIC_API_KEY is configured."
else
  echo "session-start: no ANTHROPIC_API_KEY found (env var or .env) — add one before running python3 pipeline.py for real."
fi

# Every design is built in Intuition CAD's own CAD kernel (Fusion was removed on
# 2026-11-11). It is a headless FreeCAD 1.1 that Intuition CAD starts itself; the
# kernel test modules skip when none is installed.
if [ "${CLAUDE_CODE_REMOTE:-}" != "true" ]; then
  "$PYTHON_BIN" -c "import kernel_client as k; f = k.find_kernel(); print('session-start: CAD kernel found at ' + str(f) if f else 'session-start: no CAD kernel found — ' + k.install_hint())" 2>/dev/null || true
fi

echo "session-start: ready — run 'python3 tests/run_tests.py' or 'python3 pipeline.py --demo' with no key or CAD needed. 'python3 pipeline.py' for a real design run additionally needs a real ANTHROPIC_API_KEY in .env and the CAD kernel."
