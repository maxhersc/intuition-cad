"""Does the parametric fast path resolve the right parameter, and refuse everything else?

`revise.plan_edit` is the only thing in this system that changes a part
without rebuilding it, and it decides on string matching rather than on a
model. That makes it fast — the whole point — and it also makes it the one
place where a misread silently rewrites a dimension of the user's part with
no review stage downstream to catch it. Every other check in this suite runs
BEFORE Fusion or AFTER a build; this one runs instead of both.

So the balance of this module is deliberate and matches `test_design_checks`:
the resolution cases prove it finds the right parameter, and the larger half
proves it REFUSES — a new design, a topology change, an unrecognised feature,
an ambiguous name, a derived expression, a unit it does not speak. A false
positive here is the failure that matters, because the fallback it declines to
take costs an hour and a wrong answer costs the part.

Four of the cases below are regressions from writing the module, each of which
resolved to a confidently wrong parameter before it was fixed:

  * "make the handle 5 mm taller" resolved to `height` (the mug's body)
    rather than `handle_height`, because the compound name never appears
    verbatim in the request and the plain name won the tie-break;
  * "set handle_height to 70 mm" — a request naming its parameter outright,
    the least ambiguous input there is — was REFUSED as ambiguous, because
    `height` is a substring of `handle_height` and both matched;
  * "make the base 3 mm thicker" resolved to `wall`, silently editing a
    different feature, because the one word saying WHICH feature was meant
    was never consulted;
  * "make a mug 100 mm tall" resolved against the OPEN mug's `height`, so a
    request for a new part would have resized the existing one and reported
    success.
"""

from _harness import check, report, section

import revise
from revise import Edit, Refusal, edit_script, looks_like_edit, moved, plan_edit

#: A mug as the builders actually leave one: a plain body dimension, a compound
#: one that shares its keyword, a derived expression, and a short name.
PARAMS = [
    {"name": "body_dia", "expression": "85 mm", "value_mm": 85.0},
    {"name": "height", "expression": "95 mm", "value_mm": 95.0},
    {"name": "wall", "expression": "3.5 mm", "value_mm": 3.5},
    {"name": "handle_height", "expression": "60 mm", "value_mm": 60.0},
    {"name": "rimThickness", "expression": "wall * 2", "value_mm": 7.0},
]

PART_NAMES = ("coffee mug", "MugBody")


def resolved(request, params=None, part_names=PART_NAMES):
    return plan_edit(request, PARAMS if params is None else params,
                     part_names=part_names)


# ══════════════════════════════════════════════════════════════════════════
section("resolves the edit the user meant")

for request, name, new in [
    ("make it 20 mm taller",          "height",        "115 mm"),
    ("make it 20mm taller",           "height",        "115 mm"),
    ("make it 10 mm shorter",         "height",        "85 mm"),
    ("make it 2 cm taller",           "height",        "115 mm"),
    ("make it 120 mm tall",           "height",        "120 mm"),
    ("make it 20 mm wider",           "body_dia",      "105 mm"),
    ("make the wall 1 mm thicker",    "wall",          "4.5 mm"),
    ("set the wall to 4 mm",          "wall",          "4 mm"),
    ("make the handle 5 mm taller",   "handle_height", "65 mm"),
    ("set handle_height to 70 mm",    "handle_height", "70 mm"),
    ("make the mug 20 mm taller",     "height",        "115 mm"),
    ("make the whole thing 5mm shorter", "height",     "90 mm"),
]:
    got = resolved(request)
    check(f"{request!r} -> {name} = {new}",
          isinstance(got, Edit) and got.name == name and got.new == new,
          f"got {got}")

# The two tie-breaks, stated as the property rather than as one example: a
# qualifier the user says out loud beats the plainest name, and a name that
# CONTAINS another is more of the request than the one it contains.
#
# Each goes through `named()` rather than reading `.name` off the result. A
# mutation that turns one of these into a Refusal would otherwise raise
# AttributeError, and a test module that RAISES aborts every check below it
# instead of failing one — the trap CLAUDE.md records for test_contracts'
# two-candidate check, confirmed again here while mutating the qualifier tier.
def named(request, params=None):
    got = resolved(request, params)
    return got.name if isinstance(got, Edit) else f"<refused: {got.reason}>"


