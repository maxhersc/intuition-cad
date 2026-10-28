"""The shadow workspace against the real kernel (shadow.py, MAX-52).

`test_shadow` proves the logic with a stand-in fork. This is where it meets
processes: a design is built in the real kernel, a change to its recipe goes
through the real `pipeline.run_from(sess, "rewind")` (the one entry the lead's
rewind, a picked-face edit and a hand edit all take), and the copy is a real
`kernel_pool` fork in its own process. What is asserted is what the REAL part
is afterwards, read back from the kernel: the state and the operation log, the
recipe, the plan and the edits, compared byte for byte where the change must
not have reached it.

It also measures what the shadow costs (the last section prints it) and that
no kernel process outlives `shadow.shutdown()`.

SKIPS when no kernel is installed.
"""
import json
import os
import statistics
import tempfile
import time
from pathlib import Path

from _harness import check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["AI_CAD_SHADOW"] = "1"

import acceptance  # noqa: E402
import edit_record  # noqa: E402
import kernel_pool  # noqa: E402
import llm  # noqa: E402
import pipeline  # noqa: E402
import session as design_session  # noqa: E402
import shadow  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-shadow-"))
llm.RENDER_PATH = TMP / "latest_render.png"
llm.RENDER_VIEW_PATHS = {"FRONT": TMP / "latest_render_front.png",
                         "RIGHT": TMP / "latest_render_right.png",
                         "TOP": TMP / "latest_render_top.png"}
llm.REVIEW_SHEET_PATH = TMP / "latest_review_sheet.png"
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log")
kernel_client.shared = lambda: KERNEL

EMITTED: list[dict] = []
pipeline.emit = lambda kind, **kw: EMITTED.append({"kind": kind, **kw})

PLATE_PLAN = {
    "design_intent": {"archetype": "plate", "stance": "plain", "key_move": "a plate",
                      "finishing": "none"},
    "parameters": [],
    "steps": ["1. [extrude_rectangle] 'Plate' 80 x 40 x 10.",
              "2. [hole] one Ø6 hole at (20, 0)."]}
PLATE = [
    {"plan_step": 1, "action": "extrude_rectangle",
     "args": {"body_name": "Plate", "length_mm": 80, "width_mm": 40, "height_mm": 10}},
    {"plan_step": 2, "action": "hole",
     "args": {"body_name": "Plate", "center_x_mm": 20, "center_y_mm": 0, "dia_mm": 6}}]

#: What blocks: a second body nothing describes as multi-part (D5).
EXTRA_BLOCK = {"change": "add", "after": 2, "action": "extrude_rectangle",
               "slots": {"body_name": "Block", "length_mm": 10, "width_mm": 10,
                         "height_mm": 10, "center_x_mm": 100, "operation": "new"},
               "step": "[extrude_rectangle] 'Block' 10 x 10 x 10 at x = 100."}

VERDICTS: list = []
DURATIONS: list = []       # seconds inside shadow.run, which is all the shadow adds
BUILT: list = []
INSIDE: list = []          # (real state before, real state after, copy's state) per shadow replay
MODEL_CALLS: list = []

_run, _build, _replay = shadow.run, pipeline.build_rewind, pipeline._replay_entries


def watched_run(*args, **kwargs):
    started = time.monotonic()
    verdict = _run(*args, **kwargs)
    DURATIONS.append(time.monotonic() - started)
    VERDICTS.append(verdict)
    return verdict


def watched_build(*args, **kwargs):
    BUILT.append(1)
    return _build(*args, **kwargs)


def watched_replay(entries, plan, state, **kwargs):
    """Inside the shadow's replay (this thread's kernel is not the real one),
    read the real design before and after, and the copy after."""
    if kernel_client.active() is KERNEL:
        return _replay(entries, plan, state, **kwargs)
    design = llm._active_design
    before = json.dumps(KERNEL.request("get_state", design=design)["state"], sort_keys=True)
    out = _replay(entries, plan, state, **kwargs)
    after = json.dumps(KERNEL.request("get_state", design=design)["state"], sort_keys=True)
    INSIDE.append((before, after, out[2]))
    return out


shadow.run, pipeline.build_rewind, pipeline._replay_entries = (
    watched_run, watched_build, watched_replay)


def no_model(*args, **kwargs):
    MODEL_CALLS.append("called")
    raise AssertionError("a model was reached")


pipeline.call_vision_model = pipeline.get_agent_decision = no_model


