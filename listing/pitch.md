# The pitch, for awesome-mcp lists and directories

## One paragraph

**Intuition CAD** turns plain English into real parametric CAD. Your MCP client
(Claude Code, Cursor, Codex or another coding harness) writes each part as a short program
and builds it in a local CAD kernel, then reads back the geometry, pictures and
measurements and keeps going until the design meets the numbers you stated: a
clearance, a wall, a mass, a stress under load, a joint torque, what will not
print. It runs on your own machine with no API key and calls no model of its own.

## Three bullets

- **Builds real solids**: parts and assemblies as files in your project, meshing
  gears, hinges, threads, and library parts with cited dimensions (ISO screws,
  bearings, servos, Raspberry Pi boards); exports STEP, STL and 3MF.
- **Measures instead of guessing**: requirements in `project.toml` are checked
  against the exact solid (finite-element stress, joint sweeps, balance, joint
  loads, whether it holds together) and read PASS, FAIL or NOT MEASURED with why.
- **Checks the print**: each body sliced at your printer's settings for
  overhangs, bridges, islands and features too thin to print.

## awesome-mcp-servers line

(punkpeye/awesome-mcp-servers format; the legend: 🐍 Python, 🏠 local, 🍎 macOS, 🐧 Linux.
Not 🪟 yet: Windows (x86_64) is supported from 0.4.0 but has not yet run on a real Windows machine (`docs/WINDOWS.md`), so add 🪟 only once it has.)

```markdown
- [maxhersc/intuition-cad](https://github.com/maxhersc/intuition-cad) 🐍 🏠 🍎 🐧 - Plain English to parametric CAD in a local kernel: builds parts and assemblies, checks requirements by measurement and FEM, sweeps joints and print-checks each layer.
```
