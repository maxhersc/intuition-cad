# Related work and competitors (survey, 2026-11-26)

Gathered by a research subagent (Sonnet 5.5) from arXiv abstract and HTML pages,
project pages and PyPI metadata. A summariser read each page, so numbers may be
paraphrased. Re-check anything before citing it outside this project.

**Headline:** no paper found compares CAD authoring interfaces head to head (typed
tool calls vs a Python library vs a DSL); in every paper the interface is confounded
with the harness. No public result for Claude Sonnet 5.5 was found. The nearest
Claude numbers are Sonnet 4.5/4.6 and Opus 4.7/5.5.

## Papers

| Paper | Interface | Claude models | Headline numbers | Assemblies |
|---|---|---|---|---|
| CADSmith, arXiv 2603.26512 (Mar 2026) | CadQuery; exact OCC measurements plus a VLM judge | not on the abstract | own 100 prompts: exec 95→100 %, IoU 0.81→0.96 | single parts |
| CADCodeVerify / CADPrompt, arXiv 2410.05340 | CAD script + VLM self-questions | GPT-4 only | −7.3 % point-cloud distance, +5 % success | no |
| CADTestBench, arXiv 2605.07807 (v2 2026-11-24) | CadQuery; executable tests on the B-rep | Sonnet 4.6 (ReAct) | Sonnet 4.6 + tests + log: 62.5 % detailed, 81.0 % abstract prompts; test pass rate agrees with humans 0.864 vs 0.472 for a VLM metric | no |
| Hephaestus-CCX, arXiv 2605.17448 | CadQuery → STEP, a blueprint.yaml, renders, CalculiX FEA verdicts; Claude Code and Codex | Opus 4.7, Sonnet 4.6 | multi-part requirement pass, before → after one FEA retry: GPT-5.5 15.0→36.1 %, Opus 4.7 10.7→18.6 %, Sonnet 4.6 11.8→23.4 %; almost no strict passes | yes, multi-part STEP |
| FunCADBench, arXiv 2610.26861 (Oct 2026) | programmatic CAD; Chrono + Bullet simulation, physical tests per candidate | not Claude 5.5 (GPT-6 Astra, Kimi K3, Fable 5.1, Grok 4.6) | 46 mechanism families: full harness 22/46 (Astra); requirements only 1/46; simulation tools without the harness 8/46; binary pass/fail feedback 0/46 | **yes: functional mechanisms** |
| CADEngBench, arXiv 2608.09296 | CadQuery `build()` + parameter manifest; JSON joints → URDF in PyBullet | Sonnet 4.5 | Sonnet 4.5: L0 58.0 %, assembly Typed@3 32.5 %, end-to-end joint frame 12.5 % | joint grounding only |
| Parametric CAD Bench v3, arXiv 2611.02659 (Nov 2026) | FreeCAD 1.1 Python script → .FCStd | **Claude Code + Opus 5.5: 61.0 % (top)**; mini-swe-agent + Opus 5.5 58.0 %; Opus 5: 50.9 % | 100 tasks, geometry similarity + spec | single parts |
| CAD-bench, ICML 2026 | build123d 0.10, `final.py` with `part` | any Harbor agent | 17 public tasks; agents fail on interfaces and mechanisms | private dev set only |
| BenchCAD, arXiv 2605.10865 | CadQuery | Sonnet 4.6, Opus 4.7 (snippet) | 17,900 programs, 106 families | no |
| Physics-in-the-Loop, IJCAI 2026, arXiv 2605.19717 | KBE tools in the loop | not stated | ×4.2 structural complexity, +3.5 % compile | no |
| Embodied CAD, arXiv 2606.31252 | typed operations from a skill library, solver feedback | not named | no numbers on the abstract | multi-step assembly |

What this says for the factors here:
- **Measured feedback has the strongest evidence.** FunCADBench's ablation runs
  from 1/46 to 22/46 on diagnostic feedback, and binary pass/fail gave 0/46.
- **Interface comparison is open.** Nobody holds the harness fixed and varies only
  the authoring interface. That is this experiment's gap.
- **Layout-first has only indirect evidence**: Hephaestus-CCX's blueprint and
  Embodied CAD's skill library.
- **Claude's assembly numbers are low**: 18.6–23.4 % of requirements after a retry
  (Hephaestus-CCX, Opus 4.7 / Sonnet 4.6).

## Competitors

| Product | Output | Assemblies | Can a third party reproduce it on our briefs? |
|---|---|---|---|
| Zoo Text-to-CAD / Zookeeper / KCL | B-rep, STEP export | nothing found | public pay-as-you-go API; needs an account and token; own model |
| Zoo-MCP (MIT) | KCL execution, measurement | n/a | needs a Zoo token |
| Autodesk Fusion MCP / Assistant | Fusion API | Fusion has joints | needs Fusion (removed from this repo 2026-11-11) |
| Onshape FeatureScript MCP | FeatureScript | not stated | early access, account |
| SolidWorks LEO/AURA | parametric CAD | "generative assembly" (beta) | no programmatic path found |
| AdamCAD / CADAM (GPL-3.0) | OpenSCAD → mesh (STEP "soon") | single parts | self-hostable, but needs an LLM API key; mesh only, so no B-rep scoring |
| Backflip | scan → feature tree | no | not text-to-CAD |
| SimScale Engineering AI Agent | simulation setup | n/a | a feedback tool, not an authoring arm |

## Open-source agents Claude Code could drive

- **build123d-mcp** (github.com/pzfreo/build123d-mcp, Apache-2.0, about 160 stars,
  active): persistent code session, render, measure, validate, STEP export. The most
  mature found, and the natural "best open alternative" arm. Its README claims a
  CADGenBench lift from 0.360 to 0.457 (not verified).
- cadquery-mcp (PyPI, Apache-2.0); FreeCAD MCPs (neka-nat/freecad-mcp, MIT;
  cadpilot, MIT); HF cadgenbench (a build123d/CadQuery harness and scorer).

## build123d and CadQuery

- build123d 0.13.0 (2026-09-21), Apache-2.0, Python 3.11–3.14, needs
  cadquery-ocp-novtk 8.0.
- CadQuery 2.8.0 (2026-06-21), Apache-2.0, needs cadquery-ocp below 8.0, so the
  two cannot share one environment.
- cadquery-ocp 8.0.1.1.0 has macOS arm64 wheels for cp311–cp314, about 63 MB.
- OCP and FreeCAD's own OCCT very likely cannot load in one process (indirect
  evidence only). A separate Python process that exports STEP is the safe design.

## Not verified

Any Sonnet 5.5 result; per-model tables for FunCADBench, BenchCAD, CAD-bench and
others; repository URLs and licences for CADSmith, Hephaestus-CCX, FunCADBench and
CADEngBench; the unread tails of three long papers; Zoo's price and rate limits;
the OCCT licence (LGPL 2.1 with an exception, from memory); OCP and FreeCAD
coexisting in one process.
