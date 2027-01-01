"""`voxel_flow`'s hot loops in the native library (`native/src/flow.rs`), where there is one.

`voxel_flow` asks `library()` once for each solver and keeps its numpy path for when it is None.
What goes over is checked HERE: every array's shape, type and layout, since the library trusts
its pointers. The momentum balances and the pressure's preconditioner come back the same to the
last bit as numpy's (docs/sim/cooling.md). No FreeCAD."""
import ctypes
import os
from ctypes import POINTER, c_double, c_int, c_size_t, c_void_p

import numpy as np

from . import native

F64, I32, I8, BOOL = np.float64, np.int32, np.int8, np.bool_


class _Level(ctypes.Structure):
    _fields_ = [("n", c_size_t), ("m", c_size_t)] + [(k, c_void_p) for k in (
        "matrix", "weight", "group", "first", "member", "b", "x", "y")]


class _Balance(ctypes.Structure):
    _fields_ = [("axis", c_size_t), ("n", c_size_t * 3), ("sweeps", c_size_t), ("dt", c_double),
                ("lift", c_double), ("room", c_double)] + [(k, c_void_p * 3) for k in (
                    "width", "gap", "u", "shear", "grip", "touch", "pull")] + [(k, c_void_p) for k in (
                        "nu", "p", "temp", "loss", "active", "pace", "room_for", "out")]


_ready = {}


def library():
    """The library with this file's functions, or None."""
    lib = native.load()
    if lib is None:
        return None
    if id(lib) not in _ready:
        try:
            many = c_size_t
            for name, args, gives in (
                    ("flow_matrix", (many, many, many, *[c_void_p] * 3), c_void_p),
                    ("flow_matrix_free", (c_void_p,), None),
                    ("flow_product", (many, *[c_void_p] * 3), c_int),
                    ("flow_down", (many, POINTER(_Level), many, c_void_p, c_void_p), c_int),
                    ("flow_up", (many, POINTER(_Level), many, c_void_p, c_void_p), c_int),
                    ("flow_momentum", (many, POINTER(_Balance), many), c_int)):
                f = getattr(lib, name)
                f.argtypes, f.restype = args, gives
        except AttributeError:          # one built before these were written
            lib = None
        _ready[id(lib)] = lib
    return _ready.get(id(lib))


def threads():
    """`AI_CAD_NATIVE_THREADS`, else as many as the machine has. The answer is the same."""
    try:
        stated = int(os.environ.get("AI_CAD_NATIVE_THREADS", ""))
    except ValueError:
        stated = 0
    return min(stated, 256) if stated > 0 else os.cpu_count() or 1


def _ran(code):
    if code:
        raise RuntimeError("the native flow solver failed; AI_CAD_NATIVE=0 runs without it")


def _held(x, dtype, shape, keep):
    """The address of *x* as the library reads it: this type, this shape, C order. What had to
    be copied for that is put in *keep*, which must outlive the call."""
    x = np.require(x, dtype, ["C", "A"])
    if x.shape != tuple(shape):
        raise ValueError(f"an array of {x.shape} where the native flow solver takes {tuple(shape)}")
    keep.append(x)
    return x.ctypes.data


class Matrix:
    """A scipy CSR matrix whose `@` with a vector is the library's, which keeps a copy of it."""

    def __init__(self, lib, a):
        self.lib, self.shape, self.at = lib, a.shape, None
        keep, n, many = [], a.shape[0], len(a.data)
        # the library itself refuses rows and columns out of range
        self.at = lib.flow_matrix(n, a.shape[1], many, _held(a.indptr, I32, (n + 1,), keep),
                                  _held(a.indices, I32, (many,), keep), _held(a.data, F64, (many,), keep))
        if not self.at:
            raise ValueError("a sparse matrix the native flow solver cannot read")

    def __del__(self):
        if self.at:
            self.lib.flow_matrix_free(self.at)
            self.at = None

    def __matmul__(self, x):
        keep, out = [], np.empty(self.shape[0])
        _ran(self.lib.flow_product(threads(), self.at, _held(x, F64, self.shape[1:], keep), out.ctypes.data))
        return out


