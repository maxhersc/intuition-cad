"""The shadow workspace's logic, with a stand-in fork (shadow.py, MAX-52).

No kernel and no Fusion: the pool is a fake whose `fork` hands out a fake
member, and the pipeline's bridge functions (`get_fusion_state`,
`_replay_entries`, the new-document request) are scripted. What is proved here
is the DECISION: what the copy's state and the copy's replay turn into (let the
edit through, refuse it in words, or say it was not checked and let it through),
that the copy is always given back, that a Stop is let through, that a finding
the part already had does not refuse its edit, and that the hook in
`pipeline._run_rewind` sits before the real build. `test_kernel_shadow` is the
same against real processes.
"""
import os
import re
import threading
from types import SimpleNamespace

from _harness import ROOT, check, report, section

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ.pop("AI_CAD_SHADOW", None)

import kernel_client  # noqa: E402
import kernel_pool  # noqa: E402
import llm  # noqa: E402
import pipeline  # noqa: E402
import rewind_edit  # noqa: E402
import shadow  # noqa: E402

NOTES: list[str] = []
pipeline.emit = lambda kind, **kw: NOTES.append(kw.get("text", "")) if kind == "note" else None


def body(name, cm3=10.0):
    return {"name": name, "volume_cm3": cm3, "is_solid": True, "face_count": 6,
            "bounding_box_mm": {"min": [0, 0, 0], "max": [10, 10, 10]}}


def state(*bodies, timeline=3):
    return {"design_name": "fork-d", "bodies": list(bodies),
            "timeline": [{"index": i, "name": f"F{i}"} for i in range(timeline)]}


PLAN = {"design_intent": {"archetype": "plate", "stance": "plain", "key_move": "k",
                          "finishing": "none"}, "parameters": [],
        "steps": ["1. [extrude_rectangle] a plate.", "2. [hole] a hole.",
                  "3. [hole] another hole."]}
RECIPE = [
    {"plan_step": 1, "action": "extrude_rectangle", "timeline_before": 0, "params_before": [],
     "args": {"body_name": "A", "length_mm": 80, "width_mm": 40, "height_mm": 10}},
    {"plan_step": 2, "action": "hole", "timeline_before": 1, "params_before": [],
     "args": {"body_name": "A", "center_x_mm": 20, "center_y_mm": 0, "dia_mm": 6}},
    {"plan_step": 3, "action": "hole", "timeline_before": 2, "params_before": [],
     "args": {"body_name": "A", "center_x_mm": -20, "center_y_mm": 0, "dia_mm": 6}}]
MIDDLE = rewind_edit.apply(RECIPE, PLAN, [{"change": "number", "entry": 2, "slot": "dia_mm", "to": 9}])
ADDED = rewind_edit.apply(RECIPE, PLAN, [{"change": "add", "after": 3, "action": "hole",
                                          "slots": {"body_name": "A", "center_x_mm": 0,
                                                    "center_y_mm": 10, "dia_mm": 4},
                                          "step": "[hole] a third."}])
check("the fixtures are what they claim: a change in the middle, an addition at the end",
      not isinstance(MIDDLE, str) and not isinstance(ADDED, str)
      and MIDDLE.first == 1 and ADDED.first == 3, (MIDDLE, ADDED))


class Member:
    def __init__(self):
        self.restarts = 0
        self.stopped = False

    def stop(self):
        self.stopped = True


class Pool:
    def __init__(self, error=None):
        self.error, self.forks, self.released, self.members = error, [], [], []

    def fork(self, design=None, *, wait=0.0):
        self.forks.append((design, wait))
        if self.error is not None:
            raise self.error
        member = Member()
        self.members.append(member)
        return member

    def release(self, member):
        self.released.append(member)


class World:
    """The pipeline's bridge, scripted: what the copy holds before the replay,
    after it, and what the replay says."""

    def __init__(self, before, after, error="", crash=False, raises=None):
        self.now, self.after, self.error, self.crash, self.raises = before, after, error, crash, raises
        self.new_documents = 0
        self.replayed: list = []
        self.thread_kernels: list = []

    def get_fusion_state(self, **kwargs):
        return {"status": "success", "state": self.now}

    def send_request_to_fusion(self, kind, **kwargs):
        assert kind == "new_document", kind
        self.new_documents += 1
        self.now = state(timeline=0)
        return {"status": "success", "state": self.now}

    def replay(self, entries, plan, st, *, render_last=True, first_number=1, **kwargs):
        self.replayed.append((len(entries), first_number, render_last))
        self.thread_kernels.append(kernel_client.active())
        if self.raises is not None:
            raise self.raises
        if self.crash:
            self.crash.restarts += 1
        if self.error:
            return self.error, entries[:1], st      # the first built, the second did not
        self.now = self.after
        return "", entries, self.after


REAL = (pipeline.get_fusion_state, pipeline._replay_entries, llm.send_request_to_fusion)


