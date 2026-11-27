"""`delegate` and condition B2: scripted lead and workers, fake pool.

The lead and the workers are scripted models AT THE SDK BOUNDARY (one routing
client: the model name says lead or worker, the job text says which worker),
the CAD bridge is the same fake `test_one_agent` uses, and the kernel pool is a
fake whose members each hold their own copy of the part. What is asserted is
what the HARNESS does: that two workers really run at the same time (a barrier
that times out if they do not), that a build job runs on a COPY and returns a
fragment the lead can apply, that the lead's part is untouched until it does,
that a worker which crashes, times out, never reports or cannot fork returns
one line and changes nothing, that a worker has no `done`, `ask_user`, `rewind`,
`script` or `delegate`, that research facts are verified against the pages the
worker fetched, that worker tokens are in the run's usage table, budget and
ledger row, and that B2 is a condition of its own. The real kernel is
`test_kernel_delegate`. **No live run has been made** (no key, no baseline);
nothing here says B2 is better or worse than B.
"""

import json
import os
import re
import threading
import types

from _harness import check, report, section
from _scripted_model import RoutedClient, reply

import budget
import design_checks
import delegate
import kernel_pool
import ledger
import llm
import one_agent
import pipeline
import providers
import research

CLOUD = llm.CLOUD
os.environ["ANTHROPIC_API_KEY"] = "sk-ant-test"
os.environ["AI_CAD_AGENT"] = "one"
os.environ.pop("AI_CAD_CONDITION", None)
os.environ["AI_CAD_DELEGATE"] = "1"

WORKER = providers.worker_model()
STATE0 = {"design_name": "T", "bodies": [], "sketches": [], "parameters": [],
          "timeline": []}
LIVE = {"state": STATE0}
SCRIPTS: list[str] = []


def body_state(n, height=25.0):
    return {"design_name": "T", "parameters": [], "sketches": [],
            "bodies": [{"name": "Box", "volume_cm3": 10.0, "is_solid": True,
                        "face_count": 6, "edge_count": 12, "bbox_fill": 1.0,
                        "base_footprint_mm2": 400.0,
                        "bounding_box_mm": {"min": [0, 0, 0], "max": [20, 20, height]}}],
            "timeline": [{"index": i, "name": f"F{i}", "entity_type": "X"}
                         for i in range(n)]}


def fake_script(script):
    SCRIPTS.append(script)
    n = len(LIVE["state"].get("timeline") or []) + 1
    LIVE["state"] = body_state(n)
    return {"status": "success", "stdout": "ok", "error": None,
            "render_updated": False, "state": LIVE["state"]}


pipeline.ensure_fusion_ready = lambda: None
pipeline.check_addin_current = lambda: None
pipeline.start_in_clean_document = lambda ctx: ""
pipeline.get_fusion_state = lambda *a, **k: {"state": LIVE["state"]}
pipeline.run_script_in_fusion = fake_script
pipeline.emit = lambda kind, **kw: None
pipeline.ask_user = lambda q: "ok"
pipeline.review_image = lambda *a, **k: None
pipeline.sync_session = lambda sess: None
llm.get_fusion_state = lambda *a, **k: {"state": LIVE["state"]}
import backend  # noqa: E402
backend.is_kernel = lambda: True        # the fake pool stands in for the kernel

design_checks.check_geometry = lambda *a, **k: []


# ─── a fake pool: each member holds its own copy ────────────────────────────

class FakeMember:
    def __init__(self, copy_of):
        self.state = json.loads(json.dumps(copy_of))
        self.scripts, self.measures = [], []
        self.folder = "/nonexistent"

    def request(self, kind, **kw):
        if kind == "get_state":
            return {"status": "success", "state": self.state}
        if kind == "execute_script":
            self.scripts.append(kw["script"])
            if "BOOM" in kw["script"]:
                return {"status": "failure", "error": "boom: nothing cut"}
            h = re.search(r"height_mm=([\d.]+)", kw["script"])
            self.state = body_state(len(self.scripts), float(h.group(1)) if h else 25.0)
            return {"status": "success", "state": self.state, "stdout": "ok"}
        if kind == "measure":
            self.measures.append((kw["query"], kw.get("args")))
            return {"status": "success", "measurement": {"mm": 3.5}}
        raise AssertionError(kind)


