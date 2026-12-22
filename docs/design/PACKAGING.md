# Packaging: `uvx intuition-cad install`

> **2026-12-16: the licence changed.** The owner made the repository public under the PolyForm Shield License 1.0.0 (`LICENSE.md`, `LicenseRef-PolyForm-Shield-1.0.0` in `pyproject.toml`). Every "proprietary" or "all rights reserved" below is the earlier plan, kept as history; `docs/LICENSE-DRAFT.md` was deleted.

Status: **steps 1 to 4 built** (2026-12-09), on `claude/output-quality-research-b92973`. Nothing is published: steps 5 and 6 (the licence text, PyPI) wait for the owner's answers in section 9.

## 1. The decision this carries out

The owner decided on 2026-12-09 how the public gets Intuition CAD:

- **Readable Python under a proprietary, all-rights-reserved licence.** Not
  open source, and not a compiled binary. The code can be read, but it is not
  licensed for reuse. (README's "Licence" section already says there is no
  open-source licence; this adds a licence file that says so.)
- **One command:** `uvx intuition-cad install`. `uv` supplies Python 3.14, so
  the person needs only `uv`, Claude Code and macOS or Linux.

The website (`maxhersc/ai_cad-website` PR #56) keeps its "how to get it"
placeholder until this note's last step is done and the package is published.

Today a person needs a checkout of this repository, a Python 3.14, `pip
install -r requirements.txt`, a FreeCAD 1.1 that something else put in place
(the Mac app used to bundle one; `tools/cloud_setup.sh` installs one on Linux
only), then `python3 athena_mcp.py doctor` and `install`, which registers the
server as `athena`.

## 2. What the person does

```
uvx intuition-cad install
```

1. It checks the machine: platform, `claude` on PATH, disk space.
2. If there is no CAD kernel, it **downloads FreeCAD 1.1 from FreeCAD's own
   release page**, checks it, and unpacks it into Intuition CAD's support
   folder (section 5). It says the size before starting and shows progress.
3. It registers the server with Claude Code as **`intuition-cad`**:
   `claude mcp add -s user intuition-cad -- uvx intuition-cad@<this version> serve`.
   As built, `uvx` is written as its full path (`athena_mcp_cli._find_uvx`),
   because an app opened from the Dock does not have the shell's PATH; a
   project's shared file (`--scope project`) keeps plain `uvx`. `update` gives
   an older entry the full path too.
4. If an `athena` registration exists (an earlier install from a checkout),
   it says so and prints the command that removes it. It does not remove it
   itself: that registration may point at a checkout the person still uses.
5. It says `uvx intuition-cad doctor` checks the machine. (As built, `install`
   does not run `doctor` itself: `doctor` starts the kernel, which takes a
   while, and a fresh install has just checked it exists.)

Other commands: `uvx intuition-cad doctor`, `uvx intuition-cad serve` (what
Claude Code starts), `uvx intuition-cad kernel` (fetch, or fetch again, the
kernel alone) and `uvx intuition-cad uninstall` (removes the registration;
asks before deleting the kernel folder, and never touches designs or project
folders).

**2026-12-09, later: GitHub downloads, not PyPI (the owner's choice for now).** The wheel is an asset of a GitHub release of the public `maxhersc/intuition-cad` repository (tag `v<version>`; `intuition_cad.wheel_url()`), so the command is

```
uvx --from https://github.com/maxhersc/intuition-cad/releases/download/v0.3.0/intuition_cad-0.3.0-py3-none-any.whl intuition-cad install
```

and `install` registers that same URL. Moving to PyPI later changes only the default `--spec` and the website's command. That repository's latest release also serves the old app's update feed (`releases/latest/download/appcast.xml`), so every new release carries an unchanged copy of `appcast.xml`, or installed apps would find no feed.

**Releasing** is automatic: every merge to `main` that changes what a user gets is tested and published by a GitHub Actions workflow (`RELEASING.md`, 2026-12-15).

**Automatic updates (2026-12-20, the owner's choice: on, with an off switch).** When the daily check finds a newer release, the server runs that release's own `update --auto` in the background, once per version (`updates.auto_update`, a lock so several servers start one): it moves every client registered at USER scope to the new pinned version and touches no project's shared file, registers nothing new and leaves the running server as it is, so the next session starts on it. The first tool answer of each session says what happened, for a day ("updated itself to X", "X starts with the next session", or the command after a failure), with a sentence asking the agent to tell the person. `intuition-cad auto-update off | on | status` and `AI_CAD_AUTO_UPDATE=0` turn it off; it never runs in a checkout, a CI job or a benchmark run. `doctor` says which.

**Updating (`updates.py`, built 2026-12-09).** An installed server asks GitHub at most once a day, in the background, for the latest release of `maxhersc/intuition-cad` (one anonymous request to `releases/latest`, nothing about the person or a design; the answer is kept in the support folder's `run/update-check.json`). When a newer release carries this package's wheel, the `project` tool's answer and `doctor` say so with the command to install it; nothing updates by itself, because the server is pinned on purpose. `intuition-cad update` asks now and runs the newer release's own `install` through `uvx`; when it IS the latest (what `uvx intuition-cad@latest update` runs), it reads what each client is set up to run, moves an older entry to this version with its other options kept, and installs when no client has one. `AI_CAD_UPDATE_CHECK=0` turns the check off; a checkout never asks. With no PyPI package a bare `uvx intuition-cad` finds nothing, so every command the package prints carries `--from <wheel URL>` (`intuition_cad.command`). `tests/test_updates.py`, and the `updates` section of `tests/test_packaging.py`.
The registration is pinned to a version on purpose, so the server never
changes under a running project without the person asking. (`uvx` keeps the
pinned environment cached, so starting it is quick and works offline.)

## 3. The package

**Name:** `intuition-cad` on PyPI. `intuition-cad`, `intuitioncad` and
`intuition_cad` were all unregistered on 2026-12-09. Registering the name
early (an empty first release) is the owner's call.

**The flat modules problem.** The code is 64 top-level modules with generic
names (`llm`, `session`, `paths`, `budget`, `research`, `ledger`, ...). A
wheel that installs them as top-level modules would put `import session` into
whatever environment it lands in. Moving them into a real package means
rewriting the imports in every module and test: a large change with no
benefit to the product.

**Proposed:** a thin package `intuition_cad/` whose wheel carries the source
tree as package data (`intuition_cad/app/`: the modules, `kernel/`, `parts/`,
`agents/`). The entry point `intuition_cad.cli:main` puts `app/` at the front
of `sys.path` and hands over to `athena_mcp_cli.main` / `athena_mcp.serve`.
No module changes its imports. Inside `uvx`'s environment (isolated from the
person's own) nothing collides. The checkout keeps working exactly as now.

**Left out of the wheel:** `tests/`, `benchmark/`, `research/`, `docs/`,
`gui/`, `tools/`, `step9_arm/`, the design notes, and the research tools
(`benchmark/dev_tools.py`, `--dev`). `athena_mcp.py` imported `athena_research` (now `benchmark/dev_tools.py`, left out of the wheel since 2026-12-22)
at the top (line 177), so that import becomes lazy, and in an installed copy
`--dev` says the research tools need a checkout.

**Dependencies:**

- **Required:** `python-dotenv`, `rich`, `pillow`, `certifi`, `mujoco`.
  `mujoco` is optional in a checkout, but `simulate("motion")` and the
  controller need it, and a person installing with one command should get
  them.
- **An extra** `intuition-cad[all]` adds `coacd`. Without it a concave body
  collides as its convex hull, and the answer says so.

Step 1 checks that each of these has a wheel for Python 3.14 on macOS arm64,
macOS x86_64 and Linux x86_64. A dependency with no 3.14 wheel would need a
compiler on the person's machine, which a one-command install cannot assume.

**Step 1's result** (PyPI, 2026-12-09):

| package | version | Python 3.14 wheels |
|---|---|---|
| `python-dotenv`, `rich`, `certifi` | 1.2.4, 15.0.0, 2026.11.20 | pure Python, any platform |
| `pillow` | 13.0.0 | macOS arm64 and x86_64, Linux x86_64 and aarch64 |
| `mujoco` | 4.1.0 | a pure wrapper over `mujoco-core` and `mujoco-studio`, which have 3.14 wheels for **macOS arm64**, Linux x86_64 and aarch64, and **none for macOS x86_64** (also `numpy`, `glfw`, `pyopengl`: all have wheels) |
| `coacd` | 1.0.14 | abi3: macOS arm64, Linux x86_64 and aarch64; **none for macOS x86_64** |

So `mujoco` is required everywhere except an Intel Mac, through a platform
marker, and `coacd` goes in the `all` extra with the same marker. On an Intel
Mac, `motion` and the controller read NOT MEASURED ("mujoco is not installed"),
as they do today in a checkout without it, and `doctor` says so. `mujoco` is
about 35 MB on macOS arm64 (`mujoco-core` 20.5 MB, `mujoco-studio` 14.3 MB),
not the 10 MB section 9 guessed.

**`requires-python = ">=3.14"`**: `uvx` fetches a 3.14 when the machine has
none. The kernel runs on FreeCAD's own Python, as now.

## 4. Where an installed copy writes

`paths.py` knows two modes. A checkout writes renders, logs and the mesh
beside the source. The app bundle wrote them to the support folder: that
branch has been dead since 2026-12-08.

An installed copy must not write inside the `uvx` environment: `uv cache
clean` deletes it. So **the bundle branch becomes the installed branch**. It
is chosen when a marker file `intuition_cad/app/INSTALLED` is present (the
wheel build writes it), and everything goes to
`<support>/run/` as the app's did. `AI_CAD_RUNTIME_DIR` still overrides it.

The support folder keeps its name, `~/Library/Application Support/Athena/` (or
`~/.local/share/Athena/` on Linux, `%LOCALAPPDATA%\Athena\` on Windows). CLAUDE.md lists it as a name kept so that
installs and data are not lost. The kernel and its settings live there
already.

## 5. The kernel download

- **Source:** FreeCAD's official 1.1.x release assets on GitHub
  (`FreeCAD/FreeCAD` releases):
  - macOS: the `.dmg` for the machine's architecture, mounted with `hdiutil`
    and `FreeCAD.app` copied out;
  - Linux: the AppImage, unpacked with `--appimage-extract`, so no FUSE is
    needed;
  - Windows x86_64 (2026-12-13, `docs/WINDOWS.md`): the portable `.7z`, not
    the installer, unpacked with Windows' own `System32\tar.exe` (libarchive)
    or 7-Zip into `%LOCALAPPDATA%\Athena\kernel\FreeCAD-<version>\bin\`
    (`gmsh.exe` and `ccx.exe` are beside `freecadcmd.exe` in it). Its size and
    SHA-256 were measured over the downloaded file, not read from GitHub's
    API, and no Windows machine has run any of it.

  The exact version and file names are pinned in the package (`KERNEL_RELEASE`),
  with each file's SHA-256. A download that does not match is deleted, and
  nothing is installed.
- **Where it goes:** `<support>/kernel/FreeCAD-<version>/`. That is where
  `kernel_client.find_kernel` already looks on macOS. On Linux,
  `linux_kernel_dir()` gains the unpacked AppImage's `freecadcmd`.
- **Why download instead of shipping it:** it keeps the wheel small.
- **The small kernel (2026-12-22, the owner's decision).** `kernel_fetch.SLIM`:
  FreeCAD's own files for each platform with what Intuition CAD never opens left
  out (`tools/slim_kernel.py`; 81 to 126 MB instead of 418 to 821), published on
  this repository's release `kernel-1.1.4` and tried first; if it fails its
  checksum or does not start on the machine, FreeCAD's own release is used as
  before. So Intuition CAD now DOES redistribute FreeCAD (LGPL) and the GPL
  `gmsh` and `ccx`, unchanged and run as separate programs: each archive carries
  the licence texts and a list of its packages, and the source of FreeCAD and of
  every GPL and LGPL package is on the same release page, listed in `SOURCES.txt`
  (`tools/kernel_sources.py`). A new FreeCAD release needs all of it made again.
  That release is marked not latest: the update check reads the latest one.
- **gmsh and ccx:** on macOS they are in FreeCAD's bundle `bin/`, where
  `fem.py` finds them today. In the Linux AppImage: **not checked**. Step 3
  checks it. If they are not there, `doctor` says `simulate stress` reads NOT
  MEASURED without them and names the distribution packages that supply them.
- **A kernel already present** (`AI_CAD_KERNEL`, an existing support-folder
  kernel, a conda one on Linux) is used, and nothing is downloaded.

**Measured on this Mac (macOS arm64, 2026-12-09)**, one real `fetch()` into a
throwaway HOME: the 650 MB disk image downloaded and checked against its
SHA-256 in 327 s wall time on this connection, unpacked to **2.6 GB**, and
`doctor` then found the kernel, started it, and found `gmsh` and `ccx` beside
it. (`SPACE_FACTOR` asks for 5 times the download free, from that.) The Linux
AppImage route is tested only against a fake image: no real AppImage has been
downloaded, so whether it carries `gmsh` and `ccx` is still **not checked**.

## 6. The licence

- **`LICENSE`:** all rights reserved, copyright the owner. The wording is the
  owner's to approve. This note does not draft legal text beyond a
  placeholder that says exactly that.
- **`THIRD_PARTY.md`:** what is installed alongside it and under what licence:
  - `mujoco` Apache-2.0, `coacd` MIT, `rich` MIT, `python-dotenv` BSD-3,
    `pillow` MIT-CMU, `certifi` MPL-2.0 (dependencies, installed by `uv`, not
    copied in);
  - FreeCAD LGPL-2.1+, gmsh GPL, CalculiX GPL (downloaded from upstream by
    `install`, run as separate programs).
- **The PyPI classifier:** `License :: Other/Proprietary License`.
- **Note:** the parts library's sources carry their own redistribution notes
  (`parts/sources.json`). The library already refuses a source whose terms say
  nothing about redistribution. Shipping it publicly is what those notes were
  for, but they get re-read once before the first release.

## 7. Steps (each its own commit, with tests)

1. **Check the wheels.** Confirm that every dependency has a 3.14 wheel on the
   three platforms. Write the result here. No code.
2. **The package.** Add `pyproject.toml`, `intuition_cad/cli.py` (the path
   shim) and the wheel build that copies the source tree and writes
   `INSTALLED`. Make the `athena_research` import lazy.
   - Test: build the wheel, install it into a fresh `uv` environment, and run
     `intuition-cad doctor` there.
   - Test: `paths` picks the installed branch and writes nothing inside the
     environment.
   - Test: the checkout's suite is unchanged.
3. **The kernel download** (`kernel_fetch.py`): pinned release, SHA-256,
   unpack, `find_kernel` finds it.
   - Test: against a local fake release (a small archive with a fake
     `freecadcmd`).
   - One real download on this Mac, and one on Linux in a cloud session, each
     with the timing and size written here.
   - Check whether the AppImage has gmsh and ccx.
4. **`install` / `uninstall` under the new name**: the `intuition-cad`
   registration, the version pin, the `athena` notice.
   - Test: with a fake `claude`, as `test_athena_mcp_cli` does now.
5. **Licence files and metadata:** `LICENSE` (the owner's text),
   `THIRD_PARTY.md`, classifiers, README's install section.
6. **Publish.** A TestPyPI upload first, then `uvx --index <testpypi>
   intuition-cad install` on a clean macOS user account and a clean Linux
   container. Then PyPI, which only the owner does, with their own PyPI
   account. Then the website's `GET_IT` is filled in.

Steps 1 to 4 can be built and tested without publishing anything.

## 8. Not verified, and not decided by this note

- That `uvx` starting the pinned server for every Claude Code session is fast
  enough. It is expected to be under a second from cache, but it has not been
  timed.
- The macOS `.dmg` route on Intel Macs. This Mac is arm64.
- Windows: the code and its tests exist (`docs/WINDOWS.md`, 2026-12-13), with
  the platform faked on Linux; **no Windows machine has run it**, and the
  archive's SHA-256 has not been compared with GitHub's own digest. That note
  lists what is not verified and how to verify it.
- Whether FreeCAD's release assets keep stable names across 1.1.x patch
  releases. The pin and checksum make a change a clear failure, not a
  silent one.

## 9. For the owner

1. Register `intuition-cad` on PyPI now (an empty 0.0.1), so the name is held?
2. The licence text for `LICENSE`. All rights reserved, under your name or a
   company's?
3. Version numbering: the app shipped 0.2. Should the first MCP release be
   0.3, or 1.0?
4. Is `mujoco` in the required dependencies acceptable (except on Intel
   Macs, where it has no wheel)? It adds about 35 MB and is needed for
   `motion` and the controller.
