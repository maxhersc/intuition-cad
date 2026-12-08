#!/usr/bin/env bash
# Intuition CAD on Linux: the CAD kernel, the FEM tools and the harness Python,
# installed where the code finds them with no variable set (docs/LINUX.md).
#
# This is what a Claude Code cloud environment's setup script calls. It is
# idempotent and asks nothing: a second run checks each piece, says it is
# there, and changes nothing. It prints each program's version and path.
#
#   ~/.local/share/Athena/kernel   a conda-forge environment (micromamba):
#                                  FreeCAD 1.1 (`bin/freecadcmd`, found by
#                                  kernel_client.find_kernel), numpy, scipy,
#                                  shapely in its Python, and gmsh 4.x and
#                                  CalculiX `ccx` 2.2x in the same `bin/`,
#                                  where fem.find_tool looks beside the kernel.
#                                  gmsh and ccx are GPL and are only ever run
#                                  as separate programs, never imported.
#   ~/.local/share/Athena/venv     Python 3.14 (uv) with requirements.txt,
#                                  mujoco, coacd and ruff: the harness Python,
#                                  which also runs the dynamics engine
#                                  (kernel_client sets ATHENA_ENGINE_PYTHON to it).
#   ~/athena-bench/_venvs/b123d    build123d on Python 3.13, for the research
#                                  arm b123d-python (research_arms.B123D_PYTHON).
#   ~/.local/bin/python3, micromamba
#                                  `python3` is a wrapper that runs the
#                                  venv's Python, so
#                                  `python3 tests/run_tests.py` uses it.
#                                  ~/.local/bin comes before /usr/local/bin
#                                  on the cloud image's PATH. Set
#                                  ATHENA_NO_PYTHON_WRAPPER=1 to leave python3 alone.
#
# Measured on a cloud container (Ubuntu 24.04, 4 cores), 2026-12-08: about
# 35 s for the kernel environment, 4 s for Python 3.14, 15 s for the venv;
# 57 s in all with build123d; a second run about 7 s.
#
# Usage: bash tools/cloud_setup.sh        (from anywhere; finds the checkout
#                                          beside this file for requirements.txt)
set -euo pipefail

START=$(date +%s)
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ATHENA="${ATHENA_LINUX_HOME:-$HOME/.local/share/Athena}"
KERNEL="$ATHENA/kernel"
VENV="$ATHENA/venv"
BIN="$HOME/.local/bin"
MAMBA_ROOT="${MAMBA_ROOT_PREFIX:-$HOME/.local/share/mamba}"
# What the kernel environment holds. FreeCAD 1.1 is what CAD_BACKEND.md was
# measured on; gmsh 4.x and ccx 2.2x are what the FEM tests were measured with.
KERNEL_SPECS=("freecad=1.1" "gmsh>=4,<5" "calculix>=2.20,<2.30" numpy scipy shapely)

say() { printf 'cloud_setup: %s\n' "$*"; }
mkdir -p "$BIN" "$ATHENA"

if [ "$(uname -s)" != "Linux" ] || [ "$(uname -m)" != "x86_64" ]; then
  say "this script installs the linux-64 builds; this machine is $(uname -s) $(uname -m)."
  say "On macOS the kernel is FreeCAD.app (CAD_BACKEND.md); nothing was changed."
  exit 1
fi

# ── micromamba ────────────────────────────────────────────────────────────
MAMBA="$(command -v micromamba || true)"
if [ -z "$MAMBA" ] && [ -x "$BIN/micromamba" ]; then MAMBA="$BIN/micromamba"; fi
if [ -z "$MAMBA" ]; then
  say "fetching micromamba"
  tmp="$(mktemp -d)"
  # micro.mamba.pm is refused by the cloud proxy; GitHub's release download is not.
  if curl -fsSL --retry 4 --retry-delay 3 -o "$tmp/micromamba" \
       https://github.com/mamba-org/micromamba-releases/releases/latest/download/micromamba-linux-64 \
     || curl -fsSL --retry 4 https://micro.mamba.pm/api/micromamba/linux-64/latest \
          | tar -xj -C "$tmp" --strip-components=1 bin/micromamba; then
    install -m 0755 "$tmp/micromamba" "$BIN/micromamba"
  fi
  rm -rf "$tmp"
  MAMBA="$BIN/micromamba"
  [ -x "$MAMBA" ] || { say "could not fetch micromamba; nothing else was installed."; exit 1; }
fi

# ── the kernel environment ────────────────────────────────────────────────
kernel_ok() {
  [ -x "$KERNEL/bin/freecadcmd" ] && [ -x "$KERNEL/bin/gmsh" ] && [ -x "$KERNEL/bin/ccx" ] \
    && "$KERNEL/bin/freecadcmd" -c "import FreeCAD, Part, numpy, scipy, shapely; assert FreeCAD.Version()[:2] == ['1', '1']" >/dev/null 2>&1
}
if kernel_ok; then
  say "kernel environment already complete at $KERNEL"
else
  say "installing FreeCAD 1.1, gmsh, CalculiX, numpy, scipy, shapely from conda-forge into $KERNEL"
  verb=create; [ -d "$KERNEL/conda-meta" ] && verb=install
  for attempt in 1 2 3; do
    if "$MAMBA" "$verb" -y -q -r "$MAMBA_ROOT" -p "$KERNEL" -c conda-forge \
         --strict-channel-priority "${KERNEL_SPECS[@]}"; then break; fi
    [ "$attempt" = 3 ] && { say "micromamba failed three times; see above."; exit 1; }
    say "micromamba failed (attempt $attempt); trying again"; sleep $((attempt * 5))
  done
  kernel_ok || { say "the kernel environment is installed but does not import FreeCAD 1.1 with numpy, scipy and shapely."; exit 1; }
