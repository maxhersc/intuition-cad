"""The backend switch: which CAD a run builds in.

`AI_CAD_BACKEND=kernel` sends the same pipeline through Athena's own kernel
instead of through Fusion. This module checks the switch itself, with no
kernel running: every case here replaces `kernel_client.shared` with a fake,
so it runs on a machine that has neither CAD.

The thing most worth protecting is the DEFAULT. Fusion stays the backend
until the kernel has passed a live run, so half of these assert that nothing
moved when the variable is unset. The other half drive each call site the
switch touches, because a switch checked only at `backend.name()` is the miss
CLAUDE.md records for the settled-row chip at `_settle`: the helper is right
and the caller never asks it.

`tests/test_kernel_pipeline.py` is the other half: the same switch with the
real kernel underneath.
"""
import os
from pathlib import Path

from _harness import check, report, section

import agents
import backend
import fusion_actions
import kernel_client
import llm
import pipeline
from _harness import install_script_builder  # noqa: E402
install_script_builder()  # a test-only builder that writes run_script

SAVED = os.environ.pop("AI_CAD_BACKEND", None)


class on_kernel:
    """Run a block with the kernel backend selected."""

    def __enter__(self):
        os.environ["AI_CAD_BACKEND"] = "kernel"

    def __exit__(self, *exc):
        os.environ.pop("AI_CAD_BACKEND", None)


class FakeKernel:
    """Stands in for the kernel process and records what it was asked."""

    def __init__(self, reply=None, error=None):
        self.requests = []
        self.started = 0
        self.reply = reply or {"status": "success", "stdout": "", "error": None,
                               "state": {"bodies": []}, "render_updated": False}
        self.error = error

    def start(self):
        self.started += 1
        if self.error:
            raise self.error
        return {"ready": True}

    def request(self, kind, *, timeout=90.0, poll=None, **fields):
        self.requests.append((kind, timeout, poll, fields))
        if self.error:
            raise self.error
        return dict(self.reply)


def with_fake(fake):
    real = kernel_client.shared
    kernel_client.shared = lambda: fake
    return real


# ═════════════════════════════════════════════════════════════════════════════
section("The default is Fusion, and only the word `kernel` changes it")

check("unset, the backend is fusion", backend.name() == "fusion")
for value in ("", "fusion", "Fusion", "freecad", "1", "true"):
    os.environ["AI_CAD_BACKEND"] = value
    check(f"AI_CAD_BACKEND={value!r} is still fusion",
          backend.name() == "fusion" and not backend.is_kernel())
for value in ("kernel", "KERNEL", " kernel "):
    os.environ["AI_CAD_BACKEND"] = value
    check(f"AI_CAD_BACKEND={value!r} selects the kernel", backend.is_kernel())
os.environ.pop("AI_CAD_BACKEND")
check("it is read at call time, not at import", backend.name() == "fusion")

# ═════════════════════════════════════════════════════════════════════════════
section("The catalog: all of it on Fusion, the ported part on the kernel")

ALL = [a.id for a in fusion_actions.ACTIONS if not a.kernel_only]   # Fusion lists no kernel-only action
check("on Fusion the catalog is every action", fusion_actions.ids() == ALL
      and len(ALL) == 42, len(fusion_actions.ids()))
check("on Fusion an action renders its Fusion template",
      "root." in fusion_actions.render(
          fusion_actions.get("shell_body"),
          {"body_name": "Mug", "wall_mm": 3.5, "open_face": "top"}))
check("every ported id is a real catalog action",
      fusion_actions.KERNEL_PORTED <= {a.id for a in fusion_actions.ACTIONS},
      sorted(fusion_actions.KERNEL_PORTED
             - {a.id for a in fusion_actions.ACTIONS}))

# The catalog and preflight sections below run against a FIXED small set of
# ported actions rather than the real one. The real set grows as actions are
# ported, and a check that names "an action the kernel has not got" by a real
# id goes vacuous, or red, the day that action lands.
REAL_PORTED = fusion_actions.KERNEL_PORTED
fusion_actions.KERNEL_PORTED = frozenset({
    "user_parameters", "revolve_profile", "shell_body", "sweep_handle",
    "fillet_edges", "combine"})