check("a named qualifier beats the plain keyword match",
      named("make the handle 5 mm taller") == "handle_height")
check("with no qualifier said, the plain name wins",
      named("make it 5 mm taller") == "height")
check("naming a parameter outright is never ambiguous",
      isinstance(resolved("set handle_height to 70 mm"), Edit))

# Units. cm is converted rather than refused; a bare number is millimetres,
# which is what this system is end to end.
check("cm is converted to mm", resolved("make it 1 cm taller").new == "105 mm")
check("a bare number is read as mm", resolved("set the wall to 5").new == "5 mm")

# The old expression is carried verbatim, because it is shown to the user as
# what the value WAS and a reformatted one would not match what they saw.
check("the old expression is carried verbatim",
      resolved("make it 20 mm taller").old == "95 mm")


# ══════════════════════════════════════════════════════════════════════════
section("refuses a request for a NEW part (the dangerous direction)")

# The whole failure: these carry a measurement and a dimension word and would
# resolve perfectly well against the open mug. Resolving them would resize the
# part the user already had instead of designing the one they asked for.
for request in [
    "make a mug 100 mm tall",
    "design a cube 20 mm on each side",
    "create a vase 200 mm tall",
    "design a coffee mug 95 mm tall with a handle",
    "generate a bracket 40 mm wide",
    "start a new part 50 mm tall",
]:
    got = resolved(request)
    check(f"new part: {request!r} refused", isinstance(got, Refusal),
          f"got {got}")

check("a hedge is not a new object",
      isinstance(resolved("make the wall a bit thicker by 1 mm"), Edit))

# ONLY the verb guard can catch these. Every case above names its new object
# with an indefinite article, so the article guard refuses them first and the
# verb check was VACUOUS — removing it outright left all 104 assertions
# passing. These say "the mug", so the article guard cannot see them, and
# without the verb they resolve against the open part's `height`.
for request in [
    "design the mug 20 mm taller",
    "redo the mug 20 mm taller",
    "start over with the height at 120 mm",
]:
    check(f"new-design verb alone refuses: {request!r}",
          isinstance(resolved(request), Refusal), f"got {resolved(request)}")


# ══════════════════════════════════════════════════════════════════════════
section("refuses everything it cannot resolve to exactly one parameter")

for request, because in [
    ("add a handle",                     "topology"),
    ("remove the handle",                "topology"),
    ("get rid of the fillet, 2 mm",      "topology"),
    ("make it 20 mm taller and add a spout", "topology in a compound request"),
    ("make it bigger",                   "scale"),
    ("make it twice as tall",            "scale"),
    ("make it 10% taller",               "percentage"),
    ("make it taller",                   "no measurement"),
    ("make it 20 mm taller and 5 mm wider", "two measurements"),
    ("make it 3 inches taller",          "unit not handled"),
    ("make the base 3 mm thicker",       "unrecognised feature"),
    ("make the spout 2 mm longer",       "unrecognised feature"),
    ("make the rim 1 mm thicker",        "derived expression"),
    ("make it 5 mm deeper",              "no parameter matches"),
    ("what did you just build?",         "not an edit at all"),
    ("make it 200 mm shorter",           "would go negative"),
]:
    got = resolved(request)
    check(f"refused ({because}): {request!r}", isinstance(got, Refusal),
          f"got {got}")

# ONLY the topology guard can catch these. As with the verb check above, every
# topology case in the list is ALSO caught by the indefinite-article guard
# ("a handle", "a spout") or by having no measurement at all — so removing the
# topology refusal outright left all 104 assertions passing. These carry a
# measurement and name an existing feature, so without it they resolve.
for request in [
    "cut the height by 20 mm",
    "remove the handle and make it 20 mm taller",
    "delete the wall, 4 mm",
]:
    check(f"topology word alone refuses: {request!r}",
          isinstance(resolved(request), Refusal), f"got {resolved(request)}")

