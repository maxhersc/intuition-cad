"""shadow.py — an edit is built and checked on a copy before the part is touched.

CURSOR.md section 3.3 (the shadow workspace), MAX-52. The edits that need no
model (rewind changes, face edits and hand edits; every one of them is
`pipeline.run_from(sess, "rewind")`) are a recipe with a change in it,
replayed from the first entry the change touches. Today the replay runs on the
user's own part, and a change that cannot be built is put back afterwards, a
rewind and a second replay. This module runs the replay FIRST, on a copy of
the design in another kernel process (`kernel_pool.fork`), and reads the blocking
checks off the copy:

  * a step that does not build, or a blocking finding the change brings, ends
    the edit there. The real design is never asked to do any of it, so it is
    byte-for-byte what it was, and the user is told what was asked, what
    blocked it and the numbers, exactly as a failed replay says it;
  * otherwise the real design gets the same replay it always did, and the edit
    is shown with Accept / Reject as before.

THE REPLAY IS THE REAL ONE. `kernel_client.using(member)` aims this thread's
bridge requests at the fork, and `pipeline._replay_entries` (the function every
rewind, undo and reopened file already runs) is called as it is, so the copy is
held to exactly the guards the part would be. Nothing here renders a script of
its own, and the fork writes no render file (`render_last=False`).

WHAT BLOCKS. A finding is blocking when `design_checks` marks it so AND the
part did not already have it: a part that was accepted with a thin wall is not
made uneditable by it, the same rule `_run_rewind` already applied to what it
reported. The same for the acceptance list a design holds (`acceptance.py`): an
item that fails after the change and did not fail before. Plan-level findings
stay what they were (reported, not blocking). Findings are read off the fork's
state and, for an item that needs one, the fork's own measurement.

WHEN IT DOES NOT RUN, IT SAYS SO AND THE EDIT GOES AHEAD AS IT DID: switched
off, Fusion (frozen, CAD_BACKEND.md section 11; there is no pool), no kernel,
the pool busy, the copy not made, the fork's kernel crashing. None of these is
a statement about the edit, so none of them can refuse it, and none can touch
the design: the fork is a copy in another process, closed and its process kept
for the next edit. Only a cancel (Stop) is let through.

Switch: `AI_CAD_SHADOW` (`0`/`off` stops it, `1`/`on` starts it); the default is
`DEFAULT_ON`, and CURSOR.md "Shadow workspace" has the measurement that chose it.
NOT BUILT: anything an agent writes (the lead's or the one agent's own scripts)
is not previewed; it needs a different design.
"""
from __future__ import annotations

import collections
import os
import re
import time
from dataclasses import dataclass, field

import acceptance
import backend
import design_checks
import kernel_client
import kernel_pool
import llm

ENV = "AI_CAD_SHADOW"
#: See CURSOR.md, "Shadow workspace": the extra time is measured there.
DEFAULT_ON = True

#: The sentence a refusal ends with, which `lead_turn` reads to know the part
#: was left as it was and the lead may write the change again
#: (`pipeline.REWIND_ROLLED_BACK`; `shadow.py` cannot import `pipeline`).
UNTOUCHED = "Checked on a copy of the part first, so nothing was changed."


def enabled() -> bool:
    raw = (os.environ.get(ENV) or "").strip().lower()
    if raw in ("0", "off", "no", "false"):
        return False
    if raw in ("1", "on", "yes", "true"):
        return True
    return DEFAULT_ON


@dataclass
class Verdict:
    """What the copy said. `ran` False is "not checked" (*note* says why, or ""
    when it was switched off); `ok` False is a refusal, with *why* in words."""

    ran: bool = False
    ok: bool = True
    why: str = ""
    note: str = ""
    blockers: list[str] = field(default_factory=list)
    fork_seconds: float = 0.0
    replay_seconds: float = 0.0


_pool: kernel_pool.KernelPool | None = None
#: Reasons already said this process, so Fusion does not say it every edit.
_said: set[str] = set()


def pool() -> kernel_pool.KernelPool:
    """One member is enough: an edit is one at a time. Started on first use,
    kept for the next edit, stopped at exit with the pool."""
    global _pool
    if _pool is None:
        _pool = kernel_pool.KernelPool(size=1)
    return _pool


def use_pool(replacement: kernel_pool.KernelPool | None) -> None:
    """Replace (or, with None, drop) the pool. For tests."""
    global _pool
    _pool = replacement


def shutdown() -> None:
    global _pool
    held, _pool = _pool, None
    if held is not None:
        held.shutdown()


def _skipped(reason: str, *, once: bool = False) -> Verdict:
    note = f"Not checked on a copy first: {reason}; the change goes straight onto the part."
    if once:
        if reason in _said:
            note = ""
        _said.add(reason)
    return Verdict(note=note)


def _clip(text: str, n: int = 160) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n - 1] + "…"


def _key(text: str) -> str:
    """A finding as compared before and after: its numbers set aside. A finding
    quotes the state ("no fillet in the 3-entry timeline", "2 separate bodies"),
    so an edit that adds an entry rewrites the words of one the part already had.
    The cost: a standing finding made WORSE (a thinner wall, a longer overhang) is
    still the part's own and does not block."""
    return re.sub(r"\d+(?:\.\d+)?", "#", " ".join(str(text).split()))


def _standing(state: dict | None, requirements: dict | None) -> collections.Counter:
    return collections.Counter(_key(t) for t in design_checks.blocking_texts(
        design_checks.check_geometry(None, state, requirements)))


