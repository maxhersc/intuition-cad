"""`scorer.score_many` with the pairs dealt over several measuring processes.

Every pair is still measured, by the same scorer in the same `freecadcmd`
script; only how many processes share the work differs. The answers come back
in the order asked. `score_many` runs one process on one core, and a test that
scores a hundred parts waited on it (2026-12-17: 20 minutes on a 4-core
runner).
"""
import os
from concurrent.futures import ThreadPoolExecutor

from benchmark import scorer


def score_many(pairs: list, *, sheets_dir=None) -> list[dict]:
    n = max(1, min(len(pairs), os.cpu_count() or 1))
    # Every n-th pair to one process, so a slow run of neighbours is shared.
    with ThreadPoolExecutor(max_workers=n) as pool:
        parts = list(pool.map(
            lambda k: scorer.score_many(pairs[k::n], sheets_dir=sheets_dir), range(n)))
    out: list = [None] * len(pairs)
    for k, part in enumerate(parts):
        out[k::n] = part
    return out
