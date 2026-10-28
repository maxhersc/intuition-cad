"""`delegate` (condition B2) on the REAL kernel and the REAL kernel pool.

`test_delegate` proves the loop and the caps with a fake pool. This is where
the isolation claim meets real processes: `AI_CAD_BACKEND=kernel`, the real
`one_agent.turn`, the real catalog actions, a real `KernelPool` of two FreeCAD
kernels, and two workers that each fork the lead's part, build a DIFFERENT
variant of it at the same time, and hand back a recipe fragment with the numbers
the harness measured on its copy. What has to hold: both copies are alive
together (two live kernel processes, different from the lead's), the lead's own
part has exactly its volume before and after the workers, and it changes only
when the lead runs a fragment's step itself. Only the MODELS are scripted
stand-ins at the SDK boundary. **No live Anthropic run has been made.**

SKIPS when no kernel is installed.
"""
import os
import re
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
os.environ["AI_CAD_AGENT"] = "one"
os.environ["AI_CAD_DELEGATE"] = "1"
os.environ.pop("AI_CAD_CONDITION", None)

import delegate  # noqa: E402
import kernel_pool  # noqa: E402
import ledger  # noqa: E402
import llm  # noqa: E402
import one_agent  # noqa: E402
import pipeline  # noqa: E402
import providers  # noqa: E402
from _scripted_model import RoutedClient, reply  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-delegate-"))
llm.RENDER_PATH = TMP / "latest_render.png"
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd",
                              log_path=TMP / "kernel.log", home=TMP / "home",
                              store=TMP / "store")
kernel_client.shared = lambda: KERNEL
pipeline.emit = lambda kind, **kw: None
pipeline.ask_user = lambda q: "go on"
pipeline.review_image = lambda *a, **k: None

WORKER = providers.worker_model()
POOL = kernel_pool.KernelPool(size=2, root=TMP / "pool", source=KERNEL)
delegate.use_pool(POOL)
SESS = "kd-1"


def volume(design):
    state = KERNEL.request("get_state", design=design, timeout=60)["state"]
    return next((b["volume_cm3"] for b in state["bodies"] if b["name"] == "Base"), None)


def hole(dia):
    return ("hole", {"body_name": "Base", "center_x_mm": 0, "center_y_mm": 0,
                     "dia_mm": dia, "why": f"a {dia} mm hole"})


BASE = ("extrude_rectangle", {"body_name": "Base", "length_mm": 40, "width_mm": 40,
                              "height_mm": 10, "why": "the base block"})
FILLET = ("fillet_edges", {"body_name": "Base", "radius_mm": 1.0, "why": "soften"})
ACC = ("accept", {"items": [{"id": "size", "says": "a 40 mm block", "kind": "size",
                             "axis": "longest", "mm": 40, "tol_mm": 0.5}]})

seen = {}
captured = []
real_handle = delegate.handle


def spy(run_, args):
    """What the lead's part held just before and just after the workers."""
    seen["before"] = volume(SESS)
    text, bad = real_handle(run_, args)
    seen["after"] = volume(SESS)
    captured.append((text, bad))
    return text, bad


delegate.handle = spy

