"""The optional native library (`native/`, Rust), loaded with ctypes.

`load()` gives the library or None. Every caller has a numpy path that runs
when it is None: no library is built, `AI_CAD_NATIVE=0`, or one built for
another interface. `AI_CAD_NATIVE_LIB` names a library file. No FreeCAD.
"""
import ctypes
import os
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
    return Path(__file__).resolve().parents[2] / "native" / "target" / "release" / _name()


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
