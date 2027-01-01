"""The optional native library (`native/`, Rust), loaded with ctypes.

`load()` gives the library or None. Every caller has a numpy path that runs
when it is None: no library, `AI_CAD_NATIVE=0`, one built for another
interface, or one this machine will not load. `AI_CAD_NATIVE_LIB` names a
library file; else a checkout's own build, else the one the wheel carries for
this platform (`native/lib/<platform>/`, built by native.yml). No FreeCAD.
"""
import ctypes
import os
import platform
import sys
from pathlib import Path

ABI = 1
_loaded = {}


def _name():
    if sys.platform == "win32":
        return "athena_native.dll"
    return "libathena_native." + ("dylib" if sys.platform == "darwin" else "so")


def path():
    """Where the library is looked for."""
    stated = os.environ.get("AI_CAD_NATIVE_LIB")
    if stated:
        return Path(stated)
    root = Path(__file__).resolve().parents[2] / "native"
    built = root / "target" / "release" / _name()
    return built if built.is_file() else root / "lib" / tag() / _name()


def tag():
    """The folder of this platform's library: one of `hatch_build.NATIVE`'s."""
    system = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
    machine = platform.machine().lower()
    machine = {"amd64": "x86_64", "arm64": "aarch64"}.get(machine, machine)
    return f"{system}-{machine}"


def load():
    if os.environ.get("AI_CAD_NATIVE") == "0":
        return None
    at = path()
    if at not in _loaded:
        lib = None
        try:
            if at.is_file():
                lib = ctypes.CDLL(str(at))
                lib.athena_abi.restype = ctypes.c_uint32
                if lib.athena_abi() != ABI:
                    lib = None
        except (OSError, AttributeError):
            lib = None
        _loaded[at] = lib
    return _loaded[at]