def _blockers(state: dict | None, requirements: dict | None,
              standing: collections.Counter) -> list[str]:
    """The blocking findings *state* has that the part did not already have."""
    left = collections.Counter(standing)
    out = []
    for text in design_checks.blocking_texts(
            design_checks.check_geometry(None, state, requirements)):
        if left[_key(text)] > 0:
            left[_key(text)] -= 1
        else:
            out.append(text)
    return out


def _failing(results) -> dict[str, "acceptance.Result"]:
    return {r.id: r for r in results if r.status == acceptance.FAIL}


def preview(p, sess, ctx, base_recipe: list, rewound) -> str:
    """Build *rewound*'s changed recipe on a copy of the design and check it.

    *p* is the pipeline module (as `face_edit.serve` takes it). Returns "" when
    the edit may go onto the real part, whether the copy passed it or could not
    be made (a note was said), and otherwise the refusal, in words, ending with
    the sentence `lead_turn` reads. Never changes the real design.
    """
    verdict = run(p, sess, ctx, base_recipe, rewound)
    if verdict.note:
        p.emit("note", text=verdict.note)
    if verdict.ran and verdict.ok:
        p.emit("note", text=f"Checked on a copy of the part first "
                            f"({verdict.fork_seconds + verdict.replay_seconds:.1f} s): "
                            f"nothing blocking.")
    if verdict.ran and not verdict.ok:
        return f"{verdict.why} {UNTOUCHED} {p.REWIND_ROLLED_BACK}"
    return ""


def run(p, sess, ctx, base_recipe: list, rewound) -> Verdict:
    if not enabled():
        return Verdict()
    if not backend.is_kernel():
        return _skipped("the copy is made by Athena's own CAD, and this design is in Fusion",
                        once=True)
    start = rewound.first
    old_tail = [dict(e) for e in base_recipe[start:]]
    began = time.monotonic()
    pooled = None
    try:
        try:
            pooled = pool().fork(sess.id, wait=0.0)
        except llm.PipelineCancelled:
            raise
        except kernel_pool.PoolFull:
            return _skipped("the copy kernel is busy")
        except Exception as exc:    # noqa: BLE001 — no copy is no verdict
            return _skipped(f"the part could not be copied ({_clip(exc, 100)})")
        forked = time.monotonic()
        crashes = pooled.restarts
        try:
            with kernel_client.using(pooled):
                verdict = _check(p, sess, ctx, rewound, start, old_tail)
        except llm.PipelineCancelled:
            raise
        except Exception as exc:    # noqa: BLE001 — a failing copy is no verdict either
            return _skipped(f"the copy could not be checked ({_clip(exc, 100)})")
        if pooled.restarts != crashes:
            return _skipped("the copy's kernel crashed while it was built, so it "
                            "cannot say whether the change holds")
        verdict.fork_seconds = round(forked - began, 3)
        verdict.replay_seconds = round(time.monotonic() - forked, 3)
        return verdict
    finally:
        if pooled is not None:
            try:
                pool().release(pooled)
            except Exception:       # noqa: BLE001 — a member that cannot be released is stopped
                try:
                    pooled.stop()
                except Exception:   # noqa: BLE001
                    pass


def _check(p, sess, ctx, rewound, start: int, old_tail: list) -> Verdict:
    """The replay and the checks, with this thread's kernel being the copy."""
    state0 = p.get_fusion_state().get("state") or {}
    requirements = ctx.requirements
    standing = _standing(state0, requirements)
    items = [dict(i) for i in (sess.acceptance or []) if isinstance(i, dict)]
    failing_before = (_failing(acceptance.evaluate(items, state0, measure=llm.measure))
                      if items else {})
    if old_tail:
        # THE COPY CANNOT BE REWOUND: a kernel's undo history is its own memory
        # and does not travel in the saved file, so "back to before entry N" is
        # not available on a fork. The whole changed recipe is built into a fresh
        # document of the copy instead (what opening a `.athena` file does), which
        # costs the entries before the change as well as the ones from it.
        reply = llm.send_request_to_fusion("new_document", label="shadow")
        if reply.get("status") != "success":
            return _skipped("the copy could not be started afresh ("
                            + _clip(reply.get("error") or "no reason given", 100) + ")")
        offset, state = 0, reply.get("state") or {}
    else:
        # An addition at the end: the copy already holds everything before it.
        offset, state = start, state0
    entries = [dict(e) for e in rewound.recipe[offset:]]
    error, replayed, state = p._replay_entries(
        entries, rewound.plan, state, render_last=False, first_number=offset + 1)
    if error:
        why = p._rewind_failure(rewound, offset + len(replayed), error)
        return Verdict(ran=True, ok=False, why=f"the change would not build: {why}.",
                       blockers=[error])
    state = p.get_fusion_state().get("state") or state
    brought = _blockers(state, requirements, standing)
    if items:
        for result in acceptance.evaluate(items, state, measure=llm.measure):
            if result.status == acceptance.FAIL and result.id not in failing_before:
                brought.append(f"acceptance item `{result.id}`: {result.says} - "
                               f"measured {result.measured}")
    if brought:
        shown = "; ".join(_clip(t) for t in brought[:3])
        more = f" (+{len(brought) - 3} more)" if len(brought) > 3 else ""
        return Verdict(
            ran=True, ok=False, blockers=brought,
            why=f"the change would leave the part failing {len(brought)} blocking "
                f"check{'s' if len(brought) != 1 else ''}: {shown}{more}.")
    return Verdict(ran=True, ok=True)