# Same shadowing, three more guards. Each of these was VACUOUS until the case
# beside it was added — the guard was removed outright and every assertion
# still passed, because some earlier refusal happened to catch every example.
#
#   scale words: "make it bigger" and "twice as tall" carry no measurement, so
#   the measurement check refused them first. These name a parameter outright
#   and carry one, so without the scale guard they resolve.
for request in ["double the wall to 7 mm", "halve the height to 47 mm"]:
    check(f"scale word alone refuses: {request!r}",
          isinstance(resolved(request), Refusal), f"got {resolved(request)}")

#   two measurements: "20 mm taller and 5 mm wider" names two dimensions, so
#   the multi-comparative check refused it first. Here the second measurement
#   is context and comes FIRST, so without the guard the edit is computed from
#   85 rather than 1 — a 3.5 mm wall becomes 88.5 mm.
check("two measurements alone refuse",
      isinstance(resolved("on the 85 mm body make the wall 1 mm thicker"),
                 Refusal),
      f"got {resolved('on the 85 mm body make the wall 1 mm thicker')}")

#   unknown unit: without the refusal, `3 inches` is read as 3 mm and the part
#   is silently changed by a fortieth of what was asked for.
for request in ["make it 3 inches taller", "make it 1 in taller"]:
    check(f"unhandled unit alone refuses: {request!r}",
          isinstance(resolved(request), Refusal), f"got {resolved(request)}")

# A refusal always says why. This is design_checks' D0 rule applied to the fast
# path — a check that could not run is reported, never silently passed — and it
# is the only way the vocabulary gets widened against the record.
for request in ["make it bigger", "add a handle", "make the base 3 mm thicker"]:
    got = resolved(request)
    check(f"the refusal of {request!r} carries a reason",
          isinstance(got, Refusal) and len(got.reason) > 20)

check("a Refusal is falsy so callers can branch on it",
      not resolved("make it bigger"))
check("an Edit is truthy", bool(resolved("make it 20 mm taller")))

# Ambiguity with no tie-break available must refuse rather than pick.
TWO_DIAS = [
    {"name": "rim_dia", "expression": "85 mm", "value_mm": 85.0},
    {"name": "foot_dia", "expression": "72 mm", "value_mm": 72.0},
]
def why(request, params=None):
    """The refusal reason, or a marker — never an AttributeError.

    Same discipline as `named()` above and for the same reason: a mutation
    that turns a Refusal into an Edit must FAIL this module, not abort it.
    Both crashes were observed while mutating.
    """
    got = resolved(request, params)
    return got.reason if isinstance(got, Refusal) else f"<resolved: {got.name}>"


check("two equally-good candidates refuse",
      isinstance(resolved("make it 5 mm wider", TWO_DIAS), Refusal))
check("...and name both in the reason",
      "rim_dia" in why("make it 5 mm wider", TWO_DIAS)
      and "foot_dia" in why("make it 5 mm wider", TWO_DIAS))
check("naming one of them resolves it",
      named("make the foot 5 mm wider", TWO_DIAS) == "foot_dia")

# A one- or two-letter parameter name matches almost any sentence as a
# substring, so it is only ever matched as a whole word. Without that floor a
# design carrying a fillet radius `r` resolves "make it 20 mm taller" onto `r`
# — because "talle_r_" contains one — and turns a 2 mm fillet into a 22 mm
# one while reporting success. `_MIN_SUBSTRING_NAME` is the only thing
# stopping it, and every other case here has names long enough not to notice.
SHORT_NAMES = [
    {"name": "r", "expression": "2 mm", "value_mm": 2.0},
    {"name": "height", "expression": "95 mm", "value_mm": 95.0},
    {"name": "wall", "expression": "3 mm", "value_mm": 3.0},
]
check("a short name does not match as a substring",
      named("make it 20 mm taller", SHORT_NAMES) == "height",
      f"got {resolved('make it 20 mm taller', SHORT_NAMES)}")