def build(sid, plan, recipe, body, requirements=None):
    pipeline._sessions.pop(sid, None)
    llm.ensure_fusion_ready()
    llm.use_design(sid)
    llm.send_request_to_fusion("new_document")
    state = llm.get_fusion_state()["state"]
    error, replayed, state = pipeline._replay_entries(
        [dict(e) for e in recipe], plan, state, render_last=False)
    assert not error, error
    sess = pipeline.get_session(sid)
    sess.brief, sess.requirements = "a part", requirements or {"part": body.lower()}
    sess.plan, sess.recipe = json.loads(json.dumps(plan)), replayed
    sess.gated = pipeline._plan_substance(sess.plan)
    sess.ended, sess.stage = "completed", "finished"
    sess.snapshot = design_session.snapshot(state)
    sess.sync = design_session.MATCH
    return sess


def real(sid, sess):
    """The real design, byte for byte: the kernel's state (which carries its
    operation log) and the session's recipe, plan and edits."""
    state = KERNEL.request("get_state", design=sid)["state"]
    return json.dumps({"state": state, "recipe": sess.recipe, "plan": sess.plan,
                       "edits": sess.edits}, sort_keys=True, default=str)


def volume(sid):
    state = KERNEL.request("get_state", design=sid)["state"]
    return round(sum(b["volume_cm3"] for b in state["bodies"]), 4)


def edit(sess, changes, words="change it"):
    """A recipe change through the one entry every no-model edit takes."""
    VERDICTS.clear(), BUILT.clear(), INSIDE.clear(), EMITTED.clear(), MODEL_CALLS.clear()
    started = time.monotonic()
    summary = pipeline.run_from(sess, "rewind", words, user_words=words, changes=changes)
    return summary, time.monotonic() - started


def notes():
    return [e.get("text", "") for e in EMITTED if e["kind"] == "note"]


def pids_alive(pids):
    alive = []
    for pid in pids:
        try:
            os.kill(pid, 0)
            alive.append(pid)
        except OSError:
            pass
    return alive


POOL = kernel_pool.KernelPool(size=1, root=TMP / "pool", source=KERNEL)
shadow.use_pool(POOL)
SEEN_PIDS: set[int] = set()


def remember_pids():
    SEEN_PIDS.update(POOL.pids())


# ═════════════════════════════════════════════════════════════════════════════
section("a good edit is built on a copy first, then on the part, and shown as an edit")
sess = build("sh-plate", PLATE_PLAN, PLATE, "Plate")
vol_before = volume("sh-plate")
summary, took = edit(sess, [{"change": "number", "entry": 2, "slot": "dia_mm", "to": 9}])
remember_pids()
COLD = [VERDICTS[0].fork_seconds]
check("the shadow ran, on a copy, and found nothing blocking",
      len(VERDICTS) == 1 and VERDICTS[0].ran and VERDICTS[0].ok, VERDICTS)
check("the real part was then changed as asked (a bigger hole takes more material)",
      summary.startswith("Changed the part:") and volume("sh-plate") < vol_before
      and len(BUILT) == 1, (summary, vol_before, volume("sh-plate")))
check("the user was told it was checked on a copy first",
      any("Checked on a copy of the part first" in n for n in notes()), notes())
live = edit_record.live(sess.edits)
check("it is shown as an edit with Accept/Reject: one live record, pending",
      len(live) == 1 and live[0]["status"] == edit_record.PENDING, live)
check("the copy ran in its OWN PROCESS, not the real kernel's",
      len(POOL.pids()) == 1 and POOL.pids()[0] != KERNEL.proc.pid,
      (POOL.pids(), KERNEL.proc.pid))
check("no model was called", MODEL_CALLS == [])
check("THE REAL PART WAS UNTOUCHED WHILE THE COPY WAS BUILT: byte-identical before and after "
      "the shadow's replay, and the copy did differ from it",
      len(INSIDE) == 1 and INSIDE[0][0] == INSIDE[0][1]
      and round(sum(b["volume_cm3"] for b in INSIDE[0][2]["bodies"]), 4) < vol_before,
      [(i[0] == i[1]) for i in INSIDE])
outcome = pipeline.decide_edit("sh-plate", live[0]["id"], "reject")
check("rejecting it puts the part back (the same path as before the shadow)",
      outcome.ok and volume("sh-plate") == vol_before, (outcome.message, volume("sh-plate")))

# ═════════════════════════════════════════════════════════════════════════════
section("a change that would fail a blocking check never reaches the part")
before = real("sh-plate", sess)
summary, took = edit(sess, [EXTRA_BLOCK])
check("the shadow found a blocker on the copy",
      len(VERDICTS) == 1 and VERDICTS[0].ran and not VERDICTS[0].ok
      and any("separate bodies" in b for b in VERDICTS[0].blockers), VERDICTS)
