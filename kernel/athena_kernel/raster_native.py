"""The renderers' hot loops in the native library (`native/src/raster.rs`).

Each function answers None when the library is not there (`native.load`) or the
arrays are not what the Rust reads, and the caller runs its numpy code, which
is the reference. `AI_CAD_NATIVE_THREADS` sets the threads of `light`,
`backdrop` and `finish`; no answer depends on them. No FreeCAD.
"""
import ctypes
import os

from . import native

try:
    import numpy as np
except Exception:                        # pragma: no cover - bundle has it
    np = None

_bound = set()


def _library():
    lib = native.load()
    if lib is None or np is None:
        return None
    if lib not in _bound:
        try:
            ptr, size, real = ctypes.c_void_p, ctypes.c_size_t, ctypes.c_double
            for name in ("athena_raster_visible_f32", "athena_raster_visible_f64"):
                getattr(lib, name).argtypes = [ptr, size, ptr, ptr, size, size, size, real, real, ptr]
            lib.athena_raster_depth.argtypes = [ptr, size, ctypes.c_uint32, real, real, ptr, ptr]
            lib.athena_raster_light.argtypes = [ptr, ptr, size, ptr, size, size, size,
                                                ptr, ptr, ptr, size]
            lib.athena_raster_backdrop.argtypes = [ptr, size, size, ptr, ptr, ptr, size]
            lib.athena_raster_finish.argtypes = [ptr, size, size, size, ptr, size]
        except AttributeError:           # built before this file's functions
            return None
        _bound.add(lib)
    return lib


def _threads():
    try:
        return max(0, int(os.environ.get("AI_CAD_NATIVE_THREADS") or 0))
    except ValueError:
        return 0


def _ready(a, dtype, shape):
    """*a* is exactly the block of memory the Rust reads."""
    return (isinstance(a, np.ndarray) and a.dtype == dtype and a.flags.c_contiguous
            and a.ndim == len(shape) and all(n is None or a.shape[i] == n
                                             for i, n in enumerate(shape)))


def visible(screen, triangles, closed, shape, depth_range):
    """`render._visible`'s buffer (flat, int64), or None."""
    lib = _library()
    if lib is None:
        return None
    height, width = (int(v) for v in shape)
    closed = np.ascontiguousarray(closed, dtype=np.bool_)
    if screen.dtype not in (np.float32, np.float64) or height < 0 or width < 0:
        return None
    screen = np.ascontiguousarray(screen)
    triangles = np.ascontiguousarray(triangles, dtype=np.int64)
    if not (_ready(screen, screen.dtype, (None, 3)) and _ready(triangles, np.int64, (None, 3))
            and _ready(closed, np.bool_, (len(triangles),))) or not np.isfinite(screen).all():
        return None
    # an index out of range is refused by the Rust
    buffer = np.zeros(height * width, dtype=np.int64)
    fn = lib.athena_raster_visible_f32 if screen.dtype == np.float32 \
        else lib.athena_raster_visible_f64
    failed = fn(screen.ctypes.data, len(screen), triangles.ctypes.data, closed.ctypes.data,
                len(triangles), height, width, float(depth_range[0]), float(depth_range[1]),
                buffer.ctypes.data)
    return None if failed else buffer


def depth(buffer, bits, unit, low, under=None):
    """The depth picture (flat, float32) a buffer of `visible` stands for, or
    None; *under* is one drawn before, of what stands still."""
    lib = _library()
    if lib is None or not _ready(buffer, np.int64, (None,)) \
            or under is not None and not _ready(under, np.float32, buffer.shape):
        return None
    out = np.empty(len(buffer), dtype=np.float32)
    failed = lib.athena_raster_depth(buffer.ctypes.data, len(buffer), bits, unit, low,
                                     None if under is None else under.ctypes.data,
                                     out.ctypes.data)
    return None if failed else out


class Map(ctypes.Structure):
    """One direction of light and its depth picture, as the Rust reads it."""
    _fields_ = [(n, ctypes.c_float * 3) for n in ("way", "right", "up", "toward")] \
        + [(n, ctypes.c_float) for n in ("u0", "v0", "scale", "off", "near")] \
        + [("side", ctypes.c_int32), ("depth", ctypes.c_void_p)]


def maps(ways, pictures):
    """The array `light` takes, or None. It points into the pictures' depths:
    keep them alive as long as it."""
    if _library() is None:
        return None
    out = (Map * len(pictures))()
    for m, way, p in zip(out, ways, pictures):
        if not _ready(p.depth, np.float32, (p.side * p.side,)):
            return None
        for name, value in (("way", way), ("right", p.right), ("up", p.up), ("toward", p.toward)):
            getattr(m, name)[:] = [float(v) for v in value]
        m.u0, m.v0, m.scale = p.u0, p.v0, p.scale
        m.off, m.near = 1.6 * p.texel, 0.8 * p.texel
        m.side, m.depth = p.side, p.depth.ctypes.data
    return out


def light(points, normals, table, skies, keys):
    """(sky, key, rim) at each point, or None."""
    lib = _library()
    if lib is None or table is None or not _ready(points, np.float32, (None, 3)) \
            or not _ready(normals, np.float32, (len(points), 3)):
        return None
    out = [np.empty(len(points), dtype=np.float32) for _ in range(3)]
    failed = lib.athena_raster_light(points.ctypes.data, normals.ctypes.data, len(points), table,
                                     len(table), skies, keys, *(a.ctypes.data for a in out),
                                     _threads())
    return None if failed else tuple(out)


def backdrop(canvas, height, width, inner, outer, floor=None):
    """Fill *canvas* (pixels, 3) with the backdrop under the table's light
    *floor*; False if the caller must."""
    lib = _library()
    if lib is None or not _ready(canvas, np.float32, (height * width, 3)) \
            or not (_ready(inner, np.float32, (3,)) and _ready(outer, np.float32, (3,))) \
            or floor is not None and not _ready(floor, np.float32, (height * width,)):
        return False
    return not lib.athena_raster_backdrop(
        canvas.ctypes.data, height, width, inner.ctypes.data, outer.ctypes.data,
        None if floor is None else floor.ctypes.data, _threads())


def finish(canvas, height, width, s):
    """The finished picture (uint8, height / s, width / s, 3) of a canvas of
    light, or None."""
    lib = _library()
    if lib is None or s not in (1, 2) or height % s or width % s \
            or not _ready(canvas, np.float32, (height * width, 3)):
        return None
    out = np.empty((height // s, width // s, 3), dtype=np.uint8)
    failed = lib.athena_raster_finish(canvas.ctypes.data, height, width, s, out.ctypes.data,
                                      _threads())
    return None if failed else out