def preview(world, pool, rewound=MIDDLE, *, acceptance_items=None, requirements=None):
    pipeline.get_fusion_state = world.get_fusion_state
    pipeline._replay_entries = world.replay
    llm.send_request_to_fusion = world.send_request_to_fusion
    shadow.use_pool(pool)
    NOTES.clear()
    sess = SimpleNamespace(id="d", acceptance=acceptance_items or [])
    ctx = SimpleNamespace(requirements=requirements or {})
    try:
        return shadow.preview(pipeline, sess, ctx, RECIPE, rewound)
    finally:
        pipeline.get_fusion_state, pipeline._replay_entries, llm.send_request_to_fusion = REAL
        shadow.use_pool(None)


# ═════════════════════════════════════════════════════════════════════════════
section("a copy that passes lets the edit through")
pool = Pool()
world = World(state(body("A")), state(body("A", 9.0), timeline=4))
out = preview(world, pool)
check("nothing blocking: the answer is '' and the real build goes ahead", out == "", out)
check("one copy was made, of this design, without waiting for a busy pool",
      pool.forks == [("d", 0.0)], pool.forks)
check("and given back", pool.released == pool.members and len(pool.members) == 1)
check("the user is told it was checked on a copy first",
      any("Checked on a copy of the part first" in n and "nothing blocking" in n for n in NOTES),
      NOTES)
check("the replay ran with the copy as this thread's kernel, and without a render",
      world.thread_kernels == [pool.members[0]] and world.replayed[0][2] is False,
      world.thread_kernels)
check("a change in the middle rebuilds the whole recipe in a fresh document of the copy "
      "(a fork has no undo history to rewind)",
      world.new_documents == 1 and world.replayed == [(3, 1, False)],
      (world.new_documents, world.replayed))
check("and the thread's kernel is the shared one again afterwards",
      getattr(kernel_client._local, "kernel", None) is None)

section("an addition at the end replays only the new entry, on the copy as it is")
world = World(state(body("A")), state(body("A", 9.0), timeline=4))
out = preview(world, Pool(), ADDED)
check("no fresh document; only entry 4 replayed, numbered 4",
      out == "" and world.new_documents == 0 and world.replayed == [(1, 4, False)],
      (out, world.new_documents, world.replayed))

# ═════════════════════════════════════════════════════════════════════════════
section("a step that does not build refuses the edit in words")
pool = Pool()
world = World(state(body("A")), None, error="hole (recipe step 2): ValueError: removed no material")
out = preview(world, pool)
check("the refusal says it did not build, names the entry and the reason",
      "would not build" in out and "entry 2" in out and "removed no material" in out, out)
check("it says nothing was changed, and ends so the lead may write another change",
      shadow.UNTOUCHED in out and out.endswith(pipeline.REWIND_ROLLED_BACK), out)
check("the copy was still given back", pool.released == pool.members)
check("no 'nothing blocking' line was said", not any("nothing blocking" in n for n in NOTES), NOTES)

section("a blocking finding the change brings refuses it, with the numbers")
pool = Pool()
world = World(state(body("A")), state(body("A"), body("Block"), timeline=4))
out = preview(world, pool)
check("two separate bodies is named, as the check words it",
      "failing 1 blocking check" in out and "2 separate bodies (A, Block)" in out, out)
check("and that nothing was changed", out.endswith(pipeline.REWIND_ROLLED_BACK)
      and shadow.UNTOUCHED in out, out)

section("a finding the part already had does not refuse its edit")
world = World(state(body("A"), body("B")), state(body("A"), body("B"), timeline=4))
out = preview(world, Pool())
check("two bodies stood before and stand after: the change did not bring it", out == "", out)
world = World(state(body("A"), body("B")), state(body("A"), body("B"), body("C"), timeline=4))
out = preview(world, Pool())
check("a THIRD body is the change's own, though the first two are not",
      "3 separate bodies" in out, out)
world = World(state(body("A"), timeline=3), state(body("A"), body("B"), timeline=4))
out = preview(world, Pool())
check("the D1 'no fillet in the N-entry timeline' the part had is not re-raised "
      "when N grows; only the new body is named",
      "failing 1 blocking check" in out and "D1" not in out, out)

# ═════════════════════════════════════════════════════════════════════════════
section("the acceptance list: an item that held and now fails refuses it")
items = [{"id": "heavy", "says": "the part has material", "kind": "volume", "lo": 5000.0, "hi": None},
         {"id": "huge", "says": "the part is huge", "kind": "volume", "lo": 1e9, "hi": None}]
world = World(state(body("A", 10.0)), state(body("A", 3.0), timeline=4))
out = preview(world, Pool(), acceptance_items=items)
check("`heavy` held at 10000 mm3 and now measures 3000: named, with the number",
      "acceptance item `heavy`" in out and "3000.0 mm3" in out, out)
check("`huge` failed before and still fails: not the change's, not named", "`huge`" not in out, out)
world = World(state(body("A", 10.0)), state(body("A", 9.0), timeline=4))
out = preview(world, Pool(), acceptance_items=items)
check("a change that keeps `heavy` goes through", out == "", out)