check("only the change's own finding is named: the part's standing D1 is not re-raised "
      "(its words change with the timeline's length)",
      len(VERDICTS[0].blockers) == 1 and VERDICTS[0].blockers[0].startswith("D5"),
      VERDICTS[0].blockers)
check("it is reported in words: what blocked it and that nothing was changed, and it "
      "ends so the lead may write another change",
      summary.startswith(pipeline.REWIND_FAILED) and "separate bodies" in summary
      and shadow.UNTOUCHED in summary and summary.endswith(pipeline.REWIND_ROLLED_BACK),
      summary)
check("the real design is byte-identical: state, operation log, recipe, plan, edits",
      real("sh-plate", sess) == before)
check("the real build was never started, and no edit was recorded",
      BUILT == [] and len(sess.edits) == len(json.loads(before)["edits"]), (BUILT, len(sess.edits)))
check("the shadow replay itself left the real part alone",
      len(INSIDE) == 1 and INSIDE[0][0] == INSIDE[0][1])

section("a part that already carried the blocker can still be edited")
two = [PLATE[0], {"plan_step": 2, "action": "extrude_rectangle",
                  "args": {"body_name": "Block", "length_mm": 10, "width_mm": 10,
                           "height_mm": 10, "center_x_mm": 100, "operation": "new"}},
       {"plan_step": 3, "action": "hole",
        "args": {"body_name": "Plate", "center_x_mm": 20, "center_y_mm": 0, "dia_mm": 6}}]
two_plan = {**PLATE_PLAN, "steps": PLATE_PLAN["steps"][:1]
            + ["2. [extrude_rectangle] 'Block' 10 x 10 x 10 at x = 100.",
               "3. [hole] one Ø6 hole at (20, 0)."]}
standing = build("sh-two", two_plan, two, "Plate")
summary, took = edit(standing, [{"change": "number", "entry": 3, "slot": "dia_mm", "to": 8}])
check("two bodies stood before the change, so it is not the change's: the edit goes through",
      VERDICTS and VERDICTS[0].ran and VERDICTS[0].ok and summary.startswith("Changed the part:"),
      (VERDICTS, summary))

# ═════════════════════════════════════════════════════════════════════════════
section("a step that does not build on the copy leaves the part alone")
before = real("sh-plate", sess)
summary, took = edit(sess, [{"change": "number", "entry": 2, "slot": "center_x_mm", "to": 500}])
check("the copy refused the hole, with the kernel's reason",
      len(VERDICTS) == 1 and VERDICTS[0].ran and not VERDICTS[0].ok
      and "would not build" in VERDICTS[0].why, VERDICTS)
check("it is said as a failed replay is said, naming the entry, and that nothing was changed",
      summary.startswith(pipeline.REWIND_FAILED) and "entry 2" in summary
      and shadow.UNTOUCHED in summary and summary.endswith(pipeline.REWIND_ROLLED_BACK), summary)
check("the real design is byte-identical, and nothing real was replayed",
      real("sh-plate", sess) == before and BUILT == [])

# ═════════════════════════════════════════════════════════════════════════════
section("the acceptance list is held to the copy")
plate = build("sh-accept", PLATE_PLAN, PLATE, "Plate")
items = [acceptance.normalise_item({"id": "thick", "says": "the plate is 10 mm thick",
                                    "kind": "size", "axis": "z", "mm": 10})[0],
         acceptance.normalise_item({"id": "wide", "says": "the plate is 200 mm wide",
                                    "kind": "size", "axis": "x", "mm": 200})[0]]
plate.acceptance = items
before = real("sh-accept", plate)
summary, took = edit(plate, [{"change": "number", "entry": 1, "slot": "height_mm", "to": 13}])
check("an item that held before and fails now blocks the edit, with the number",
      VERDICTS and not VERDICTS[0].ok
      and any("`thick`" in b and "13.000 mm" in b for b in VERDICTS[0].blockers)
      and summary.startswith(pipeline.REWIND_FAILED), (VERDICTS, summary))
check("an item that was already failing (`wide`) is not the change's, and is not named",
      not any("`wide`" in b for b in VERDICTS[0].blockers), VERDICTS[0].blockers)
check("the real design is byte-identical", real("sh-accept", plate) == before)
summary, took = edit(plate, [{"change": "number", "entry": 2, "slot": "dia_mm", "to": 7}])
check("a change that keeps every item that held goes ahead (the failing one stays failing)",
      VERDICTS[0].ok and summary.startswith("Changed the part:"), (VERDICTS, summary))