class FakePool:
    def __init__(self, size=2):
        self.size, self.members, self.released, self.fail = size, [], [], None
        self.lock = threading.Lock()

    def fork(self, design=None, wait=0.0):
        if self.fail:
            raise self.fail
        with self.lock:
            m = FakeMember(LIVE["state"])
            self.members.append(m)
        return m

    def release(self, member):
        self.released.append(member)


def Router(lead, workers, barrier=None, delay=0.0):
    return RoutedClient(WORKER, lead, workers, barrier, delay)


def run(router, pool, *, user="make a box", sess_id="d1"):
    llm.use_provider(providers.anthropic_provider({"AI_CAD_EFFORT": "medium"}))
    llm._client = router
    llm.reset_tokens()      # one process, many runs: each starts its own table
    delegate.use_pool(pool)
    SCRIPTS.clear()
    LIVE["state"] = STATE0
    sess = pipeline.get_session(sess_id)
    result = one_agent.turn(pipeline, user, [], sess)
    return result, sess


ACC = ("accept", {"items": [{"id": "height", "says": "a box 25 mm tall",
                             "kind": "size", "axis": "z", "mm": 25, "tol_mm": 0.5}]})
EXT = "extrude_rectangle"


def ext(height):
    return (EXT, {"body_name": "Box", "length_mm": 20, "width_mm": 20,
                  "height_mm": height, "why": f"a {height} block"})