with on_kernel():
    ported = fusion_actions.ids()
    check("on the kernel the catalog is exactly the ported actions",
          set(ported) == set(fusion_actions.KERNEL_PORTED)
          and len(ported) == len(fusion_actions.KERNEL_PORTED), ported)
    check("...in the catalog's own order",
          ported == [i for i in ALL if i in fusion_actions.KERNEL_PORTED])
    check("an action the kernel has not got does not exist there",
          fusion_actions.get("hinge") is None
          and fusion_actions.get("shell_body") is not None)
    shell = fusion_actions.get("shell_body")
    check("an action renders to ONE call of the kernel operation",
          fusion_actions.render(shell, {"body_name": "Mug", "wall_mm": 3.5,
                                        "open_face": "top"})
          == "ops.shell_body(body_name='Mug', wall_mm=3.5, open_face='top', "
             "open_faces=None)")
    check("an optional slot left out is passed as its default",
          fusion_actions.render(fusion_actions.get("fillet_edges"),
                                {"body_name": "Mug", "radius_mm": 1})
          == "ops.fillet_edges(body_name='Mug', radius_mm=1.0, where='all', "
             "edges=None)")
    check("a list slot renders as one string literal, array or not",
          fusion_actions.render(fusion_actions.get("user_parameters"),
                                {"names": ["a", "b"], "values_mm": [1, 2.5]})
          == "ops.user_parameters(names='a,b', values_mm='1,2.5')")

    def refused(action, args):
        try:
            fusion_actions.render(fusion_actions.get(action), args)
        except fusion_actions.ActionError as exc:
            return str(exc)
        return ""

    check("slot validation still runs: a negative wall is refused",
          "must be\npositive".replace("\n", " ") in refused(
              "shell_body", {"body_name": "Mug", "wall_mm": -1,
                             "open_face": "top"}))
    check("a name carrying code is refused, never spliced in",
          "plain name" in refused(
              "shell_body", {"body_name": "M'); import os; os.system('x",
                             "wall_mm": 3, "open_face": "top"}))
    check("an unknown slot is refused",
          "has no slot" in refused("shell_body", {"body_name": "M",
                                                  "wall_mm": 3,
                                                  "open_face": "top",
                                                  "depth": 2}))
    try:
        fusion_actions.render(fusion_actions._BY_ID["hinge"],
                              {"base_body": "A", "lid_body": "B",
                               "edge": "max_y", "pin_dia_mm": 4})
        said = ""
    except fusion_actions.ActionError as exc:
        said = str(exc)
    check("an unported action reached some other way still cannot render",
          "not available on the CAD kernel yet" in said, said)
    planner = fusion_actions.planner_view()
    check("the planner is shown only what the kernel can build",
          "[shell_body]" in planner and "[hinge] " not in planner
          and "[spur_gear]" not in planner)
    builder = fusion_actions.builder_view()
    check("the builder is shown only what the kernel can build",
          "[sweep_handle]" in builder and "[gear_train]" not in builder)
    check("the reviewer is shown only what the kernel can build",
          "[combine]" in fusion_actions.reviewer_view()
          and "[joint_limit]" not in fusion_actions.reviewer_view())
    check("a plan's focus drops a marker the kernel has not got",
          fusion_actions.focus_from_plan(
              {"steps": ["1. [shell_body] x", "2. [hinge] y"]})
          == {"shell_body"})

# A MACRO THE KERNEL HAS NO OPERATION FOR runs as its pieces: one expansion,
# the same arithmetic on both backends. Driven with a synthetic macro so it
# does not depend on which real macro exists or which pieces are ported.
def _two_pieces(a):
    return [("shell_body", {"body_name": a["body_name"], "wall_mm": 2,
                            "open_face": "top"}),
            ("fillet_edges", {"body_name": a["body_name"], "radius_mm": 1})]


_MACRO = fusion_actions.Action(
    id="shell_and_round", purpose="test macro", template="",
    slots=(fusion_actions.Slot("body_name", "name", "the body"),),
    expand=_two_pieces, uses=("shell_body", "fillet_edges"))
_UNPORTED = fusion_actions.Action(
    id="shell_and_hinge", purpose="test macro", template="",
    slots=(fusion_actions.Slot("body_name", "name", "the body"),),
    expand=_two_pieces, uses=("shell_body", "fillet_edges", "hinge"))
_SAVED_ACTIONS = fusion_actions.ACTIONS
fusion_actions.ACTIONS = _SAVED_ACTIONS + (_MACRO, _UNPORTED)
fusion_actions._BY_ID.update({_MACRO.id: _MACRO, _UNPORTED.id: _UNPORTED})
try:
    with on_kernel():
        check("a macro whose pieces are all ported is in the kernel's catalog",
              fusion_actions.get("shell_and_round") is _MACRO
              and "shell_and_round" in fusion_actions.ids())
        check("...and one using a piece the kernel lacks is not",
              fusion_actions.get("shell_and_hinge") is None
              and "shell_and_hinge" not in fusion_actions.ids())
        check("it renders as one kernel call per piece, in order",
              fusion_actions.render(_MACRO, {"body_name": "Box"})
              == "ops.shell_body(body_name='Box', wall_mm=2.0, "
                 "open_face='top', open_faces=None)\n"
                 "ops.fillet_edges(body_name='Box', radius_mm=1.0, "
                 "where='all', edges=None)")
        check("every call is an operation the kernel preflight knows",
              llm.check_script(fusion_actions.render(
                  _MACRO, {"body_name": "Box"})) is None)
        try:
            fusion_actions.render(_UNPORTED, {"body_name": "Box"})
            said = ""
        except fusion_actions.ActionError as exc:
            said = str(exc)
        check("reached some other way, the unported macro refuses to render",
              "not available on the CAD kernel yet" in said, said)
        try:
            fusion_actions.render(_MACRO, {"body_name": "M'); x('"})
            said = ""
        except fusion_actions.ActionError as exc:
            said = str(exc)
        check("its slots are validated like any action's",
              "plain name" in said, said)
    check("on Fusion it is still one script of every piece",
          "Shell" in fusion_actions.render(_MACRO, {"body_name": "Box"})
          and "ops." not in fusion_actions.render(_MACRO, {"body_name": "Box"}))
