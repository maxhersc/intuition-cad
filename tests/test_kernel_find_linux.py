"""kernel_client.find_kernel off macOS (docs/LINUX.md).

Cloud Claude Code sessions are Linux containers. Before this, `find_kernel`
looked only for a `FreeCAD*.app` under the macOS support folder and
/Applications, so on Linux it found nothing, every kernel test printed SKIP and
passed, and a session could test almost nothing that matters. These cases
build each Linux layout in a throwaway HOME and pin the order it is searched in:

  AI_CAD_KERNEL (a file, or a folder holding one of the layouts)
  > the app's own kernel (macOS layout, any platform)
  > ~/.local/share/Athena/kernel (an env prefix, an unpacked AppImage, or
    either one folder down, newest name first)
  > `freecadcmd` / `FreeCADCmd` on PATH
  > a conda environment (CONDA_PREFIX, then MAMBA_ROOT_PREFIX's envs, ...).

And that macOS is untouched: with `sys.platform` set to darwin, the same Linux
layouts are NOT found and the hint names the macOS folder.

No kernel is started; the "programs" are empty executable files.
"""

import os
import sys
import tempfile
from pathlib import Path

from _harness import check, report, section

import kernel_client

if os.name == "nt":
    print("SKIP  the Linux layouts are links and executable bits, which Windows has none of "
          "(tests/test_windows.py is Windows' own)")
    raise SystemExit(0)


