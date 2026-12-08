"""The agent tree (condition T): contract, tools, caps, budgets, integration.

Every model is a scripted stand-in AT THE SDK BOUNDARY (`TaggedClient`: one
client for the whole tree, a node's queue picked by the tag in its opening), the
kernel pool is a fake whose members each hold their own copy of the part, and
the root of most scenarios is driven by the test itself through `Tree.tool`,
which is exactly what `one_agent` does with the root's tool calls. What is
asserted is what the HARNESS does, and each is a rule that would otherwise only
be a sentence in a prompt:

  * a 3-level run (root -> two section leads -> workers): messages, status, wait,
    collect and apply behave, models differ per level, kernels are handed back
  * a lead controls only its OWN children (no grandchild, no sibling's child)
  * a child's question reaches its parent, blocks it, and the answer comes back
  * budgets are CARVED out of the parent's and ENFORCED: a runaway is stopped and
    reported, a subtree is stopped with its lead, the tree never passes the root's
    budget, and the usage table agrees with the tree's own count
  * depth, live-agent and kernel caps refuse with a sentence
  * a contract change by a non-owner is HELD, only the owner (or the root)
    decides, an accepted change marks every dependent section
  * a child that crashes changes nothing in its parent's design
  * integration is MEASURED, and a failure goes to each section involved
  * `one_agent.turn` with AI_CAD_AGENT=tree wires all of it, and B/B2 are unchanged

The real kernel is `test_kernel_agent_tree`. **No live run has been made**
(no Anthropic key); nothing here says a tree builds better parts than one agent.
"""

import json
import os
import re
import threading
import time

from _harness import check, report, section
from _scripted_model import TaggedClient, reply

import agent_tree
import backend
import budget
import contract as contract_mod
import delegate
import ledger
import llm
import one_agent
import pipeline
import providers

CLOUD = llm.CLOUD
os.environ["ANTHROPIC_API_KEY"] = "sk-ant-test"
# `held` is the kernel's measurement (test_kernel_held); the scripted tree
# here runs on a fake CAD with none, so the gate is off.
os.environ["AI_CAD_HELD"] = "0"
for key in ("AI_CAD_AGENT", "AI_CAD_CONDITION", "AI_CAD_DELEGATE", "AI_CAD_TREE_DEPTH",
            "AI_CAD_TREE_AGENTS", "AI_CAD_TREE_TOKENS", "AI_CAD_TREE_LEAD_MODEL"):
    os.environ.pop(key, None)

backend.is_kernel = lambda: True
llm.use_provider(providers.anthropic_provider({"AI_CAD_EFFORT": "medium"}))
MODELS = {"root": "m-root", "lead": "m-lead", "worker": "m-work"}
saved_turns = (delegate.MAX_TURNS, delegate.SECONDS)


# ─── fakes: a part as boxes, a pool whose members hold their own copy ───────

def parse_call(script):
    m = re.search(r"ops\.(\w+)\((.*)\)", script, re.S)
    if not m:
        return None, {}
    args = {}
    for k, v in re.findall(r"(\w+)=('[^']*'|-?[\d.]+)", m.group(2)):
        args[k] = v.strip("'") if v.startswith("'") else float(v)
    return m.group(1), args


def body_of(a):
    l, w, h = a["length_mm"], a["width_mm"], a["height_mm"]
    cx, cy, z = a.get("center_x_mm", 0.0), a.get("center_y_mm", 0.0), a.get("base_z_mm", 0.0)
    return {"name": a["body_name"], "volume_cm3": l * w * h / 1000.0, "is_solid": True,
            "face_count": 6, "edge_count": 12, "bbox_fill": 1.0,
            "base_footprint_mm2": l * w,
            "bounding_box_mm": {"min": [cx - l / 2, cy - w / 2, z],
                                "max": [cx + l / 2, cy + w / 2, z + h]}}


def state_of(bodies):
    return {"design_name": "T", "parameters": [], "sketches": [], "bodies": list(bodies),
            "timeline": [{"index": i, "name": f"F{i}", "entity_type": "X"}
                         for i in range(len(bodies))]}


def interference(bodies):
    pairs, n = [], 0
    for i, a in enumerate(bodies):
        for b in bodies[i + 1:]:
            n += 1
            lo = [max(a["bounding_box_mm"]["min"][k], b["bounding_box_mm"]["min"][k]) for k in range(3)]
            hi = [min(a["bounding_box_mm"]["max"][k], b["bounding_box_mm"]["max"][k]) for k in range(3)]
            o = [hi[k] - lo[k] for k in range(3)]
            if all(v > 1e-6 for v in o):
                vol = o[0] * o[1] * o[2]
                small = min(a["volume_cm3"], b["volume_cm3"]) * 1000.0
                pairs.append({"a": a["name"], "b": b["name"], "volume_mm3": vol,
                              "fraction_of_smaller": vol / small,
                              "bbox_mm": {"min": lo, "max": hi}})
    return {"pairs": pairs, "pairs_checked": n, "interfering": bool(pairs)}


class FakeMember:
    def __init__(self, state):
        self.bodies = json.loads(json.dumps(state.get("bodies") or []))
        self.scripts, self.folder = [], "/nonexistent"

    def request(self, kind, **kw):
        if kind == "get_state":
            return {"status": "success", "state": state_of(self.bodies)}
        if kind == "execute_script":
            self.scripts.append(kw["script"])
            if "BOOM" in kw["script"]:
                return {"status": "failure", "error": "boom: nothing built"}
            action, a = parse_call(kw["script"])
            if action == "extrude_rectangle":
                self.bodies.append(body_of(a))
            return {"status": "success", "state": state_of(self.bodies), "stdout": "ok"}
        if kind == "measure":
            if kw["query"] == "interference":
                return {"status": "success", "measurement": interference(self.bodies)}
            return {"status": "success", "measurement": {"mm": 3.5}}
        raise AssertionError(kind)


class FakePool:
    def __init__(self, size=6):
        self.size, self.members, self.released = size, [], []
        self.sources, self.lock = [], threading.Lock()

    def fork(self, design=None, wait=0.0, source=None):
        with self.lock:
            self.sources.append((design, source))
            state = state_of(source.bodies) if source is not None else state_of([])
            m = FakeMember(state)
            self.members.append(m)
        return m

    def release(self, member):
        self.released.append(member)


class FakeSite:
    """The root's design: boxes, applied step by step like `_Run.action`."""

    def __init__(self):
        self.bodies, self.applied, self.measured = [], [], []
        self.fail_measure = None

    def state(self):
        return state_of(self.bodies)

    def apply(self, action_id, args):
        if args.get("body_name") == "FAILME":
            return "FAILED, and the part is unchanged: nothing built", True
        self.applied.append((action_id, dict(args)))
        if action_id == "extrude_rectangle":
            self.bodies.append(body_of({**args, "length_mm": float(args["length_mm"]),
                                        "width_mm": float(args["width_mm"]),
                                        "height_mm": float(args["height_mm"])}))
        return f"OK. {len(self.bodies)} body(ies)", False

    def measure(self, query, **args):
        self.measured.append(query)
        if self.fail_measure:
            raise llm.PipelineError(self.fail_measure)
        return interference(self.bodies)


def ext(name, l, w, h, **kw):
    return ("extrude_rectangle", {"body_name": name, "length_mm": l, "width_mm": w,
                                  "height_mm": h, **kw})