# ═════════════════════════════════════════════════════════════════════════════
section("a copy that cannot give a verdict says so and lets the edit through")
for label, make in (("no copy could be saved", lambda: Pool(kernel_client.KernelError("disk full"))),
                    ("the pool is busy", lambda: Pool(kernel_pool.PoolFull("all in use")))):
    pool = make()
    out = preview(World(state(body("A")), state(body("A"))), pool)
    check(f"{label}: '' (the edit goes ahead), with ONE line saying it was not checked",
          out == "" and sum("Not checked on a copy first" in n for n in NOTES) == 1, (out, NOTES))
    check(f"{label}: nothing was given back that was never taken", pool.released == [])

pool = Pool()
world = World(state(body("A")), state(body("A", 1.0)))


def crash_replay(entries, plan, st, **kwargs):
    pool.members[0].restarts += 1
    return "the kernel stopped: crash", [], st


world.replay = crash_replay
out = preview(world, pool)
check("a kernel that crashed during the replay is no verdict on the edit: '' and a note",
      out == "" and any("crashed" in n for n in NOTES), (out, NOTES))
check("and the copy was given back", pool.released == pool.members)

pool = Pool()
world = World(state(body("A")), None, raises=llm.PipelineError("Timed out after 90s"))
out = preview(world, pool)
check("a copy that times out or raises is a note, not a refusal",
      out == "" and any("could not be checked" in n for n in NOTES), (out, NOTES))
check("and is given back", pool.released == pool.members)

pool = Pool()
world = World(state(body("A")), None, raises=llm.PipelineCancelled("stop"))
try:
    preview(world, pool)
    raised = False
except llm.PipelineCancelled:
    raised = True
check("a Stop is let through, not swallowed as a failed copy", raised)
check("and the copy is given back even then", pool.released == pool.members and len(pool.members) == 1)

# ═════════════════════════════════════════════════════════════════════════════
section("when it does not run, it says so, or says nothing when switched off")
os.environ["AI_CAD_SHADOW"] = "0"
pool = Pool()
out = preview(World(state(body("A")), state(body("A"))), pool)
check("AI_CAD_SHADOW=0: no copy is made, no line is said, the edit goes ahead",
      out == "" and pool.forks == [] and NOTES == [], (out, pool.forks, NOTES))
for off in ("off", "no", "false"):
    os.environ["AI_CAD_SHADOW"] = off
    check(f"AI_CAD_SHADOW={off} also stops it", not shadow.enabled())
os.environ["AI_CAD_SHADOW"] = "1"
check("AI_CAD_SHADOW=1 starts it", shadow.enabled())
os.environ.pop("AI_CAD_SHADOW")
check("unset, it follows DEFAULT_ON", shadow.enabled() == shadow.DEFAULT_ON)

os.environ["AI_CAD_BACKEND"] = "fusion"
shadow._said.clear()
pool = Pool()
out = preview(World(state(body("A")), state(body("A"))), pool)
check("on Fusion: no copy is made (there is no pool), one line says why, the edit goes ahead",
      out == "" and pool.forks == [] and any("Fusion" in n for n in NOTES), (out, NOTES))
out = preview(World(state(body("A")), state(body("A"))), pool)
check("and it does not say it again on every edit", NOTES == [], NOTES)
os.environ["AI_CAD_BACKEND"] = "kernel"

# ═════════════════════════════════════════════════════════════════════════════
section("the copy is a thread's kernel, and never anyone else's")
sentinel, mine = object(), object()
real_shared = kernel_client.shared
kernel_client.shared = lambda: sentinel
seen = {}


def other():
    seen["other"] = kernel_client.active()


try:
    with kernel_client.using(mine):
        t = threading.Thread(target=other)
        t.start(), t.join()
        inside = kernel_client.active()
    after = kernel_client.active()
    try:
        with kernel_client.using(mine):
            raise RuntimeError("x")
    except RuntimeError:
        restored = kernel_client.active()
finally:
    kernel_client.shared = real_shared
check("inside `using` this thread gets the copy; another thread still gets the shared kernel",
      inside is mine and seen["other"] is sentinel, (inside, seen))
check("afterwards, and after an exception, the shared kernel again",
      after is sentinel and restored is sentinel)

# ═════════════════════════════════════════════════════════════════════════════
section("the hook sits before the real build")
source = (ROOT / "pipeline.py").read_text()
body_text = source[source.index("def _run_rewind("):source.index("def _run_undo(")]
check("`_run_rewind` previews on a copy BEFORE `build_rewind`, and refuses on the answer",
      0 < body_text.index("shadow.preview(") < body_text.index("build_rewind(ctx")
      and re.search(r"if blocked:\s+ctx\.stage = STAGES\[7\]\s+run\.summary = f\"\{REWIND_FAILED\} \{blocked\}\"",
                    body_text) is not None)
check("the amend, fast-path and agent-written paths are not previewed: only `_run_rewind` calls it",
      source.count("shadow.preview(") == 1)

raise SystemExit(report(min_checks=40))
