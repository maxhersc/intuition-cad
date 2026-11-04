"""The agent tree (condition T) on the REAL kernel and the REAL kernel pool.

`test_agent_tree` proves the rules with a fake pool and fake boxes. This is where
they meet real processes: `AI_CAD_BACKEND=kernel`, the real `one_agent.turn` as
the root, the real catalog actions, a real `KernelPool` of two FreeCAD kernels,
and two SECTION LEADS that each fork the root's part, build their own section at
the same time, and hand back a recipe fragment. What has to hold:

  * both forks are alive together (two live pool kernels, neither the root's)
  * the root's own part is EMPTY until the root applies a fragment
  * `apply` replays a fragment through the root's own action path, so the
    sections land in the root's recipe and in the shared kernel
  * the arm was built overlapping the plate and below its envelope, and
    `integrate` finds both by the KERNEL'S measurement (500 mm3, 5 mm), and tells
    BOTH sections, which is what the test reads off the nodes
  * a lead whose model crashes changes nothing in the root's part

Only the MODELS are scripted stand-ins at the SDK boundary. **No live Anthropic
run has been made.** SKIPS when no kernel is installed.
"""
import os
import tempfile
import threading
from pathlib import Path

from _harness import check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["ANTHROPIC_API_KEY"] = "sk-ant-test"
os.environ["AI_CAD_AGENT"] = "tree"
for key in ("AI_CAD_CONDITION", "AI_CAD_DELEGATE"):
    os.environ.pop(key, None)

import agent_tree  # noqa: E402
import delegate  # noqa: E402
import kernel_pool  # noqa: E402
import ledger  # noqa: E402
import llm  # noqa: E402
import one_agent  # noqa: E402
import pipeline  # noqa: E402
import providers  # noqa: E402
from _scripted_model import TaggedClient, reply  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-tree-"))
llm.RENDER_PATH = TMP / "latest_render.png"
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd",
                              log_path=TMP / "kernel.log", home=TMP / "home",
                              store=TMP / "store")
kernel_client.shared = lambda: KERNEL
pipeline.emit = lambda kind, **kw: None
pipeline.ask_user = lambda q: "go on"
pipeline.review_image = lambda *a, **k: None

POOL = kernel_pool.KernelPool(size=2, root=TMP / "pool", source=KERNEL)
delegate.use_pool(POOL)
SESS = "kt-1"

CONTRACT = {
    "goal": "a plate with one arm",
    "sections": [
        {"name": "plate", "bodies": ["Plate"],
         "envelope": {"min": [-30, -30, 0], "max": [30, 30, 10]}},
        {"name": "arm", "bodies": ["Arm"],
         "envelope": {"min": [10, -10, 10], "max": [30, 10, 60]}}],
    "interfaces": [{"id": "foot", "owner": "plate", "users": ["arm"],
                    "kind": "seat", "says": "the arm stands on the plate's top face",
                    "spec": {"seat_z_mm": 10}}]}
ACC = ("accept", {"items": [{"id": "stated", "says": "a plate with an arm",
                             "kind": "stated"}]})


def bodies(design):
    state = KERNEL.request("get_state", design=design, timeout=60)["state"]
    return {b["name"]: b for b in state["bodies"]}


live, seen, captured = {}, {}, {}
real_apply, real_attach = agent_tree.Tree.apply, agent_tree.attach


def spy_apply(self, caller, a):
    seen.setdefault("before", sorted(bodies(SESS)))
    return real_apply(self, caller, a)


def spy_attach(run):
    real_attach(run)
    captured["run"] = run


agent_tree.Tree.apply = spy_apply
agent_tree.attach = spy_attach


def thread_names():
    return [t for t in threading.enumerate() if t.name.startswith("tree-") and t.is_alive()]