finally:
    fusion_actions.ACTIONS = _SAVED_ACTIONS
    for _gone in (_MACRO.id, _UNPORTED.id):
        fusion_actions._BY_ID.pop(_gone, None)

check("back on Fusion the whole catalog is there again",
      fusion_actions.get("hinge") is not None and len(fusion_actions.ids()) == 42)

# ═════════════════════════════════════════════════════════════════════════════
section("Preflight: a kernel script is checked as a kernel script")

GOOD = ("shape = body('Mug')\n"
        "shape = shape.cut(Part.makeCylinder(3, 200, V(0, 0, -50)))\n"
        "if len(shape.Solids) != 1:\n"
        "    raise ValueError('split')\n"
        "set_body('Mug', shape)\n"
        "ops.fillet_edges(body_name='Mug', radius_mm=1.0, where='top')\n"
        "print(round(bbox(shape).ZLength, 1), math.pi)")

check("on Fusion, a kernel script is rejected: those names are not Fusion's",
      "`body` is not defined" in (llm.check_script(GOOD) or ""))

with on_kernel():
    check("a correct kernel script passes", llm.check_script(GOOD) is None,
          llm.check_script(GOOD))
    check("the materials call passes: it is an operation, not a catalog action",
          llm.check_script("ops.set_material(material='PETG')") is None)
    why = llm.check_script("import adsk.core\nx = 1") or ""
    check("importing Fusion's API is rejected, and says there is no Fusion",
          "there is no Fusion here" in why, why)
    why = llm.check_script("sk = root.sketches.add(root.xYConstructionPlane)") or ""
    check("Fusion's `root` is named as Fusion's, not as a typo",
          "`root` is Fusion's and does not exist here" in why
          and "Did you mean" not in why, why)
    why = llm.check_script("add_body('P', Part.makeBox(mm(10), 2, 3))") or ""
    check("the unit helper is refused: lengths are plain millimetres",
          "`mm` is Fusion's" in why and "plain millimetres" in why, why)
    why = llm.check_script("ops.shell(body_name='Mug', wall_mm=3)") or ""
    check("an operation that does not exist is named, with the nearest one",
          "`ops.shell` does not exist" in why
          and "Did you mean `ops.shell_body`?" in why, why)
    why = llm.check_script("ops.hinge(base_body='A', lid_body='B')") or ""
    check("an action the kernel has not got is refused before it is sent",
          "`ops.hinge` does not exist" in why, why)
    why = llm.check_script("shape = body('Mug')\nset_body('Mug', shpe)") or ""
    check("an undefined name is caught, and the suggestion is the script's own",
          "`shpe` is not defined. Did you mean `shape`?" in why, why)
    why = llm.check_script("set_body('Mug', shpe)") or ""
    check("with nothing close in the script, no builtin is offered instead",
          "`shpe` is not defined." in why and "super" not in why, why)
    check("a name the script defines itself is fine",
          llm.check_script("shape = body('Mug')\nprint(shape.Volume)") is None)
    why = llm.check_script("def broken(:\n    pass") or ""
    check("a syntax error is caught before anything is sent",
          why.startswith("SyntaxError at line 1"), why)
    check("an empty script is refused",
          "empty" in (llm.check_script("   ") or ""))
    why = llm.check_script("ops.shell(body_name='M')\nops.shell(body_name='N')") or ""
    check("the same objection is stated once, not once per line",
          why.count("`ops.shell` does not exist") == 1, why)
    # The first live run on the kernel, step 27: three fillets each in a
    # try/except that printed the failure. Two failed and the step was
    # recorded as a success.
    SWALLOW = ("try:\n"
               "    ops.fillet_edges(body_name='Mug', radius_mm=1.5, "
               "where='top')\n"
               "    print('rim filleted')\n"
               "except Exception as e:\n"
               "    print('rim fillet failed:', e)")
    why = llm.check_script(SWALLOW) or ""
    check("an except that swallows a failed operation is refused",
          "swallows a failed operation" in why and "line 4" in why, why)
    check("...and so is one round a direct body change",
          "swallows" in (llm.check_script(
              "try:\n    set_body('M', body('M').cut(body('T')))\n"
              "except Exception:\n    pass") or ""))
    check("an except that re-raises is fine",
          llm.check_script(
              "try:\n    ops.shell_body(body_name='M', wall_mm=3)\n"
              "except Exception as e:\n"
              "    raise ValueError('the shell failed: ' + str(e))")
          is None)
    check("a try that only READS is left alone: a probe may fall back",
          llm.check_script(
              "try:\n    size = bbox(body('M')).ZLength\n"
              "except Exception:\n    size = 0\nprint(size)") is None)
    check("a rejection is in the form the override reads back",
          len(llm.preflight_objections(why)) == 1)
    check("the kernel's script names are what `script_globals` returns",
          llm.script_globals() is llm.KERNEL_SCRIPT_GLOBALS)
    check("a Fusion NameError is not read as a stale add-in",
          llm.missing_injected_helper(
              "NameError: name 'poly' is not defined") is None)

