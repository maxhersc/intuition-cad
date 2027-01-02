"""Teach a small network where the dock is in a picture, from `pictures.npz` (made by worlds/pictures.py),
and write `dock_net.npz`, which controllers/rover.py loads. numpy only; any framework would do: the
controller is the project's own Python.

    python3 training/train.py"""
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent


def look(pictures):
    """[n, 48, 64, 3] of 0..255 -> what the network is given: every 2 x 2 pixels as one, each picture's own
    brightness and contrast taken out."""
    p = pictures.astype(np.float32).reshape(-1, 24, 2, 32, 2, 3).mean(axis=(2, 4)).reshape(len(pictures), -1)
    return (p - p.mean(axis=1, keepdims=True)) / (p.std(axis=1, keepdims=True) + 8)


def main(hidden=(96, 32), rounds=60, seed=0):
    rng = np.random.default_rng(seed)
    got = np.load(HERE / "pictures.npz")
    x, truth = look(got["pictures"]), got["truth"]
    seen = truth[:, 0] > 0.5
    y = np.stack([seen, truth[:, 1], np.log(truth[:, 2]), truth[:, 3]], axis=1).astype(np.float32)
    test = np.arange(len(x)) % 10 == 0
    sizes = [x.shape[1], *hidden, 4]
    W = [rng.normal(0, a ** -0.5, (a, b)).astype(np.float32) for a, b in zip(sizes, sizes[1:])]
    B = [np.zeros(b, np.float32) for b in sizes[1:]]
    m, v, k = [np.zeros_like(p) for p in W + B], [np.zeros_like(p) for p in W + B], 0
    train = np.flatnonzero(~test)
    for r in range(rounds):
        rate = 1.5e-3 * 0.5 * (1 + np.cos(np.pi * r / rounds)) + 1e-5
        for some in np.array_split(rng.permutation(train), len(train) // 64):
            a = [x[some] + rng.normal(0, 0.15, (len(some), x.shape[1])).astype(np.float32)]
            for w, b in zip(W, B):
                z = a[-1] @ w + b
                a.append(np.tanh(z) if len(a) < len(W) else z)
            weight = np.where(seen[some, None], [[1, 6, 1.5, 3]], [[1, 0, 0, 0]]).astype(np.float32)
            d = (a[-1] - y[some]) * weight / len(some)
            gw, gb = [None] * len(W), [None] * len(W)
            for i in reversed(range(len(W))):
                gw[i], gb[i] = a[i].T @ d + 1e-4 * W[i], d.sum(axis=0)
                d = (d @ W[i].T) * (1 - a[i] ** 2)
            k += 1
            for i, (p, g) in enumerate(zip(W + B, gw + gb)):
                m[i] = 0.9 * m[i] + 0.1 * g
                v[i] = 0.999 * v[i] + 0.001 * g * g
                p -= rate * (m[i] / (1 - 0.9 ** k)) / (np.sqrt(v[i] / (1 - 0.999 ** k)) + 1e-8)
    a = x[test]
    for i, (w, b) in enumerate(zip(W, B)):
        a = a @ w + b
        a = np.tanh(a) if i < len(W) - 1 else a
    off = np.abs(a - y[test])[seen[test]]
    print(f"on {test.sum()} pictures it never saw: {np.mean((a[:, 0] > 0.5) == seen[test]):.1%} right about whether the "
          f"dock is there; off by {np.degrees(off[:, 1].mean()):.1f} deg in bearing, {100 * off[:, 2].mean():.0f} % in "
          f"distance, {np.degrees(off[:, 3].mean()):.1f} deg in which side of it")
    np.savez_compressed(HERE / "dock_net.npz", **{f"w{i}": w.astype(np.float16) for i, w in enumerate(W)},
                        **{f"b{i}": b.astype(np.float16) for i, b in enumerate(B)})


if __name__ == "__main__":
    main()
