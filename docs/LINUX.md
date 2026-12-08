# Intuition CAD on Linux

Written 2026-12-08 in a Claude Code cloud session (Ubuntu 24.04.5, x86_64,
4 cores, 15 GB, running as root), so that cloud sessions can work on Intuition
CAD with the real kernel instead of a suite whose kernel tests all print SKIP.

## What runs on Linux

Everything in Python: the harness (`pipeline.py`, `tui.py`, `--demo`), the
one agent and its tools, the MCP server (`athena_mcp.py`, `doctor`,
`install`), the CAD kernel (headless FreeCAD 1.1), the finite-element tools
(`gmsh`, CalculiX `ccx`), the print check (`shapely` in the kernel's Python),
the dynamics engine (MuJoCo, in the harness Python), the benchmark scorer and
the test suite.

What does not, and what it does instead (each says so in a sentence, none
crashes):

| macOS-only piece | On Linux |
|---|---|
| The Mac app (`gui/`, SwiftUI, Sparkle updates, the release bundle and `make-release.sh`) | Out of scope; not built. `gui_bridge.py` itself is plain Python. |
| Keep-awake (`/awake`, `caffeinate`) | `keepawake.unavailable_reason()`: "no caffeinate on this machine — it is macOS only". `athena_research`'s `tests` job runs the suite without it. |
| File picker (`/image`, `osascript`) | `zenity`, `kdialog` or tkinter when there is a display; with none (a container), "no file picker on this machine (no desktop session to open a window on)". Pass the path instead. |
| Support folder `~/Library/Application Support/Athena` | `~/.local/share/Athena` (`paths.support_dir`, `provider_store`, `parts_library`, the kernel's settings). This was already so. |
| Benchmark folder `/Users/Shared/athena-bench` | `/var/tmp/athena-bench` (`benchmark/looks.BENCH_DEFAULT`): outside the home folder, as a judge's run folder must be. |
| Claude Desktop's config (`install --client claude-desktop`) | Written to `~/.config/Claude/claude_desktop_config.json` with a sentence that this place is not verified; `--client print` gives the entry for any client. |
| `git_repo`'s Xcode check (`xcode-select`) | Absent, so the system git is trusted, as it always was off macOS. |

## The install (`tools/cloud_setup.sh`)

Idempotent and non-interactive; prints each version and where it is.

| Piece | How | Where | Version here |
|---|---|---|---|
| micromamba | GitHub release download (`micro.mamba.pm` is refused by the cloud proxy; it is the fallback) | `~/.local/bin/micromamba` | 2.10.0 |
| FreeCAD (headless `freecadcmd`) | conda-forge `freecad=1.1` | `~/.local/share/Athena/kernel/bin/freecadcmd` | 1.1.3 (OCCT 7.9.3), Python 3.14.10 |
| its numpy, scipy, shapely | conda-forge, same environment | (the kernel's Python) | 2.5.5, 1.18.1, 2.2.0 |
| gmsh | conda-forge `gmsh>=4,<5` | `.../kernel/bin/gmsh` | 4.15.2 |
| CalculiX | conda-forge `calculix>=2.20,<2.30` | `.../kernel/bin/ccx` | 2.24 |
| Python 3.14 | `uv python install 3.14` | uv's managed folder | 3.14.6 |
| harness venv | `uv venv` + `uv pip install -r requirements.txt mujoco coacd ruff` | `~/.local/share/Athena/venv` | mujoco 4.1.0 |
| build123d | `uv venv` on Python 3.13 + `uv pip install build123d` (the research arm `b123d-python`) | `~/athena-bench/_venvs/b123d` | 0.14.0 |
| `python3` | a two-line wrapper that execs the venv's Python (`ATHENA_NO_PYTHON_WRAPPER=1` skips it) | `~/.local/bin/python3` (before `/usr/local/bin` on the cloud image's PATH) | |

The conda-forge route was used; the AppImage route was not tried (GitHub's
FreeCAD release page was refused by the proxy, and conda-forge worked with no
display). `find_kernel` still looks for an unpacked AppImage.

gmsh and ccx are GPL and are only ever run as separate programs; they sit in
the kernel's `bin/`, where `fem.find_tool` looks beside the kernel's own
program, so no variable is needed.

Timings measured here: **57 s** from an empty home folder (about 35 s for the
kernel environment, 4 s for Python, 15 s for the venv, the rest build123d);
**7 s** for a second run, which installs nothing.

### How the code finds it (no variable set)

`kernel_client.find_kernel`, after `AI_CAD_KERNEL` (still first; a file, or a
folder holding one of the layouts below) and the app's own kernel, looks off
macOS in:

1. `~/.local/share/Athena/kernel/` as an environment prefix (`bin/freecadcmd`)
   or an unpacked AppImage (`squashfs-root/usr/bin/freecadcmd`), then each
   folder in it, newest name first;
2. `freecadcmd` or `FreeCADCmd` on PATH;
3. a conda environment: `CONDA_PREFIX`, then the `envs/` of
   `MAMBA_ROOT_PREFIX`, `CONDA_ROOT`, `~/.local/share/mamba`,
   `~/.local/share/micromamba`, `~/micromamba`, `~/miniforge3`, `~/mambaforge`,
   `~/miniconda3`, `~/anaconda3`, `/opt/conda`.

macOS is unchanged (pinned by `tests/test_kernel_find_linux.py` with
`sys.platform` set to darwin).

The dynamics engine runs in the harness Python (`kernel_client` sets
`ATHENA_ENGINE_PYTHON` to `sys.executable`), which is the venv with mujoco.

## A Claude Code cloud environment

In the environment's settings, paste this as the **setup script** (it runs as
root in the folder holding the checkouts, before Claude starts):

```bash
#!/bin/bash
set -euo pipefail
for d in Project_Athena project_athena; do
  if [ -f "$d/tools/cloud_setup.sh" ]; then bash "$d/tools/cloud_setup.sh"; exit 0; fi
done
echo "Intuition CAD: tools/cloud_setup.sh not found; nothing installed." >&2
```

**Network:** the defaults are enough when package managers are allowed
(conda-forge at `conda.anaconda.org`, PyPI, uv's Python downloads) plus
`github.com` and its release-asset host `objects.githubusercontent.com` for
micromamba. Nothing else is fetched.

**Variables:** none are needed. Optional:

| Variable | Effect |
|---|---|
| `AI_CAD_KERNEL` | a `freecadcmd` (or a folder holding one) to use instead |
| `AI_CAD_GMSH`, `AI_CAD_CCX` | a gmsh / ccx to use instead of the kernel's |
| `AI_CAD_DYN_PYTHON` | the Python that runs MuJoCo, instead of the harness's |
| `ATHENA_LINUX_HOME` | install somewhere other than `~/.local/share/Athena` (then set `AI_CAD_KERNEL` too) |
| `ATHENA_BD_PYTHON` | a Python with build123d to use instead of `~/athena-bench/_venvs/b123d` (then none is installed) |
| `ATHENA_NO_PYTHON_WRAPPER=1` | leave `python3` as the image's (then run the suite with `~/.local/share/Athena/venv/bin/python`) |

`ANTHROPIC_API_KEY` is only for a live run of the app's agent; the suite and
the MCP server need none.

After the setup script, in the session:

```bash
python3 tests/run_tests.py
```

## The suite on Linux

One full run, `python3 tests/run_tests.py` with the kernel, gmsh, ccx and
MuJoCo found and no variable set, on 2026-12-08: **211/217 modules passed,
14,018 assertions, in 160 min** (one core used at a time; the Mac's figure is
216/216). Each of the six was then fixed or explained, and every fixed module
was run again on its own and passed. A second full run was not made.

| Module | What happened | Now |
|---|---|---|
| `test_agent_tree` | A race in the TEST: a scripted child finished and handed its budget back before the refusal it was spawned to provoke (1 in 12 runs alone). | Fixed in the test (the child waits on an Event); 164 pass. `agent_tree.py` unchanged. |
| `test_contracts` | `find_kernel` now reads `CONDA_PREFIX`, which `.env.example` did not document. | `CONDA_PREFIX` added to `SESSION_VARS` (conda's activation sets it, nobody configures it); 571 pass. |
| `test_transient_retry` | `KeyError: 'httpx'`: openai 3.x (3.66 here) imports `httpx2`. Not a Linux difference: any fresh install gets openai 3.x. | The test takes whichever module `openai._exceptions` imports; 67 pass. |
| `test_projects` | 36 assertions against a floor of 37: the read-only-folder check is skipped for root, and a cloud container runs as root. | As root the copy is made to raise the `PermissionError` a read-only folder gives; 37 pass. Floor unchanged. |
| `test_kernel_parts_set_screws` | Stopped by hand after 30 min; it was not hung. Every script re-renders the whole design (more views each time) with the kernel's pure-Python rasteriser, and 21 sizes pile up in one design. About 1.5 ms per triangle on this 2.3 GHz Xeon; conda's numpy is no slower than pip's on the same work. | Passes run alone: 74 assertions in **29.6 min**. |
| `test_kernel_stress` | **Two Lamé checks miss: a figure that differs on Linux's build. Left failing for the owner** (below). | 99 of 101 pass. |

One SKIP, a section of `test_kernel_research_arms`: "build123d's environment
is not installed" (`research_arms.B123D_PYTHON`, a venv of its own). The setup
script now installs it; the section runs and the module passes, 65 assertions.

### A figure that differs: the thick tube under pressure (Lamé)

`tests/test_kernel_stress.py`, section "a thick tube under internal pressure":
10 MPa in a 7 mm bore of a 10 mm radius tube; the hoop stress at the bore is
29.22 MPa and the radial stress −10 MPa. The meshes are the Mac's (the bending
tube on the same geometry gives the same tetrahedron counts and the docstring's
figures to the digit), so the difference is in the solve or the stresses read
at the nodes; ccx is 2.24 here and 2.23 on the Mac.

| Mesh | Tetrahedra | Hoop at the bore, Linux | Mac (docstring) | Radial at the bore, Linux | Tolerance | Result |
|---|---|---|---|---|---|---|
| 3 mm | 4,382 | 27.92 MPa, −4.4 % | −3.9 % | −9.34, −6.6 % | 5 % / 10 % | pass |
| 2 mm | 9,669 | 28.32 MPa, −3.1 % | −3.4 % | −8.97, **−10.3 %** | 5 % / 10 % | **FAIL** |
| 1.5 mm | 28,413 | 28.91 MPa, −1.1 % | −0.4 % | −9.64, **−3.6 %** | 2 % / 2 % | **FAIL** |

The hoop stress passes everywhere; the radial stress (a value at a loaded
boundary node) misses its tolerance on the two finer meshes. The Mac's radial
values are not recorded in the test. The tolerances were not touched: the
owner decides whether they change, or whether `ccx` is pinned to 2.23.

### Figures that agree with the Mac

`test_kernel_stress`'s other series match the docstring: cantilever tip
−0.87 / −0.77 / −0.71 % (Mac −0.87 / −0.76 / −0.71) in 0.18 / 1.14 / 25.6 s;
the tube in bending +4.04 / +4.18 / +4.24 % and −1.12 / −0.98 / −0.93 %; the
bar in tension 99.999 MPa on every mesh and elongation −0.34 / −0.32 / −0.31 %;
gravity 0.000576–0.000578 mm against 0.000577. Every print-check, mass, sweep,
statics, motion, modal and drive test passed within its stated tolerance (none
was loosened). Their timings were not compared with the Mac's.

### The slowest modules here

`test_kernel_parts_set_screws` 30 min, `test_benchmark_scorer` about 19 min,
`test_quad_frame_open_sheet` 8.5, `test_kernel_shadow` 7.3,
`test_kernel_gears` 6.8, `test_kernel_gearbox_run` 5.5; everything else under
5 min. Most of the 160 minutes is the kernel's software renderer and the
scorer's FreeCAD measurements on a 2.3 GHz core. Run the suite in the
background with a log:

```bash
nohup python3 tests/run_tests.py > suite.log 2>&1 &
```

## Not verified

- Any of this on a Mac after the change: the macOS branches of `find_kernel`,
  `BENCH_DEFAULT` and the Claude Desktop path were checked by setting
  `sys.platform` to `darwin` in the tests, not on macOS.
- The setup script on any image but this one, as a user that is not root, or
  with `micro.mamba.pm` reachable (its fallback path has never run).
- An AppImage: the layout is searched and tested with stand-in files only.
- A Claude Code cloud environment actually running the pasted setup script:
  it was run by hand in this session, in this home folder and in an empty one.
- Claude Desktop on Linux reading `~/.config/Claude/claude_desktop_config.json`.
- A live agent run, a benchmark run (`benchmark.experiment`, `claude -p`) or
  a looks judge on Linux: none was made.
- The Mac app on Linux: not built, by design.
- A second full suite run after the fixes: each fixed module was run alone.
- Whether the Lamé difference comes from ccx 2.24, gmsh 4.15.2 or FreeCAD
  1.1.3: only the versions differ, and none was swapped to find out.
- The suite as a user that is not root (the root branch of `test_projects`
  is the one that ran).
