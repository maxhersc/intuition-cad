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

# .env is gitignored (it holds NVIDIA_API_KEY) so it never exists on a fresh
# checkout, local or remote. .env.example is written to be copied verbatim
# ("Copy to .env and fill in your free key") — scaffold it once so the only
# thing left to do is paste in a real key, never overwriting one that's
# already there.
if [ ! -f .env ] && [ -f .env.example ]; then
  cp .env.example .env
  echo "session-start: created .env from .env.example — add your NVIDIA_API_KEY to it (free key: https://build.nvidia.com)."
fi

if [ -f .env ] && grep -qE '^NVIDIA_API_KEY=nvapi-your-key-here\s*$' .env; then
  echo "session-start: NVIDIA_API_KEY in .env is still the placeholder — python3 pipeline.py will run but can't call any model until a real key is set."
elif [ -n "${NVIDIA_API_KEY:-}${NVIDIA_API_TOKEN:-}" ] || { [ -f .env ] && grep -qE '^(NVIDIA_API_KEY|NVIDIA_API_TOKEN)=nvapi-' .env; }; then
  echo "session-start: NVIDIA_API_KEY is configured."
else
  echo "session-start: no NVIDIA_API_KEY found (env var or .env) — add one before running python3 pipeline.py for real."
fi

# run_pipeline() calls ensure_fusion_ready() before anything else (even before
# the planner's first call), so the real pipeline needs Fusion 360 open with
# the Nurbs Action Runner add-in running — this is a real desktop app with a
# GUI and a license, which cannot exist in a cloud sandbox at all. Only check
# for it locally, where it's actually possible to have it.
if [ "${CLAUDE_CODE_REMOTE:-}" != "true" ]; then
  if [ -f fusion_response.json ]; then
    echo "session-start: fusion_response.json exists — the Fusion add-in has run in this checkout before."
  else
    echo "session-start: fusion_response.json not found yet — the Fusion add-in has never responded here."
  fi
  if [ -f install_action_runner_addin.py ]; then
    "$PYTHON_BIN" install_action_runner_addin.py --dry-run 2>&1 | sed 's/^/session-start: [fusion add-in] /'
  fi
fi

echo "session-start: ready — run 'python3 tests/run_tests.py' or 'python3 pipeline.py --demo' with no key or Fusion needed. 'python3 pipeline.py' for a real design run additionally needs a real NVIDIA_API_KEY in .env and Fusion 360 open locally with the add-in running (see the [fusion add-in] lines above)."