fusion_actions.KERNEL_PORTED = REAL_PORTED

check("on Fusion the script names are Fusion's",
      llm.script_globals() is llm.FUSION_SCRIPT_GLOBALS)
check("on Fusion a missing injected helper is still a stale add-in",
      llm.missing_injected_helper("NameError: name 'poly' is not defined")
      == "poly")

# ═════════════════════════════════════════════════════════════════════════════
section("On Fusion, `no_render` puts render: false on the request")

_sent_fusion = []
_real_send = llm.send_request_to_fusion
llm.send_request_to_fusion = lambda kind, **k: _sent_fusion.append((kind, k)) or {}
try:
    llm.run_script_in_fusion("x = 1")
    with llm.no_render():
        llm.run_script_in_fusion("x = 2")
finally:
    llm.send_request_to_fusion = _real_send
check("an ordinary script carries no render field: an old add-in sees no change",
      "render" not in _sent_fusion[0][1], _sent_fusion)
check("inside no_render the request says render: False",
      _sent_fusion[1][1].get("render") is False, _sent_fusion)
_addin = (Path(__file__).resolve().parent.parent / "fusion_addin" / "ai_CAD_action_runner"
          / "ai_CAD_action_runner.py").read_text(encoding="utf-8")
_handler = _addin[_addin.index("def handle_execute_script"):]
_handler = _handler[:_handler.index("\ndef ", 1)]
check("  ...and the add-in's execute handler is what reads it",
      'request.get("render", True) is not False' in _handler, _handler[-600:])

# ═════════════════════════════════════════════════════════════════════════════
section("The bridge: the same functions, the kernel underneath")