def until(fn, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if fn():
            return True
        time.sleep(0.02)
    return False


def terminal(*nodes):
    return until(lambda: all(n.state in agent_tree.TERMINAL for n in nodes))


CONTRACT = {
    "goal": "a plate with an arm",
    "sections": [
        {"name": "frame", "bodies": ["Plate"], "brief": "the centre plate",
         "envelope": {"min": [-30, -30, 0], "max": [30, 30, 10]}},
        {"name": "arms", "bodies": ["Arm"], "brief": "one arm",
         "envelope": {"min": [10, -10, 10], "max": [30, 10, 140]}}],
    "interfaces": [{"id": "mount", "owner": "frame", "users": ["arms"],
                    "kind": "bolt pattern", "says": "arm foot on the plate",
                    "spec": {"pitch_mm": 20, "bolt": "M3"}}]}


def make(*, caps=None, pool=None, site=None, tokens=500_000, seconds=300, models=None,
         with_contract=False, client=None):
    if client is not None:      # a scratch tree must not take the shared client away
        llm.reset_tokens()
        llm._client = client
    tree = agent_tree.Tree(caps=caps or agent_tree.Caps(), pool=pool or FakePool(),
                           models=models or MODELS, root_tokens=tokens,
                           root_seconds=seconds, site=site or FakeSite())
    if with_contract:
        text, bad = T(tree, "contract", action="set", contract=CONTRACT)
        assert not bad, text
    return tree


def T(tree, tool, /, **args):
    return tree.tool(tree.root, tool, args)


def add_node(tree, ident, role, parent, section="", level=2, tokens=20_000):
    n = agent_tree.Node(ident, role, level, parent, "m-x", section=section,
                        budget_tokens=tokens, deadline=time.monotonic() + 100,
                        started=time.monotonic())
    tree.nodes[ident] = n
    parent.children.append(n)
    return n


try:
    # ═══════════════════════════════════════════════════════════════════════
    section("the contract: owners, held requests, dependents")
    # ═══════════════════════════════════════════════════════════════════════
    c, problems = contract_mod.Contract.from_data(CONTRACT)
    check("a valid contract builds", c is not None and not problems, str(problems))
    check("every interface has one owner and its users", c.interfaces["mount"]["owner"] == "frame"
          and c.interfaces["mount"]["users"] == ["arms"])
    check("the root sees everything", "section frame" in c.view() and "section arms" in c.view()
          and "interface mount" in c.view())
    check("a section's slice marks its own and shows its neighbours' envelopes",
          "> section arms (YOURS)" in c.view("arms") and "- section frame" in c.view("arms"))
    bad_cases = {
        "an owner that is not a section": {**CONTRACT, "interfaces": [
            {"id": "x", "owner": "ghost", "users": ["arms"], "spec": {}}]},
        "overlapping envelopes": {"sections": [
            {"name": "a", "envelope": {"min": [0, 0, 0], "max": [10, 10, 10]}},
            {"name": "b", "envelope": {"min": [5, 5, 5], "max": [15, 15, 15]}}]},
        "a flat envelope": {"sections": [
            {"name": "a", "envelope": {"min": [0, 0, 0], "max": [10, 10, 0]}}]},
        "a duplicate section": {"sections": [{"name": "a"}, {"name": "a"}]},
        "a body claimed twice": {"sections": [
            {"name": "a", "bodies": ["P"]}, {"name": "b", "bodies": ["P"]}]},
        "no sections": {"sections": []},
        "not an object": [1, 2],
        "too many sections": {"sections": [{"name": f"s{i}"} for i in range(13)]},
    }
    for label, data in bad_cases.items():
        got, why = contract_mod.Contract.from_data(data)
        check(f"refused: {label}", got is None and why, str(why))
    check("  ...the overlap is said with its size",
          "overlap by 5.0 x 5.0 x 5.0 mm" in str(contract_mod.Contract.from_data(
              bad_cases["overlapping envelopes"])[1]))
    ok_overlap, _ = contract_mod.Contract.from_data({"sections": [
        {"name": "a", "overlaps_ok": ["b"], "envelope": {"min": [0, 0, 0], "max": [10, 10, 10]}},
        {"name": "b", "envelope": {"min": [5, 5, 5], "max": [15, 15, 15]}}]})
    check("  ...unless one lists the other in `overlaps_ok`", ok_overlap is not None)

    req, why = c.request_change("mount", "arms", {"pitch_mm": 25}, "wider foot")
    check("a request from a non-owner is HELD and the spec is unchanged",
          req["status"] == "held" and c.interfaces["mount"]["spec"]["pitch_mm"] == 20
          and c.version == 1)
    check("it is listed for the owner", [r["id"] for r in c.held_for("frame")] == ["r1"]
          and "HELD request r1" in c.view("frame"))
    got, why = c.decide("r1", "arms", True, "me")
    check("the requester cannot decide it", got is None and "only the owner of 'mount' (frame)" in why, why)
    got, why = c.decide("r1", "ghost", True)
    check("nor can a stranger", got is None, why)
    got, why = c.decide("r1", "frame", True, "ok")
    check("the owner accepts: the spec changes and the version moves",
          got["status"] == "accepted" and c.interfaces["mount"]["spec"]["pitch_mm"] == 25
          and c.version == 2)
    check("  ...and every dependent is marked to recheck (owner, user, requester once)",
          sorted(got["marked"]) == ["arms", "frame"] and c.needs_recheck("arms")
          and c.needs_recheck("frame") and len(c.recheck["arms"]) == 1, str(got))
    got, why = c.decide("r1", "frame", False)
    check("a decided request cannot be decided again", got is None and "already accepted" in why)
    check("acknowledging clears the reasons", c.acknowledge("arms") == 1 and not c.needs_recheck("arms"))
    req, _ = c.request_change("mount", "arms", {"bolt": "M4"}, "bigger")
    got, _ = c.decide(req["id"], "arms", False)
    got, why = c.decide(req["id"], contract_mod.ROOT, False, "no")
    check("the root may decide any request, and a rejection leaves the spec alone",
          got["status"] == "rejected" and c.interfaces["mount"]["spec"]["bolt"] == "M3"
          and c.version == 2, why)
    req, _ = c.request_change("mount", "frame", {"pitch_mm": 30, "bolt": None})
    check("the owner's own request is accepted at once; a null removes a key",
          req["status"] == "accepted" and c.interfaces["mount"]["spec"] == {"pitch_mm": 30}
          and c.version == 3)
    req, why = c.request_change("nope", "frame", {"a": 1})
    check("an unknown interface is refused with the list", req is None and "mount" in why, why)
    req, why = c.request_change("mount", "frame", {})
    check("an empty change is refused", req is None, why)

    # ═══════════════════════════════════════════════════════════════════════
    section("the switch, the models, the ledger label")
    # ═══════════════════════════════════════════════════════════════════════
    check("off by default", not providers.tree_selected() and not agent_tree.enabled())
    os.environ["AI_CAD_AGENT"] = "tree"
    check("AI_CAD_AGENT=tree selects it, as the one agent's runtime",
          providers.tree_selected() and providers.agent_selected() == "one"
          and one_agent.enabled())
    check("  ...and the ledger calls it T", ledger.condition_now() == "T" and "T" in ledger.CONDITIONS)
    os.environ["AI_CAD_DELEGATE"] = "1"
    check("  ...delegation cannot switch on beside it (no B2 tool in a T run)",
          not providers.delegate_selected() and ledger.condition_now() == "T")
    os.environ["AI_CAD_CONDITION"] = "B"
    check("told it is B, the tools are NOT offered (no T run recorded as B)",
          not providers.tree_selected() and ledger.condition_now() == "B")
    os.environ["AI_CAD_AGENT"] = "one"
    os.environ["AI_CAD_CONDITION"] = "T"
    check("a benchmark naming T on the one agent turns it on",
          providers.tree_selected() and ledger.condition_now() == "T")
    os.environ["AI_CAD_AGENT"] = "pipeline"
    os.environ.pop("AI_CAD_CONDITION")
    check("the pipeline never grows a tree", not providers.tree_selected())
    for key in ("AI_CAD_AGENT", "AI_CAD_DELEGATE", "AI_CAD_CONDITION"):
        os.environ.pop(key, None)
    m = providers.tree_models({})
    check("models per level: root the provider's, leads Sonnet, workers Haiku",
          m == {"root": "claude-haiku-5-5", "lead": "claude-sonnet-5-5",
                "worker": "claude-haiku-5-5"}, str(m))
    check("  ...all Claude, and each overridable",
          all(v.startswith("claude-") for v in m.values())
          and providers.tree_models({"AI_CAD_TREE_LEAD_MODEL": "claude-opus-5-5",
                                     "AI_CAD_EFFORT": "high"})
          == {"root": "claude-opus-5-5", "lead": "claude-opus-5-5",
              "worker": "claude-haiku-5-5"})
    old = json.loads('{"run": "r", "stage": "finished", "config": {"model": "m"}}')
    check("a ledger row from before the column reads as no tree",
          ledger.Row(**old).tree == {} and ledger.row("x", usage={}).tree == {})
    check("a tree dict survives the row's JSON",
          json.loads(ledger.row("x", usage={}, tree={"agents": 3}).to_json())["tree"] == {"agents": 3})

    # ═══════════════════════════════════════════════════════════════════════
    section("the tools each level is shown")
    # ═══════════════════════════════════════════════════════════════════════
    root_t, lead_t, work_t = (agent_tree.tools(r) for r in ("root", "lead", "worker"))
    names = lambda ts: [t["name"] for t in ts]  # noqa: E731
    check("the root has the nine lead tools and no ask_parent",
          names(root_t) == list(agent_tree.LEAD_TOOLS))
    check("a lead has them plus ask_parent, and never ask_user (only the root talks to the user)",
          names(lead_t) == list(agent_tree.LEAD_TOOLS) + ["ask_parent"] and "ask_user" not in names(lead_t))
    check("a worker can only ask its parent", names(work_t) == ["ask_parent"])
    check("the specs are the same on every call (a stable cached prefix)",
          json.dumps(agent_tree.tools("lead"), sort_keys=True) == json.dumps(lead_t, sort_keys=True))
    check("the base tool list and the MCP server do not carry them",
          not set(agent_tree.TOOL_NAMES) & set(names(one_agent.tools())))
    tree = make()
    text, bad = tree.tool(add_node(tree, "w", "worker", tree.root, level=2), "spawn", {})
    check("a worker calling a lead tool is told there is none", bad and "no tool" in text, text)

    # ═══════════════════════════════════════════════════════════════════════
    section("a 3-level run: root -> two section leads -> workers")
    # ═══════════════════════════════════════════════════════════════════════
    pool, site = FakePool(6), FakeSite()
    client = TaggedClient({
        "TAG-LEADF": [
            reply(("spawn", {"role": "worker", "kind": "component", "name": "plate",
                             "instruction": "TAG-WPLATE a plate", "tokens": 30000})),
            reply(("wait", {"seconds": 20})),
            reply(("collect", {"child": "plate"}), ("apply", {"child": "plate"}),
                  ("integrate", {})),
            reply(("report", {"summary": "frame built"}))],
        "TAG-WPLATE": [reply(ext("Plate", 60, 60, 10, why="the plate")),
                       reply(("check", {})),
                       reply(("report", {"summary": "plate built"}))],
        "TAG-LEADA": [
            reply(("spawn", {"role": "worker", "kind": "component", "name": "armw",
                             "instruction": "TAG-WARM an arm", "tokens": 30000})),
            reply(("wait", {"seconds": 20})),
            reply(("message", {"child": "armw", "text": "the arm is 120 mm long"})),
            reply(("wait", {"seconds": 20})),
            reply(("stop", {"child": "plate"}), ("message", {"child": "plate", "text": "hi"}),
                  ("collect", {"child": "armw"}), ("apply", {"child": "armw"})),
            reply(("report", {"summary": "arm built"}))],
        "TAG-WARM": [reply(("ask_parent", {"question": "how long is the arm?"})),
                     reply(ext("Arm", 10, 10, 120, center_x_mm=20, base_z_mm=5)),
                     reply(("report", {"summary": "arm built"}))]},
        barrier=None)
    tree = make(pool=pool, site=site, client=client, with_contract=True)
    t0 = T(tree, "spawn", role="lead", section="frame", name="frame", tokens=150_000,
           instruction="TAG-LEADF build the centre plate")
    t1 = T(tree, "spawn", role="lead", section="arms", name="arms", tokens=150_000,
           instruction="TAG-LEADA build the arm")
    check("two leads started, each with its carve", not t0[1] and not t1[1]
          and "Started frame (lead, section frame; level 2; m-lead; 150,000 tokens" in t0[0], t0[0])
    check("  ...the root has the rest free: 500,000 - 300,000", tree.available(tree.root) == 200_000)
    frame, arms = tree.nodes["frame"], tree.nodes["arms"]
    until(lambda: tree.nodes.get("armw") and tree.nodes["armw"].question)
    text, _ = T(tree, "status")
    check("status lists both children with state, budget and level", "frame [lead frame, L2, m-lead]" in text
          and "arms [lead arms, L2, m-lead]" in text and "/150,000 tokens" in text, text)
    reach = [T(tree, n, child="plate", **({"text": "x"} if n == "message" else {}))
             for n in ("message", "stop", "collect", "apply")]
    check("the root cannot reach a grandchild: message, stop, collect, apply all REFUSED",
          all(bad and "is not one of your children" in text for text, bad in reach), str(reach))
    ok = terminal(frame, arms)
    check("both leads finished", ok and frame.state == "done" and arms.state == "done",
          f"{frame.state}/{frame.reason} {arms.state}/{arms.reason}")
    plate, armw = tree.nodes["plate"], tree.nodes["armw"]
    check("the workers finished too, on level 3", plate.state == "done" and armw.state == "done"
          and plate.level == armw.level == 3)
    refused = json.dumps(client.of("TAG-LEADA")[-1]["messages"][-1])
    check("a sibling's child is unreachable: the arms lead's stop and message on 'plate' were refused",
          refused.count("is not one of your children") == 2, refused[:900])
    check("  ...and plate was not stopped by it", plate.state == "done")
    check("the question reached the parent, which saw it in `wait`'s status",
          any("ASKS: how long is the arm?" in json.dumps(r["messages"])
              for r in client.of("TAG-LEADA")))
    check("  ...and the answer came back to the worker as the tool result",
          "ANSWER FROM YOUR PARENT: the arm is 120 mm long" in client.told("TAG-WARM"))
    models = {r["tag"]: r["model"] for r in client.requests}
    check("each level ran on its own model",
          models["TAG-LEADF"] == models["TAG-LEADA"] == "m-lead"
          and models["TAG-WPLATE"] == models["TAG-WARM"] == "m-work")
    check("a worker's fork copied its LEAD's design, not the root's",
          any(src is not None for _, src in pool.sources) and len(pool.members) == 4)
    check("the frame lead applied its worker's fragment to its own copy and integrated it",
          "Applied all 1 steps of plate" in client.told("TAG-LEADF")
          and "INTEGRATION: no findings" in client.told("TAG-LEADF"), client.told("TAG-LEADF")[-500:])
    check("every kernel went back to the pool", len(pool.released) == 4 and tree.holders == 0)
    text, bad = T(tree, "collect", child="frame")
    check("collect returns the lead's fragment: its worker's steps, with the measure",
          not bad and "DONE" in text and "1. extrude_rectangle" in text and "Plate" in text
          and "(a fragment: nothing is applied until you `apply` it)" in text, text)
    check("the root's part has not changed by collecting", not site.applied)
    text, bad = T(tree, "apply", child="frame")
    check("apply replays it into the root's part", not bad and [a[0] for a in site.applied] == ["extrude_rectangle"]
          and [b["name"] for b in site.bodies] == ["Plate"], text)
    text, bad = T(tree, "apply", child="frame")
    check("applying the same child twice is refused", bad and "already applied" in text, text)
    check("collect + apply the arm", not T(tree, "collect", child="arms")[1]
          and not T(tree, "apply", child="arms")[1] and len(site.bodies) == 2)
    text, bad = T(tree, "integrate")
    check("integrate measures: the plate and the arm share 500 mm3, found by the harness",
          "Plate (section frame) and Arm (section arms) share 500.000 mm3" in text, text)
    check("  ...the arm also leaves its envelope, by a number",
          "Arm leaves section arms's envelope: 5.000 mm below z=10" in text, text)
    check("  ...both sections are told: findings recorded on each, rechecks marked",
          any("share 500.000" in f for f in frame.findings)
          and any("share 500.000" in f for f in arms.findings)
          and tree.contract.needs_recheck("frame") and tree.contract.needs_recheck("arms"))
    check("  ...and, the leads having ended, the root hears of it in its status",
          "(ended)" in T(tree, "status")[0] and "NEEDS RECHECK" in T(tree, "status")[0])
    stats = tree.stats()
    check("the shape is recorded: 5 agents, 3 levels, tokens per level",
          stats["agents"] == 5 and stats["depth"] == 3 and stats["leads"] == 2
          and stats["workers"] == 2 and set(stats["tokens_by_level"]) == {"1", "2", "3"}
          and stats["tokens_by_level"]["1"] == 0, str(stats))
    used = llm.usage_by_agent()
    check("the usage table agrees with the tree's own count (one budget)",
          sum(r["tokens"] for r in used.values()) == stats["tokens"]
          and "tree:L2" in used and "worker:component" in used, str(used))
    check("  ...lead and worker tokens are metered apart",
          used["tree:L2"]["tokens"] == frame.own_tokens + arms.own_tokens
          and used["worker:component"]["tokens"] == plate.own_tokens + armw.own_tokens)
    tree.close()

    # ═══════════════════════════════════════════════════════════════════════
    section("stop: a lead and its whole subtree; partial work is collectable")
    # ═══════════════════════════════════════════════════════════════════════
    pool = FakePool(6)
    client = TaggedClient({
        "TAG-L1": [reply(("spawn", {"role": "worker", "kind": "component", "name": "w1",
                                    "instruction": "TAG-W1 build", "tokens": 20000})),
                   reply(ext("Part", 10, 10, 10)),
                   reply(("wait", {"seconds": 60})),      # returns at once: the worker asked
                   reply(("wait", {"seconds": 60}))],
        "TAG-W1": [reply(ext("Inner", 5, 5, 5)), reply(("ask_parent", {"question": "q?"}))]})
    tree = make(pool=pool, client=client, with_contract=True)
    T(tree, "spawn", role="lead", section="frame", name="l1", tokens=100_000, instruction="TAG-L1 go")
    l1 = tree.nodes["l1"]
    until(lambda: "w1" in tree.nodes and tree.nodes["w1"].state == "waiting")
    check("the lead is blocked in `wait` and its worker is waiting on a question",
          l1.live and tree.nodes["w1"].state == "waiting")
    text, bad = T(tree, "stop", child="l1")
    check("stop reports the subtree it stopped", not bad and "Stopped l1 and 1 below it" in text, text)
    check("  ...both are stopped at once, their threads end, the kernels come back",
          l1.state == "stopped" and tree.nodes["w1"].state == "stopped"
          and until(lambda: not l1.thread.is_alive() and not tree.nodes["w1"].thread.is_alive())
          and until(lambda: tree.holders == 0) and len(pool.released) == 2)
    text, bad = T(tree, "apply", child="l1")
    check("a stopped child's work is partial: apply needs `partial`", bad and "partial" in text, text)
    text, bad = T(tree, "collect", child="l1")
    check("collect still returns what it had built", not bad and "STOPPED" in text, text)
    text, bad = T(tree, "message", child="l1", text="more")
    check("a message to an ended child is refused, not lost", bad and "already ended" in text, text)
    check("stopping twice is harmless", "already stopped" in T(tree, "stop", child="l1")[0])
    tree.close()

    # the parent sees the stop AT ONCE, whatever the threads are still doing
    tree = make()
    lead_ = add_node(tree, "lead", "lead", tree.root, "frame")
    kid = add_node(tree, "kid", "worker", lead_, level=3)
    text, bad = T(tree, "stop", child="lead")
    check("stop marks the lead and everything below it stopped immediately, before any thread reacts",
          lead_.state == "stopped" and kid.state == "stopped" and kid.stop.is_set()
          and "Stopped lead and 1 below it" in text, f"{lead_.state} {kid.state}: {text}")
    check("  ...and unblocks a child that was waiting on a question", kid.answered.is_set())
    tree.close()

    # ═══════════════════════════════════════════════════════════════════════
    section("a child's question: answered, unanswered, and from the root")
    # ═══════════════════════════════════════════════════════════════════════
    client = TaggedClient({
        "TAG-QA": [reply(("ask_parent", {"question": "which bolt?"})),
                   reply(("report", {"summary": "used the bolt"}))],
        "TAG-QB": [reply(("ask_parent", {"question": "nobody answers?"})),
                   reply(("report", {"summary": "assumed"}))]})
    tree = make(client=client, caps=agent_tree.Caps(ask_seconds=20))
    T(tree, "spawn", role="worker", kind="research", name="qa", instruction="TAG-QA find")
    text, _ = T(tree, "wait", seconds=10)
    check("`wait` returns as soon as a child has asked, and the status shows the question",
          "qa asks: which bolt?" in text and "WAITING" in text and "ASKS: which bolt?" in text, text)
    text, bad = T(tree, "message", child="qa", text="M3")
    check("the answer is delivered as the answer", not bad and "Answer delivered to qa" in text, text)
    check("  ...and the child goes on and finishes", terminal(tree.nodes["qa"])
          and tree.nodes["qa"].state == "done" and "ANSWER FROM YOUR PARENT: M3" in client.told("TAG-QA"))
    tree.caps.ask_seconds = 0.6
    T(tree, "spawn", role="worker", kind="research", name="qb", instruction="TAG-QB find")
    check("an unanswered question times out, saying so, and the child goes on",
          terminal(tree.nodes["qb"]) and tree.nodes["qb"].state == "done"
          and "No answer came" in client.told("TAG-QB"))
    tree.close()

    # ═══════════════════════════════════════════════════════════════════════
    section("budgets are carved out of the parent's, and what is unspent comes back")
    # ═══════════════════════════════════════════════════════════════════════
    # Child a is HELD at its first call until the refusals below are checked:
    # unheld, a scripted child can finish and hand its budget back before the
    # second spawn, and the refusal is then (rightly) not made. It failed that
    # way once in 12 runs on a Linux container (docs/LINUX.md).
    hold_a = threading.Event()

    def held_first(_request):
        hold_a.wait(timeout=30)
        return reply(ext("A", 1, 1, 1))

    client = TaggedClient({"TAG-A": [held_first, reply(("report", {"summary": "a"}))],
                           "TAG-B": [reply(("report", {"summary": "b"}))]})
    tree = make(client=client, tokens=200_000)
    text, bad = T(tree, "spawn", role="worker", kind="component", name="a", tokens=120_000,
                  instruction="TAG-A a block")
    check("a child's budget is reserved at once", not bad and tree.available(tree.root) == 80_000, text)
    text, bad = T(tree, "spawn", role="worker", kind="component", name="b", tokens=100_000,
                  instruction="TAG-B b")
    check("a second child that would not fit is REFUSED with the numbers",
          bad and "only 80,000 are free" in text and "budget 200,000" in text
          and "reserved for your children 120,000" in text, text)
    text, bad = T(tree, "spawn", role="worker", kind="component", name="b", tokens=100,
                  instruction="TAG-B b")
    check("a budget under the minimum is refused", bad and "minimum" in text, text)
    hold_a.set()
    terminal(tree.nodes["a"])
    spent = tree.subtree_tokens(tree.nodes["a"])
    check("the child spent 2 calls of 120", spent == 240, str(spent))
    check("  ...and the rest came back: free = 200,000 - 240", tree.available(tree.root) == 200_000 - 240,
          str(tree.available(tree.root)))
    text, bad = T(tree, "spawn", role="worker", kind="component", name="b", tokens=190_000,
                  instruction="TAG-B b")
    check("so a larger child now fits", not bad, text)
    deadline_ok = tree.nodes["b"].deadline <= tree.root.deadline
    check("a child's deadline is never past its parent's", deadline_ok)
    text, _ = T(tree, "spawn", role="worker", kind="component", name="c", tokens=5000, seconds=100000,
                instruction="TAG-C c")
    check("  ...even when it asks for more time", tree.nodes.get("c") is None
          or tree.nodes["c"].deadline <= tree.root.deadline)
    tree.close()

    # ═══════════════════════════════════════════════════════════════════════
    section("budgets are enforced: a runaway is stopped and reported; the tree never passes the root's")
    # ═══════════════════════════════════════════════════════════════════════
    delegate.MAX_TURNS = 500
    client = TaggedClient({"TAG-R1": [reply(("state", {}))] * 300,
                           "TAG-R2": [reply(("state", {}))] * 300,
                           "TAG-R3": [reply(("state", {}))] * 300})
    tree = make(client=client, tokens=30_000)
    for i in (1, 2, 3):
        T(tree, "spawn", role="worker", kind="component", name=f"r{i}", tokens=9000,
          instruction=f"TAG-R{i} loop")
    text, bad = T(tree, "spawn", role="worker", kind="component", name="r4", tokens=9000,
                  instruction="TAG-R4 loop")
    check("a fourth would pass the root's budget: REFUSED", bad and "only 3,000 are free" in text, text)
    rs = [tree.nodes[f"r{i}"] for i in (1, 2, 3)]
    check("every runaway was stopped by the harness", terminal(*rs) and all(r.state == "over_budget" for r in rs),
          str([(r.state, r.reason) for r in rs]))
    check("  ...each within its own carve", all(r.own_tokens <= 9000 for r in rs)
          and all("tokens: spent" in r.reason for r in rs), str([r.own_tokens for r in rs]))
    check("  ...so the tree is within the root's budget", tree.subtree_tokens(tree.root) <= 30_000)
    check("  ...and the usage table says the same as the tree",
          sum(r["tokens"] for r in llm.usage_by_agent().values()) == tree.subtree_tokens(tree.root))
    text, _ = T(tree, "status")
    check("the parent is told, in status and in collect", "OVER_BUDGET" in text
          and "OVER_BUDGET" in T(tree, "collect", child="r1")[0], text)
    check("  ...partial work needs `partial` to apply", "partial" in T(tree, "apply", child="r1")[0])
    tree.close()

    # a lead that overruns takes its subtree with it
    client = TaggedClient({
        "TAG-OL": [reply(("spawn", {"role": "worker", "kind": "component", "name": "ow",
                                    "instruction": "TAG-OW wait", "tokens": 4000}))]
        + [reply(("state", {}))] * 300,
        "TAG-OW": [reply(("ask_parent", {"question": "blocked"}))]})
    caps = agent_tree.Caps(lead_turns=500)
    tree = make(client=client, tokens=100_000, caps=caps, with_contract=True)
    T(tree, "spawn", role="lead", section="frame", name="ol", tokens=6000, instruction="TAG-OL go")
    ol = tree.nodes["ol"]
    check("a lead over its budget stops", terminal(ol) and ol.state == "over_budget", f"{ol.state} {ol.reason}")
    ow = tree.nodes["ow"]
    check("  ...and its subtree with it, the carved worker included",
          until(lambda: ow.state == "stopped" and not ow.thread.is_alive()), ow.state)
    check("  ...the lead's own spend stayed under budget less the carve",
          ol.own_tokens + tree.subtree_tokens(ow) <= 6000, f"{ol.own_tokens} + {tree.subtree_tokens(ow)}")
    tree.close()

    # a child out of time
    client = TaggedClient({"TAG-SLOW": [reply(("state", {}))] * 50}, delay=0.25)
    tree = make(client=client)
    T(tree, "spawn", role="worker", kind="component", name="slow", seconds=0.8, tokens=50_000,
      instruction="TAG-SLOW go")
    check("a child out of time is over budget, not hung", terminal(tree.nodes["slow"])
          and tree.nodes["slow"].state == "over_budget" and "out of time" in tree.nodes["slow"].reason,
          str((tree.nodes["slow"].state, tree.nodes["slow"].reason)))
    tree.close()
    delegate.MAX_TURNS = saved_turns[0]

    # the root's own gate, with nothing else able to stop it
    tree = make(tokens=10_000, client=TaggedClient({}))
    tree.root._own, tree.root.headroom = 7000, 200
    tree.root_gate()
    check("the root may call while spent + reserved + its largest call fit its budget", True)
    tree.root._own = 9900
    try:
        tree.root_gate()
        raised = ""
    except budget.BudgetExhausted as exc:
        raised = str(exc)
    check("the root is stopped BEFORE the call that would pass the tree's budget, saying so",
          "the tree's tokens" in raised and "10,000" in raised, raised)
    llm._client = TaggedClient({"TAG-HELD": [reply(("ask_parent", {"question": "hold"}))]})
    tree.root._own = 100
    T(tree, "spawn", role="worker", kind="research", name="held", tokens=4000, instruction="TAG-HELD x")
    until(lambda: tree.nodes["held"].state == "waiting")
    tree.root._own = 6000       # alone it would fit (6,000 + 200 < 10,000)
    try:
        tree.root_gate()
        raised = ""
    except budget.BudgetExhausted as exc:
        raised = str(exc)
    check("  ...tokens reserved for a live child count against the root",
          "4,000 spent or reserved below it" in raised, raised)
    tree.close()

    # ═══════════════════════════════════════════════════════════════════════
    section("caps refuse cleanly: depth, live agents, kernels, sections")
    # ═══════════════════════════════════════════════════════════════════════
    client = TaggedClient({f"TAG-C{i}": [reply(("ask_parent", {"question": "hold"}))] for i in range(1, 6)}
                          | {"TAG-D1": [reply(("ask_parent", {"question": "hold"}))]})
    tree = make(client=client, with_contract=True, caps=agent_tree.Caps(depth=3, live=3))
    check("no contract, no lead",
          "write the contract first" in T(make(), "spawn", role="lead", section="x", instruction="y")[0])
    text, bad = T(tree, "spawn", role="lead", section="ghost", instruction="TAG-D1 x")
    check("a lead for a section that is not in the contract is refused", bad and "not a section" in text, text)
    T(tree, "spawn", role="lead", section="frame", name="f", tokens=50_000, instruction="TAG-C1 f")
    until(lambda: tree.nodes["f"].state == "waiting")
    text, bad = T(tree, "spawn", role="lead", section="frame", instruction="TAG-C2 again")
    check("a section has ONE lead", bad and "already has a lead" in text, text)
    f = tree.nodes["f"]
    text, bad = tree.tool(f, "spawn", {"role": "lead", "section": "arms", "instruction": "TAG-C2 x"})
    check("depth: a lead on level 3 could start nothing, so it is refused", bad and "depth cap" in text
          or "could start nothing" in text, text)
    text, bad = tree.tool(f, "spawn", {"role": "worker", "kind": "component", "name": "fw",
                                       "tokens": 5000, "instruction": "TAG-C3 w"})
    check("  ...a worker on level 3 is fine", not bad, text)
    until(lambda: tree.nodes["fw"].state == "waiting")
    text, bad = tree.tool(tree.nodes["fw"], "spawn", {"role": "worker", "instruction": "x"})
    check("  ...and nothing can start below it (workers have no spawn)", bad)
    T(tree, "spawn", role="worker", kind="component", name="r2", tokens=5000, instruction="TAG-C4 w")
    until(lambda: tree.nodes["r2"].state == "waiting")
    text, bad = T(tree, "spawn", role="worker", kind="component", name="r3", tokens=5000,
                  instruction="TAG-C5 w")
    check("live agents are capped: the fourth is refused, saying what to do",
          bad and "3 agents are live and the cap is 3" in text, text)
    T(tree, "stop", child="r2")
    text, bad = T(tree, "spawn", role="worker", kind="component", name="r3", tokens=5000,
                  instruction="TAG-C5 w")
    check("  ...and a slot frees when one stops", not bad, text)
    lone = add_node(tree, "last", "lead", tree.root, "arms", level=3)
    text, bad = tree.tool(lone, "spawn", {"role": "worker", "kind": "component", "tokens": 5000,
                                           "instruction": "TAG-C4 x"})
    check("depth: even a lead on the LAST level cannot start a worker below it",
          bad and "depth cap" in text and "3 levels" in text, text)
    tree.close()
    tree = make(caps=agent_tree.Caps(depth=2), with_contract=True)
    text, bad = T(tree, "spawn", role="lead", section="frame", instruction="TAG-D1 x")
    check("with two levels a lead could have no children, so it is refused", bad and "could start nothing" in text, text)
    tree.close()
    client = TaggedClient({"TAG-K1": [reply(("ask_parent", {"question": "hold"}))],
                           "TAG-K2": [reply(("report", {"summary": "found"}))]})
    tree = make(client=client, pool=FakePool(1))
    T(tree, "spawn", role="worker", kind="component", name="k1", tokens=5000, instruction="TAG-K1 w")
    text, bad = T(tree, "spawn", role="worker", kind="variant", name="k3", tokens=5000, instruction="TAG-K3 w")
    check("one pool kernel per child that has a copy: the second is refused", bad and "1 pool kernels are held" in text, text)
    text, bad = T(tree, "spawn", role="worker", kind="research", name="k2", tokens=5000, instruction="TAG-K2 w")
    check("  ...a research worker needs no kernel", not bad, text)
    tree.close()
    check("bad arguments are sentences", all(T(make(), "spawn", **a)[1] for a in (
        {"role": "boss", "instruction": "x"}, {"role": "worker", "instruction": " "},
        {"role": "worker", "kind": "paint", "instruction": "x"})))

    # ═══════════════════════════════════════════════════════════════════════
    section("contract changes in the tree: held for the owner, decided by the owner, dependents told")
    # ═══════════════════════════════════════════════════════════════════════
    tree = make(with_contract=True)
    frame = add_node(tree, "frame", "lead", tree.root, "frame")
    arms = add_node(tree, "arms", "lead", tree.root, "arms")
    text, bad = tree.tool(arms, "contract", {"action": "request", "interface": "mount",
                                              "change": {"pitch_mm": 25}, "why": "a wider foot"})
    check("a non-owner's request is HELD, the spec unchanged", not bad and "HELD for frame" in text
          and tree.contract.interfaces["mount"]["spec"]["pitch_mm"] == 20, text)
    check("  ...and the OWNER's lead is told, with how to decide",
          any("CHANGE REQUEST r1" in m and "`decide`" in m for m in frame.inbox), str(frame.inbox))
    check("  ...the other side is not told yet", not arms.inbox)
    text, bad = tree.tool(arms, "contract", {"action": "decide", "request": "r1", "accept": True})
    check("the requester cannot accept its own request", bad and "only the owner" in text, text)
    text, bad = tree.tool(frame, "contract", {"action": "decide", "request": "r1", "accept": True,
                                              "reason": "fine"})
    check("the owner accepts", not bad and "accepted" in text and "v2" in text
          and tree.contract.interfaces["mount"]["spec"]["pitch_mm"] == 25, text)
    check("  ...both dependents are told to recheck",
          any("CONTRACT CHANGED to v2" in m for m in arms.inbox)
          and any("CONTRACT CHANGED to v2" in m for m in frame.inbox))
    check("  ...and the status shows them as needing a recheck", "NEEDS RECHECK" in T(tree, "status")[0])
    check("  ...until they acknowledge", "Cleared 1" in tree.tool(arms, "contract", {"action": "ack"})[0]
          and "Cleared 1" in tree.tool(frame, "contract", {"action": "ack"})[0]
          and "NEEDS RECHECK" not in T(tree, "status")[0])
    tree.tool(arms, "contract", {"action": "request", "interface": "mount", "change": {"bolt": "M4"},
                                  "why": "stronger"})
    text, bad = tree.tool(frame, "contract", {"action": "decide", "request": "r2", "accept": False,
                                              "reason": "too big"})
    check("a rejection reaches the requester and leaves the spec", not bad
          and any("REJECTED by frame: too big" in m for m in arms.inbox)
          and tree.contract.interfaces["mount"]["spec"]["bolt"] == "M3", text)
    tree.tool(arms, "contract", {"action": "request", "interface": "mount", "change": {"bolt": "M5"}})
    text, bad = T(tree, "contract", action="decide", request="r3", accept=True, reason="root says")
    check("the root may decide a request on an interface it does not own", not bad
          and tree.contract.interfaces["mount"]["spec"]["bolt"] == "M5", text)
    text, bad = tree.tool(frame, "contract", {"action": "request", "interface": "mount",
                                               "change": {"pitch_mm": 30}})
    check("the owner's own request is accepted at once", not bad and "accepted at once" in text, text)
    text, bad = T(tree, "contract", action="request", interface="mount", change={"pitch_mm": 18})
    check("so is the root's", not bad and "accepted at once" in text and tree.contract.version == 5, text)
    text, bad = tree.tool(arms, "contract", {"action": "set", "contract": CONTRACT})
    check("a lead cannot rewrite the contract", bad and "only the root" in text, text)
    text, bad = T(tree, "contract", action="set", contract=CONTRACT)
    check("nor can the root, once a lead has started: the contract is in force", bad and "in force" in text, text)
    check("`view` for a lead is its slice", "(YOURS)" in tree.tool(arms, "contract", {"action": "view"})[0])
    owner_root, _ = contract_mod.Contract.from_data({"sections": [{"name": "s"}], "interfaces": [
        {"id": "i", "owner": "root", "users": ["s"], "spec": {}}]})
    tree2 = make()
    tree2.contract = owner_root
    s = add_node(tree2, "s", "lead", tree2.root, "s")
    tree2.tool(s, "contract", {"action": "request", "interface": "i", "change": {"k": 1}, "why": "w"})
    text, _ = T(tree2, "status")
    check("a request held for the ROOT shows in the root's status, to decide",
          "HELD for you: request r1 on i by s" in text, text)
    tree.close()
    tree2.close()

    # ═══════════════════════════════════════════════════════════════════════
    section("a crashing child changes nothing in its parent's design")
    # ═══════════════════════════════════════════════════════════════════════
    pool, site = FakePool(), FakeSite()
    client = TaggedClient({
        "TAG-X1": [reply(ext("Half", 10, 10, 10)), RuntimeError("model fell over")] * 2,
        "TAG-X2": [reply(ext("Good", 10, 10, 10)), reply(ext("FAILME", 10, 10, 10)),
                   reply(("report", {"summary": "two steps"}))],
        "TAG-XLEAD": [reply(("spawn", {"role": "worker", "kind": "component", "name": "x3w",
                                    "instruction": "TAG-X3W hold", "tokens": 5000})),
                   RuntimeError("lead model fell over")] * 2,
        "TAG-X3W": [reply(("ask_parent", {"question": "hold"}))]})
    tree = make(pool=pool, site=site, client=client, with_contract=True)
    T(tree, "spawn", role="worker", kind="component", name="x1", tokens=20_000, instruction="TAG-X1 go")
    check("a worker that crashes after building is FAILED with one line", terminal(tree.nodes["x1"])
          and tree.nodes["x1"].state == "failed", str(tree.nodes["x1"].state))
    text, bad = T(tree, "collect", child="x1")
    check("  ...collect says so and that nothing changed", "FAILED" in text and "model fell over" in text
          and "unchanged" in text, text)
    text, bad = T(tree, "apply", child="x1")
    check("  ...there is nothing to apply, and the root's design is untouched",
          bad and "failed" in text and not site.applied and not site.bodies, text)
    check("  ...its kernel went back", len(pool.released) == 1 and tree.holders == 0)
    T(tree, "spawn", role="worker", kind="component", name="x2", tokens=20_000, instruction="TAG-X2 go")
    terminal(tree.nodes["x2"])
    text, bad = T(tree, "apply", child="x2")
    check("a fragment whose second step fails stops there and says how far it got",
          bad and "APPLIED 1 of 2; step 2 (extrude_rectangle) FAILED" in text
          and [b["name"] for b in site.bodies] == ["Good"], text)
    T(tree, "spawn", role="lead", section="arms", name="x3", tokens=40_000, instruction="TAG-XLEAD go")
    x3, x3w = tree.nodes["x3"], None
    until(lambda: "x3w" in tree.nodes)
    x3w = tree.nodes["x3w"]
    check("a lead that crashes takes its workers with it", terminal(x3) and x3.state == "failed"
          and until(lambda: x3w.state == "stopped" and not x3w.thread.is_alive()), f"{x3.state} {x3w.state}")
    check("  ...and the root's design is as the one successful apply left it", len(site.bodies) == 1)
    tree.close()
    client = TaggedClient({"TAG-DIE": [reply(ext("Half", 10, 10, 10))]})
    tree = make(pool=pool, client=client)
    T(tree, "spawn", role="worker", kind="component", name="die", tokens=20_000, instruction="TAG-DIE go")
    check("a thread that dies on something that is not an Exception (the scripted model ran out) "
          "reads as FAILED, never as done",
          terminal(tree.nodes["die"]) and tree.nodes["die"].state == "failed"
          and "without a result" in tree.nodes["die"].reason
          and "FAILED" in T(tree, "collect", child="die")[0],
          str((tree.nodes["die"].state, tree.nodes["die"].reason)))
    tree.close()
    check("closing the tree leaves no tree thread running",
          not [t for t in threading.enumerate() if t.name.startswith("tree-") and t.is_alive()])

    # ═══════════════════════════════════════════════════════════════════════
    section("integration is measured and goes to every section involved")
    # ═══════════════════════════════════════════════════════════════════════
    site = FakeSite()
    tree = make(site=site, with_contract=True)
    frame = add_node(tree, "frame", "lead", tree.root, "frame")
    arms = add_node(tree, "arms", "lead", tree.root, "arms")
    site.apply(*ext("Plate", 60, 60, 10))
    site.apply(*ext("Arm", 10, 10, 120, center_x_mm=20, base_z_mm=10))
    text, bad = T(tree, "integrate")
    check("parts that fit: no findings, and it says how many pairs were measured",
          not bad and "no findings. 1 body pair(s) measured" in text, text)
    site.bodies[1] = body_of({"body_name": "Arm", "length_mm": 10, "width_mm": 10, "height_mm": 120,
                              "center_x_mm": 28, "base_z_mm": 10})
    text, bad = T(tree, "integrate")
    check("an arm that sticks out past its envelope is found, by axis and size",
          "Arm leaves section arms's envelope: 3.000 mm above x=30" in text, text)
    site.bodies[1] = body_of({"body_name": "Arm", "length_mm": 10, "width_mm": 10, "height_mm": 120,
                              "center_x_mm": 20, "base_z_mm": 8})
    text, bad = T(tree, "integrate")
    check("an overlap is found by the kernel's own number, not by anyone's claim",
          "share 200.000 mm3" in text and "Reported to: arms, frame" in text, text)
    check("  ...each section gets the finding, in its inbox while it lives",
          any("INTEGRATION FINDING (measured by the harness" in m and "200.000" in m for m in frame.inbox)
          and any("200.000" in m for m in arms.inbox))
    check("  ...and on the node, and as a contract recheck",
          any("200.000" in f for f in frame.findings) and any("200.000" in f for f in arms.findings)
          and any("integration" in r for r in tree.contract.recheck["frame"]))
    site.fail_measure = "no such body"
    text, bad = T(tree, "integrate")
    check("a measurement that cannot be made is NOT a pass, and says so",
          bad and "could NOT be measured" in text and "that is not a pass" in text, text)
    site.fail_measure = None
    site.apply(*ext("Plate2", 60, 60, 10, base_z_mm=5))
    tree.contract.sections["frame"]["bodies"].append("Plate2")
    text, bad = T(tree, "integrate")
    check("two bodies of the SAME section are not reported against each other",
          "Plate (section frame) and Plate2 (section frame)" not in text
          and "Arm (section arms) and Plate2 (section frame) share 700.000" in text, text)
    tree.contract.sections["frame"]["overlaps_ok"] = ["arms"]
    text, bad = T(tree, "integrate")
    check("`overlaps_ok` silences a declared overlap", "Plate (section frame) and Arm" not in text, text)
    check("integrate without a contract is refused", T(make(), "integrate")[1])
    tree.close()

    # ═══════════════════════════════════════════════════════════════════════
    section("wired into the one agent: AI_CAD_AGENT=tree through one_agent.turn")
    # ═══════════════════════════════════════════════════════════════════════
    CAPTURE = {}
    LIVE = {"state": state_of([])}

    def fake_script(script):
        action, a = parse_call(script) if "ops." in script else (None, {})
        n = len(LIVE["state"].get("timeline") or []) + 1
        LIVE["state"] = state_of([body_of({**a, "body_name": a.get("body_name", "Box")})]) \
            if action == "extrude_rectangle" else LIVE["state"]
        LIVE["state"]["timeline"] = [{"index": i, "name": f"F{i}", "entity_type": "X"} for i in range(n)]
        return {"status": "success", "stdout": "ok", "error": None, "render_updated": False,
                "state": LIVE["state"]}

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
    real_measure = llm.measure
    llm.measure = lambda query, design=None, **a: {"pairs": [], "pairs_checked": 0}
    real_attach = agent_tree.attach

    def spy_attach(run):
        real_attach(run)
        CAPTURE["run"] = run
    agent_tree.attach = spy_attach

    SMALL = {"sections": [{"name": "base", "bodies": ["Box"],
                           "envelope": {"min": [-20, -20, 0], "max": [20, 20, 40]}}]}
    ACC = ("accept", {"items": [{"id": "height", "says": "a box 25 mm tall", "kind": "size",
                                 "axis": "z", "mm": 25, "tol_mm": 0.5}]})

    def run_turn(root_replies, nodes, *, sess_id, pool=None, user="a box"):
        llm.use_provider(providers.anthropic_provider({"AI_CAD_EFFORT": "medium"}))
        client = TaggedClient(nodes, root=root_replies)
        llm._client = client
        llm.reset_tokens()
        delegate.use_pool(pool or FakePool())
        LIVE["state"] = state_of([])
        sess = pipeline.get_session(sess_id)
        result = one_agent.turn(pipeline, user, [], sess)
        return client, result, sess

    os.environ["AI_CAD_AGENT"] = "tree"
    client, result, sess = run_turn(
        [reply(("contract", {"action": "set", "contract": SMALL}),
               ("spawn", {"role": "lead", "section": "base", "name": "base", "tokens": 100000,
                          "instruction": "TAG-BASE a 25 mm box"})),
         reply(("wait", {"seconds": 20})),
         reply(("collect", {"child": "base"}), ("apply", {"child": "base"}), ACC,
               ("integrate", {})),
         reply(("done", {"summary": "A 25 mm box."}))],
        {"TAG-BASE": [reply(ext("Box", 20, 20, 25, why="the box")), reply(("check", {})),
                      reply(("report", {"summary": "box built"}))]}, sess_id="tw-1")
    first = client.of(None)[0]
    check("the root was offered the tree tools, ask_user, and the tree paragraph",
          set(agent_tree.LEAD_TOOLS) <= set(first["tools"]) and "ask_user" in first["tools"]
          and "ask_parent" not in first["tools"] and "THE TREE." in json.dumps(first["system"]))
    check("the run ended completed with the root's summary", sess.ended == "completed"
          and result.text.startswith("A 25 mm box."), f"{sess.ended}: {result.text}")
    check("the lead's fragment was applied through the root's OWN action path: it is in the recipe",
          [e["action"] for e in sess.recipe] == ["extrude_rectangle"], str(sess.recipe))
    lead_req = client.of("TAG-BASE")[0]
    check("the lead was offered its tools, no ask_user, and the contract slice",
          "spawn" in lead_req["tools"] and "ask_parent" in lead_req["tools"]
          and "ask_user" not in lead_req["tools"] and "done" not in lead_req["tools"]
          and "section base (YOURS)" in json.dumps(lead_req["messages"]))
    row = ledger.read(llm.LOG_DIR)[-1]
    check("the ledger row is condition T on the root's model", row.config["condition"] == "T"
          and row.config["model"] == llm.MODEL, str(row.config))
    tr = row.tree
    check("  ...with the tree: 2 agents, 2 levels, per-level tokens, the models",
          tr["agents"] == 2 and tr["depth"] == 2 and tr["leads"] == 1 and tr["workers"] == 0
          and set(tr["tokens_by_level"]) == {"1", "2"} and tr["models"]["lead"] == "claude-sonnet-5-5"
          and tr["contract_version"] == 1, str(tr))
    check("  ...the run's tokens ARE the tree's (one budget)", row.tokens == tr["tokens"]
          and tr["tokens_by_level"]["2"] == 360 and tr["tokens_by_level"]["1"] == 480, str((row.tokens, tr)))

    # a worker as the root's child: counted as a delegated worker in the old columns
    client, result, sess = run_turn(
        [reply(("spawn", {"role": "worker", "kind": "component", "name": "w", "tokens": 20000,
                          "instruction": "TAG-WK a box"})),
         reply(("wait", {"seconds": 20})),
         reply(("collect", {"child": "w"}), ("apply", {"child": "w"}), ACC),
         reply(("done", {"summary": "A 25 mm box."}))],
        {"TAG-WK": [reply(ext("Box", 20, 20, 25)), reply(("report", {"summary": "box"}))]},
        sess_id="tw-2")
    row = ledger.read(llm.LOG_DIR)[-1]
    check("a worker child fills the existing worker columns too",
          row.delegated == 1 and row.worker_model == "claude-haiku-5-5" and row.worker_calls == 2
          and row.worker_tokens == 240 and row.tree["workers"] == 1, str(row))

    # the root's own budget: the tree stops the turn, and no thread is left behind
    saved_budget = pipeline.BUDGET
    pipeline.BUDGET = budget.Budget(seconds=None, tokens=6000, calls=None)
    delegate.MAX_TURNS = 500
    try:
        stopped = ""
        try:
            client, result, sess = run_turn(
                [reply(("spawn", {"role": "worker", "kind": "component", "name": "run",
                                  "tokens": 4000, "instruction": "TAG-RUN loop"}))]
                + [reply(("status", {}))] * 60,
                {"TAG-RUN": [reply(("state", {}))] * 300}, sess_id="tw-3")
            stopped = result.text
        except budget.BudgetExhausted as exc:
            stopped = str(exc)
        row = ledger.read(llm.LOG_DIR)[-1]
        check("the root's budget ended the turn, saying which budget", "budget" in stopped.lower()
              or "tree" in stopped.lower(), stopped)
        check("  ...the whole tree spent no more than the ceiling", row.tokens <= 6000, str(row.tokens))
        check("  ...and nothing of the tree is still running",
              until(lambda: not [t for t in threading.enumerate()
                                 if t.name.startswith("tree-") and t.is_alive()]))
    finally:
        pipeline.BUDGET = saved_budget
        delegate.MAX_TURNS = saved_turns[0]

    # B and B2 are unchanged
    os.environ["AI_CAD_AGENT"] = "one"
    client, result, sess = run_turn(
        [reply(ACC, ext("Box", 20, 20, 25)), reply(("done", {"summary": "A box."}))], {},
        sess_id="tw-b")
    check("without the switch the root gets no tree tools and the plain prompt",
          not set(agent_tree.TOOL_NAMES) & set(client.of(None)[0]["tools"])
          and client.of(None)[0]["system"][0]["text"] == one_agent.system_text())
    row = ledger.read(llm.LOG_DIR)[-1]
    check("  ...and the row is condition B with no tree", row.config["condition"] == "B" and row.tree == {})
finally:
    agent_tree.attach = real_attach if "real_attach" in dir() else agent_tree.attach
    if "real_measure" in dir():
        llm.measure = real_measure
    delegate.MAX_TURNS = saved_turns[0]
    delegate.use_pool(None)
    llm.use_provider(CLOUD)
    llm._client = None
    for key in ("AI_CAD_AGENT", "AI_CAD_DELEGATE", "AI_CAD_CONDITION"):
        os.environ.pop(key, None)

raise SystemExit(report(min_checks=150))