# ═════════════════════════════════════════════════════════════════════════════
section("a copy that cannot be made degrades to today's behaviour, with one line")


class FailingPool(kernel_pool.KernelPool):
    def __init__(self, error):
        self.error = error

    def fork(self, design=None, *, wait=0.0):
        raise self.error

    def release(self, member):
        pass

    def shutdown(self):
        pass


for label, error, word in (("no copy could be saved", kernel_client.KernelError("disk full"),
                            "could not be copied"),
                           ("the pool is busy", kernel_pool.PoolFull("all in use"), "busy")):
    plain = build("sh-degrade", PLATE_PLAN, PLATE, "Plate")
    shadow.use_pool(FailingPool(error))
    before_volume = volume("sh-degrade")
    summary, took = edit(plain, [{"change": "number", "entry": 2, "slot": "dia_mm", "to": 9}])
    check(f"{label}: the edit is made on the part as it always was",
          summary.startswith("Changed the part:") and volume("sh-degrade") < before_volume,
          summary)
    check(f"{label}: one line says it was not checked first, and why",
          sum("Not checked on a copy first" in n for n in notes()) == 1
          and any(word in n for n in notes()), notes())
    check(f"{label}: no verdict refused anything", VERDICTS and not VERDICTS[0].ran
          and VERDICTS[0].ok)
shadow.use_pool(POOL)

section("a copy whose kernel crashes degrades the same way, and the pool carries on")


class CrashingPool(kernel_pool.KernelPool):
    """A real pool whose member dies on the first script it is given."""

    def fork(self, design=None, *, wait=0.0):
        member = super().fork(design, wait=wait)
        real_request = member.request

        def request(kind, **fields):
            if kind == "execute_script" and not getattr(member, "_killed", False):
                member._killed = True
                member.proc.kill()
                member.proc.wait()
            return real_request(kind, **fields)

        member.request = request
        return member


crash_pool = CrashingPool(size=1, root=TMP / "pool-crash", source=KERNEL)
shadow.use_pool(crash_pool)
plain = build("sh-crash", PLATE_PLAN, PLATE, "Plate")
before_volume = volume("sh-crash")
summary, took = edit(plain, [{"change": "number", "entry": 2, "slot": "dia_mm", "to": 9}])
check("the copy's kernel died, and that is a note, not a verdict",
      VERDICTS and not VERDICTS[0].ran and any("crashed" in n for n in notes()), (VERDICTS, notes()))
check("the real part carried on as it does without the shadow: edited, and intact",
      summary.startswith("Changed the part:") and volume("sh-crash") < before_volume
      and KERNEL.running(), summary)
summary, took = edit(plain, [{"change": "number", "entry": 2, "slot": "dia_mm", "to": 7}])
check("the next edit is checked on a fresh copy kernel",
      VERDICTS and VERDICTS[0].ran and VERDICTS[0].ok, VERDICTS)
SEEN_PIDS.update(crash_pool.pids())
crash_pool.shutdown()
shadow.use_pool(POOL)

section("switched off, it is silent and the edit is as it was")
os.environ["AI_CAD_SHADOW"] = "0"
plain = build("sh-off", PLATE_PLAN, PLATE, "Plate")
summary, took = edit(plain, [{"change": "number", "entry": 2, "slot": "dia_mm", "to": 9}])
check("AI_CAD_SHADOW=0: no copy, no note, the change made",
      VERDICTS and not VERDICTS[0].ran and not any("copy" in n for n in notes())
      and summary.startswith("Changed the part:"), (VERDICTS, notes()))
os.environ["AI_CAD_SHADOW"] = "1"

# ═════════════════════════════════════════════════════════════════════════════
section("what the shadow costs: a face edit and a rewind, with it and without")


def timed(sid, plan, recipe, body, make_changes, n=5):
    """Seconds of n edits (each undone, untimed), median."""
    sess = build(sid, plan, recipe, body)
    out = []
    for i in range(n):
        summary, took = edit(sess, make_changes(i))
        assert summary.startswith("Changed the part:"), summary
        out.append(took)
        pipeline.run_from(sess, "undo")
    return out


BRACKET_PLAN = {
    "design_intent": {"archetype": "bracket", "stance": "plain", "key_move": "an L of sheet",
                      "finishing": "none"},
    "parameters": [],
    "steps": ["1. [extrude_rectangle] 'Bracket' 80 x 40 x 3 base.",
              "2. [extrude_rectangle] join a 3 x 40 x 40 leg at x = -38.5.",
              "3. [hole] two Ø8 holes at (-15, 0) and (25, 0)."]}