fake = FakeKernel()
real = with_fake(fake)
try:
    with on_kernel():
        reply = llm.run_script_in_fusion("ops.hole(body_name='P')")
        kind, timeout, poll, fields = fake.requests[-1]
        check("a script goes to the kernel as execute_script",
              kind == "execute_script"
              and fields["script"] == "ops.hole(body_name='P')", fake.requests)
        check("it asks for all four review renders, at the files the sheet reads",
              fields["render"] == {
                  "iso": str(llm.RENDER_PATH),
                  "front": str(llm.RENDER_VIEW_PATHS["FRONT"]),
                  "right": str(llm.RENDER_VIEW_PATHS["RIGHT"]),
                  "top": str(llm.RENDER_VIEW_PATHS["TOP"])}, fields.get("render"))
        # A batch asks for a render after its LAST action only (see
        # `llm.no_render`), and the kernel's word for "none" is no paths.
        with llm.no_render():
            llm.run_script_in_fusion("ops.hole(body_name='P')")
        check("inside no_render it asks for no render at all",
              fake.requests[-1][3]["render"] == {}, fake.requests[-1][3])
        llm.run_script_in_fusion("ops.hole(body_name='P')")
        check("  ...and after the block it asks for all four again",
              len(fake.requests[-1][3]["render"]) == 4)
        check("it waits the bridge's own timeout",
              timeout == llm.RESPONSE_TIMEOUT_SECONDS, timeout)
        check("a Stop reaches a run waiting on the kernel",
              poll is llm.raise_if_cancelled)
        check("the reply comes back as the response dict",
              reply["status"] == "success")
        llm.get_fusion_state(timeout=12)
        kind, timeout, poll, fields = fake.requests[-1]
        check("a state read is get_state, with the caller's shorter timeout",
              kind == "get_state" and timeout == 12 and "render" not in fields,
              fake.requests[-1])
        llm.revert_design_to(3, ["h"], "Athena")
        kind, _t, _p, fields = fake.requests[-1]
        check("a revert carries its baseline unchanged",
              kind == "revert" and fields == {"timeline_marker": 3,
                                              "param_names": ["h"],
                                              "design_name": "Athena"}, fields)
        llm.ensure_fusion_ready()
        check("being ready means STARTING the kernel, not checking a file",
              fake.started == 1)
        # A receipt naming a dead Fusion process: on Fusion that means the
        # add-in is gone, and a state read is skipped. On the kernel there is
        # no add-in to be gone, whatever file is lying about.
        import json as _json
        import tempfile as _tempfile
        from pathlib import Path as _Path
        stale = _Path(_tempfile.mkdtemp()) / "fusion_ack.json"
        stale.write_text(_json.dumps({"request_id": "x", "pid": 2 ** 22 + 7}))
        real_ack, llm.ACK_PATH = llm.ACK_PATH, stale
        try:
            check("the add-in is never reported gone on the kernel",
                  llm.addin_gone() is False)
            os.environ.pop("AI_CAD_BACKEND")
            check("...where the same receipt on Fusion says it is",
                  llm.addin_gone() is True)
            os.environ["AI_CAD_BACKEND"] = "kernel"
        finally:
            llm.ACK_PATH = real_ack

        fake.reply = {"status": "success", "answer": "ops.shell_body(...)"}
        check("an API lookup is answered by the kernel",
              llm.api_lookup("ops.shell_body") == "ops.shell_body(...)"
              and fake.requests[-1][0] == "lookup"
              and fake.requests[-1][3] == {"query": "ops.shell_body"})

        fake.error = kernel_client.KernelTimeout("slow")
        try:
            llm.run_script_in_fusion("x = 1")
            said = ""
        except llm.PipelineError as exc:
            said = str(exc)
        check("a gear train waits longer, by the gear levels it names: nine "
              "pieces for three gears, twelve for a double among three",
              llm.response_timeout(
                  "ops.gear_train(teeth='20,30,15', module_mm=2.0)") == 162.0
              and llm.response_timeout(
                  "ops.gear_train(teeth='15,40/15,40', module_mm=2.0)")
              == 186.0,
              llm.response_timeout("ops.gear_train(teeth='20,30,15', "
                                   "module_mm=2.0)"))
        check("assembling gears waits by the gears it names",
              llm.response_timeout(
                  "ops.assemble_gears(frame_body='Plate', gears='A,B,C', "
                  "fixed_bodies=None)") == 138.0)
        check("and any other kernel call still waits exactly 90",
              llm.response_timeout("ops.shell_body(body_name='M', wall_mm=3, "
                                   "open_face='top')") == 90.0)
        check("a kernel timeout is a PipelineError that names the kernel",
              "waiting for the CAD kernel" in said and "Fusion" not in said, said)
        fake.error = kernel_client.KernelError(kernel_client.install_hint())
        try:
            llm.ensure_fusion_ready()
            said = ""
        except llm.PipelineError as exc:
            said = str(exc)
        check("a missing kernel is a PipelineError that says what to set",
              "AI_CAD_KERNEL" in said, said)
        fake.error = None

    before = len(fake.requests)
    try:
        llm.send_request_to_fusion("get_state", timeout=0)
    except llm.PipelineError:
        pass
    check("on Fusion nothing is sent to the kernel",
          len(fake.requests) == before)
finally:
    kernel_client.shared = real

# ═════════════════════════════════════════════════════════════════════════════
section("The pipeline's own call sites")

geometry = agents.AGENTS["geometryAgent"]
materials = agents.AGENTS["scriptBuilderAgent"]
check("on Fusion the builders get the Fusion sheet",
      pipeline._instructions("geometryAgent") is geometry.INSTRUCTIONS
      and pipeline._instructions("scriptBuilderAgent") is materials.INSTRUCTIONS)
