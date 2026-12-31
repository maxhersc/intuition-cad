"""The iterative solvers `heat_solver` and `voxel_flow` share: scipy's own, less the threads."""
import numpy as np


def _dot(a, b):
    """BLAS hands a dot product this small to every thread and waits for them, which took
    four fifths of a solve: einsum does it where it stands."""
    return float(np.einsum("i,i->", a, b))


def pcg(a, b, x, precondition, rtol, most):
    """(x, whether it got there): conjugate gradients, for a symmetric matrix."""
    x = np.zeros_like(b) if x is None else x.copy()
    r = b - a @ x
    stop = rtol ** 2 * max(_dot(b, b), 1e-300)
    p, old = None, 0.0
    for _ in range(most):
        if _dot(r, r) <= stop:
            return x, True
        z = precondition(r)
        new = _dot(r, z)
        p = z if p is None else z + (new / old) * p
        q = a @ p
        step = new / _dot(p, q)
        x += step * p
        r -= step * q
        old = new
    return x, _dot(r, r) <= stop


def bicgstab(a, b, x, precondition, rtol, most):
    """(x, whether it got there): stabilized bi-conjugate gradients, for one
    that is not (heat that a flow carries one way)."""
    x = x.copy()
    r = b - a @ x
    first, stop = r.copy(), (rtol ** 2) * max(_dot(b, b), 1e-300)
    rho = alpha = omega = 1.0
    v = p = np.zeros_like(b)
    for _ in range(most):
        if _dot(r, r) <= stop:
            return x, True
        new = _dot(first, r)
        if new == 0 or omega == 0:              # it lost its way: start again from here
            first, rho, alpha, omega = r.copy(), 1.0, 1.0, 1.0
            v = p = np.zeros_like(b)
            new = _dot(first, r)
        p = r + (new / rho) * (alpha / omega) * (p - omega * v)
        y = precondition(p)
        v = a @ y
        down = _dot(first, v)
        if down == 0:                           # nothing to step along: not there
            break
        alpha = new / down
        s = r - alpha * v
        z = precondition(s)
        t = a @ z
        omega = _dot(t, s) / max(_dot(t, t), 1e-300)
        x += alpha * y + omega * z
        r = s - omega * t
        rho = new
    return x, _dot(r, r) <= stop
