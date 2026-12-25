"""Where the fitted airflow engine (OpenFOAM) comes from, and how it is found and started.

OpenFOAM is GPL-3.0. It is a SEPARATE PROGRAM: never bundled, never imported, downloaded from its
publisher only when a person asks for it by running this file, and then only ever started as its
own process on files (docs/design/CFD_ENGINE.md). Everything about where it comes from is here,
so another source is a change to `SOURCES`.

    python3 cfd_fetch.py           says what was found
    python3 cfd_fetch.py --get     downloads it into Intuition CAD's own folder
    python3 cfd_fetch.py --remove  deletes what --get downloaded

A program already on the machine is used first (`find`). On a Mac the download is one person's
packaging of OpenFOAM, ad-hoc signed and not notarised: its app is never opened. Only the
read-only disk image inside is kept, attached for as long as something runs, and detached.

Nothing but the standard library: the runner (`cfd_engine.py`) and tests use it as it is."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

NAME = "OpenFOAM"


@dataclass(frozen=True)
class Source:
    """One release a machine can use. `sha256` is of the file named, as its publisher lists it."""
    version: str
    publisher: str
    download_mb: int
    disk_mb: int
    file: str
    sha256: str
    url: str = ""
    size: int = 0
    inner: str = ""             # the disk image inside the archive
    package: str = ""           # a conda package's exact build


#: Read 2026-12-24 from the GitHub API (repos/gerlero/openfoam-app/releases) and from
#: api.anaconda.org/package/conda-forge/openfoam. The Mac one was run; the Linux one was not.
SOURCES = {
    ("darwin", "arm64"): Source(
        "v2612", "github.com/gerlero/openfoam-app (release v2.3.1)", 265, 1220, "openfoam2612-app.zip",
        "1beed9c45049f9c2850ece57dee32a36f9cb575c110a3cee5f26128472b24808",
        "https://github.com/gerlero/openfoam-app/releases/download/v2.3.1/openfoam2612-app.zip", 264650953,
        inner="OpenFOAM-v2612.app/Contents/Resources/OpenFOAM-v2612.dmg"),
    ("linux", "x86_64"): Source(
        "v2412", "conda-forge", 126, 1500, "openfoam-2412-h946d6a9_1.conda",
        "9b9cfd55e21d999bb9b8895f607d3b2529550046ad15e030085d2caae56eb6a3",
        package="openfoam=2412=h946d6a9_1"),
}
#: The Mac build's own floor.
MAC_FLOOR = 15


class FetchError(RuntimeError):
    """It could not be fetched or started; the message says why."""


def machine():
    arch = platform.machine().lower()
    return sys.platform if sys.platform in ("darwin", "win32") else "linux", \
        {"amd64": "x86_64", "aarch64": "arm64"}.get(arch, arch)


def home() -> Path:
    """The folder the program and its runs live in: `AI_CAD_AIRFLOW_HOME`, else `airflow` in
    Intuition CAD's support folder; on a Mac beside it, for `Application Support` has a space
    and OpenFOAM takes none in a path."""
    named = os.environ.get("AI_CAD_AIRFLOW_HOME", "").strip()
    if named:
        return Path(named)
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Athena"
    elif os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Athena"
    else:
        base = Path.home() / ".local" / "share" / "Athena"
    return base / "airflow"


@dataclass(frozen=True)
class Program:
    """A usable OpenFOAM. *kind*: "image" (a disk image to attach), "tree" (a folder with
    etc/bashrc) or "conda" (an environment's folder)."""
    kind: str
    path: str
    version: str


def _version(text):
    """`v2612` in a name, or None. Only openfoam.com's releases are named so; openfoam.org's
    (`11`, `dev`) read different settings files and are not used."""
    got = re.search(r"v?(2[0-9](?:06|12))(?!\d)", str(text))
    return f"v{got.group(1)}" if got else None


def _as_program(path):
    path = Path(path)
    if path.suffix == ".app":
        images = sorted(path.glob("Contents/Resources/OpenFOAM*.dmg"))
        path = images[-1] if images else path
    if path.suffix == ".dmg" and path.is_file():
        return Program("image", str(path), _version(path.name) or "unknown")
    if (path / "conda-meta").is_dir() and (path / "bin" / "simpleFoam").is_file():
        meta = sorted((path / "conda-meta").glob("openfoam-*.json"))
        return Program("conda", str(path), _version(meta[-1].name if meta else "") or "unknown")
    if (path / "etc" / "bashrc").is_file():
        version = _version(path.name)
        if version is None:
            with contextlib.suppress(OSError):
                version = _version(re.search(r"^export WM_PROJECT_VERSION=(\S+)", (
                    path / "etc" / "bashrc").read_text(errors="replace"), re.M).group(1))
        return Program("tree", str(path), version) if version else None
    return None


def find() -> Program | None:
    """`AI_CAD_OPENFOAM` (a disk image, an app, an installation's folder or a conda environment)
    or nothing else when it is set; what --get downloaded; the environment this was started in;
    then the usual places."""
    named = os.environ.get("AI_CAD_OPENFOAM", "").strip()
    if named:
        return _as_program(named)
    places = []
    if home().is_dir():
        places += sorted(home().glob("OpenFOAM-v*.dmg"), reverse=True) + [home() / "conda"]
    if os.environ.get("WM_PROJECT_DIR"):
        places.append(Path(os.environ["WM_PROJECT_DIR"]))
    if os.environ.get("CONDA_PREFIX"):
        places.append(Path(os.environ["CONDA_PREFIX"]))
    if sys.platform == "darwin":
        for folder in (Path("/Applications"), Path.home() / "Applications"):
            places += sorted(folder.glob("OpenFOAM-v*.app"), reverse=True)
    elif os.name != "nt":
        for folder in ("/usr/lib/openfoam", "/opt", "/opt/OpenFOAM", str(Path.home() / "OpenFOAM")):
            places += sorted(Path(folder).glob("[oO]pen[fF][oO][aA][mM]*"), reverse=True)
        beside = shutil.which("simpleFoam")
        if beside:
            places.append(Path(beside).resolve().parents[1])
    for place in places:
        with contextlib.suppress(OSError):
            got = _as_program(place)
            if got:
                return got
    return None


def missing() -> str:
    """Why there is none, and what gets it."""
    named = os.environ.get("AI_CAD_OPENFOAM", "").strip()
    if named:
        return f"AI_CAD_OPENFOAM names {named}, which is no OpenFOAM this can use"
    source = SOURCES.get(machine())
    text = "the fitted airflow engine, OpenFOAM, is not on this computer. It is a separate program (GPL-3.0)"
    if source is None:
        return (f"{text}, and there is no download here for {' '.join(machine())}. One already installed is "
                f"used when AI_CAD_OPENFOAM names its folder. `engine: \"box\"` needs nothing more")
    return (f"{text}: about {source.download_mb} MB to download from {source.publisher} and "
            f"{source.disk_mb / 1000:.1f} GB on disk. It is fetched only when the person says so, with: "
            f"\"{_python()}\" \"{Path(__file__).resolve()}\" --get . `engine: \"box\"` needs nothing more")


def _python():
    for var in ("ATHENA_ENGINE_PYTHON", "AI_CAD_DYN_PYTHON"):
        if os.environ.get(var, "").strip():
            return os.environ[var].strip()
    return "python3" if "freecad" in os.path.basename(sys.executable).lower() else sys.executable


# ── starting it ─────────────────────────────────────────────────────────────

_SAY_ALL = r'''source "$FOAM_FILE" >/dev/null 2>&1
for v in $(compgen -e); do printf '%s=%s\0' "$v" "${!v}"; done'''


def _shell_env(file, extra=None):
    """The environment *file* sets when a shell reads it. `compgen` and `printf` are the shell's
    own: macOS strips DYLD_* from what its own programs (env, bash) are started with."""
    keep = {k: v for k, v in os.environ.items() if k in ("HOME", "USER", "LOGNAME", "LANG", "TMPDIR")}
    keep.update(PATH="/usr/bin:/bin:/usr/sbin:/sbin", FOAM_FILE=str(file), **(extra or {}))
    bash = shutil.which("bash") or "/bin/bash"
    done = subprocess.run([bash, "--noprofile", "--norc", "-c", _SAY_ALL], env=keep, capture_output=True,
                          stdin=subprocess.DEVNULL, timeout=60)
    out = dict(row.split("=", 1) for row in done.stdout.decode(errors="replace").split("\0") if "=" in row)
    out.pop("FOAM_FILE", None)
    if not out.get("WM_PROJECT_DIR"):
        raise FetchError(f"{file} did not set OpenFOAM up: "
                         f"{done.stderr.decode(errors='replace').strip()[-300:] or 'it set no WM_PROJECT_DIR'}")
    return out


def _attached(image):
    """Where *image* is already attached, or None."""
    done = subprocess.run(["hdiutil", "info", "-plist"], capture_output=True, stdin=subprocess.DEVNULL)
    with contextlib.suppress(Exception):
        for row in plistlib.loads(done.stdout).get("images", []):
            if os.path.realpath(row.get("image-path", "")) == os.path.realpath(image):
                for part in row.get("system-entities", []):
                    if part.get("mount-point"):
                        return part["mount-point"]
    return None


def alive(pid):
    try:
        os.kill(int(pid), 0)
    except (ProcessLookupError, ValueError):
        return False
    except PermissionError:
        return True
    return True


@contextlib.contextmanager
def _locked(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as fh:
        with contextlib.suppress(ImportError):
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX)
        yield


@contextlib.contextmanager
def _image(image):
    """The disk image attached read-only, out of the Finder's sight. The last user detaches it;
    one that was attached by somebody else is used where it is and left alone."""
    base = home() / "attached"
    users, lock, mount = base / "users", base / "lock", base / "volume"
    me = users / f"{os.getpid()}-{time.monotonic_ns()}"
    with _locked(lock):
        users.mkdir(parents=True, exist_ok=True)
        for row in list(users.iterdir()):
            if not alive(row.name.split("-")[0]):
                row.unlink(missing_ok=True)
        where = _attached(image)
        if where is None:
            mount.mkdir(parents=True, exist_ok=True)
            done = subprocess.run(["hdiutil", "attach", "-nobrowse", "-readonly", "-noautoopen", "-mountpoint",
                                   str(mount), str(image)], capture_output=True, text=True,
                                  stdin=subprocess.DEVNULL)
            if done.returncode:
                raise FetchError(f"the disk image {image} could not be attached: {done.stderr.strip()[-300:]}")
            where = str(mount)
        me.touch()
    try:
        yield where
    finally:
        with _locked(lock):
            me.unlink(missing_ok=True)
            if os.path.realpath(where) == os.path.realpath(mount) and not any(users.iterdir()):
                subprocess.run(["hdiutil", "detach", "-quiet", str(mount)], capture_output=True,
                               stdin=subprocess.DEVNULL)


#: Where a conda OpenFOAM's own programs look for the library their processes talk through. That
#: place is written in them and comes before LD_LIBRARY_PATH; next they look in `lib/dummy`,
#: whose stand-in cannot run side by side.
SIDE_BY_SIDE = Path("lib") / "sys-mpich"


def _side_by_side(root):
    """Give the environment at *root* its `lib/sys-mpich`. The 2412 build has that library in
    `lib/mpich-3.3` instead, so its programs found the stand-in (measured on Linux, 2026-12-25)."""
    if not (root / SIDE_BY_SIDE).exists():
        for lib in sorted((root / "lib").glob("mpich*/libPstream.so")):
            (root / SIDE_BY_SIDE).symlink_to(lib.parent.name)
            break


def _no_space(path):
    if re.search(r"\s", str(path)):
        raise FetchError(f"OpenFOAM cannot run from a path with a space in it, and {path} has one. "
                         "AI_CAD_AIRFLOW_HOME names another folder for it and its runs")


@contextlib.contextmanager
def ready(program):
    """(the environment its programs run in, the words that start *n* of one side by side)."""
    _no_space(home() if program.kind == "image" else program.path)
    _no_space(home())
    if program.kind == "image":
        with _image(program.path) as root:
            env = _shell_env(Path(root) / "etc" / "bashrc")
            inside = Path(root) / "env"
            env["PATH"] = f"{inside / 'bin'}:{env['PATH']}"
            # Open MPI has where it was built baked in; it is told where it is. Its socket's
            # path must be short, which macOS's own temporary folder is not
            env.update(OPAL_PREFIX=str(inside), PRTE_PREFIX=str(inside), PMIX_PREFIX=str(inside), TMPDIR="/tmp")
            yield env, lambda n: [str(inside / "bin" / "mpirun"), "--prefix", str(inside), "--bind-to", "none",
                                  "-np", str(n), "-x", "DYLD_LIBRARY_PATH"]
        return
    if program.kind == "conda":
        root = Path(program.path)
        env = _shell_env(root / "etc" / "conda" / "activate.d" / "openfoam_activate.sh",
                         {"CONDA_PREFIX": str(root)})
        env["PATH"] = f"{root / 'bin'}:{env['PATH']}"
        env["LD_LIBRARY_PATH"] = ":".join([str(root / "lib"), str(root / SIDE_BY_SIDE),
                                           str(root / "lib" / "dummy")])
        # its MPI tries every network card there is, and on some computers one refuses and the run
        # with it (2 of 14 Linux runners, 2026-12-25). Nothing here leaves this computer.
        env.update(UCX_TLS=os.environ.get("UCX_TLS", "self,sm,tcp"),
                   UCX_NET_DEVICES=os.environ.get("UCX_NET_DEVICES", "lo"))
        beside = (root / SIDE_BY_SIDE / "libPstream.so").is_file()      # else one core, and it is said
        yield env, (lambda n: [str(root / "bin" / "mpiexec"), "-n", str(n)]) if beside else None
        return
    env = _shell_env(Path(program.path) / "etc" / "bashrc")
    env.update(OMPI_ALLOW_RUN_AS_ROOT="1", OMPI_ALLOW_RUN_AS_ROOT_CONFIRM="1")  # a container's only user
    mpi = shutil.which("mpirun", path=env["PATH"]) or shutil.which("mpiexec", path=env["PATH"])
    yield env, (lambda n: [mpi, "-np", str(n)]) if mpi else None


# ── getting it ──────────────────────────────────────────────────────────────

def _tls():
    """The system's own certificates, or certifi's where Python was built with none."""
    import ssl
    context = ssl.create_default_context()
    if not context.cert_store_stats().get("x509_ca"):
        with contextlib.suppress(ImportError):
            import certifi
            context = ssl.create_default_context(cafile=certifi.where())
    return context


def _download(source, dest, say, opener=None):
    opener = opener or (lambda url: urllib.request.urlopen(url, timeout=60, context=_tls()))
    digest, got, shown = hashlib.sha256(), 0, -1
    try:
        with opener(source.url) as reply, open(dest, "wb") as out:
            while block := reply.read(1 << 20):
                out.write(block)
                digest.update(block)
                got += len(block)
                if got * 10 // source.size != shown:
                    shown = got * 10 // source.size
                    say(f"  {got / 1e6:.0f} of {source.size / 1e6:.0f} MB")
    except OSError as exc:
        dest.unlink(missing_ok=True)
        raise FetchError(f"the download of {source.url} failed: {exc}. Nothing was installed") from None
    if got != source.size or digest.hexdigest() != source.sha256:
        dest.unlink(missing_ok=True)
        raise FetchError(f"{source.file} is not the file its publisher lists ({got} bytes, SHA-256 "
                         f"{digest.hexdigest()[:16]}...; expected {source.size}, {source.sha256[:16]}...). It was "
                         f"deleted and nothing was installed")


def fetch(say=print, opener=None, source=None):
    """Download, check and unpack the pinned release into `home()`; the `Program`. Nothing is
    installed anywhere else."""
    source = source or SOURCES.get(machine())
    if source is None:
        raise FetchError(missing())
    folder = home()
    _no_space(folder)
    folder.mkdir(parents=True, exist_ok=True)
    room = shutil.disk_usage(folder).free / 1e6
    if room < source.download_mb + source.disk_mb:
        raise FetchError(f"{room:.0f} MB is free in {folder}; about {source.download_mb + source.disk_mb} MB is "
                         f"needed while it is unpacked")
    if source.package:
        return _fetch_conda(source, folder, say)
    with contextlib.suppress(ValueError, IndexError):
        if int(platform.mac_ver()[0].split(".")[0]) < MAC_FLOOR:
            raise FetchError(f"this build needs macOS {MAC_FLOOR} or later")
    part, image = folder / (source.file + ".part"), folder / Path(source.inner).name
    say(f"Downloading {NAME} {source.version} ({source.download_mb} MB) from {source.url}")
    _download(source, part, say, opener)
    say("Checked against its published SHA-256. Unpacking its disk image...")
    try:
        with zipfile.ZipFile(part) as archive, archive.open(source.inner) as src, \
                open(f"{image}.part", "wb") as out:
            shutil.copyfileobj(src, out, 1 << 20)
        os.replace(f"{image}.part", image)
    except (KeyError, zipfile.BadZipFile, OSError) as exc:
        raise FetchError(f"{source.file} could not be unpacked: {exc}") from None
    finally:
        part.unlink(missing_ok=True)
        Path(f"{image}.part").unlink(missing_ok=True)
    program = _as_program(image)
    _starts(program)
    say(f"{NAME} is at {image}")
    return program


def _fetch_conda(source, folder, say):
    tool = shutil.which("micromamba") or shutil.which("mamba") or shutil.which("conda")
    beside = Path.home() / ".local" / "bin" / "micromamba"
    tool = tool or (str(beside) if beside.is_file() else None)
    if tool is None:
        raise FetchError("on Linux it comes from conda-forge, and there is no micromamba, mamba or conda here to get "
                         "it with (tools/cloud_setup.sh installs micromamba). An OpenFOAM installed any other way is "
                         "used when AI_CAD_OPENFOAM names its folder")
    into = folder / "conda"
    shutil.rmtree(into, ignore_errors=True)
    say(f"Getting {source.package} from conda-forge into {into}")
    done = subprocess.run([tool, "create", "-y", "-q", "-p", str(into), "-c", "conda-forge", "--override-channels",
                           source.package], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if done.returncode:
        shutil.rmtree(into, ignore_errors=True)
        raise FetchError(f"{Path(tool).name} could not get it: {(done.stderr or done.stdout).strip()[-400:]}")
    meta = sorted((into / "conda-meta").glob("openfoam-*.json"))
    if not meta or json.loads(meta[-1].read_text()).get("sha256") != source.sha256:
        shutil.rmtree(into, ignore_errors=True)
        raise FetchError(f"the package that came is not {source.file} as conda-forge listed it. It was deleted")
    _side_by_side(into)
    program = _as_program(into)
    _starts(program)
    say(f"{NAME} is at {into}")
    return program


def _starts(program):
    with ready(program) as (env, _):
        exe = shutil.which("simpleFoam", path=env["PATH"])
        if exe is None:
            raise FetchError("simpleFoam is not in it")
        done = subprocess.run([exe, "-help"], env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                              timeout=300)
        if done.returncode:
            raise FetchError(f"it does not start on this computer: {(done.stderr or done.stdout).strip()[-300:]}")


def remove(say=print):
    """Delete what `fetch` put in `home()`. Finished runs stay."""
    gone = [p for p in [*home().glob("OpenFOAM-v*.dmg"), home() / "conda"] if p.exists()]
    for path in gone:
        shutil.rmtree(path) if path.is_dir() else path.unlink()
        say(f"Removed {path}")
    return bool(gone)


def main(argv):
    try:
        if "--get" in argv:
            have = find()
            if have:
                print(f"{NAME} {have.version} is already here: {have.path}")
            else:
                fetch()
        elif "--remove" in argv:
            remove() or print("Nothing to remove.")
        else:
            have = find()
            print(f"{NAME} {have.version}: {have.path}" if have else missing())
    except FetchError as exc:
        print(exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