check("...and does not make an unrelated request ambiguous",
      named("make the wall 1 mm thicker", SHORT_NAMES) == "wall",
      f"got {resolved('make the wall 1 mm thicker', SHORT_NAMES)}")

# `part_names` is what lets "the mug" mean the whole object rather than a
# feature no parameter defines. Without it the commonest phrasing of the
# commonest edit refuses — and the check was VACUOUS until the loose substring
# match below was fixed, because the one-character unit word "m" made every
# word containing an m "known" and rescued "mug" by accident.
check("part_names is what makes 'the mug' resolvable",
      named("make the mug 20 mm taller") == "height")
check("...and without it the same request refuses",
      isinstance(resolved("make the mug 20 mm taller", part_names=()), Refusal),
      f"got {resolved('make the mug 20 mm taller', part_names=())}")

# `_stray_qualifier` is driven directly for the unit case, because `plan_edit`
# runs its measurement checks FIRST and every phrasing that puts a determiner
# in front of a unit ("the 85 mm body") carries two measurements, so the
# ordering makes it unreachable end to end. That is a fact about the order,
# not a reason to leave the helper unguarded — reorder those checks and this
# is live again.
check("a unit word is never a stray qualifier",
      revise._stray_qualifier("on the 85 mm body", PARAMS, PART_NAMES) is None)
check("...but a real unknown feature still is",
      revise._stray_qualifier("the spout", PARAMS, PART_NAMES) == "spout")
# The loose-substring hole, stated on its own: a one-character known token
# must not make an unrelated word known.
check("a one-character token does not launder an unknown word",
      revise._stray_qualifier("the mount", PARAMS, ()) == "mount")

check("a design with no parameters refuses",
      isinstance(plan_edit("make it 20 mm taller", []), Refusal))
check("an empty request refuses",
      isinstance(plan_edit("", PARAMS), Refusal))


# ══════════════════════════════════════════════════════════════════════════
section("malformed parameter tables degrade instead of raising")

# The state comes off the bridge, and this project's record is full of fields
# arriving in a shape nothing expected. A degradation test has to assert what
# still WORKS, not merely that nothing raised — that exact weakness let a
# whole-file bug through in design_checks (CLAUDE.md).
for bad in [
    [None, "wall", 42],
    [{"name": ""}],
    [{"expression": "5 mm"}],
    [{"name": "height"}],                                    # no value at all
    [{"name": "height", "expression": None, "value_mm": None}],
]:
    got = plan_edit("make it 20 mm taller", bad)
    check(f"survives {str(bad)[:40]!r}", isinstance(got, (Edit, Refusal)),
          f"got {type(got).__name__}")

# ...and still resolves a good parameter sitting beside the junk.
mixed = [None, "wall", {"name": "height", "expression": "95 mm", "value_mm": 95.0}]
got = plan_edit("make it 20 mm taller", mixed)
check("a good parameter beside junk still resolves",
      isinstance(got, Edit) and got.name == "height" and got.new == "115 mm",
      f"got {got}")

# A relative change needs a current value; an absolute one does not.
no_value = [{"name": "height", "expression": "95 mm"}]
check("relative change with no readable value refuses",
      isinstance(plan_edit("make it 20 mm taller", no_value), Refusal))
check("absolute change with no readable value still works",
      isinstance(plan_edit("set height to 120 mm", no_value), Edit))


# ══════════════════════════════════════════════════════════════════════════
section("looks_like_edit gates the noise, not the behaviour")

# It decides only whether a REFUSAL is worth a line on screen. Saying "no
# measurement in the request" after "design a coffee mug" is noise on every
# ordinary run; saying it after "make the base 3 mm thicker" is the only way
# the user learns the shape of the tool.
for request in ["make it 20 mm taller", "make the base 3 mm thicker",
                "make it bigger by 10 mm", "set the wall to 4 mm"]:
    check(f"worth reporting: {request!r}", looks_like_edit(request))

