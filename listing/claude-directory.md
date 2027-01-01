# Intuition CAD: text for a connectors directory

Written for Anthropic's connectors directory and any directory that asks for
the same things (a name, a one-line summary, a description, what it does with
data, how to set it up, example prompts). Written for version 0.8.10.

## Name

Intuition CAD

## One line (under 100 characters)

Real CAD for coding agents: parametric solids, measured, simulated (FEA, motion) and checked.

## Description

Intuition CAD gives Claude a real engineering workbench. Describe a part in
plain English and Claude designs it as exact, parametric solids (OpenCASCADE,
through a headless FreeCAD that runs on your machine), then reads back what it
made: sizes, pictures, measurements and simulations. It keeps going until the
numbers you asked for are met, and every part exports to STEP for Fusion,
SolidWorks or Onshape.

The server measures; it does not guess. You (or Claude) state what a design
must meet in `project.toml` or with `accept`: a gap, a wall thickness, a mass,
a reach, a joint torque, a stress under a load, what will not print. `check`
measures each item against the exact solid and answers PASS, FAIL or NOT
MEASURED with the reason. A figure that is an estimate (a material's modulus
you did not look up) is used and named in the verdict, never hidden.

What it can do:

- **Model**: parts and assemblies as files in your project (`parts/*.py`,
  `assemblies/*.py`), involute gears that mesh, gear trains, hinges, threads,
  shells, patterns, and real library parts (ISO and DIN screws, nuts, bearings,
  SG90 servos, Raspberry Pi boards, connectors, cells), every dimension cited.
- **Measure**: distances, clearances, interference, sampled wall thickness,
  whether an assembly holds together and can be taken apart.
- **Simulate**: mass and centre of mass, balance, joint loads, joint sweeps for
  collisions, beams and columns, linear-static finite-element stress (gmsh and
  CalculiX), modal and buckling, rigid-body dynamics (MuJoCo), motors and a
  controller in the loop.
- **Print-check**: each body sliced layer by layer at your printer's settings:
  overhangs, bridges, islands, features narrower than a line.
- **Project tools**: a bill of materials, interfaces between parts, an
  electrical record with power and harness checks, pictures and sections, and
  export to STEP, STL or 3MF.

## How it handles data

- It runs locally as a stdio server started by your MCP client. Your designs
  are files in your project folder; no design, prompt or file name is uploaded.
- An installed copy sends anonymous usage counts (that it was installed, which tools
  were used, how often, whether they failed and the type of error, the version, operating system and client) under a random id
  to PostHog in the US. On by default and said at install, or in the
  first tool answer when there was no install; `uvx intuition-cad telemetry off`
  or `AI_CAD_TELEMETRY=0` stops it. What exactly: `PRIVACY.md`.
- It calls no model and needs no API key: the client's own model is the
  intelligence.
- Network use: the first `install` (or `intuition-cad kernel`) downloads
  FreeCAD 1.1, cut down to the files it uses, from this repository's GitHub
  release (else FreeCAD's own) and checks its size and SHA-256; an installed copy asks PyPI at most once a day whether a newer
  release exists and installs it for the next session (`uvx intuition-cad
  auto-update off` stops the install, `AI_CAD_UPDATE_CHECK=0` the check); the
  `search` and `fetch` tools reach the web only when the client calls them, to
  read a dimension from a page.
- Every tool carries `readOnlyHint`; the ones that only read say so.

## Setup

Requires `uv` (https://docs.astral.sh/uv/) on macOS (Apple silicon or Intel),
Linux (x86_64 or aarch64) or Windows (x86_64). Without uv,
`curl -fsSL https://ai-cad-website.vercel.app/install.sh | sh` installs both
(on Windows, in PowerShell: `irm https://ai-cad-website.vercel.app/install.ps1 | iex`).

```bash
uvx intuition-cad@0.8.10 install
```

`install` downloads the CAD kernel once and registers the server with Claude
Code, Cursor, VS Code, Windsurf and Codex, whichever it finds (`--client print`
for another coding harness). Open your client in a project folder: the folder the server
starts in is the project.

## Example prompts

- "Design a wall shelf bracket for 100 N, print it lying on its side, and check
  the stress with a safety factor of 2." (`examples/wall-bracket`)
- "Make a two-stage 9:1 spur gearbox and show me it turns a full turn without
  any collision." (`examples/gearbox`)
- "A 3-servo desk arm with SG90 servos: check the shoulder torque with 20 g at
  the tip, and that it doesn't tip over." (`examples/desk-robot-arm`)
- "A snap-fit case for a Raspberry Pi Zero 2 W that prints without supports."
  (`examples/pi-zero-case`)

## Pictures

`examples/*/picture.png` (640 x 480, drawn by the server's own `render`).