fi

# ── Python 3.14 and the harness venv ──────────────────────────────────────
UV="$(command -v uv || true)"
if [ -z "$UV" ]; then
  say "no uv on PATH; installing it with pip"
  python3 -m pip install -q --user uv
  UV="$BIN/uv"
fi
if [ ! -x "$VENV/bin/python" ] || ! "$VENV/bin/python" -c 'import sys; assert sys.version_info[:2] == (3, 14)' 2>/dev/null; then
  say "installing Python 3.14 and the venv at $VENV"
  "$UV" python install 3.14
  rm -rf "$VENV"
  # The managed interpreter's own path, never the ~/.local/bin/python3.14 shim.
  "$UV" venv -q -p "$("$UV" python find --managed-python 3.14)" "$VENV"
fi
deps_ok() {
  "$VENV/bin/python" - <<'PY' 2>/dev/null
import importlib.util as u
need = ("anthropic", "openai", "dotenv", "rich", "prompt_toolkit", "PIL", "certifi",
        "mujoco", "coacd", "ruff")
raise SystemExit(0 if all(u.find_spec(m) for m in need) else 1)
PY
}
if deps_ok; then
  say "harness packages already installed"
else
  say "installing requirements.txt, mujoco, coacd and ruff into the venv"
  VIRTUAL_ENV="$VENV" "$UV" pip install -q -r "$HERE/requirements.txt" mujoco coacd ruff
fi

# ── build123d, for the research arm b123d-python ──────────────────────────
# research_arms.B123D_PYTHON runs a build123d program in a Python of its own
# (never beside FreeCAD's OpenCascade): ~/athena-bench/_venvs/b123d unless
# ATHENA_BD_PYTHON names one. Without it test_kernel_research_arms SKIPS that
# section. Python 3.13: build123d's OpenCascade wheels (cadquery-ocp) are what
# decide the version, and 3.13 is the one that installed here.
BD="$HOME/athena-bench/_venvs/b123d"
if [ -z "${ATHENA_BD_PYTHON:-}" ]; then
  if "$BD/bin/python" -c 'import build123d' 2>/dev/null; then
    say "build123d already installed at $BD"
  else
    say "installing build123d (Python 3.13) at $BD"
    "$UV" python install 3.13
    rm -rf "$BD"
    "$UV" venv -q -p "$("$UV" python find --managed-python 3.13)" "$BD"
    VIRTUAL_ENV="$BD" "$UV" pip install -q build123d
  fi
fi

# ── python3 means the venv's Python ───────────────────────────────────────
# Only `python3`: uv owns ~/.local/bin/python3.14 (a symlink INTO its managed
# interpreter, which the venv also points at), and writing a wrapper through
# that link would overwrite the interpreter itself. A link or file already at
# python3 is removed first, never written through.
if [ "${ATHENA_NO_PYTHON_WRAPPER:-}" != "1" ]; then
  want=$(printf '#!/bin/sh\n# written by Intuition CAD tools/cloud_setup.sh\nexec "%s" "$@"' "$VENV/bin/python")
  if [ -L "$BIN/python3" ] || [ ! -f "$BIN/python3" ] || [ "$(cat "$BIN/python3")" != "$want" ]; then
    rm -f "$BIN/python3"
    printf '%s\n' "$want" > "$BIN/python3"
    chmod 0755 "$BIN/python3"
  fi
fi

# ── what is here ──────────────────────────────────────────────────────────
say "─────────────────────────────────────────────────────────────"
say "micromamba   $("$MAMBA" --version)  $MAMBA"
say "freecadcmd   $("$KERNEL/bin/freecadcmd" -c 'import FreeCAD; print(".".join(FreeCAD.Version()[:3]))' 2>/dev/null | tail -1)  $KERNEL/bin/freecadcmd"
say "  its Python $("$KERNEL/bin/freecadcmd" -c 'import sys, numpy, scipy, shapely; print(sys.version.split()[0], "numpy", numpy.__version__, "scipy", scipy.__version__, "shapely", shapely.__version__)' 2>/dev/null | tail -1)"
say "gmsh         $("$KERNEL/bin/gmsh" --version 2>&1 | tail -1)  $KERNEL/bin/gmsh"
say "ccx          $("$KERNEL/bin/ccx" -v 2>&1 | tr -d '\000' | grep -o 'Version [0-9.]*' | head -1)  $KERNEL/bin/ccx"
say "python       $("$VENV/bin/python" -c 'import sys; print(sys.version.split()[0])')  $VENV/bin/python"
say "  packages   $("$VENV/bin/python" -c 'import mujoco, coacd, anthropic; print("mujoco", mujoco.__version__, "anthropic", anthropic.__version__)' 2>/dev/null)"
if [ -z "${ATHENA_BD_PYTHON:-}" ]; then
  say "build123d    $("$BD/bin/python" -c 'import build123d, sys; print(build123d.__version__, "on Python", sys.version.split()[0])' 2>/dev/null)  $BD/bin/python"
fi
say "python3 on PATH -> $(command -v python3 || echo none)  ($(python3 -c 'import sys; print(sys.executable)' 2>/dev/null || echo '?'))"
if [ -f "$HERE/kernel_client.py" ]; then
  say "find_kernel  $(cd "$HERE" && "$VENV/bin/python" -c 'import kernel_client as k; print(k.find_kernel())')"
fi
say "done in $(( $(date +%s) - START )) s"