try:
    # ═══════════════════════════════════════════════════════════════════════
    section("B2 is a condition of its own, and the switch cannot disagree with the label")
    # ═══════════════════════════════════════════════════════════════════════
    check("agent one + AI_CAD_DELEGATE=1 is delegating", providers.delegate_selected())
    check("  ...and the ledger calls it B2", ledger.condition_now() == "B2")
    os.environ["AI_CAD_DELEGATE"] = "0"
    check("delegation off: the ledger says B", ledger.condition_now() == "B"
          and not providers.delegate_selected())
    os.environ.pop("AI_CAD_DELEGATE")
    os.environ["AI_CAD_CONDITION"] = "B2"
    check("a benchmark runner naming B2 turns it on without the flag",
          providers.delegate_selected() and ledger.condition_now() == "B2")
    os.environ["AI_CAD_CONDITION"] = "B"
    os.environ["AI_CAD_DELEGATE"] = "1"
    check("told it is B, the tool is NOT offered (no B2 run recorded as B)",
          not providers.delegate_selected() and ledger.condition_now() == "B")
    os.environ["AI_CAD_CONDITION"] = "K"
    check("another explicit condition wins and withholds the tool",
          not providers.delegate_selected() and ledger.condition_now() == "K")
    os.environ.pop("AI_CAD_CONDITION")
    os.environ["AI_CAD_AGENT"] = "pipeline"
    check("the pipeline never delegates, whatever the flag says",
          not providers.delegate_selected() and ledger.condition_now() == "pipeline")
    os.environ["AI_CAD_AGENT"] = "one"
    check("B2 is a ledger condition", "B2" in ledger.CONDITIONS)
    check("the workers' model is Haiku, from the model table",
          WORKER == providers.ANTHROPIC_MODELS.low == "claude-haiku-5-5")
    check("  ...unless AI_CAD_WORKER_MODEL names another",
          providers.worker_model({"AI_CAD_WORKER_MODEL": "m-x"}) == "m-x")

    # ═══════════════════════════════════════════════════════════════════════
    section("the lead's tool list: B is as it was, B2 has one more tool")
    # ═══════════════════════════════════════════════════════════════════════
    names_b = [t["name"] for t in one_agent.tools()]
    check("`delegate` is not in the base tool list (B and the MCP server)",
          "delegate" not in names_b)
    spec = delegate.tool()
    check("the tool takes a list of tasks with a kind, an instruction and a design",
          set(spec["input_schema"]["properties"]["tasks"]["items"]["properties"])
          == {"kind", "instruction", "design"}
          and spec["input_schema"]["properties"]["tasks"]["items"]["properties"]
          ["kind"]["enum"] == list(delegate.KINDS))
    check("  ...and is the same on every call (a stable cached prefix)",
          json.dumps(delegate.tool(), sort_keys=True) == json.dumps(spec, sort_keys=True))

    # ═══════════════════════════════════════════════════════════════════════
    section("two workers build two variants in parallel; the lead's part is untouched until it applies one")
    # ═══════════════════════════════════════════════════════════════════════
    pool = FakePool(size=2)
    barrier = threading.Barrier(2)
    router = Router(
        lead=[reply(("delegate", {"tasks": [
                  {"kind": "variants", "instruction": "TAG-A a 25 mm tall block"},
                  {"kind": "variant", "instruction": "TAG-B a 30 mm tall block"}]})),
              reply(ACC, ext(25)),
              reply(("done", {"summary": "A 25 mm box."}))],
        workers={"TAG-A": [reply(ext(25)), reply(("check", {})),
                           reply(("report", {"summary": "25 mm block built"}))],
                 "TAG-B": [reply(ext(30)), reply(("check", {})),
                           reply(("report", {"summary": "30 mm block built"}))]},
        barrier=barrier)
    result, sess = run(router, pool, sess_id="d-par")
    check("the run finished with the lead's summary",
          result.kind == "run" and result.text.startswith("A 25 mm box."), result.text)
    check("two workers ran, each on its own copy of the part",
          len(pool.members) == 2 and pool.members[0] is not pool.members[1]
          and all(len(m.scripts) == 1 for m in pool.members))
    check("  ...and both were handed back to the pool", len(pool.released) == 2)
    check("they built DIFFERENT variants",
          sorted(float(re.search(r"height_mm=([\d.]+)", m.scripts[0]).group(1))
                 for m in pool.members) == [25.0, 30.0], str([m.scripts for m in pool.members]))
    check("they ran at the same time (the barrier would have timed out)",
          barrier.n_waiting == 0 and not barrier.broken)
    lead_calls = [r for r in router.requests if r["model"] != WORKER]
    check("the lead was offered `delegate`, and its system prompt says when to use it",
          "delegate" in lead_calls[0]["tools"]
          and "DELEGATING" in json.dumps(lead_calls[0]["system"]))
    # the lead's delegate result, as the lead saw it
    sent = [r for r in router.requests if r["model"] != WORKER]
    check("the lead made three calls", len(sent) == 3)
    check("the lead's recipe holds ONLY what the lead then ran itself",
          [e["action"] for e in sess.recipe] == [EXT], str(sess.recipe))
    check("  ...the bridge saw exactly the lead's one script, none of the workers'",
          len(SCRIPTS) == 1, str(len(SCRIPTS)))

    # ═══════════════════════════════════════════════════════════════════════
    section("what the lead is told: a fragment it can apply, measured, and 'nothing changed'")
    # ═══════════════════════════════════════════════════════════════════════
    captured = []
    real_handle = delegate.handle

    def spy(run_, args):
        text, bad = real_handle(run_, args)
        captured.append((text, bad))
        return text, bad
    delegate.handle = spy
    pool = FakePool(size=2)
    router = Router(
        lead=[reply(("delegate", {"tasks": [
                  {"kind": "variant", "instruction": "TAG-A a 25 mm tall block"}]})),
              reply(("done", {"summary": "stopped"}))],
        workers={"TAG-A": [reply(ext(25)), reply(("report", {"summary": "built"}))]})
    run(router, pool, sess_id="d-text")
    text, bad = captured[-1]
    check("a result is not an error", not bad, text)
    check("it names the worker, its kind and its turns", "Worker 1 (variant, 2 turn(s)" in text, text)
    check("it lists the action with its arguments as a fragment",
          "1. extrude_rectangle" in text and '"height_mm":25' in text, text)
    check("it says nothing is applied until the lead runs the steps",
          "nothing is applied until you run these steps yourself" in text)
    check("it carries what the HARNESS measured on the copy, not the worker's say-so",
          "on its copy:" in text and "Box" in text, text)
    check("it ends by saying the lead's part has not changed",
          text.rstrip().endswith("Your part has not changed."))
    check("the lead's part still has no body", LIVE["state"] == STATE0 and not SCRIPTS)

    # ═══════════════════════════════════════════════════════════════════════
    section("a worker has no done, ask_user, rewind, script, accept or delegate")
    # ═══════════════════════════════════════════════════════════════════════
    probe = []
    for kind in delegate.KINDS:
        w = delegate._Worker(delegate.Task(1, kind, "x"),
                             types.SimpleNamespace(ctx=types.SimpleNamespace(
                                 plan={}, requirements=None)), WORKER, 0, None)
        probe.append((kind, [t["name"] for t in w.tools()]))
    banned = {"done", "ask_user", "rewind", "script", "accept", "delegate"}
    check("no worker kind can call a lead-only tool",
          all(not (banned & set(names)) for _, names in probe), str(probe))
    check("every worker kind can report", all("report" in n for _, n in probe))
    check("only build kinds get action tools",
          {k for k, n in probe if EXT in n} == set(delegate.BUILD_KINDS))
    check("only diagnose can measure",
          {k for k, n in probe if "measure" in n} == {"diagnose"})
    check("only research and extract can fetch",
          {k for k, n in probe if "fetch" in n} == {"research", "extract"})
    pool = FakePool(size=2)
    router = Router(
        lead=[reply(("delegate", {"tasks": [
                  {"kind": "variant", "instruction": "TAG-A a block"}]})),
              reply(("done", {"summary": "no build"}))],
        workers={"TAG-A": [reply(("done", {"summary": "I am done"}),
                                 ("rewind", {"changes": []}), ext(25)),
                           reply(("report", {"summary": "built"}))]})
    captured.clear()
    result, sess = run(router, pool, sess_id="d-ban")
    wreq = [r for r in router.requests if r["model"] == WORKER]
    check("the worker's request never carried those tools",
          not (banned & set(wreq[0]["tools"])), str(wreq[0]["tools"]))
    check("  ...and calling them anyway changed nothing",
          not SCRIPTS and sess.recipe == [] and len(pool.members[0].scripts) == 1)
    check("  ...the call was an error result to the worker, the build still ran",
          "OK" in captured[-1][0] and "1. extrude_rectangle" in captured[-1][0])

    # ═══════════════════════════════════════════════════════════════════════
    section("a worker that crashes, times out, never reports or cannot fork: one line, nothing changed")
    # ═══════════════════════════════════════════════════════════════════════
    def one_worker(answers, *, pool=None, kind="variant", delay=0.0, tag="TAG-A"):
        captured.clear()
        pool = pool or FakePool(size=2)
        router = Router(
            lead=[reply(("delegate", {"tasks": [
                      {"kind": kind, "instruction": f"{tag} do it"}]})),
                  reply(("done", {"summary": "end"}))],
            workers={tag: answers}, delay=delay)
        result, sess = run(router, pool, sess_id="d-fail")
        return captured[-1][0], pool, sess

    text, pool, sess = one_worker([RuntimeError("gateway fell over")] * 3)
    check("a crash is a one-line failure", "FAILED, " in text and "gateway fell over" in text
          and text.count("\n") == 1, text)
    check("  ...the copy went back to the pool", len(pool.released) == 1)
    check("  ...and the lead's part is untouched", not SCRIPTS and LIVE["state"] == STATE0)

    saved = (delegate.SECONDS, delegate.MAX_TURNS)
    delegate.SECONDS = 0.5
    text, pool, _ = one_worker([reply(("state", {}))] * 20, delay=0.3)
    check("a worker that runs past its wall time is stopped with a line saying so",
          "FAILED, timed out" in text, text)
    delegate.SECONDS = saved[0]
    delegate.MAX_TURNS = 3
    text, pool, _ = one_worker([reply(("state", {}))] * 5)
    check("a worker that never reports stops at the turn cap",
          "no report after 3 turns" in text, text)
    delegate.MAX_TURNS = saved[1]
    text, pool, _ = one_worker([reply(text="all done, no tools")])
    check("a worker that ends without calling `report` fails",
          "ended without a report" in text, text)
    text, pool, _ = one_worker([reply(("report", {"summary": "I did nothing"}))])
    check("a build worker that built nothing offers no fragment",
          "FAILED, it built nothing" in text, text)
    full = FakePool(size=2)
    full.fail = kernel_pool.PoolFull("all 2 pool kernels are in use")
    text, pool, _ = one_worker([reply(("report", {"summary": "x"}))], pool=full)
    check("a full pool is a failure line for that task", "no free pool kernel" in text, text)
    broken = FakePool(size=2)
    broken.fail = kernel_pool.KernelError("the kernel holds no design called 'x'")
    text, pool, _ = one_worker([reply(("report", {"summary": "x"}))], pool=broken)
    check("a fork the source cannot make is a failure line, not a traceback",
          "could not copy the part" in text and "Traceback" not in text, text)

    # ═══════════════════════════════════════════════════════════════════════
    section("the caps: tasks per call, tasks per run, kinds")
    # ═══════════════════════════════════════════════════════════════════════
    tasks, why = delegate._tasks({"tasks": [{"kind": "research", "instruction": "x"}] * 3},
                                 2, 0)
    check("more tasks than the pool holds are refused", tasks is None and "at most 2" in why, why)
    tasks, why = delegate._tasks({"tasks": [{"kind": "research", "instruction": "x"}]},
                                 3, delegate.MAX_TASKS_PER_RUN)
    check("a run is capped in total", tasks is None and "of 12" in why, why)
    tasks, why = delegate._tasks({"tasks": [{"kind": "paint", "instruction": "x"}]}, 3, 0)
    check("an unknown kind is refused", tasks is None and "kind must be" in why, why)
    tasks, why = delegate._tasks({"tasks": [{"kind": "diagnose", "instruction": " "}]}, 3, 0)
    check("an empty instruction is refused", tasks is None and "empty" in why, why)
    tasks, why = delegate._tasks({"tasks": [{"kind": "variants", "instruction": "a" * 5000}]}, 3, 0)
    check("`variants` is read as `variant`, and a long instruction is cut",
          tasks[0].kind == "variant" and len(tasks[0].instruction) == delegate.INSTRUCTION_CHARS)
    captured.clear()
    pool = FakePool(size=1)
    router = Router(lead=[reply(("delegate", {"tasks": [
        {"kind": "research", "instruction": "TAG-A"}, {"kind": "research", "instruction": "TAG-B"}]})),
        reply(("done", {"summary": "e"}))], workers={})
    run(router, pool, sess_id="d-cap")
    check("a refused call starts no worker and says what the cap is",
          captured[-1][0].startswith("REFUSED") and captured[-1][1]
          and not [r for r in router.requests if r["model"] == WORKER], captured[-1][0])

    # ═══════════════════════════════════════════════════════════════════════
    section("research: a fact is VERIFIED only by a quote in a page the worker fetched")
    # ═══════════════════════════════════════════════════════════════════════
    URL = "https://example.test/pi5"
    PAGE = "The Raspberry Pi 5 board is 85 mm x 56 mm. Mounting holes are 58 mm by 49 mm apart."
    real_fetch = research.fetch
    research.fetch = lambda url, focus=None, limit=0: research.Source(
        url=url, text=PAGE if url == URL else "", error="" if url == URL else "HTTP 404")
    try:
        text, pool, _ = one_worker([
            reply(("fetch", {"url": URL})),
            reply(("report", {"summary": "board facts", "facts": [
                {"name": "hole spacing x", "value": 58, "unit": "mm", "source": URL,
                 "quote": "Mounting holes are 58 mm by 49 mm apart."},
                {"name": "board width", "value": 56, "unit": "mm", "source": URL,
                 "quote": "The board is 56 mm"},
                {"name": "thickness", "value": 1.6, "unit": "mm", "source": URL,
                 "quote": "Mounting holes are 58 mm by 49 mm apart."},
                {"name": "from memory", "value": 85, "unit": "mm",
                 "source": "https://elsewhere.test/", "quote": "85 mm"}]}))],
            kind="research")
    finally:
        research.fetch = real_fetch
    check("a quote that is in the fetched page and holds the number is VERIFIED",
          re.search(r"hole spacing x: 58 mm \[VERIFIED\]", text), text)
    check("a quote that is not in the page is UNVERIFIED, saying so",
          "board width: 56 mm [UNVERIFIED: the quote is not in that page]" in text, text)
    check("a quote that does not hold the number is UNVERIFIED",
          "does not contain that number" in text, text)
    check("a source the worker never fetched is UNVERIFIED (memory with a URL)",
          "not a page the worker fetched" in text, text)
    check("research needed no pool kernel", not pool.members)
    check("verify_fact is arithmetic over strings",
          delegate.verify_fact({"source": "u", "quote": "a  58   mm", "value": 58}, {"u": "x A 58 MM y"})
          == "VERIFIED")

    # ═══════════════════════════════════════════════════════════════════════
    section("diagnose reads only: its measurements are listed for the lead to check")
    # ═══════════════════════════════════════════════════════════════════════
    text, pool, _ = one_worker([
        reply(("measure", {"query": "wall_thickness", "args": {"body": "Box"}})),
        reply(("extrude_rectangle", {"body_name": "Box", "length_mm": 1, "width_mm": 1,
                                     "height_mm": 1})),
        reply(("report", {"summary": "wall is thin", "findings": ["wall 3.5 mm at the top"]}))],
        kind="diagnose")
    check("the measurement the worker took is listed with its answer",
          'measured: wall_thickness {"body": "Box"} -> {"mm": 3.5}' in text, text)
    check("its finding is listed", "* wall 3.5 mm at the top" in text, text)
    check("a diagnose worker could not build (no action tool): the copy was not changed",
          not pool.members[0].scripts)

    # ═══════════════════════════════════════════════════════════════════════
    section("worker tokens are metered: usage table, budget, ledger row")
    # ═══════════════════════════════════════════════════════════════════════
    pool = FakePool(size=2)
    router = Router(
        lead=[reply(("delegate", {"tasks": [
                  {"kind": "variant", "instruction": "TAG-A a block"},
                  {"kind": "variant", "instruction": "TAG-B a block"}]})),
              reply(("done", {"summary": "nothing built"}))],
        workers={"TAG-A": [reply(ext(25)), reply(("report", {"summary": "a"}))],
                 "TAG-B": [reply(ext(30)), reply(("report", {"summary": "b"}))]})
    result, sess = run(router, pool, sess_id="d-meter")
    row = ledger.read(llm.LOG_DIR)[-1]
    check("the row is condition B2 on the lead's model",
          row.config.get("condition") == "B2" and row.config.get("model") == "claude-sonnet-5-5",
          str(row.config))
    check("it records the worker model and the jobs handed out",
          row.worker_model == WORKER and row.delegated == 2, str((row.worker_model, row.delegated)))
    check("worker calls are the four worker turns, 120 tokens each",
          row.worker_calls == 4 and row.worker_tokens == 480,
          str((row.worker_calls, row.worker_tokens)))
    check("the run's total includes them (one budget): lead 2 calls + workers 4",
          row.calls == 6 and row.tokens == 720, str((row.calls, row.tokens)))
    check("a worker's tokens are not hidden in the lead's row of the usage table",
          "worker:variant" in llm.usage_by_agent()
          and llm.usage_by_agent()["worker:variant"]["tokens"] == 480)
    spend = budget.Spend()
    spend.observe(llm.usage_by_agent())
    check("the budget sees worker tokens (Spend.observe sums every agent)",
          spend.tokens == 720 and spend.calls == 6, str((spend.tokens, spend.calls)))
    old = '{"run": "r", "stage": "finished", "config": {"model": "m"}}'
    check("a row written before these columns still reads, as no delegation",
          ledger.Row(**{k: v for k, v in json.loads(old).items()}).delegated == 0
          and ledger.Row().worker_model == "" and ledger.Row().worker_tokens == 0)
    row0 = ledger.row("noworkers", usage={"oneAgent": {"calls": 2, "tokens": 300, "seconds": 1.0}})
    check("a run that delegated nothing records zeros",
          (row0.delegated, row0.worker_model, row0.worker_tokens, row0.worker_calls)
          == (0, "", 0, 0))
    check("  ...and the label is the prefix the delegate module meters under",
          delegate.ledger.WORKER_AGENT_PREFIX == "worker:")

    # a budget ceiling reached BY the workers stops the run, before another call
    saved_budget = pipeline.BUDGET
    pipeline.BUDGET = budget.Budget(seconds=None, tokens=300, calls=None)
    try:
        pool = FakePool(size=2)
        router = Router(
            lead=[reply(("delegate", {"tasks": [
                      {"kind": "variant", "instruction": "TAG-A a block"}]})),
                  reply(("done", {"summary": "x"}))],
            workers={"TAG-A": [reply(("state", {}))] * 6})
        try:
            result, sess = run(router, pool, sess_id="d-budget")
            stopped = result.text
        except budget.BudgetExhausted as exc:
            stopped = str(exc)
        worker_calls = len([r for r in router.requests if r["model"] == WORKER])
        check("worker calls stop once the shared token ceiling is crossed",
              2 <= worker_calls <= 3, str(worker_calls))
        check("  ...the run ended on the budget, not on a worker's failure line",
              "budget" in stopped.lower(), stopped)
        check("  ...and the copy went back", len(pool.released) == 1)
    finally:
        pipeline.BUDGET = saved_budget

    # ═══════════════════════════════════════════════════════════════════════
    section("B and the pipeline are unchanged")
    # ═══════════════════════════════════════════════════════════════════════
    os.environ.pop("AI_CAD_DELEGATE")
    router = Router(lead=[reply(ACC, ext(25)), reply(("done", {"summary": "A box."}))],
                    workers={})
    result, sess = run(router, FakePool(), sess_id="d-b")
    check("without the flag the lead is offered no `delegate` and gets the plain prompt",
          "delegate" not in router.requests[0]["tools"]
          and router.requests[0]["system"][0]["text"] == one_agent.system_text())
    check("  ...and the row is condition B with no delegation",
          ledger.read(llm.LOG_DIR)[-1].config["condition"] == "B"
          and ledger.read(llm.LOG_DIR)[-1].delegated == 0)
    text, bad = one_agent._Run.delegate(types.SimpleNamespace(pl=pipeline), {"tasks": []})
    check("a `delegate` call outside B2 is refused", bad and "not available" in text, text)
finally:
    delegate.handle = real_handle
    delegate.use_pool(None)
    llm.use_provider(CLOUD)
    llm._client = None
    for key in ("AI_CAD_AGENT", "AI_CAD_DELEGATE", "AI_CAD_CONDITION"):
        os.environ.pop(key, None)

raise SystemExit(report(min_checks=75))