try:
    # ═══════════════════════════════════════════════════════════════════════
    section("two section leads fork the root's part, build in parallel, and are integrated")
    # ═══════════════════════════════════════════════════════════════════════
    barrier = threading.Barrier(2)

    def at_first(tag):
        live[tag] = POOL.pids()

    client = TaggedClient(
        {"TAG-PLATE": [reply(("extrude_rectangle", {
                            "body_name": "Plate", "length_mm": 60, "width_mm": 60,
                            "height_mm": 10, "why": "the plate"})),
                       reply(("check", {})),
                       reply(("report", {"summary": "plate built"}))],
         "TAG-ARM": [reply(("extrude_rectangle", {
                         "body_name": "Arm", "length_mm": 10, "width_mm": 10,
                         "height_mm": 40, "center_x_mm": 20, "base_z_mm": 5,
                         "why": "the arm, 5 mm too low"})),
                     reply(("check", {})),
                     reply(("report", {"summary": "arm built"}))]},
        root=[
            reply(("contract", {"action": "set", "contract": CONTRACT}),
                  ("spawn", {"role": "lead", "section": "plate", "name": "plate",
                             "tokens": 100000, "instruction": "TAG-PLATE the plate"}),
                  ("spawn", {"role": "lead", "section": "arm", "name": "arm",
                             "tokens": 100000, "instruction": "TAG-ARM the arm"})),
            reply(("wait", {"seconds": 120})),
            reply(("wait", {"seconds": 120})),
            reply(("collect", {"child": "plate"}), ("collect", {"child": "arm"}),
                  ("apply", {"child": "plate"}), ("apply", {"child": "arm"}),
                  ACC, ("integrate", {})),
            reply(text="The arm overlaps the plate; reported to both sections.")],
        barrier=barrier, on_first=at_first)
    llm.use_provider(providers.anthropic_provider({"AI_CAD_EFFORT": "medium"}))
    llm._client = client
    sess = pipeline.get_session(SESS)
    result = one_agent.turn(pipeline, "a plate with an arm", [], sess)
    tree = captured["run"].tree

    leads = [tree.nodes["plate"], tree.nodes["arm"]]
    check("both leads finished", all(n.state == "done" for n in leads),
          str([(n.id, n.state, n.reason) for n in leads]))
    pids = sorted({p for v in live.values() for p in v})
    check("two pool kernels were alive together, neither the root's",
          len(pids) == 2 and KERNEL.proc.pid not in pids, str((pids, KERNEL.proc.pid)))
    check("the root's part was empty until it applied a fragment", seen["before"] == [],
          str(seen))
    final = bodies(SESS)
    check("after apply the shared kernel holds both sections' bodies, as built",
          sorted(final) == ["Arm", "Plate"]
          and abs(final["Plate"]["volume_cm3"] - 36.0) < 1e-3
          and abs(final["Arm"]["volume_cm3"] - 4.0) < 1e-3,
          str({k: v["volume_cm3"] for k, v in final.items()}))
    check("they arrived through the root's own action path: they are in its recipe",
          [e["action"] for e in sess.recipe] == ["extrude_rectangle", "extrude_rectangle"],
          str([e["action"] for e in sess.recipe]))
    texts = [f for n in leads for f in n.findings]
    check("integrate found the overlap by the kernel's measurement: 500 mm3 (10 x 10 x 5)",
          any("Plate (section plate) and Arm (section arm) share 500.000 mm3" in f
              or "Arm (section arm) and Plate (section plate) share 500.000 mm3" in f
              for f in texts), str(texts))
    check("  ...and that the arm leaves its envelope, by 5.000 mm",
          any("Arm leaves section arm's envelope: 5.000 mm below z=10" in f
              for f in leads[1].findings), str(leads[1].findings))
    check("  ...BOTH sections were told, and both are marked to recheck",
          any("share 500.000" in f for f in leads[0].findings)
          and any("share 500.000" in f for f in leads[1].findings)
          and tree.contract.needs_recheck("plate") and tree.contract.needs_recheck("arm"))
    check("  ...the pool kernels are back and the run left no tree thread",
          len(POOL._free) == len(POOL.members()) and not thread_names())
    row = ledger.read(llm.LOG_DIR)[-1]
    check("the ledger row is condition T with a 3-agent, 2-level tree",
          row.config["condition"] == "T" and row.tree["agents"] == 3
          and row.tree["depth"] == 2 and row.tree["leads"] == 2
          and row.tree["tokens"] == row.tokens, str((row.config.get("condition"), row.tree)))

    # ═══════════════════════════════════════════════════════════════════════
    section("a lead whose model crashes changes nothing in the root's part")
    # ═══════════════════════════════════════════════════════════════════════
    before = bodies(SESS)
    client = TaggedClient(
        {"TAG-CRASH": [reply(("extrude_rectangle", {
                           "body_name": "Ghost", "length_mm": 5, "width_mm": 5,
                           "height_mm": 5})),
                       RuntimeError("lead model fell over")] * 2},
        root=[reply(("contract", {"action": "set", "contract": CONTRACT}),      # a tree lives for one turn
                    ("spawn", {"role": "lead", "section": "arm", "name": "crash",
                               "tokens": 50000, "instruction": "TAG-CRASH build"})),
              reply(("wait", {"seconds": 60})),
              reply(("collect", {"child": "crash"}), ("apply", {"child": "crash"})),
              reply(text="it failed")])
    llm._client = client
    sess = pipeline.get_session(SESS)
    one_agent.turn(pipeline, "try the arm again", [], sess)
    crash = captured["run"].tree.nodes["crash"]
    check("the crashed lead is FAILED with its reason", crash.state == "failed"
          and "lead model fell over" in crash.reason, f"{crash.state}: {crash.reason}")
    check("the root's part is exactly as it was: no Ghost, same volumes",
          "Ghost" not in bodies(SESS)
          and {k: v["volume_cm3"] for k, v in bodies(SESS).items()}
          == {k: v["volume_cm3"] for k, v in before.items()})
    check("its fork was closed and handed back", len(POOL._free) == len(POOL.members())
          and not any(m.designs for m in POOL.members()) and not thread_names())
finally:
    agent_tree.Tree.apply = real_apply
    agent_tree.attach = real_attach
    delegate.use_pool(None)
    POOL.shutdown()
    KERNEL.stop()
    llm.use_provider(llm.CLOUD)
    llm._client = None
    for key in ("AI_CAD_AGENT", "AI_CAD_BACKEND"):
        os.environ.pop(key, None)

raise SystemExit(report(min_checks=13))