BRACKET = [
    {"plan_step": 1, "action": "extrude_rectangle",
     "args": {"body_name": "Bracket", "length_mm": 80, "width_mm": 40, "height_mm": 3}},
    {"plan_step": 2, "action": "extrude_rectangle",
     "args": {"body_name": "Bracket", "length_mm": 3, "width_mm": 40, "height_mm": 40,
              "center_x_mm": -38.5, "operation": "join"}},
    {"plan_step": 3, "action": "hole",
     "args": {"body_name": "Bracket", "center_x_mm": -15, "center_y_mm": 0, "dia_mm": 8,
              "more_centers_mm": "25,0"}}]
BIG_PLAN = {**PLATE_PLAN, "steps": ["1. [extrude_rectangle] 'Plate' 200 x 100 x 10."]
            + [f"{i + 2}. [hole] one Ø6 hole at ({-90 + i * 15}, {(-30, 30)[i % 2]})."
               for i in range(11)]}
BIG = [{"plan_step": 1, "action": "extrude_rectangle",
        "args": {"body_name": "Plate", "length_mm": 200, "width_mm": 100, "height_mm": 10}}] + [
    {"plan_step": i + 2, "action": "hole",
     "args": {"body_name": "Plate", "center_x_mm": -90 + i * 15,
              "center_y_mm": (-30, 30)[i % 2], "dia_mm": 6}} for i in range(11)]
PARTS = {"3 entries": (BRACKET_PLAN, BRACKET, "Bracket", 3, "dia_mm", 9, "length_mm", 90),
         "12 entries": (BIG_PLAN, BIG, "Plate", 12, "dia_mm", 9, "length_mm", 210)}
EXTRA = {}        # (part, kind) -> seconds the shadow added to each edit
TOTAL = {}        # (part, kind, switch) -> end-to-end seconds, for context
for label, (plan, recipe, body, last, slot, val, first_slot, first_val) in PARTS.items():
    for kind, entry, name, base in (("face edit", last, slot, val),
                                    ("rewind from entry 1", 1, first_slot, first_val)):
        sess = build("sh-t", plan, recipe, body)
        # alternating, so a slow minute on the machine lands on both
        for i in range(12):
            on = i % 2 == 1
            os.environ["AI_CAD_SHADOW"] = "1" if on else "0"
            DURATIONS.clear()
            summary, took = edit(sess, [{"change": "number", "entry": entry, "slot": name,
                                         "to": base + i * 0.1}])
            assert summary.startswith("Changed the part:"), summary
            TOTAL.setdefault((label, kind, on), []).append(took)
            if on and len(TOTAL[(label, kind, on)]) > 1:
                EXTRA.setdefault((label, kind), []).append(DURATIONS[0])
            pipeline.run_from(sess, "undo")
os.environ["AI_CAD_SHADOW"] = "1"
for (label, kind), added in EXTRA.items():
    off = statistics.median(TOTAL[(label, kind, False)])
    on = statistics.median(TOTAL[(label, kind, True)])
    print(f"   {label:>10}, {kind:<20} shadow adds median {statistics.median(added):.2f} s "
          f"(max {max(added):.2f}, n={len(added)});  whole edit {off:.2f} s without, {on:.2f} s with")
print(f"   the first copy of a process also starts its kernel: {COLD[0]:.2f} s to fork, "
      f"then {min([d for v in EXTRA.values() for d in v]):.2f} s and up")
extra = {key: statistics.median(v) for key, v in EXTRA.items()}
check("with the shadow on, a face edit and a rewind each take under 1.5 s more than without (median) "
      "(the measurement that decides the default; see CURSOR.md, Shadow workspace)",
      all(v < 1.5 for v in extra.values()) and shadow.DEFAULT_ON, extra)

# ═════════════════════════════════════════════════════════════════════════════
section("no kernel process is left behind")
remember_pids()
check("the shadow ran in a process of its own at some point", len(SEEN_PIDS) >= 1, SEEN_PIDS)
shadow.shutdown()
POOL.shutdown()
time.sleep(0.5)
check("after shutdown none of the copy kernels is alive",
      pids_alive(SEEN_PIDS) == [], pids_alive(SEEN_PIDS))
check("and the real kernel is, and is still the one holding the design",
      KERNEL.running() and "sh-plate" in (KERNEL.request("designs")["open"]
                                        + KERNEL.request("designs")["saved"]), KERNEL.request("designs"))

raise SystemExit(report(min_checks=36))