for request in ["design a coffee mug", "hello", "what did you build?",
                "a slim vase for single stems", ""]:
    check(f"stays quiet: {request!r}", not looks_like_edit(request))


# ══════════════════════════════════════════════════════════════════════════
section("the script the edit becomes")

edit = resolved("make it 20 mm taller")
script = edit_script(edit)
check("the script names the parameter", "'height'" in script)
check("the script sets the new expression", "'115 mm'" in script)
# expression, not value: an expression is what Fusion stores and what the state
# exports, and assigning .value silently drops the unit.
check("the script assigns .expression", "p.expression =" in script)
check("the script does not assign .value",
      "p.value =" not in script and "p.value=" not in script)
# It must raise rather than pass silently when the parameter is gone, or a
# missing parameter reads exactly like a successful edit.
check("the script raises when the parameter is missing", "raise" in script)

# It has to survive the same preflight every generated script does — a script
# nobody reviews is the one that most needs the check.
import llm                                                     # noqa: E402
check("the edit script passes check_script", llm.check_script(script) is None,
      str(llm.check_script(script)))
# ...which is only meaningful if the names it uses are ones the add-in injects.
check("`design` is an injected global", "design" in llm.FUSION_SCRIPT_GLOBALS)

# A quote in a parameter name would break out of the literal. Fusion allows a
# limited character set, but the script is built by formatting and repr is what
# makes that safe rather than the assumption that it never happens.
weird = Edit(name="it's", old="1 mm", new="2 mm", why="")
check("names are repr'd, not interpolated raw",
      '"it\'s"' in edit_script(weird) or "\\'" in edit_script(weird))


# ══════════════════════════════════════════════════════════════════════════
section("moved(): did the geometry actually change?")

def state(*volumes):
    return {"bodies": [{"volume_cm3": v} for v in volumes]}

check("a volume change is progress", moved(state(100.0), state(120.0)) is True)
check("an identical volume is not", moved(state(100.0), state(100.0)) is False)
check("summed across bodies", moved(state(50.0, 50.0), state(50.0, 60.0)) is True)

# None, never False, when it cannot be told. "Nothing measured this" must never
# be reported as "nothing happened" — the degradation rule _no_progress_scripts
# follows, and the reason a guard meant to warn cannot stop a good edit.
for before, after, why in [
    (None, state(100.0), "no before state"),
    (state(100.0), None, "no after state"),
    ({"bodies": []}, state(100.0), "no bodies before"),
    (state(100.0), {"bodies": [{"volume_cm3": "big"}]}, "unreadable volume"),
    (state(100.0), {"bodies": [{}]}, "volume absent"),
]:
    check(f"unmeasurable -> None ({why})", moved(before, after) is None)


# ══════════════════════════════════════════════════════════════════════════
section("the vocabulary tables agree with themselves")

# Every comparative must name at least one keyword, or it can never resolve and
# is dead vocabulary that silently refuses.
for word, (keywords, sign) in revise.COMPARATIVES.items():
    check(f"{word!r} has keywords and a direction",
          bool(keywords) and sign in (-1, 1))
for word, keywords in revise.ADJECTIVES.items():
    check(f"{word!r} has keywords", bool(keywords))

# A word cannot be both a comparative and a scale word, or the refusal order
# decides the meaning and the tables have stopped being readable.
check("comparatives and scale words do not overlap",
      not (set(revise.COMPARATIVES) & revise.SCALE_WORDS))
check("adjectives and scale words do not overlap",
      not (set(revise.ADJECTIVES) & revise.SCALE_WORDS))
check("topology words and dimension words do not overlap",
      not (revise.TOPOLOGY_WORDS
           & (set(revise.COMPARATIVES) | set(revise.ADJECTIVES))))

# ══════════════════════════════════════════════════════════════════════════
section("the fast path is actually WIRED IN (drives the real handle_input)")

