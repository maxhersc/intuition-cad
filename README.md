<!-- mcp-name: io.github.maxhersc/intuition-cad -->

<div align="center">

<h1><img src="https://raw.githubusercontent.com/maxhersc/intuition-cad/main/docs/brand/icon.svg" width="24" height="24" alt="">&ensp;&nbsp;Intuition CAD</h1>

### Real CAD for your coding agent.<br>Sim tools and checks so designs actually work.

[![PyPI](https://img.shields.io/pypi/v/intuition-cad?label=PyPI&color=2f6feb)](https://pypi.org/project/intuition-cad/)
[![Python](https://img.shields.io/badge/Python-3.14-3776ab?logo=python&logoColor=white)](pyproject.toml)
[![MCP](https://img.shields.io/badge/MCP-server-6f42c1)](https://modelcontextprotocol.io)
[![Platforms](https://img.shields.io/badge/platform-macOS%20%7C%20Windows%20%7C%20Linux-555)](#get-started)
[![Licence](https://img.shields.io/badge/licence-PolyForm%20Shield-2f6feb)](LICENSE.md)
[![Glama](https://glama.ai/mcp/servers/maxhersc/intuition-cad/badges/score.svg)](https://glama.ai/mcp/servers/maxhersc/intuition-cad)

[**Get started**](#get-started) · [**Examples**](#examples) · [**How it works**](#how-it-works) · [**Docs**](docs/DEVELOPMENT.md) · [**Website**](https://ai-cad-website.vercel.app) · [**Privacy**](PRIVACY.md)

</div>

**Intuition CAD** is a local MCP server that lets Claude Code, Cursor, VS Code,
Windsurf or Codex design parts as exact, parametric solids, then measure,
simulate and check them against your numbers until they're right.

```bash
uvx intuition-cad install
```

No API key, no account, nothing hosted. It runs on your machine, on the agent
you already use.

| | |
|---|---|
| ![](https://raw.githubusercontent.com/maxhersc/intuition-cad/main/examples/desk-robot-arm/picture.png) | ![](https://raw.githubusercontent.com/maxhersc/intuition-cad/main/examples/gearbox/picture.png) |

---

## Why it's different

An agent writing CAD code on its own is guessing: it can't see the part, can't
measure it, and has no idea whether the gears mesh or the bracket holds. Intuition
CAD gives it an engineer's workbench.

- **A real CAD kernel.** Parts are exact B-rep solids (OpenCASCADE, through a
  headless FreeCAD that Intuition CAD runs itself), not meshes. Fillets, holes,
  threads, gears and hinges are real geometry, and every part exports to STEP
  for Fusion, SolidWorks or Onshape.
- **Parametric by design.** Every design is a short Python file in your project,
  `parts/<name>.py`, with its key numbers in one `P = {...}` block. Change a
  number and it rebuilds. It lives in git like the rest of your code.
- **It measures, not guesses.** Distances, clearances, interference, wall
  thickness and cross-sections are read off the exact solid.
- **It simulates.** Finite-element stress, vibration modes and buckling; mass,
  balance and joint loads; joints swept through their range with every collision
  found; dynamics over time with motors and your own control code; a 3D-print
  check sliced at your printer's settings; a CNC check for what a mill can reach.
- **It checks itself.** The agent states what the design must meet (a gap, a
  load, a reach, a weight) and Intuition CAD measures every item on the real
  solid. It also checks that the assembly holds together and can be taken apart.
- **Real parts, real dimensions.** A library of standard screws, nuts, washers,
  bearings, servos and boards, every dimension traced to a published source.
- **You can play with it too.** The design page turns the part in 3D, lets you
  drag its joints, and plays back the simulations your agent ran, without using a
  token.
- **Point instead of describing.** On that page click faces and edges, hold
  Shift and draw on the part, or Option-click to pin a comment. Then just say
  "make this deeper": your agent reads what you marked.

---

## Get started

**1. Install it.** On macOS, Linux or Windows, with [uv](https://docs.astral.sh/uv/):

```bash
uvx intuition-cad install
```

It finds your coding agents (Claude Code, Cursor, VS Code, Windsurf, Codex) and
registers with each one, and downloads the CAD kernel the first time (80 to
130 MB). No uv yet? `curl -fsSL https://ai-cad-website.vercel.app/install.sh | sh`
installs it as well (on Windows, in PowerShell:
`irm https://ai-cad-website.vercel.app/install.ps1 | iex`).

**2. See it work.**

```bash
uvx intuition-cad try
```

builds, checks, renders and exports a sample bracket in about 15 seconds.

**3. Design something.** Open your agent in a project folder and ask:

> Design a wall bracket for a 20 mm shelf that holds 10 kg, printed in PLA.
> Check it with a stress analysis and show me.

New versions install themselves for your next session; `uvx intuition-cad
auto-update off` turns that off. `uvx intuition-cad doctor` checks the setup.

---

## Examples

Seven ready-made projects in [`examples/`](examples/): copy a folder, open your
agent in it and ask it to build and check everything. Every requirement in
every example passes.

| | |
|---|---|
| ![](https://raw.githubusercontent.com/maxhersc/intuition-cad/main/examples/wall-bracket/picture.png) **[Wall shelf bracket](examples/wall-bracket/)**: a 100 N load checked by finite elements, two brackets under a plank | ![](https://raw.githubusercontent.com/maxhersc/intuition-cad/main/examples/gearbox/picture.png) **[Two-stage gearbox](examples/gearbox/)**: 9:1, swept a full input turn with no collision |
| ![](https://raw.githubusercontent.com/maxhersc/intuition-cad/main/examples/hinged-box/picture.png) **[Hinged box](examples/hinged-box/)**: lid swept to 110 degrees, held together, taken apart, print-checked | ![](https://raw.githubusercontent.com/maxhersc/intuition-cad/main/examples/desk-robot-arm/picture.png) **[Desk robot arm](examples/desk-robot-arm/)**: three SG90 servos, joint torque, balance, reach |
| ![](https://raw.githubusercontent.com/maxhersc/intuition-cad/main/examples/pi-zero-case/picture.png) **[Raspberry Pi Zero 2 W case](examples/pi-zero-case/)**: a snap-fit lid, sliced layer by layer | ![](https://raw.githubusercontent.com/maxhersc/intuition-cad/main/examples/rc-car/picture.png) **[RC car](examples/rc-car/)**: drive it yourself in a yard, or watch it follow a line on its own sensors |
| ![](https://raw.githubusercontent.com/maxhersc/intuition-cad/main/examples/dock-robot/picture.png) **[Robot and charging dock](examples/dock-robot/)**: two designs in a furnished room; it finds the dock by camera, drives in and charges | |

---

## What your agent can do with it

| | |
|---|---|
| **Build** | Parts and assemblies as Python files: constrained sketches, profiles, extrusions, revolves, lofts, holes of every kind, shells, fillets, patterns, text, threads, springs, gears that mesh, wings and propeller blades from their sections, hinges and joints. |
| **See** | Renders from any side, cross-sections, the design posed at any joint angle. |
| **Measure** | Distance, clearance, interference, wall thickness, sections, fits. |
| **Simulate** | FEA stress, modes and buckling; mass, balance and joint loads; motion sweeps with collision detection; heat, settled or over time, heat-sink sizing, and air or liquid flow round the parts; several of these run together, each driving the others; beams and columns; time-stepped dynamics with motors, servos and your own controller code; worlds the agent builds round the design, with the ground, the weather and noisy sensors its code has to read; thrust and drag; lift, drag, trim and stall of wings, fins and foils, and thrust and torque of propellers, fans and turbines, from their own shape; 3D-print and CNC checks. |
| **Check** | An acceptance list measured on every build; project-wide requirements in `project.toml`; whether the assembly holds together and comes apart; interfaces and envelopes between parts. |
| **Source** | A parts library with cited dimensions; web search and fetch, with facts checked against the page they came from. |
| **Show you** | Studio-lit photos and videos of the design turning, moving, coming apart, or bending under load, with collisions in red and stress and heat in colour. |
| **Adjust by hand** | A design page beside your agent: turn the part, move its joints, point at faces and edges, watch the simulations, and work the controls yourself in a world made for the design, with no tokens used. |
| **Deliver** | STEP, STL and 3MF export; print-ready plates, laid out and opened in your slicer; a bill of materials split into make, buy and cut; an electrical record checked for power budget and wiring; a review packet for a second agent to read cold. |
| **Bring your own** | Import a STEP from any CAD and check, measure or simulate it, or design around it. |

**Honest numbers.** The FEA solver is checked against textbook answers: a
cantilever's tip deflection within 1% of beam theory, a bar in tension at
99.999 MPa against 100. Anything that can't be measured is reported as **NOT
MEASURED** with the reason, never counted as a pass, and an estimate is always
labelled as one.

---

## How it works

Intuition CAD is a local [MCP](https://modelcontextprotocol.io) server. Your
agent is the designer; Intuition CAD is the workbench.

```
you ──▶ your coding agent ──▶ writes parts/bracket.py ──▶ Intuition CAD
                ▲                                        │ builds it in the kernel
                │                                        │ measures, simulates, checks
                └──────── numbers, pictures, verdicts ◀──┘
```

- **Your project folder is the project**: designs in `parts/` and
  `assemblies/`, requirements in `project.toml`, your printer and preferences
  in `ATHENA.md`, outputs in `build/`.
- **Builds are all-or-nothing.** Each one runs in a transaction, so a failed
  step never leaves a half-built part.
- **Fast and parallel.** Each design gets its own kernel process, and results
  are cached by content, so an unchanged part is never rebuilt.
- **Private.** Your designs never leave your machine. Anonymous usage counts
  (that it was installed, which tools ran, what type of error) can be turned off with one command; see
  [PRIVACY.md](PRIVACY.md).

The full tool reference, settings and internals are in
[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

---

## Where to find it

- **PyPI:** [`intuition-cad`](https://pypi.org/project/intuition-cad/),
  installed with `uvx intuition-cad install`.
- **Releases:** every version's wheel is attached to a
  [GitHub release](https://github.com/maxhersc/intuition-cad/releases).
- **Website:** [ai-cad-website.vercel.app](https://ai-cad-website.vercel.app).
- **MCP directories:** the official MCP Registry
  (`io.github.maxhersc/intuition-cad`) and
  [Glama](https://glama.ai/mcp/servers/maxhersc/intuition-cad), where you can
  browse its tools and see its quality score.

---

## Licence

Source-available under the [PolyForm Shield License 1.0.0](LICENSE.md): use it,
study it, change it and share it, at home or at work, as long as you don't use
it to build a competing product.

FreeCAD (LGPL), gmsh and CalculiX (GPL) are not part of this repository:
Intuition CAD runs all three as separate programs, each under its own licence.
The install downloads FreeCAD's own files, unchanged and cut down to the ones it
uses, from [this release](https://github.com/maxhersc/intuition-cad/releases/tag/kernel-1.1.4),
where their source is too.
