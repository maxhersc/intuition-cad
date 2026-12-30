# Windows (x86_64)

Most people who use CAD use Windows. Until 2026-12-13 `kernel_fetch` covered
only macOS and Linux, and several pieces of the server assumed POSIX. This note
says what was changed so that `uvx --from <wheel URL> intuition-cad install`
can work on Windows 10 and 11 (x86_64).

**Tested since 2026-12-22 on GitHub's Windows Server machines**
(`.github/workflows/windows.yml`), and since 2026-12-30 **no release is made
until it passes** (`RELEASING.md`): the whole suite, with the real FreeCAD
archive downloaded and unpacked as an install does it, the real server over
stdio, gmsh, CalculiX and MuJoCo. That found and fixed: a save lost when another
program had the file open (`portable.replace`), labels with no font, an entry
naming a `uvx.exe` that is gone, and paths shown with `\\`. **Still not tried: a
person's own Windows 10 or 11 PC, a real Claude Code or other client there, and
a slicer opened on a print file.** Where the text below says something was not
verified on Windows, it was written before that.

**Found there on 2026-12-30** and fixed: `stress` read 0 N at every joint
(Windows' kernel brings CalculiX 2.22; `docs/sim/fem-joints.md`); writers of
`electrical.json` were refused after 30 s because each loaded the parts library
with the lock held; the kernel started ahead of need was not stopped with the
server, which left its folder on the disk.

## 1. What was changed

**The kernel download** (`kernel_fetch.py`). FreeCAD 1.1.4's **portable
archive**, `FreeCAD_1.1.4-Windows-x86_64-py311.7z` (418,088,341 bytes,
SHA-256 `4828741f…f4d6d`), from FreeCAD's own GitHub release, pinned like the
four others. The portable archive was chosen over the installer
(`…-installer.exe`): it needs no administrator, writes nothing outside
Intuition CAD's folder, and can be unpacked without running FreeCAD's code.

- **Where the size and digest came from.** The four existing entries were read
  from GitHub's API (`gh api repos/FreeCAD/FreeCAD/releases/tags/1.1.4`). This
  session could not reach that API (HTTP 403 for that repository). So the size
  is the `Content-Length` GitHub's release download served, and the SHA-256 was
  computed here over the whole file downloaded from
  `https://github.com/FreeCAD/FreeCAD/releases/download/1.1.4/`. The same route
  gave the Linux AppImage's pinned size (820,812,280) exactly. **The digest has
  not been compared with GitHub's own `digest` field** (section 4, step 1).
- **The archive's layout, read from the file itself** (38,796 entries): one top
  folder, `FreeCAD_1.1.4-Windows-x86_64-py311/`, holding `bin/freecadcmd.exe`
  (the program `find_kernel` wants), `bin/gmsh.exe` and `bin/ccx.exe` (so
  `simulate stress` finds both beside the kernel, as on macOS),
  `bin/python.exe`, `bin/Lib/site-packages/shapely/` (the print check's 2-D
  geometry) and `Mod/`. There is also a `FreeCADCmd.exe` at the top: a 129 KB
  launcher; the one in `bin/` is used. It is LZMA2 + LZMA with the BCJ2 filter,
  solid. It unpacks to **2.3 GB**, so the free space asked for on Windows is 7
  times the download (`SPACE_FACTORS`), not 5.
- **The unpack.** Windows 10 (1803 and later) and 11 carry `tar.exe` in
  `System32`: it is bsdtar, built on libarchive, which reads 7z. It is called
  **by its path** (`%SYSTEMROOT%\System32\tar.exe`): a `tar` found on PATH first
  may be Git for Windows' GNU tar, which cannot read 7z. Else a `7z` / `7za` on
  PATH (7-Zip), else a `bsdtar`. With none, the error says to install 7-Zip or
  unpack by hand and set `AI_CAD_KERNEL`. libarchive 3.7.2 (Ubuntu's) unpacked
  **every entry** of the real archive here, BCJ2 included.
- **Where it goes:** `%LOCALAPPDATA%\Athena\kernel\FreeCAD-1.1.4\`, with the
  archive's top folder dropped, so the program is
  `...\FreeCAD-1.1.4\bin\freecadcmd.exe`. Dropping it keeps paths short: the
  archive's longest entry is 183 characters, and Windows' classic limit is 260.
  It is unpacked into a scratch folder named `.x` beside the target first, for
  the same reason.

**The support folder** (`portable.support_dir`, which `paths.support_dir`
returns): `%LOCALAPPDATA%\Athena` (`~\AppData\Local\Athena` when the variable is
missing). LOCAL, not roaming: the kernel alone is 2.3 GB. The name stays
`Athena` (CLAUDE.md: renaming it loses data). The kernel's private settings are
`kernel-home` inside it, as on the other platforms (`kernel_client.private_home`
now asks `paths.support_dir()` instead of repeating the macOS and Linux paths),
and so is the person's own parts library, `parts` inside it
(`parts_library.user_parts_dir`, which repeated them too).

**Finding the kernel** (`kernel_client._find_windows`), after `AI_CAD_KERNEL`
and an app bundle's kernel, as on Linux:
1. Intuition CAD's kernel folder (`kernel_dir()`), the folder itself then each
   folder in it, newest name first (`bin\freecadcmd.exe`);
2. `freecadcmd` on PATH (`shutil.which` tries `.exe`);
3. FreeCAD's own installer: `%PROGRAMFILES%\FreeCAD*` (all users), then
   `%LOCALAPPDATA%\Programs\FreeCAD*` (one user), newest name first;
4. a conda environment (`CONDA_PREFIX`), whose programs are in `Library\bin`.

`AI_CAD_KERNEL` may name the program or a folder holding `bin\freecadcmd.exe`.
The hint when none is found names `intuition-cad kernel`, the folder,
`AI_CAD_KERNEL` and this note.

**Asking whether a process is alive** (`portable.pid_alive`). Two places
(`kernel_client._design_store`, `athena_mcp._clean_stale_pools`) asked with
`os.kill(pid, 0)` before deleting a dead server's folder. **On Windows
`os.kill` with any signal but the two console events calls `TerminateProcess`**:
asking would have KILLED whatever process had that id. Windows now asks
`OpenProcess` + `GetExitCodeProcess` (STILL_ACTIVE is alive; no such process is
dead; access denied is "cannot tell"), and a folder is deleted only when its
process is known to be gone, on every platform.

**The contract's and the electrical record's lock** (`project_contract.locked`,
through `portable.try_lock` / `unlock`): `fcntl.flock` on POSIX, and on Windows
`msvcrt.locking` on the lock file's first byte, non-blocking, retried until
`LOCK_SECONDS`. Before, Windows had no lock at all (`fcntl` was None there), so
two agents in two server processes would have lost each other's edits.

**No console windows** (`portable.popen_flags`, and the same one line in the
kernel's code, which does not import the repository's modules): the kernel,
`gmsh`, `ccx`, the dynamics engine and a controller are started with
`CREATE_NO_WINDOW` on Windows. A console program started by a process with no
console (Claude Desktop starts the server that way) otherwise opens a window
of its own for every run.

**The controller's pipe** (`dyn_control._Pipe`): it waited for a line with
`select.select`, which on Windows takes sockets only. There a thread reads the
pipe into a queue and the wait is on the queue; POSIX keeps `select`.

**gmsh and ccx** (`fem.find_tool`, `athena_mcp_cli._solver` for `doctor`):
`gmsh.exe` / `ccx.exe` are looked for beside the kernel first on Windows.

**stdin and stdout of the protocol**: every protocol stream opened with
`os.fdopen` (the MCP server's replies, the kernel's, the controller host's) is
opened with `newline="\n"`, so Windows' text mode does not end each line
`\r\n`; and the MCP server reads stdin as UTF-8 (`mcp_stdio.utf8_stdin`),
because Python on Windows reads a pipe in the ANSI code page unless UTF-8 mode
is on, which would garble `°` or `Ø` in a request. `os.dup` / `os.dup2` (the
fd 1 → stderr rule) exist on Windows and are unchanged.

**`install`** (`athena_mcp_cli.py`): Claude Code is registered the same way
(`claude mcp add -s user intuition-cad -- uvx --from <wheel URL> intuition-cad
serve`; `shutil.which("claude")` finds `claude.exe` or npm's `claude.cmd`).
Claude Desktop's config is `%APPDATA%\Claude\claude_desktop_config.json`, the
place MCP's own documentation gives for Windows. The checkout's printed hints
say `python`, not `python3`, on Windows.

**Dependencies:** `pillow` 13.0.0, `mujoco-core` / `mujoco-studio` 4.1.0,
`numpy` 2.5.5, `glfw` and `coacd` 1.0.14 all have Python 3.14 `win_amd64`
wheels on PyPI (checked 2026-12-13), so `pyproject.toml` needs no marker for
Windows. The wheel itself is pure Python.

## 2. Tests (all on Linux, the platform faked)

- `tests/test_windows.py`: `sys.platform = "win32"` for every path decision
  (support folder, kernel search in each of its places, Claude Desktop's
  config, `doctor`'s `ccx.exe`); a fake `kernel32` for `pid_alive` (alive,
  exited, no such process, denied, unreadable exit code, and that `os.kill` is
  never reached), with the two callers deleting only a dead process's folder; a
  fake `msvcrt` for the lock (one byte, at the file's start, released), the real
  `flock` contending between two handles, and `locked` waiting then saying so;
  `fem.find_tool` finding `bin\gmsh.exe` beside a fake `freecadcmd.exe`; the
  controller's threaded pipe against a real echo process (a line back whole, a
  timeout, the end); a cp1252 pipe read as UTF-8; and source checks that every
  protocol stdout is `newline="\n"` and every child gets `CREATE_NO_WINDOW`.
- `tests/test_kernel_fetch.py`: Windows is pinned and is the `.7z`; AMD64 maps
  to it and ARM64 is said; the archive is unpacked by a fake `tar.exe`
  (`-xf A -C D`) and a fake 7-Zip (`x -y -oD A`) that lay out the real top
  folder, the top folder is dropped, nothing is left behind, `find_kernel` finds
  the result; `System32\tar.exe` is chosen before a `7z` on PATH; no unpacker,
  and an unpacker that fails, are each said with the installed kernel left in
  place; and **when the host has libarchive's `bsdtar`, a real small `.7z` made
  by it is fetched and unpacked** (it ran in this session; a host without
  `bsdtar` prints SKIP).

Each new check was broken on purpose and failed: `pid_alive` without its
Windows branch, the support folder without `LOCALAPPDATA`, the unpack without
dropping the top folder, the threaded pipe waiting without a limit, stdin left
in the ANSI code page.

## 3. NOT VERIFIED (no Windows machine ran any of it)

- That FreeCAD 1.1.4's `bin\freecadcmd.exe` starts `kernel\main.py` headless,
  answers the protocol, and builds a part. Everything about the kernel on
  Windows is read from the archive's listing, not from running it.
- That the SHA-256 above is GitHub's own (it is the one computed over the file
  this session downloaded; section 4, step 1).
- Windows' own `tar.exe` reading this archive (BCJ2): libarchive 3.7.2 on Linux
  read it; the version in a given Windows build was not tried. Nor the
  260-character path limit in practice (a user name over about 30 characters
  is the risk).
- `msvcrt.locking` between two real server processes; `OpenProcess` /
  `GetExitCodeProcess` through real `ctypes`; `CREATE_NO_WINDOW` suppressing
  the windows; the threaded controller pipe with a real controller.
- `simulate stress` with the archive's `gmsh.exe` and `ccx.exe`; `simulate
  motion` with MuJoCo's Windows wheel; the print check's `shapely` inside the
  kernel's Python.
- `claude mcp add` run through `claude.cmd`, and arguments with spaces passed
  to it; Claude Desktop reading `%APPDATA%\Claude\claude_desktop_config.json`
  and which folder it starts the server in.
- `uvx` installing the wheel and Python 3.14 on Windows; `doctor`'s output.
- Replacing a kernel while it runs (`intuition-cad kernel --replace`): Windows
  refuses to rename a folder whose program is running; stop the server first.
- An atomic write (`os.replace`) over a file another process has open, which
  Windows refuses where POSIX does not (the contract, the electrical record,
  build records).
- Left as they were, being off the product's path: `baseline_run.py` (a
  research runner, `os.killpg`), `git_repo.py`'s askpass `#!/bin/sh` script
  (the `git` tool is not offered over MCP), `tools/cloud_setup.sh` (Linux).
- Windows on ARM: FreeCAD publishes no build; the error says so.

## 4. How the owner can verify on a Windows machine

1. Confirm the pin against GitHub (any machine with `gh`):

   ```
   gh api repos/FreeCAD/FreeCAD/releases/tags/1.1.4 --jq ".assets[] | select(.name | test(\"Windows-x86_64-py311.7z$\")) | [.size, .digest]"
   ```

   It should print `418088341` and `sha256:4828741fc91ee37fafcdb97a1abacb18b04ba451ac4372d9ff7a7349b36f4d6d`.
2. On Windows 10 or 11, from a checkout of this branch, in PowerShell:

   ```
   py -3.14 -m pip install -r requirements.txt
   py -3.14 kernel_fetch.py
   py -3.14 athena_mcp.py doctor
   ```

   `kernel_fetch.py` should download, check and unpack into
   `%LOCALAPPDATA%\Athena\kernel\FreeCAD-1.1.4\`; `doctor` should say the kernel
   starts and answers and find `gmsh.exe` and `ccx.exe`, with **no console
   window opening**.
3. The suite: `py -3.14 tests\run_tests.py` (long: the kernel modules build real
   parts). The first to read: `test_windows` (now on the real platform, the
   `nt` branches take the real `msvcrt` and `kernel32`), `test_kernel`,
   `test_kernel_stress` (gmsh and ccx), `test_interfaces` (the multi-process
   lock race: six processes, nothing lost), `test_kernel_athena_mcp` (the real
   server over stdio).
4. Register it: `py -3.14 athena_mcp.py install` (Claude Code), then open
   Claude Code in a project folder and ask it to build a 40 mm cube.
5. Once a wheel is released: `uvx --from <wheel URL> intuition-cad install` on
   a Windows machine with nothing else installed.