# Everything above tests `revise.py` in isolation, and all of it passes with
# the call site deleted — the exact miss CLAUDE.md records twice, for the
# settled-row chip at `_settle` and for `format_history` at `run_builder`. So
# this drives the REAL `pipeline.handle_input` with only the Fusion boundary
# faked, and asserts on what actually happened: no agent call, one script, and
# the script being the edit.
import pipeline                                                # noqa: E402

STATE = {
    "design_name": "Mug",
    "bodies": [{"name": "MugBody", "volume_cm3": 120.0, "is_solid": True,
                "bounding_box_mm": {"min": [0, 0, 0], "max": [85, 85, 95]}}],
    "parameters": [
        {"name": "height", "expression": "95 mm", "value_mm": 95.0},
        {"name": "wall", "expression": "3.5 mm", "value_mm": 3.5},
    ],
    "timeline": [{"name": "Revolve1", "entity_type": "RevolveFeature"}],
}

calls = {"agent": 0, "scripts": [], "pipeline": 0, "state_reads": 0}


def _fake_state():
    calls["state_reads"] += 1
    return {"state": STATE, "render_updated": False}


def _fake_script(script, timeout=None):
    calls["scripts"].append(script)
    return {"status": "success", "output": "ok", "state": STATE,
            "render_updated": False}


def _fake_agent(agent_name, prompt, **k):
    """Stands in for the lead agent — the ONLY agent a fast edit
    must never reach. It answers `start_design` for anything that names a
    part, so the "a new design still reaches the pipeline" case exercises the
    real route rather than being triaged into chat by a stub that always
    said so."""
    calls["agent"] += 1
    if "design" in prompt.lower().split("USER MESSAGE")[-1]:
        return {"tool": "start_design", "brief": "a mug", "thought": ""}
    return {"tool": "chat", "message": "hi", "thought": ""}


def _fake_pipeline(brief, reference_image=None, session=None):
    calls["pipeline"] += 1
    return "built something"


pipeline.ensure_fusion_ready = lambda: None
pipeline.get_fusion_state = _fake_state
pipeline.run_script_in_fusion = _fake_script
pipeline.get_agent_decision = _fake_agent
pipeline.run_pipeline = _fake_pipeline
pipeline.set_event_sink(lambda ev: None)


_drive_n = [0]


def drive(text):
    """Run one turn through the real handle_input, recording what it did.

    An exception is RECORDED, not allowed out: a module that raises aborts
    every check below it instead of failing one, and the "no Fusion falls
    through" case is precisely a mutation that makes handle_input raise.
    """
    calls["agent"] = calls["pipeline"] = calls["state_reads"] = 0
    calls["scripts"] = []
    calls["raised"] = ""
    # A fresh session per turn. The lead reads the document before deciding
    # anything when its session already HAS a design (`sync_session`), which
    # is a deliberate read; what this module measures is the fast path's
    # trigger, so every turn starts from a conversation with no design.
    _drive_n[0] += 1
    try:
        pipeline.handle_input(text, [], session=f"revise-drive-{_drive_n[0]}")
    except Exception as exc:                                   # noqa: BLE001
        calls["raised"] = f"{type(exc).__name__}: {exc}"
    return calls


got = drive("make it 20 mm taller")
check("an edit runs exactly one script", len(got["scripts"]) == 1,
      f"{len(got['scripts'])} scripts")
check("...which is the parameter assignment",
      got["scripts"] and "p.expression = '115 mm'" in got["scripts"][0])
# The whole point: no model call, not even the lead's.
check("...with NO agent call at all, triage included", got["agent"] == 0,
      f"{got['agent']} agent calls")
check("...and without entering the full pipeline", got["pipeline"] == 0)

got = drive("design a coffee mug")
check("a new design still reaches the pipeline", got["pipeline"] == 1)
check("...and runs no edit script", not got["scripts"])
check("...after one call to the lead", got["agent"] == 1)