class Legs:
    """`voxel_flow._Aggregates.__call__` but for the coarsest level, which stays scipy's."""

    def __init__(self, lib, levels):
        self.lib, self.keep, self.room = lib, [], []
        self.levels = (_Level * len(levels))()
        for at, (a, weight, r, back) in zip(self.levels, levels):
            n, m = a.shape[0], r.shape[0]
            if (a.shape != (n, n) or r.shape != (m, n) or back.shape != (n, m) or back.nnz != n or r.nnz != n
                    or r.indices.min() < 0 or r.indices.max() >= n or back.indices.min() < 0
                    or back.indices.max() >= m or (np.diff(r.indptr) < 0).any() or r.indptr[-1] != n):
                raise ValueError("a level of the wrong shape")
            at.n, at.m = n, m
            self.keep.append(Matrix(lib, a))
            at.matrix = self.keep[-1].at
            at.weight = _held(weight, F64, (n,), self.keep)
            at.first = _held(r.indptr, I32, (m + 1,), self.keep)
            at.member = _held(r.indices, I32, (n,), self.keep)
            at.group = _held(back.indices, I32, (n,), self.keep)
            self.room.append([np.empty(n) for _ in range(3)])
            at.b, at.x, at.y = (x.ctypes.data for x in self.room[-1])
        for one, two in zip(levels, levels[1:]):
            if one[2].shape[0] != two[0].shape[0]:
                raise ValueError("two levels that do not meet")
        self.coarse, self.spare = np.empty(levels[-1][2].shape[0]), np.empty(levels[0][0].shape[0])

    def __call__(self, b, last):
        """*last*: the coarsest equation's solver."""
        self.room[0][0][:] = b
        with_ = threads(), self.levels, len(self.levels), self.spare.ctypes.data
        _ran(self.lib.flow_down(*with_, self.coarse.ctypes.data))
        keep = []
        _ran(self.lib.flow_up(*with_, _held(last(self.coarse), F64, self.coarse.shape, keep)))
        return self.room[0][1].copy()


def _balance(s, a, dt, sweeps, nu, room_for, out, keep):
    n, c = tuple(s.n), s.case
    faces = [tuple(m + (x == t) for x, m in enumerate(n)) for t in range(3)]
    b = _Balance(axis=a, sweeps=sweeps, dt=dt)
    b.n[:] = n
    for t in range(3):
        b.width[t] = _held(s.w[t], F64, (n[t],), keep)
        b.gap[t] = _held(s.gap[t], F64, (n[t] + 1,), keep)
        b.u[t] = _held(s.u[t], F64, faces[t], keep)
        b.shear[t] = _held(s.shear[t], F64, faces[t], keep)
        b.grip[t] = _held(s.grip[t], F64, n, keep)
        b.touch[t] = _held(s.touch[t], I8, n, keep)
        if s.pull is not None and t != a:
            b.pull[t] = _held(s.pull[t][a], F64, n, keep)
    b.nu, b.p = _held(nu, F64, n, keep), _held(s.p, F64, n, keep)
    if c.expansion and c.gravity[a]:
        b.lift, b.room, b.temp = c.gravity[a] * c.expansion, c.room, _held(s.temp, F64, n, keep)
    if c.loss is not None:
        b.loss = _held(c.loss[..., a], F64, n, keep)
    b.active = _held(s.active[a], BOOL, faces[a], keep)
    if s.paced:
        b.pace = _held(s.pace[a], F64, faces[a], keep)
    b.room_for, b.out = room_for.ctypes.data, out.ctypes.data
    return b


def momentum(lib, s, dt, sweeps):
    """`Solver._momentum` of solver *s*, along all three axes at once."""
    n, keep = s.n, []
    axes = [a for a in range(3) if n[a] > 1]
    if s.scratch is None:
        s.scratch = [np.empty(9 * int(np.prod([m + 1 + (x != a) for x, m in enumerate(n)]))) for a in axes]
    fresh = [np.empty([m + (x == a) for x, m in enumerate(n)]) if a in axes else s.u[a].copy()
             for a in range(3)]
    nu = s.nu + s.nu_t
    balances = (_Balance * len(axes))(*(
        _balance(s, a, dt, sweeps, nu, room, fresh[a], keep) for a, room in zip(axes, s.scratch)))
    if axes:
        _ran(lib.flow_momentum(threads(), balances, len(axes)))
    return fresh