with on_kernel():
    check("on the kernel the geometry builder gets the kernel sheet",
          pipeline._instructions("geometryAgent") is geometry.KERNEL_INSTRUCTIONS)
    check("and so does the materials builder",
          pipeline._instructions("scriptBuilderAgent") is materials.KERNEL_INSTRUCTIONS)
    planning = agents.AGENTS["materialsPlanningAgent"]
    check("the materials planner picks from the kernel's materials",
          pipeline._instructions("materialsPlanningAgent")
          is planning.KERNEL_INSTRUCTIONS
          and "stainless steel" in planning.KERNEL_INSTRUCTIONS
          and "Fusion" not in planning.KERNEL_INSTRUCTIONS,
          planning.KERNEL_INSTRUCTIONS[-700:])
    check("and on Fusion it picks from Fusion's own library names, not the kernel's",
          "Fusion's own\nlibrary names" in planning.INSTRUCTIONS
          and "ABS Plastic" in planning.INSTRUCTIONS
          and "stainless steel" not in planning.INSTRUCTIONS)
    check("an agent with no kernel sheet keeps its own",
          pipeline._instructions("designPlannerAgent")
          is agents.AGENTS["designPlannerAgent"].INSTRUCTIONS)
    ctx = pipeline.PipelineContext(brief="a mug")
    ctx.plan = {"steps": ["1. [revolve_profile] body", "2. [shell_body] it"],
                "parameters": [], "design_intent": {}}
    prompt = pipeline._builder_instructions("geometryAgent", ctx)
    check("the catalog is spliced into the kernel sheet",
          fusion_actions.CATALOG_MARK not in prompt
          and "[revolve_profile]" in prompt and "wall_mm" in prompt)
    check("the kernel sheet teaches no Fusion API",
          "adsk" not in prompt and "val_mm" not in prompt
          and "xYConstructionPlane" not in prompt)
    # The builder builds with catalog actions only, so its kernel sheet is
    # the action protocol plus the catalog, not a script cheatsheet.
    check("it is the action protocol and the catalog, not a script sheet",
          len(prompt) < 22000 and "run_script" not in prompt, len(prompt))
    check("every name it tells a script it can use is one the kernel injects",
          all(name in llm.KERNEL_SCRIPT_GLOBALS for name in (
              "body", "set_body", "add_body", "remove_body", "rename_body",
              "body_names", "bbox", "genus", "V", "ops", "face_xy", "face_xz",
              "round_loop", "cap_face", "flat_faces", "pick_edges",
              "one_solid", "Part", "math", "App")))
    for agent, module in (("geometryAgent", geometry),
                          ("scriptBuilderAgent", materials)):
        allowed = set(pipeline.AGENT_TOOL_SPECS[agent])
        named = {word for word in allowed
                 if f'"tool": "{word}"' in module.KERNEL_INSTRUCTIONS}
        check(f"{agent}: every tool the kernel sheet shows is one it may call",
              all(f'"tool": "{tool}"' not in module.KERNEL_INSTRUCTIONS
                  or tool in allowed
                  for tool in ("run_script", "run_action", "run_actions",
                               "get_state", "lookup_api", "done", "pause",
                               "unknown_action", "plan", "verdict")), named)
        builds_with = "run_action" if agent == "geometryAgent" else "run_script"
        check(f"{agent}: and it shows {builds_with}, done and pause",
              {builds_with, "done", "pause"} <= named, named)
    check("the kernel sheet's example script passes the kernel preflight",
          llm.check_script("add_body('Peg', Part.makeCylinder(4, 20))") is None)

    sent = []
    real_run, real_send = pipeline.run_script_in_fusion, llm.send_request_to_fusion
    pipeline.run_script_in_fusion = lambda script: sent.append(script) or {
        "status": "success", "stdout": "MISSING:", "state": {}}
    llm.send_request_to_fusion = lambda kind, *a, **k: sent.append(kind) or {
        "status": "success", "state": {"bodies": [], "timeline": [],
                                       "parameters": []}}
    real_state = pipeline.get_fusion_state
    pipeline.get_fusion_state = lambda *a, **k: {
        "state": {"bodies": [], "timeline": [], "parameters": []}}
    try:
        pipeline.check_addin_current()
        check("the add-in probe is not sent: the kernel has no second copy",
              sent == [], sent)
        ctx = pipeline.PipelineContext(brief="a mug")
        ctx.state = {"bodies": [], "timeline": [], "parameters": []}
        note = pipeline.start_in_clean_document(ctx)
        check("an empty design is left alone, and nothing is sent",
              note == "" and sent == [], (note, sent))
        ctx.state = {"bodies": [{"name": "Old"}], "timeline": [{"name": "E"}],
                     "parameters": []}
        note = pipeline.start_in_clean_document(ctx)
        check("a design that holds something gets a NEW one, by one request",
              sent == ["new_document"], sent)
        check("and the user is told what the old one held",
              "Started a new design" in note and "1 body" in note
              and "Fusion" not in note, note)
        check("the context is re-read afterwards", ctx.state["bodies"] == [])

        # "Make it 20 mm taller" on a design that has a `height`. On Fusion
        # that is one parameter assignment. Here a parameter drives nothing.
        built = {"bodies": [{"name": "Mug", "volume_cm3": 90.0}],
                 "timeline": [{"name": "Revolve1"}],
                 "parameters": [{"name": "height", "value_mm": 95.0,
                                 "expression": "95 mm"}]}
        pipeline.get_fusion_state = lambda *a, **k: {"state": built}
        heard, real_sink = [], pipeline._event_sink
        pipeline.set_event_sink(heard.append)
        sent.clear()
        try:
            answer = pipeline.try_parametric_edit("make it 20 mm taller")
        finally:
            pipeline.set_event_sink(real_sink)
        kinds = [e.get("kind") for e in heard]
        check("a one-parameter edit is handed to the full pipeline on the "
              "kernel", answer is None, answer)
        check("...without announcing a run of its own, and without sending "
              "Fusion's script to the kernel",
              "pipeline_start" not in kinds and sent == [], (kinds, sent))
        check("...and the user is told the part is being rebuilt, with the "
              "value that was understood",
              any("being rebuilt with height = 115 mm" in str(e.get("text"))
                  for e in heard), heard)
    finally:
        pipeline.run_script_in_fusion = real_run
        llm.send_request_to_fusion = real_send
        pipeline.get_fusion_state = real_state