got = drive("hello")
check("chat runs no script", not got["scripts"])
check("...and is still triaged", got["agent"] == 1)

# THE TRIGGER'S WHOLE JOB is to keep the fast path from touching Fusion on
# input that is not an edit — it runs on every message typed. Asserting only
# that chat still reaches the lead is vacuous: `plan_edit` refuses
# "hello" anyway, so deleting the trigger outright left all 137 assertions
# passing. What changes is whether the bridge was read at all.
for text in ["hello", "design a coffee mug", "what did you just build?"]:
    got = drive(text)
    check(f"no Fusion read for {text!r}", got["state_reads"] == 0,
          f"{got['state_reads']} reads")
check("...but an edit does read it", drive("make it 20 mm taller")["state_reads"])

# The fast path must not fire on an empty document — there is nothing built to
# edit, and resizing a leftover from a previous session is not what was asked.
_saved_bodies = STATE["bodies"]
STATE["bodies"] = []
got = drive("make it 20 mm taller")
check("an empty document falls through to the pipeline",
      not got["scripts"] and got["pipeline"] == 1)
STATE["bodies"] = _saved_bodies

# An enhancement, never a dependency. A machine with no add-in running is a
# working configuration for chat, and for this whole suite — calling
# ensure_fusion_ready before the trigger made every message raise, which
# test_image_attach caught.
def _no_fusion():
    raise pipeline.PipelineError("no add-in")


pipeline.ensure_fusion_ready = _no_fusion
got = drive("make it 20 mm taller")
check("no Fusion falls through instead of raising",
      not got["scripts"] and got["pipeline"] == 1 and not got["raised"],
      got["raised"] or "")
pipeline.ensure_fusion_ready = lambda: None

# The kill switch.
pipeline.FAST_EDIT = False
got = drive("make it 20 mm taller")
check("AI_CAD_FAST_EDIT=0 disables the whole path",
      not got["scripts"] and got["pipeline"] == 1)
pipeline.FAST_EDIT = True

# A Fusion failure must not swallow the request: the user asked for a change
# and has to get one, so the full pipeline runs.
pipeline.run_script_in_fusion = lambda s, timeout=None: {
    "status": "error", "error": "boom"}
got = drive("make it 20 mm taller")
check("a failed assignment falls back to the pipeline", got["pipeline"] == 1)
pipeline.run_script_in_fusion = _fake_script

# `_part_names` reads the two sources the harness already holds. Without it
# "make the mug 20 mm taller" refuses, which is the commonest phrasing there
# is — so this pins that the pipeline actually supplies them.
check("_part_names reads the body names",
      "MugBody" in pipeline._part_names(STATE, None))
check("_part_names reads the spec's part",
      "coffee mug" in pipeline._part_names(STATE, {"part": "coffee mug"}))
# ...and is actually THREADED, which the two checks above cannot see: passing
# `part_names=()` at the call site left them both passing. "Mug" reaches this
# request only off the body name `MugBody`, so a broken hand-off refuses the
# commonest phrasing of the commonest edit and nothing else notices.
got = drive("make the mug 20 mm taller")
check("part_names reaches plan_edit from the live state",
      len(got["scripts"]) == 1, f"{got['scripts']}")

section("replay: which steps read a parameter, and what a parameters step sets")
# The kernel half of replay is driven end to end in test_kernel_pipeline. These
# are the two pure decisions inside it, each a way to replay the wrong build.
_ext = {"action": "extrude_rectangle",
        "args": {"body_name": "Box", "length_mm": 40,
                 "height_mm": "box_height + 2*wall"}}
check("a step whose size names the parameter reads it, through arithmetic",
      pipeline._reads_parameter(_ext, "box_height")
      and pipeline._reads_parameter(_ext, "wall"))
check("  ...matched the way parameter names are everywhere: case and separators",
      pipeline._reads_parameter(_ext, "Box-Height"))