try:
    # ═══════════════════════════════════════════════════════════════════════
    section("two workers fork the lead's part and build different variants at once")
    # ═══════════════════════════════════════════════════════════════════════
    live = {}
    barrier = threading.Barrier(2)

    def at_first(tag):
        live[tag] = POOL.pids()

    client = RoutedClient(
        WORKER,
        lead=[reply(ACC, BASE, FILLET),
              reply(("delegate", {"tasks": [
                  {"kind": "variant", "instruction": "TAG-SMALL one 4 mm hole in Base"},
                  {"kind": "variant", "instruction": "TAG-BIG one 12 mm hole in Base"}]})),
              reply(hole(4)),
              reply(("done", {"summary": "A 40 mm block with a 4 mm hole."}))],
        workers={"TAG-SMALL": [reply(hole(4)), reply(("check", {})),
                               reply(("report", {"summary": "4 mm hole"}))],
                 "TAG-BIG": [reply(hole(12)), reply(("check", {})),
                             reply(("report", {"summary": "12 mm hole"}))]},
        barrier=barrier, on_first=at_first)
    llm.use_provider(providers.anthropic_provider({"AI_CAD_EFFORT": "medium"}))
    llm._client = client
    sess = pipeline.get_session(SESS)
    result = one_agent.turn(pipeline, "a 40 mm block with a hole", [], sess)
    text, bad = captured[-1]

    check("the run ended completed", sess.ended == "completed", f"{sess.ended}: {result.text}")
    check("the delegate call succeeded", not bad, text)
    check("both workers got a result, each with a fragment of its own hole",
          text.count(": OK.") == 2 and '"dia_mm":4' in text and '"dia_mm":12' in text, text)
    pids = sorted({p for v in live.values() for p in v})
    check("two pool kernels were alive together, neither the lead's",
          len(pids) == 2 and KERNEL.proc.pid not in pids,
          str((pids, KERNEL.proc.pid)))
    check("the lead's part had the same volume before and after the workers",
          seen["before"] is not None and seen["before"] == seen["after"],
          str((seen["before"], seen["after"])))
    vols = [float(v) for v in re.findall(r"Base[^\n]*?(\d+\.\d+) cm", text)]
    check("the harness measured each copy: the volumes differ, the bigger hole is smaller",
          len(vols) >= 2 and min(vols) < max(vols) < seen["before"], f"{vols} vs {seen['before']}")
    check("the lead then applied the 4 mm hole itself, and only that",
          [e["action"] for e in sess.recipe] == ["extrude_rectangle", "fillet_edges", "hole"]
          and sess.recipe[-1]["args"]["dia_mm"] == 4, str([e["action"] for e in sess.recipe]))
    final = volume(SESS)
    check("its part changed only then: volume dropped by about the 4 mm hole",
          final < seen["after"] and abs((seen["after"] - final) - 3.14159 * 4 * 9 / 1000 * 0.9) < 1.0,
          f"{seen['after']} -> {final}")
    check("every worker copy was closed and handed back",
          len(POOL._free) == len(POOL.members()) and not any(m.designs for m in POOL.members()))
    row = ledger.read(llm.LOG_DIR)[-1]
    check("the ledger row is B2 with the workers' model, tokens and calls",
          row.config["condition"] == "B2" and row.worker_model == WORKER
          and row.delegated == 2 and row.worker_calls == 6 and row.worker_tokens == 720,
          str((row.config.get("condition"), row.worker_model, row.delegated,
               row.worker_calls, row.worker_tokens)))

    # ═══════════════════════════════════════════════════════════════════════
    section("a crash, an unknown design and too many tasks change nothing")
    # ═══════════════════════════════════════════════════════════════════════
    before = volume(SESS)
    client = RoutedClient(
        WORKER,
        lead=[reply(("delegate", {"tasks": [
                  {"kind": "variant", "instruction": "TAG-CRASH a hole"},
                  {"kind": "component", "instruction": "TAG-GONE a lid", "design": "no-such"}]})),
              reply(("delegate", {"tasks": [{"kind": "diagnose", "instruction": "TAG-A"}] * 3})),
              reply(("done", {"summary": "end"}))],
        workers={"TAG-CRASH": [RuntimeError("worker model fell over")] * 3})
    llm._client = client
    captured.clear()
    result = one_agent.turn(pipeline, "now try workers", [], sess)
    first, second = captured[0], captured[1]
    check("a worker that crashes is one line, and the other task's unknown design too",
          first[0].count("FAILED, ") == 2 and "worker model fell over" in first[0]
          and "could not copy the part" in first[0], first[0])
    check("three tasks on a pool of two are refused before anything starts",
          second[1] and "at most 2" in second[0], second[0])
    check("the lead's part is exactly as it was", volume(SESS) == before)
    check("the pool still works afterwards: both members are free",
          len(POOL._free) == len(POOL.members()))
finally:
    delegate.handle = real_handle
    delegate.use_pool(None)
    POOL.shutdown()
    KERNEL.stop()
    llm.use_provider(llm.CLOUD)
    llm._client = None
    for key in ("AI_CAD_AGENT", "AI_CAD_DELEGATE", "AI_CAD_BACKEND"):
        os.environ.pop(key, None)

raise SystemExit(report(min_checks=14))
