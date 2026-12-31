# Intuition CAD

Real CAD for coding agents. Describe a part in plain English and Claude designs
it as exact, parametric solids (OpenCASCADE, through a headless FreeCAD on your
machine), then measures, simulates and checks it against your numbers, and
exports STEP, STL or 3MF. It calls no model and needs no API key.

The server runs on your computer, so this plugin works in Claude Code and in
Cowork sessions that run on your computer, not in chat.

## Setup

1. Install `uv` (https://docs.astral.sh/uv/). It fetches Python 3.14 the first
   time the plugin starts, if you don't have it.
2. Download the CAD kernel once: `uvx intuition-cad kernel`.
3. Open Claude in a project folder. The folder the server starts in is the project.

## What it runs, sends and fetches

- `.mcp.json` starts `server.py` with `uv run` from the committed `uv.lock`,
  which installs the `intuition-cad` package and its dependencies from PyPI.
  The package's source is https://github.com/maxhersc/intuition-cad.
- The server runs FreeCAD, gmsh and CalculiX as programs on your machine. The
  `kernel` command downloads them from this project's GitHub release (else
  FreeCAD's own) and checks their size and SHA-256.
- Design programs run fenced. The `run_code` tool and a controller in a motion
  simulation run Python files from your own project without a fence.
- Anonymous usage counts (which tools ran, whether they failed, version and
  operating system, under a random id) go to PostHog in the US. No design,
  prompt or file name is sent. `uvx intuition-cad telemetry off` or
  `AI_CAD_TELEMETRY=0` stops them. See
  https://github.com/maxhersc/intuition-cad/blob/main/PRIVACY.md.
- Once a day it asks PyPI whether a newer release exists
  (`AI_CAD_UPDATE_CHECK=0` stops it). It does not update itself under this
  plugin: updates arrive as new plugin versions.
- The `search`, `fetch` and `facts` tools reach the web when Claude calls them.
- The design page listens on 127.0.0.1 only and opens nothing by itself.

## License

PolyForm Shield 1.0.0 (`LICENSE.md`).