check("a name in a NAME slot is not a read: the body is not a size",
      not pipeline._reads_parameter(
          {"action": "shell_body", "args": {"body_name": "box_height",
                                            "wall_mm": 2, "open_face": "top"}},
          "box_height"))
check("[user_parameters] lists every parameter and reads none of them",
      not pipeline._reads_parameter(
          {"action": "user_parameters",
           "args": {"names": "box_height", "values_mm": "20"}}, "box_height"))
check("a step that only uses numbers reads nothing",
      not pipeline._reads_parameter(
          {"action": "extrude_rectangle",
           "args": {"body_name": "B", "length_mm": 4, "width_mm": 4,
                    "height_mm": 4}}, "box_height"))
# A PARAMETERS STEP INSIDE THE REPLAYED RANGE would set the old number straight
# back, and the edit would replay the build it was meant to replace.
check("a parameters step being replayed sets the NEW value of the one edited",
      pipeline._with_value({"names": "a,box_height,c", "values_mm": "1,20,3"},
                           "box_height", 40.0)
      == {"names": ["a", "box_height", "c"], "values_mm": ["1", "40.0", "3"]})
check("  ...whichever shape its lists were written in",
      pipeline._with_value({"names": ["box_height"], "values_mm": [20]},
                           "Box_Height", 40.0)["values_mm"] == ["40.0"])
check("  ...and leaves one that does not set it alone",
      pipeline._with_value({"names": "a", "values_mm": "1"}, "box_height",
                           40.0)["values_mm"] == ["1"])

# ...and at the CALL SITE, which the two checks above pass without: a fake
# bridge records what `_replay_from` actually sends.
_sent: list[str] = []
_fake_state = {"design_name": "T", "bodies": [], "timeline": [],
               "parameters": [{"name": "box_height", "value_mm": 40.0}]}


def _fake_send(script):
    _sent.append(script)
    _fake_state["timeline"] = _fake_state["timeline"] + [{"entity_type": "F"}]
    return {"status": "success", "stdout": "", "state": dict(_fake_state),
            "render_updated": False}


_real_send = pipeline.run_script_in_fusion
pipeline.run_script_in_fusion = _fake_send
try:
    _err, _entries, _ = pipeline._replay_from(
        [{"seq": 0, "action": "user_parameters",
          "args": {"names": "box_height", "values_mm": "20"}},
         {"seq": 1, "action": "extrude_rectangle",
          "args": {"body_name": "Box", "length_mm": 10, "width_mm": 10,
                   "height_mm": "box_height"}}],
        0, {"parameters": [{"name": "box_height", "value_mm": 20}]},
        "box_height", 40.0, render_last=True)
finally:
    pipeline.run_script_in_fusion = _real_send
check("the replay ran: the set, the parameters step, the block",
      not _err and len(_sent) == 3 and len(_entries) == 2, (_err, len(_sent)))
check("  ...and the parameters step it REPLAYED set the new value, not the old",
      len(_sent) > 1 and "'40.0'" in _sent[1] and "'20'" not in _sent[1],
      _sent[1][:300] if len(_sent) > 1 else "")
check("  ...and the block read the new value off the table",
      len(_sent) > 2 and "40.0" in _sent[2], "")

# The same replay is what an amendment runs over the steps it keeps, with
# each entry's plan step moved to where the amended plan put it.
_sent.clear()
pipeline.run_script_in_fusion = _fake_send
try:
    _err, _moved, _ = pipeline._replay_entries(
        [{"seq": 4, "action": "extrude_rectangle", "plan_step": 3,
          "args": {"body_name": "Box", "length_mm": 10, "width_mm": 10,
                   "height_mm": 5}}],
        {"parameters": []}, dict(_fake_state), plan_steps={3: 4})
finally:
    pipeline.run_script_in_fusion = _real_send
check("a replayed entry takes its plan step from the amendment's map",
      not _err and len(_sent) == 1 and _moved[0]["plan_step"] == 4
      and _moved[0]["seq"] == 4, (_err, _moved))

raise SystemExit(report(min_checks=142))