# ═════════════════════════════════════════════════════════════════════════════
section("The state text shows what a body is made of")

text = llm.format_state_for_prompt({"bodies": [{
    "name": "Mug", "volume_cm3": 90.2, "is_solid": True, "face_count": 5,
    "edge_count": 6, "material": "PETG", "mass_g": 114.57,
    "bounding_box_mm": {"min": [-42, -42, 0], "max": [42, 42, 95]}}]})
check("a material the kernel reported is printed with its mass",
      "material PETG (114.57 g)" in text, text)
text = llm.format_state_for_prompt({"bodies": [{
    "name": "Mug", "volume_cm3": 90.2, "is_solid": True, "face_count": 5,
    "edge_count": 6,
    "bounding_box_mm": {"min": [-42, -42, 0], "max": [42, 42, 95]}}]})
check("a body with none says nothing about material: Fusion's state is unchanged",
      "material" not in text, text)

# ═════════════════════════════════════════════════════════════════════════════
section("Choosing the CAD: one switch, asked by the app and by the terminal")

import tui  # noqa: E402

os.environ.pop("AI_CAD_BACKEND", None)
REAL_FIND = kernel_client.find_kernel
kernel_client.find_kernel = lambda: "/somewhere/freecadcmd"

for word in ("athena", "kernel", "native", "Athena ", "KERNEL"):
    check(f"{word!r} names Athena's own CAD", backend.resolve(word) == backend.KERNEL)
for word in ("fusion", "Fusion", "autodesk"):
    check(f"{word!r} names Fusion", backend.resolve(word) == backend.FUSION)
for word in ("", None, "plasticine", "kern", "fusion kernel"):
    check(f"{word!r} names neither", backend.resolve(word) is None)
check("the first word for each is one it answers to itself",
      all(backend.resolve(words[0]) == which for which, words in backend.WORDS.items()))
check("every CAD that can be chosen has a title",
      set(backend.TITLES) == set(backend.WORDS) == {backend.KERNEL, backend.FUSION})

choice = backend.choose("athena")
check("choosing Athena's own CAD switches to it",
      choice.ok and choice.changed and choice.backend == backend.KERNEL
      and backend.is_kernel(), choice)
again = backend.choose("kernel")
check("choosing the CAD already in use is neither a refusal nor a switch",
      again.ok and not again.changed and again.backend == backend.KERNEL
      and "Already" in again.message, again)
busy = backend.choose("fusion", running=True)
check("under a run the switch is refused and nothing moves",
      not busy.ok and busy.backend == backend.KERNEL and backend.is_kernel()
      and "Stop the run" in busy.message, busy)
unknown = backend.choose("plasticine")
check("a CAD it has never heard of is refused, and the answer names both real ones",
      not unknown.ok and backend.is_kernel() and "Unknown CAD" in unknown.message
      and "athena" in unknown.message and "fusion" in unknown.message, unknown)
back = backend.choose("fusion")
check("choosing Fusion switches back",
      back.ok and back.changed and backend.name() == backend.FUSION, back)

kernel_client.find_kernel = lambda: None
missing = backend.choose("athena")
check("Athena's own CAD is refused on a machine that has none, with where to put one",
      not missing.ok and missing.backend == backend.FUSION
      and backend.name() == backend.FUSION
      and missing.message == kernel_client.install_hint(), missing)
check("  and Fusion is still offered there: it is never probed",
      backend.choose("fusion").ok)
rows = backend.choices()
check("with no kernel the picker still lists Athena's own CAD, marked as not here",
      [r["id"] for r in rows] == [backend.KERNEL, backend.FUSION]
      and rows[0]["available"] is False, rows)
check("  and Fusion is offered as available all the same",
      rows[1]["available"] is True, rows)
kernel_client.find_kernel = lambda: "/somewhere/freecadcmd"
rows = backend.choices()
check("with a kernel both rows are available, under the titles a menu shows",
      [r["available"] for r in rows] == [True, True]
      and [r["title"] for r in rows] == [backend.title(backend.KERNEL),
                                         backend.title(backend.FUSION)], rows)


def said(renderable) -> str:
    return renderable.plain


check("/cad is offered in the terminal", "/cad" in tui.COMMANDS, list(tui.COMMANDS))
check("  and its blurb names both words to type",
      "/cad athena" in tui.COMMANDS["/cad"] and "/cad fusion" in tui.COMMANDS["/cad"],
      tui.COMMANDS["/cad"])
asked = said(tui.run_cad("", running=False))
check("bare /cad says which CAD is in use and changes nothing",
      "Autodesk Fusion" in asked.splitlines()[0] and backend.name() == backend.FUSION,
      asked)
