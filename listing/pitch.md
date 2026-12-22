# The pitch, for awesome-mcp lists and directories

## One paragraph

**Intuition CAD** is real CAD for your coding agent. Describe a part in plain
English and Claude Code, Cursor, Codex or another coding agent designs it as
exact, parametric solids in a local CAD kernel, then measures it, simulates it
and checks it against your numbers until it's right: a clearance, a wall, a
mass, a stress under load, a joint torque, what will print. Designs are short
Python files in your project, every part exports to STEP, and it runs on your
own machine with no API key.

## Three bullets

- **Builds real solids**: parts and assemblies as files in your project, with
  meshing gears, hinges, threads, and library parts whose dimensions cite their
  source (ISO screws, bearings, servos, Raspberry Pi boards); exports STEP, STL
  and 3MF.
- **Measures instead of guessing**: finite-element stress, vibration modes,
  motion sweeps with collision detection, balance and joint loads, measured on
  the exact solid and reported PASS, FAIL or NOT MEASURED with the reason.
- **Checks how it's made**: each body sliced at your printer's settings for
  overhangs, bridges and features too thin to print, and checked for what a
  3-axis mill can reach.

## awesome-mcp-servers line

(punkpeye/awesome-mcp-servers format; the legend: 🐍 Python, 🏠 local, 🍎 macOS, 🪟 Windows, 🐧 Linux.)

```markdown
- [maxhersc/intuition-cad](https://github.com/maxhersc/intuition-cad) 🐍 🏠 🍎 🪟 🐧 - Real CAD for coding agents: parametric solids in a local kernel, checked by measurement, FEA, motion sweeps and a print check; exports STEP.
```

## HOL line

```markdown
- [Intuition CAD](https://github.com/maxhersc/intuition-cad) - MCP server: lets Claude Code, Codex, Cursor and other coding agents design parametric CAD parts and assemblies in a local kernel, then measure, simulate and check them, with STEP, STL and 3MF export.
```