def _exe(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n")
    path.chmod(0o755)
    return path


class Env:
    def __init__(self, **values):
        self.values, self.saved = values, {}

    def __enter__(self):
        for k, v in self.values.items():
            self.saved[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return self

    def __exit__(self, *exc):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


work = Path(tempfile.mkdtemp(prefix="find-kernel-"))
home = work / "home"
home.mkdir()
empty_bin = work / "empty-bin"
empty_bin.mkdir()
# A PATH with nothing on it but the empty folder, so the machine's own
# freecadcmd (the cloud setup puts none on PATH, a person might) cannot answer.
BASE = dict(HOME=str(home), PATH=str(empty_bin), AI_CAD_KERNEL=None,
            CONDA_PREFIX=None, MAMBA_ROOT_PREFIX=None, CONDA_ROOT=None)



def E(**values):
    """The base environment with some of it changed."""
    return Env(**{**BASE, **values})


saved_platform = sys.platform
saved_search = kernel_client._SEARCH
try:
    sys.platform = "linux"
    # The macOS folders are searched on every platform; on a Mac that has a
    # kernel they would answer first, so the Linux cases search none of them.
    kernel_client._SEARCH = ()
    support = home / ".local" / "share" / "Athena" / "kernel"

    section("nothing installed")
    with E():
        found = kernel_client.find_kernel()
        hint = kernel_client.install_hint()
    # /opt/conda is the one fixed path outside HOME; a machine that has a
    # FreeCAD there finds it, which is right, so only an empty one is pinned.
    if not Path("/opt/conda/bin/freecadcmd").exists():
        check("none found in an empty home", found is None, found)
    check("the hint names the setup script and the folder",
          "tools/cloud_setup.sh" in hint and str(support) in hint, hint)
    check("the hint names `uvx intuition-cad kernel` first, for an installed copy",
          hint.index("uvx intuition-cad kernel") < hint.index("tools/cloud_setup.sh"), hint)
    check("the hint names AI_CAD_KERNEL and docs/LINUX.md",
          "AI_CAD_KERNEL" in hint and "docs/LINUX.md" in hint, hint)

    section("a conda environment")
    env = home / "micromamba" / "envs" / "freecad"
    conda_exe = _exe(env / "bin" / "freecadcmd")
    with E():
        check("an env under ~/micromamba/envs is found",
              kernel_client.find_kernel() == conda_exe, kernel_client.find_kernel())
    mamba_root = work / "mroot"
    rooted = _exe(mamba_root / "envs" / "cad" / "bin" / "FreeCADCmd")
    with E(MAMBA_ROOT_PREFIX=str(mamba_root)):
        got = kernel_client.find_kernel()
        check("MAMBA_ROOT_PREFIX's envs come before the home folder's, FreeCADCmd too",
              got is not None and os.path.samefile(got, rooted), got)
    active = _exe(work / "active" / "bin" / "freecadcmd")
    with E(CONDA_PREFIX=str(work / "active"),
             MAMBA_ROOT_PREFIX=str(mamba_root)):
        check("the active environment (CONDA_PREFIX) comes first among them",
              kernel_client.find_kernel() == active, kernel_client.find_kernel())
    not_exec = work / "noexec" / "bin" / "freecadcmd"
    not_exec.parent.mkdir(parents=True)
    not_exec.write_text("")
    with E(CONDA_PREFIX=str(work / "noexec")):
        check("a file that cannot be run is passed over",
              kernel_client.find_kernel() == conda_exe, kernel_client.find_kernel())

    section("PATH")
    on_path = _exe(work / "pathbin" / "freecadcmd")
    with E(PATH=f"{work / 'pathbin'}{os.pathsep}{empty_bin}"):
        check("freecadcmd on PATH beats a conda environment",
              kernel_client.find_kernel() == on_path, kernel_client.find_kernel())

    section("Intuition CAD's own kernel folder")
    appimage = _exe(support / "FreeCAD_1.0" / "squashfs-root" / "usr" / "bin" / "freecadcmd")
    with E(PATH=f"{work / 'pathbin'}{os.pathsep}{empty_bin}"):
        check("an AppImage unpacked one folder down beats PATH",
              kernel_client.find_kernel() == appimage, kernel_client.find_kernel())
    newer = _exe(support / "FreeCAD_1.1" / "squashfs-root" / "usr" / "bin" / "freecadcmd")
    with E():
        check("the newest name wins, as FreeCAD*.app does on macOS",
              kernel_client.find_kernel() == newer, kernel_client.find_kernel())
    prefix = _exe(support / "bin" / "freecadcmd")
    with E():
        check("the folder itself as an environment prefix comes first",
              kernel_client.find_kernel() == prefix, kernel_client.find_kernel())

    section("AI_CAD_KERNEL still wins")
    named = _exe(work / "named" / "freecadcmd")
    with E(AI_CAD_KERNEL=str(named)):
        check("a file", kernel_client.find_kernel() == named)
    unpacked = _exe(work / "img" / "squashfs-root" / "usr" / "bin" / "FreeCADCmd")
    with E(AI_CAD_KERNEL=str(work / "img")):
        got = kernel_client.find_kernel()
        # samefile: a case-insensitive disk (a Mac's) answers the lowercase
        # name first for the same file.
        check("a folder holding an unpacked AppImage",
              got is not None and os.path.samefile(got, unpacked), got)
    with E(AI_CAD_KERNEL=str(work / "absent")):
        check("one that is not there is None, not a search",
              kernel_client.find_kernel() is None)

    section("macOS is unchanged")
    sys.platform = "darwin"
    kernel_client._SEARCH = (home / "Library" / "Application Support" / "Athena" / "kernel",)
    with E(PATH=f"{work / 'pathbin'}{os.pathsep}{empty_bin}"):
        check("no Linux layout is searched on macOS",
              kernel_client.find_kernel() is None, kernel_client.find_kernel())
        with Env(AI_CAD_KERNEL=str(work / "img")):
            check("an AI_CAD_KERNEL folder is read only as FreeCAD.app's layout",
                  kernel_client.find_kernel() == work / "img")
        hint = kernel_client.install_hint()
    check("the macOS hint names `uvx intuition-cad kernel`, AI_CAD_KERNEL and the folder",
          "uvx intuition-cad kernel" in hint and "AI_CAD_KERNEL" in hint
          and str(kernel_client._SEARCH[0]) in hint, hint)
    mac_app = _exe(kernel_client._SEARCH[0] / "FreeCAD.app" / "Contents" / "Resources"
                   / "bin" / "freecadcmd")
    with E():
        check("and FreeCAD.app under the support folder is still found",
              kernel_client.find_kernel() == mac_app, kernel_client.find_kernel())
finally:
    sys.platform = saved_platform
    kernel_client._SEARCH = saved_search

raise SystemExit(report(min_checks=17))