check("  and how to get the other one", "/cad athena" in asked, asked)
moved = said(tui.run_cad(" athena", running=False))
check("/cad athena switches, and says nothing else has to be open",
      backend.is_kernel() and "now building in Athena's own CAD" in moved
      and "nothing else has to be open" in moved, moved)
asked = said(tui.run_cad("", running=False))
check("bare /cad then names Athena's own CAD and offers Fusion",
      "Athena's own CAD" in asked.splitlines()[0] and "/cad fusion" in asked, asked)
held = said(tui.run_cad("fusion", running=True))
check("/cad is refused mid-run, saying what is still in use",
      backend.is_kernel() and "not switched" in held and "Stop the run" in held
      and "still building in Athena's own CAD" in held, held)
check("/cad with a word it does not know is refused the same way",
      "not switched" in said(tui.run_cad("plasticine", running=False))
      and backend.is_kernel())
moved = said(tui.run_cad("fusion", running=False))
check("/cad fusion switches back, and says what has to be open",
      backend.name() == backend.FUSION and "now building in Autodesk Fusion" in moved
      and "Athena Action Runner" in moved, moved)
check("/cad fusion again says so rather than reporting a switch",
      "already building in Autodesk Fusion" in said(tui.run_cad("fusion", running=False)))

# The call sites. Every check above passes with `/cad` wired to nothing, so
# both front ends are driven: the plain loop here, the bridge in
# test_gui_bridge, and the full-screen shell's dispatch by source below.
import io  # noqa: E402

from rich.console import Console  # noqa: E402


class _Idle:
    running = False


_real_console = tui.console
tui.console = Console(file=io.StringIO(), width=80, force_terminal=False, no_color=True)
try:
    keep_going = tui.run_command("/cad athena", _Idle())
    printed = tui.console.file.getvalue()
finally:
    tui.console = _real_console
check("typed at the plain prompt, /cad athena switches the CAD",
      keep_going is not False and backend.is_kernel()
      and "now building in Athena's own CAD" in printed, printed)
import inspect  # noqa: E402

check("the full-screen shell dispatches /cad to the same function",
      'name == "/cad"' in inspect.getsource(tui.Shell._command)
      and "run_cad(" in inspect.getsource(tui.Shell._command))

banner = tui._banner_renderable(80).plain
check("the banner says which CAD builds the part",
      "builds in Athena's own CAD" in banner, banner[-200:])
os.environ.pop("AI_CAD_BACKEND", None)
check("  read fresh, so it follows a switch",
      "builds in Autodesk Fusion" in tui._banner_renderable(80).plain)
check("  and dropped where it does not fit, like the line above it",
      "builds in" not in tui._banner_renderable(24).plain)

# ═════════════════════════════════════════════════════════════════════════════
section("Measurements: asked of the kernel, refused on Fusion (MAX-43)")

fake = FakeKernel(reply={"status": "success", "stdout": "", "error": None,
                         "state": {}, "render_updated": False,
                         "measurement": {"min_mm": 2.0, "summary": "ok"}})
real = with_fake(fake)
try:
    with on_kernel():
        got = llm.measure("wall_thickness", body="Case", min_mm=1.5)
    kind, wait, _, fields = fake.requests[-1]
    check("llm.measure sends ONE `measure` request naming the query and its arguments",
          kind == "measure" and fields["query"] == "wall_thickness"
          and fields["args"] == {"body": "Case", "min_mm": 1.5}, fake.requests[-1])
    check("  ...and returns the kernel's measurement, not the whole reply",
          got == {"min_mm": 2.0, "summary": "ok"}, got)
    check("  ...with a wait that suits a measurement, not the default",
          wait == llm.MEASURE_TIMEOUT_SECONDS, wait)
    fake.requests.clear()
    try:
        llm.measure("distance", a="A", b="B")
        said = ""
    except llm.PipelineError as exc:
        said = str(exc)
    check("on Fusion it refuses, says what to switch to, and sends nothing",
          "needs Athena's own CAD" in said and fake.requests == [], said)
    fake.reply = {"status": "failure", "stdout": "", "state": {},
                  "error": "Traceback...\nKernelError: no body named 'Nope'",
                  "render_updated": False}
    with on_kernel():
        try:
            llm.measure("wall_thickness", body="Nope")
            said = ""
        except llm.PipelineError as exc:
            said = str(exc)
    check("a refusal from the kernel arrives as its last sentence, without the class name",
          said == "no body named 'Nope'", said)
finally:
    kernel_client.shared = real

kernel_client.find_kernel = REAL_FIND
os.environ.pop("AI_CAD_BACKEND", None)

if SAVED is not None:
    os.environ["AI_CAD_BACKEND"] = SAVED

raise SystemExit(report(min_checks=150))
