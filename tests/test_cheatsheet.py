"""The Fusion snippets the builder agents copy verbatim.

geometryAgent's instructions embed a cheatsheet, and the agent reproduces it
almost literally — so a mistake there is not a documentation bug, it is a bug
in every build that follows. One already happened: the agent produced
`adsk.core.degrees(360)` and `adsk.core.val_deg(360)` before finding plain
`val_deg`, burning three steps.

What this can prove: the code blocks are valid Python, and neither cheatsheet
contains the forms that are known to fail. What it cannot prove: that any
snippet does the right thing in Fusion. Only a live run shows that.
"""

import ast
import math
import re
import textwrap
import types

from _harness import ROOT, check, report, section

import agents
import llm
from llm import _ANGLE_TYPOS, _BARE_HELPERS

#: Minimum parseable code blocks per script-writing prompt. geometryAgent
#: carries the pipeline's Fusion cheatsheet, instructions.py the single-agent
#: loop's, and materialsAgent has one narrow job and one snippet.
#:
#: instructions.py is here because leaving it out is what let it fall behind:
#: poly() and profile_of() were added to the add-in and to geometryAgent while
#: the single-agent cheatsheet kept describing the old namespace, and no test
#: covered it. Both cheatsheets teach the same API, so both get checked.
MIN_BLOCKS = {"geometryAgent": 5, "instructions.py": 5, "materialsAgent": 1}


#: Cap on how many lines one candidate block may span. Bounds the cost of the
#: search and is comfortably longer than any recipe in either cheatsheet.
MAX_RUN = 40


def _parse(lines):
    body = textwrap.dedent("\n".join(lines))
    try:
        return body, ast.parse(body)
    except SyntaxError:
        return None


def _is_real_code(tree):
    """A parsed block that actually calls the Fusion API, not a data literal.

    Without this, JSON fragments from the state-schema examples parse cleanly
    and get treated as code to be validated.
    """
    if not any(isinstance(n, (ast.Assign, ast.Expr, ast.For, ast.If,
                             ast.FunctionDef, ast.With))
               for n in tree.body):
        return False
    return any(isinstance(n, (ast.Call, ast.Attribute)) for n in ast.walk(tree))


def code_blocks(text):
    """Every run of lines in a prompt that parses as real Python.

    Deliberately indentation-agnostic, because indentation has been the wrong
    signal twice. Grouping by "indented region" first dropped geometryAgent's
    REVOLVE example — prose and code share an indent there, so the region never
    parsed — and then silently found almost nothing in instructions.py, whose
    cheatsheet sits at column 0: MIN_BLOCKS passed on JSON fragments while the
    actual code went unchecked. A test that cannot fail on its own subject is
    worse than no test.

    So the only signal used is: does this run of lines parse as Python that
    calls something? For each starting line, take the longest run that does,
    then continue after it. Prose fails to parse and is skipped.
    """
    lines = text.splitlines()
    blocks, i = [], 0
    while i < len(lines):
        if not lines[i].strip() or lines[i].lstrip().startswith("#"):
            i += 1
            continue
        best = None
        for end in range(min(i + MAX_RUN, len(lines)), i, -1):   # longest first
            found = _parse(lines[i:end])
            if found and _is_real_code(found[1]):
                best = (found, end)
                break
        if best:
            blocks.append(best[0])
            i = best[1]
        else:
            i += 1
    return blocks


from instructions import INSTRUCTIONS as SINGLE_AGENT  # noqa: E402


def prompt_for(name):
    if name == "instructions.py":
        return SINGLE_AGENT
    return agents.AGENTS[name].INSTRUCTIONS


for name, minimum in MIN_BLOCKS.items():
    text = prompt_for(name)
    blocks = code_blocks(text)

    section(f"{name}: code blocks")
    check("found parseable code blocks", len(blocks) >= minimum,
          f"{len(blocks)} blocks, need {minimum}")

    for body, tree in blocks:
        first = body.strip().splitlines()[0][:60]
        bad = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Attribute):
                continue
            base = node.value
            if not (isinstance(base, ast.Attribute)
                    and isinstance(base.value, ast.Name) and base.value.id == "adsk"):
                continue
            if node.attr in _BARE_HELPERS:
                bad.append(f"adsk.{base.attr}.{node.attr} — helper is a bare name")
            elif node.attr in _ANGLE_TYPOS:
                bad.append(f"adsk.{base.attr}.{node.attr} — does not exist")
        check(f"  no bad helper form in: {first}", not bad, "; ".join(bad))

    section(f"{name}: bad forms appear only as warnings, never as example code")
    # These strings DO appear in geometryAgent — as explicit warnings, which is
    # the point. What matters is that no runnable block demonstrates them, so
    # the check is scoped to code rather than to the prose around it.
    code_text = "\n".join(body for body, _ in blocks)
    for helper in sorted(_BARE_HELPERS):
        for module in ("core", "fusion"):
            check(f"  no code block uses adsk.{module}.{helper}",
                  f"adsk.{module}.{helper}" not in code_text)
    for typo in sorted(_ANGLE_TYPOS):
        check(f"  no code block uses adsk.core.{typo}",
              f"adsk.core.{typo}" not in code_text)
    check("  no code block passes a raw number as an angle",
          not re.search(r"createByReal\(\s*(360|180|90)\b", code_text))

section("geometryAgent warns about the traps that actually cost steps")
geo = agents.geometryAgent.INSTRUCTIONS
check("warns that adsk.core.degrees does not exist", "adsk.core.degrees" in geo)
check("warns that the helpers are not adsk.core attributes",
      "never\nattributes of adsk.core" in geo or "never attributes" in geo
      or "not\nattributes of adsk.core" in geo)
check("warns createByReal takes radians", "RADIANS" in geo)

section("geometryAgent teaches the forms that were missing")
for form, why in [
    ("val_deg(360)", "the only correct way to give a revolve its angle"),
    ("poly(", "the helper that makes an open profile impossible"),
    ("profile_of(", "the helper that explains an empty profile"),
    ("profiles.count", "the check that catches an open loop immediately"),
    ("JoinFeatureOperation", "how a handle ends up part of the body"),
    ("base_footprint_mm2", "the state field that proves it can stand"),
    ("bbox_fill", "the state field that catches a cone or an unshelled solid"),
]:
    check(f"mentions {form} — {why}", form in geo)

section("no poly() example can itself produce a cone")
# The cone came from a half-profile whose base ran to the axis, so every
# example has to show a base with real width. Checking only the first match
# is how this test originally passed while the revolve example was broken —
# so check them all.
def poly_points(args):
    return [(float(x), float(y)) for x, y in
            re.findall(r"\(\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*\)", args)]


#: A line the cheatsheet marks as the WRONG way to do something. These are
#: deliberately broken, so scraping them as examples asserts the opposite of
#: what the sheet teaches. Kept deliberately narrow — only a line whose own
#: text begins with the marker — so it cannot become a way to hide bad code
#: from the checks below. The WRONG lines are not merely skipped: the section
#: on nesting drives them through check_script and requires a rejection.
_COUNTEREXAMPLE = re.compile(r"^\s*(?:#\s*)?WRONG\b", re.I)


def example_text(prompt):
    """The prompt with its counter-example lines removed."""
    return "\n".join(ln for ln in prompt.splitlines()
                     if not _COUNTEREXAMPLE.match(ln))


def nesting_problems(snippet):
    """Every DOUBLE-CONVERSION objection on one marked line, or None.

    Both checks, not just `_double_conversions`: the sheets now mark a second
    shape of the same mistake — a parameter's `.value`, which is already in
    Fusion's internal centimetres, handed to a helper that takes millimetres —
    and it is `_parameter_value_into_helper` that rejects that one. Running
    only the first would let a WRONG line the sheet teaches go unenforced,
    which is precisely what this function exists to stop.

    Returning None rather than raising is deliberate: an unparseable snippet is
    a failure of that one check, not a reason for the module to die and take
    every remaining assertion with it. That silent-vacuity failure is exactly
    what the per-module floor in run_tests.py exists to catch.
    """
    try:
        tree = ast.parse(snippet)
        return (llm._double_conversions(tree)
                + llm._parameter_value_into_helper(tree))
    except SyntaxError:
        return None


# Calls with no numeric coordinates are the signature line — `poly(sketch,
# [(x,y), ...])` — not examples, so they carry nothing to validate.
# Both cheatsheets, since both now show a revolve half-profile.
poly_calls = []
for sheet in MIN_BLOCKS:
    for args in re.findall(r"poly\(\s*\w+\s*,\s*\[([^\]]+)\]",
                           example_text(prompt_for(sheet))):
        pts = poly_points(args)
        if pts:
            poly_calls.append((sheet, pts))
check("poly() examples with real coordinates are present",
      len(poly_calls) >= 3, f"{len(poly_calls)} examples")

for i, (sheet, coords) in enumerate(poly_calls, 1):
    label = f"{sheet} example {i} {coords}"
    if not check(f"  {label}: has at least 3 points", len(coords) >= 3):
        continue
    check(f"  {label}: no repeated point (a zero-length segment)",
          len(set(coords)) == len(coords))
    if len(coords) >= 4:
        lowest = min(y for _, y in coords)
        base_x = [x for x, y in coords if y == lowest]
        check(f"  {label}: base spans real width, not a point",
              len(base_x) >= 2 and max(base_x) - min(base_x) > 0,
              f"base x = {sorted(base_x)}")

section("the xZ sign convention is right — verified against live Fusion")
# On the xZ plane sketch-Y runs DOWNWARD in the model: sketch-Y +100 becomes
# world z -100. The recipe used to use positive heights, so every revolved
# vessel was built hanging below the origin with its RIM at the bottom — an
# upside-down mug. Worse, base_footprint_mm2 measures min-Z, so it read the rim
# area and the stance check PASSED on an inverted part.
for sheet in MIN_BLOCKS:
    prompt = prompt_for(sheet)
    if "xZConstructionPlane" not in prompt:
        continue
    check(f"{sheet}: states that sketch-Y on xZ runs downward",
          "runs DOWNWARD" in prompt or "runs DOWNWARD" in prompt.upper()
          or "DOWNWARD" in prompt.upper())
    # Every revolve half-profile must carry its height as NEGATIVE sketch-Y.
    #
    # The bound is `<= 0`, not `== 0`, and the difference matters: a profile
    # that is REVOLVED AS A CUT legitimately starts partway up. A vessel's
    # cavity begins at the top of its floor, so a profile running y=-3.5 to
    # y=-96 is the correct one and the `== 0` form rejected it — a fault
    # reported in correct work, which is the failure this suite guards hardest
    # against. The defect being caught here is a POSITIVE height, which builds
    # the part hanging below the origin, and `<= 0` catches that unchanged.
    # That a body-building profile still stands ON the origin is asserted once,
    # below, rather than demanded of every profile in the sheet.
    #
    # SCOPED TO THE HALF-PROFILE HELPERS. `round_poly` and `mirror_poly` draw
    # FOOTPRINTS on xY, where a positive Y is not merely legal but the ordinary
    # case — a 80 x 60 plate runs -30..+30. What decides the convention is the
    # sketch PLANE, which this regex cannot see, so the scoping is by call:
    # `poly` and `arc_poly` are the two these sheets use for a revolved
    # half-profile. Every loop-helper example, whichever it is, is separately
    # driven through the real helper below.
    reaches_origin = False
    for args in re.findall(r"(?<![A-Za-z_])(?:arc_)?poly\(\s*\w+\s*,\s*\[([^\]]+)\]",
                           example_text(prompt)):
        pts = poly_points(args)
        if len(pts) < 4:
            continue
        ys = [y for _, y in pts]
        reaches_origin = reaches_origin or max(ys) == 0
        ok_sign = min(ys) < 0 and max(ys) <= 0
        check(f"  {sheet}: profile {pts} carries height as negative Y", ok_sign,
              "" if ok_sign else f"y range {min(ys)}..{max(ys)} — a positive "
                                 "height builds the part inverted")
    check(f"  {sheet}: and at least one worked profile stands ON the origin",
          reaches_origin,
          "a sheet whose every example starts above y=0 teaches a body that "
          "floats clear of the build plate")


# ═══════════════════════════════════════════════════════════════════════════
# Every loop-helper example is one the helper actually ACCEPTS
#
# The builders reproduce these snippets almost verbatim, so a documented point
# list the helper refuses does not teach a shape — it teaches a failed step.
# That is the trap this suite already records for the SWEEP recipe, where the
# worked example demonstrated the very defect the prose beside it warned
# against, and it is the reason these are EXECUTED rather than eyeballed.
# The helpers cannot be imported (the add-in `import adsk`), so their source is
# extracted and exec'd against a fake exactly as tests/test_addin_helpers.py
# does.
# ═══════════════════════════════════════════════════════════════════════════

section("the loop-helper examples in both sheets build")

_ADDIN = (ROOT / "fusion_addin" / "ai_CAD_action_runner"
          / "ai_CAD_action_runner.py").read_text()
_helpers = re.search(
    r"(    def _loop_points_problem\(.*?)(?=\n    def _profile_of)", _ADDIN, re.S)
if check("the add-in's loop helpers were found", _helpers is not None):
    _ns = {"math": math, "adsk": types.SimpleNamespace(core=types.SimpleNamespace(
        Point3D=types.SimpleNamespace(create=lambda x, y, z: (x, y))))}
    exec("\n".join(ln[4:] for ln in _helpers.group(1).splitlines()), _ns)

    class _Curves:
        def __init__(self):
            self.drawn = []

        def addByTwoPoints(self, a, b):
            self.drawn.append((a, b))

        def addByThreePoints(self, a, b, c):
            self.drawn.append((a, b, c))

    def _fake_sketch():
        return types.SimpleNamespace(sketchCurves=types.SimpleNamespace(
            sketchLines=_Curves(), sketchArcs=_Curves()))

    #: `helper(sketch, [points], rest)` — the point list never nests a bracket,
    #: which is what lets one regex find every call in the prose.
    _CALL = re.compile(
        r"(?<![A-Za-z_])((?:arc_|round_|mirror_)?poly)\("
        r"\s*\w+\s*,\s*(\[[^\]]+\])\s*(?:,\s*([^)\n]*))?\)")

    _seen = 0
    for sheet in MIN_BLOCKS:
        for name, points, rest in _CALL.findall(example_text(prompt_for(sheet))):
            try:
                pts = ast.literal_eval(points)
            except (ValueError, SyntaxError):
                continue          # a call written with names, not literals
            if not isinstance(pts, list) or not pts:
                continue
            extra, kwargs = [], {}
            for part in [p.strip() for p in (rest or "").split(",") if p.strip()]:
                key, _, value = part.partition("=")
                try:
                    parsed = ast.literal_eval(value if _ else part)
                except (ValueError, SyntaxError):
                    parsed = None
                if parsed is None:
                    break
                if _:
                    kwargs[key.strip()] = parsed
                else:
                    extra.append(parsed)
            else:
                _seen += 1
                try:
                    _ns["_" + name](_fake_sketch(), pts, *extra, **kwargs)
                    check(f"  {sheet}: {name}({pts}) builds", True)
                except Exception as exc:                         # noqa: BLE001
                    check(f"  {sheet}: {name}({pts}) builds", False, str(exc))
    # The floor is the vacuity guard: a regex that stops matching would leave
    # every check above unrun and the module still reporting ALL PASSED.
    check("both sheets' loop-helper examples were found and driven", _seen >= 8,
          f"{_seen} calls matched; under 8 means the extractor stopped "
          f"finding them and every check above went unrun")

check("geometryAgent tells the builder to verify the bbox after revolving",
      "min z should be ~0" in geo or "min z ~0" in geo)
check("  ...and what to do if z came out negative",
      "negate the height coordinates" in geo)
check("  ...and warns the stance check passes on an inverted part",
      "reads the RIM area" in geo or "reads the RIM" in geo)

check("it warns that a base at x=0 makes a cone",
      "makes a cone" in geo or "not a taper" in geo)

section("units guidance survives")
check("states internal units are centimetres", "CENTIMETRES" in geo.upper())
check("distinguishes mm() from val_mm()", "NOT interchangeable" in geo)

section("nested unit helpers — the 10x error that reports SUCCESS")
# A real run wrote poly(s, [(mm(87/2), 0), ...]) for a Ø87 mug. mm() returns
# internal cm and poly() divides by ten itself, so Fusion built the body at
# 8.7 mm and reported success. Every other unit mistake in these sheets raises;
# this one does not, so the part is simply wrong and the build continues on it.
# Both halves are checked: the sheet must WARN, and the harness must REJECT.
#: A sheet that teaches DIMENSIONED geometry — it shows a real poly() profile
#: with an argument list. materialsAgent only names the helpers in its
#: namespace table and never passes a dimension through one, so requiring the
#: warning there would be prompt weight guarding a mistake it cannot make.
TEACHES_DIMENSIONS = re.compile(r"poly\(\s*\w+\s*,\s*\[")

for sheet in MIN_BLOCKS:
    prompt = prompt_for(sheet)
    if not TEACHES_DIMENSIONS.search(prompt):
        continue
    check(f"{sheet}: forbids nesting one helper inside another",
          "NEVER NEST" in prompt.upper())
    check(f"  {sheet}: says the mistake succeeds rather than raising",
          "TENTH" in prompt.upper())

    # The WRONG lines are not decoration — check_script must actually reject
    # each one, and must NOT reject the RIGHT line beside it. Without the
    # second half a check that rejects everything would score full marks.
    wrong = [ln for ln in prompt.splitlines()
             if _COUNTEREXAMPLE.match(ln) and re.search(r"\b(mm|p3d|val_mm)\(", ln)]
    check(f"  {sheet}: shows nested-helper counter-examples",
          len(wrong) >= 2, f"{len(wrong)} found")
    for line in wrong:
        snippet = line.split(":", 1)[1].strip()
        problems = nesting_problems(snippet)
        check(f"  {sheet}: check_script rejects `{snippet[:52]}`",
              bool(problems),
              "(does not parse)" if problems is None else
              "" if problems else "(the sheet warns; nothing enforces it)")

    # THE SECOND SHAPE OF THE SAME MISTAKE, and the one no sheet stated
    # outside a recipe region. `.value` is Fusion's internal centimetres, so a
    # parameter read back and handed to a helper converts twice — 45 scripts
    # across 13 logged runs did it, 11 of them recorded by Fusion as SUCCESS.
    # The only statement of it was a trailing comment inside
    # `<<recipe:user_parameters>>`, which `_trim_recipes` deletes for exactly
    # the plans that mark the action (test_actions proves the fundamentals
    # version survives that trim).
    check(f"  {sheet}: says a parameter read back is already in CENTIMETRES",
          re.search(r"read\s+back\s+is\s+ALREADY\s+IN\s+CENTIMETRES",
                    prompt, re.I) is not None)
    check(f"  {sheet}: and names `.value` as the member that returns them",
          ".value" in prompt and "* 10" in prompt)
    check(f"  {sheet}: shows the counter-example as a real line of code",
          any(_COUNTEREXAMPLE.match(ln) and ".value" in ln
              and re.search(r"\b(mm|val_mm|p3d)\(", ln)
              for ln in prompt.splitlines()),
          "the sheet states the rule with nothing check_script can reject")

    right = [ln.split(":", 1)[1].strip() for ln in prompt.splitlines()
             if re.match(r"^\s*RIGHT\b", ln, re.I)
             and re.search(r"\b(poly|p3d|val_mm)\(", ln)]
    check(f"  {sheet}: shows the corrected form beside each", len(right) >= 2,
          f"{len(right)} found")
    for snippet in right:
        problems = nesting_problems(snippet)
        check(f"  {sheet}: and accepts `{snippet[:52]}`", problems == [],
              "(does not parse)" if problems is None else "; ".join(problems)[:80])

    # AND THE REVERSE: a builder that got `.value * 10` RIGHT holds millimetres,
    # and the raw constructors take CENTIMETRES. 20260911_101623 built an
    # 80 x 60 lid 800 x 600 mm that way and reported SUCCESS. Enforced, not
    # decorative: the WRONG line must be rejected by the check that exists for
    # it, and the RIGHT line directly under it must pass every unit check.
    check(f"  {sheet}: says millimetres never go to Fusion raw",
          "NEVER HAND THEM TO FUSION RAW" in prompt)
    lines = prompt.splitlines()
    raw_wrong = [i for i, ln in enumerate(lines)
                 if _COUNTEREXAMPLE.match(ln) and "Point3D.create" in ln]
    check(f"  {sheet}: shows millimetres into Point3D.create as a WRONG line",
          len(raw_wrong) >= 1, f"{len(raw_wrong)} found")
    for i in raw_wrong:
        snippet = lines[i].split(":", 1)[1].strip()
        check(f"  {sheet}: check_script rejects `{snippet[:52]}`",
              bool(llm._millimetres_into_raw_sink(ast.parse(snippet))),
              "(the sheet warns; nothing enforces it)")
        below = lines[i + 1] if i + 1 < len(lines) else ""
        check(f"  {sheet}: with the corrected form directly under it",
              re.match(r"^\s*RIGHT\b", below) is not None, below[:60])
        fixed = below.split(":", 1)[-1].strip()
        check(f"  {sheet}: and accepts `{fixed[:52]}`",
              nesting_problems(fixed) == []
              and llm._millimetres_into_raw_sink(ast.parse(fixed)) == [],
              str(nesting_problems(fixed))[:80])

    # AND THE THIRD WAY IN: a user parameter's `'mm'` argument looks like it
    # handles the unit and only sets how Fusion DISPLAYS the value.
    # 20260912_013504 step 54 hand-wrote nine of these, the table came out
    # `body_height = 300 mm`, and the state printed that back faithfully — so
    # its lid, built by a script that read the parameter and converted
    # correctly, landed at z=300 under a box that was right. Enforced the same
    # way: the WRONG line must be rejected by the check that exists for it, and
    # the RIGHT line directly under it must pass every unit check.
    check(f"  {sheet}: says the parameter's unit argument only DISPLAYS",
          "ONLY SETS HOW IT IS DISPLAYED" in prompt)
    unit_wrong = [i for i, ln in enumerate(lines)
                  if _COUNTEREXAMPLE.match(ln) and "createByReal" in ln
                  and re.search(r"\.add\(", ln)]
    check(f"  {sheet}: shows a 'mm' parameter in createByReal as WRONG",
          len(unit_wrong) >= 1, f"{len(unit_wrong)} found")
    for i in unit_wrong:
        snippet = lines[i].split(":", 1)[1].strip()
        check(f"  {sheet}: check_script rejects `{snippet[:52]}`",
              bool(llm._unit_declared_raw_value(ast.parse(snippet))),
              "(the sheet warns; nothing enforces it)")
        below = lines[i + 1] if i + 1 < len(lines) else ""
        check(f"  {sheet}: with the corrected form directly under it",
              re.match(r"^\s*RIGHT\b", below) is not None, below[:60])
        fixed = below.split(":", 1)[-1].strip()
        check(f"  {sheet}: and accepts `{fixed[:52]}`",
              nesting_problems(fixed) == []
              and llm._unit_declared_raw_value(ast.parse(fixed)) == []
              and llm._millimetres_into_raw_sink(ast.parse(fixed)) == [],
              str(nesting_problems(fixed))[:80])


section("both sheets teach the face-selection steps a real run lost")
# One logged build lost three of ten steps here, at 60-1000 s per call: a list
# passed to shellFeatures.createInput (twice, in two different runs), then
# `f.normal` which does not exist on a BRepFace, then a bounding-box comparison
# that can never be true and so SUCCEEDED having done nothing.
import textwrap as _tw  # noqa: E402
import types as _types  # noqa: E402


class _LooksPlane:
    """Stands in for adsk.core.Plane when a sheet's looks() is driven."""

    def __init__(self, z):
        self.normal = _types.SimpleNamespace(x=0.0, y=0.0, z=z)


def _taught_looks(prompt):
    """The sheet's own `def looks(f):` block, dedented, or None."""
    lines = prompt.splitlines()
    start = next((i for i, ln in enumerate(lines)
                  if ln.strip() == "def looks(f):"), None)
    if start is None:
        return None
    end = next((i for i in range(start, len(lines))
                if lines[i].strip().startswith("return (s")), None)
    return None if end is None else _tw.dedent("\n".join(lines[start:end + 1]))


for sheet in MIN_BLOCKS:
    prompt = prompt_for(sheet)
    # Same guard the nesting checks use: materialsAgent applies appearances and
    # is told NOT to touch geometry, so holding it to a geometry cheatsheet
    # would demand text that has no business being in it.
    if not TEACHES_DIMENSIONS.search(prompt):
        continue
    check(f"{sheet}: says createInput takes an ObjectCollection, not a list",
          "createInput" in prompt and "NEVER A PYTHON LIST" in prompt.upper())
    check(f"  {sheet}: names createWithArray as the one place a list is right",
          "createWithArray" in prompt)
    check(f"  {sheet}: warns a BRepFace has no .normal",
          re.search(r"no\s+`?\.?normal", prompt, re.I) is not None)
    check(f"  {sheet}: points at f.geometry.normal instead",
          "geometry.normal" in prompt)
    # ...and that normal is the PLANE's, not the way the face looks: an
    # extrude's bottom face lies on its sketch plane, which points UP, with
    # isParamReversed set. Both sheets taught `f.geometry.normal.z < 0` as
    # RIGHT, and shell_body, built on that idiom, told 20260910_151335 a 2 mm
    # plate had no bottom face. DRIVEN, not grepped: the looks() each sheet
    # teaches is executed on a reversed bottom face.
    check(f"  {sheet}: marks the raw plane normal WRONG for the bottom",
          re.search(r"WRONG:\s+f\.geometry\.normal\.z < 0", prompt) is not None)
    _src = _taught_looks(prompt)
    check(f"  {sheet}: teaches a looks() there is to drive", _src is not None)
    if _src is not None:
        _ns = {"adsk": _types.SimpleNamespace(
            core=_types.SimpleNamespace(Plane=_LooksPlane))}
        exec(_src, _ns)
        _bottom = _types.SimpleNamespace(geometry=_LooksPlane(1.0),
                                         isParamReversed=True)
        check(f"  {sheet}: its looks() turns a reversed bottom face DOWN",
              _ns["looks"](_bottom)[2] < 0)
    check(f"  {sheet}: warns the bbox comparison succeeds while doing nothing",
          re.search(r"never be true", prompt, re.I) is not None)

    # The enforced half: check_script must actually reject the list form the
    # sheet marks WRONG, or the sheet is warning about something nothing
    # catches. Driven per sheet so neither can drift alone.
    listy = [ln for ln in prompt.splitlines()
             if _COUNTEREXAMPLE.match(ln) and "createInput([" in ln]
    check(f"  {sheet}: shows the list-to-createInput counter-example",
          bool(listy), f"{len(listy)} found")
    for line in listy:
        snippet = line.split(":", 1)[1].strip()
        err = llm.check_script("body = root.bRepBodies.item(0)\n"
                           "shellFeatures = root.features.shellFeatures\n" + snippet)
        check(f"  {sheet}: check_script rejects `{snippet[:48]}`",
              bool(err and "Python list was passed" in err),
              "(the sheet warns; nothing enforces it)")


section("a section diameter goes into addByCenterRadius HALVED")
# The most-repeated mistake in the record, and the sheet's own example is what
# caused it: the SWEEP recipe showed `mm(5.5)` for its Ø11 handle with no note
# that 5.5 was half of anything, while HOLE and COUNTERBORE annotated theirs
# (`mm(2.5)   # Ø5`). 6 of the 7 logged handle sweeps passed the plan's section
# DIAMETER straight through — mm(13.5), mm(9), mm(12), mm(11), mm(11), mm(12) —
# and built a rod twice as thick. The one that got it right was the build that
# copied 5.5 verbatim without substituting its own number.
#
# check_script cannot catch this: mm(11) is valid Python and a valid call. So
# what is enforced here is the ANNOTATION — that every annotated radius really
# is half the diameter beside it, and that both sheets say which one the API
# takes. An example whose comment disagrees with its own number teaches the
# mistake twice over.
#: How each sheet ends a recipe. geometryAgent puts the heading at column 0 and
#: indents the body, so the next unindented line is the next recipe;
#: instructions.py rules its sections off with box-drawing.
_RECIPE_END = {"geometryAgent": re.compile(r"^\S", re.M),
               "instructions.py": re.compile(r"^─", re.M)}


def sweep_recipe(sheet):
    """Just the SWEEP recipe out of a sheet, or None.

    Scoped tightly on purpose. A first attempt ran from the SWEEP heading to
    the next ALL-CAPS line, which was 5896 characters and swallowed three
    unrelated sections — so a check meant to be about the handle passed on
    evidence from the revolve recipe instead.
    """
    prompt = prompt_for(sheet)
    # Anchored at the START of a heading line, not merely on a line CONTAINING
    # the word. Prose elsewhere in the sheet legitimately refers to "the SWEEP
    # recipe below", and the loose form then scoped every check in this section
    # to that paragraph — which is the same failure this docstring already
    # records one level up, from a different cause.
    head = re.search(r"^[\u2500\s#]*SWEEP\b.*$", prompt, re.M)
    if head is None:
        return None
    rest = prompt[head.end():]
    end = _RECIPE_END[sheet].search(rest.lstrip("\n"))
    body = rest.lstrip("\n")
    return body[:end.start()] if end else body


def annotated_radii(text):
    """(radius, diameter) for every addByCenterRadius whose comment states a Ø.

    Written as a scan rather than one regex because THE CALL MAY WRAP. The
    SWEEP recipe's does — the diameter comment sits on the line after the
    opening paren — and that is precisely the example this section exists for.
    A single-line pattern was tried first and matched HOLE and COUNTERBORE
    while silently skipping the handle, so the section reported four clean
    annotations and checked nothing about the one that has actually cost
    builds. `sweep_is_annotated` below is the guard against that recurring.
    """
    out = []
    for call in re.finditer(r"addByCenterRadius\(", text):
        # Bounded, and cut at the next call so one recipe's comment can never
        # be read as the previous recipe's annotation.
        window = text[call.end():call.end() + 240].split("addByCenterRadius")[0]
        note = re.search(r"#\s*Ø\s*([\d.]+)", window)
        if not note:
            continue
        radii = re.findall(r"\bmm\(([\d.]+)\)", window[:note.start()])
        if radii:
            out.append((float(radii[-1]), float(note.group(1))))
    return out


annotated = []
for sheet in MIN_BLOCKS:
    prompt = prompt_for(sheet)
    if not TEACHES_DIMENSIONS.search(prompt):
        continue
    annotated += [(sheet, r, d) for r, d in annotated_radii(example_text(prompt))]
    check(f"{sheet}: says addByCenterRadius takes the RADIUS",
          re.search(r"addByCenterRadius\s+takes\s+the\s+RADIUS", prompt,
                    re.I) is not None)
    check(f"  {sheet}: and that passing the diameter is SILENT",
          re.search(r"reports? success|no error anywhere", prompt, re.I)
          is not None)

# The floor exists because the regex is the fragile part: a recipe reworded past
# it contributes nothing and the loop below would then assert nothing at all.
check("both sheets carry annotated radius examples", len(annotated) >= 3,
      f"{len(annotated)} found: {annotated}")
for sheet, radius, dia in annotated:
    check(f"  {sheet}: mm({radius:g}) really is half of Ø{dia:g}",
          abs(radius * 2 - dia) < 1e-9,
          f"mm({radius:g}) builds Ø{radius * 2:g}, the comment says Ø{dia:g}")

# THE ONE THAT MATTERS. Every check above passes on HOLE and COUNTERBORE alone,
# which were already annotated and have never gone wrong — so without this the
# section scores full marks while saying nothing about the handle sweep, which
# is the recipe 6 of 7 builds got wrong.
for sheet in MIN_BLOCKS:
    if not TEACHES_DIMENSIONS.search(prompt_for(sheet)):
        continue
    sweep = sweep_recipe(sheet)
    check(f"{sheet}: the SWEEP recipe was located", sweep is not None)
    if sweep is None:
        continue
    swept = annotated_radii(sweep)
    check(f"  {sheet}: the swept section's radius carries its diameter too",
          bool(swept),
          "the recipe HOLE and COUNTERBORE annotate is still bare")
    for radius, dia in swept:
        check(f"  {sheet}: and mm({radius:g}) really is half of Ø{dia:g}",
              abs(radius * 2 - dia) < 1e-9, f"mm({radius:g}) builds Ø{radius * 2:g}")


section("the handle sweep must not raise the top of the part")
# Three logged mugs came out taller than their own body, because the path is a
# CENTRELINE and the section is swept round it — an arc ending at z=91 with a
# Ø12 rod tops out at ~97. The recipe's verification print checked X against Y
# ("if Y grew instead, the path went on yZ") and said nothing about Z, which is
# the axis the defect actually moved.
# Read out of the SWEEP recipe itself, never the whole prompt. Both traps here
# were found by mutation: `maxPoint.z` alone is satisfied by the pre-existing
# `maxPoint.z-bb.minPoint.z` extent print in the same recipe, and scoping to
# the absolute form was still satisfied by the REVOLVE recipe's own
# `bb.maxPoint.z*10` — so the check passed with the new line deleted outright,
# twice over. A span cannot answer "did the top move", and neither can a print
# in a different recipe.
for sheet in MIN_BLOCKS:
    if not TEACHES_DIMENSIONS.search(prompt_for(sheet)):
        continue
    recipe = sweep_recipe(sheet)
    check(f"{sheet}: has a SWEEP recipe to check", recipe is not None)
    if recipe is None:
        continue
    check(f"  {sheet}: warns the swept solid reaches past the path's ends",
          "CENTRELINE" in recipe)
    check(f"  {sheet}: says Z must not grow",
          re.search(r"Z (?:MUST NOT|DID NOT) GROW", recipe, re.I) is not None)
    check(f"  {sheet}: and prints the top to check it against",
          re.search(r"maxPoint\.z\s*\*", recipe) is not None)


section("the handle's ends must end up in the wall, not through it")
# Run 20260821_010418 built a mug with the handle INSIDE it. The cause was one
# number: the ends were buried by `section_dia_mm / 2`, which is a fact about
# the bar and none about the wall it has to fit in — and on a mug it is always
# the larger, half a Ø12 bar being 6 mm against a wall of 3-4. The end plane
# landed at r=36.5 against an inner wall at 38.5 and the tilted cap disc reached
# 5 mm into the drinking cavity. `fusion_actions` enforces the bound now; these
# sheets are the path the builder actually takes most of the time, and the
# recipe here said only "bury the arc ends 1-2 mm inside the wall" — in a
# comment BELOW the sweep call, with an example whose numbers demonstrated no
# embedding at all. The example is the instruction, so the example is checked.
#: The wall's own radius at a stated height — "r(12) = 36.82". A tapered body
#: has one per height, and a recipe that does not state them cannot show an
#: end being sunk into the wall it actually lands in.
_WALL_AT = re.compile(r"\br\((\d+(?:\.\d+)?)\)\s*=\s*(\d+(?:\.\d+)?)")
_WORKED = re.compile(
    r"wall ([\d.]+), \u00d8([\d.]+) bar -> embed = min\(([\d.]+), ([\d.]+)\)"
    r" = ([\d.]+)")
for sheet in MIN_BLOCKS:
    if not TEACHES_DIMENSIONS.search(prompt_for(sheet)):
        continue
    recipe = sweep_recipe(sheet)
    if recipe is None:
        continue
    check(f"  {sheet}: bounds the embed by the WALL, not the section alone",
          "min(section/2, wall/2)" in recipe,
          "half a section is always more than a mug wall")
    hit = _WORKED.search(recipe)
    check(f"  {sheet}: and works the bound through on real numbers", bool(hit),
          "a rule with no worked number beside it is the state that shipped")
    if not hit:
        continue
    wall, dia, half_sec, half_wall, embed = (float(g) for g in hit.groups())
    check(f"  {sheet}: the worked embed really is the smaller of the two",
          abs(half_sec - dia / 2) < 1e-9 and abs(half_wall - wall / 2) < 1e-9
          and abs(embed - min(half_sec, half_wall)) < 1e-9,
          f"min({half_sec}, {half_wall}) = {min(half_sec, half_wall)}, "
          f"not {embed}")

    # And the ARC the recipe draws has to satisfy the rule it just stated. The
    # ends subtract that embed from the same x the middle adds the reach to —
    # a bare pair of coordinates (the old `p3d(28, -30), p3d(52, -47),
    # p3d(28, -64)`) states no body radius, so a builder copying it verbatim,
    # which the record says they do, has no embedding to copy.
    pts = re.search(
        r"addByThreePoints\(\s*p3d\(([^)]*)\),\s*p3d\(([^)]*)\),"
        r"\s*p3d\(([^)]*)\)\)", recipe)
    check(f"  {sheet}: the recipe's own arc is drawn from a body radius",
          pts is not None and "-" in pts.group(1).split(",")[0]
          and "+" in pts.group(2).split(",")[0],
          "the ends must subtract the embed from the x the middle adds to")
    if pts is None:
        continue
    xs, ys = [], []
    for grp in pts.groups():
        a, b = grp.split(",")
        xs.append(eval(a))                                       # noqa: S307
        ys.append(eval(b))                                       # noqa: S307
    check(f"  {sheet}: with its middle point at the ends' mid-height",
          abs(ys[1] - (ys[0] + ys[2]) / 2) < 1e-9,
          f"ends at {ys[0]}/{ys[2]}, middle at {ys[1]}")

    # AND EACH END SUNK INTO THE WALL AT ITS OWN HEIGHT. This check used to
    # demand `xs[0] == xs[2]` — the two ends at the SAME x — which is right
    # only for a cylinder, and every vessel here tapers because a
    # straight-sided revolve is blocked at the gate. So the old assertion
    # required the recipe to teach the defect: one radius for two different
    # walls, which is the lower end floating clear of the body or the upper
    # end coming through into the cavity, and 25 of the 25 logged plans that
    # state a handle path did exactly that. What must be equal is the DEPTH
    # IN THE WALL, which on a tapered body means different x.
    walls = {float(z): float(r) for z, r in _WALL_AT.findall(recipe)}
    check(f"  {sheet}: states the wall's radius at each attachment height",
          all(-y in walls for y in (ys[0], ys[2])),
          f"heights {[-ys[0], -ys[2]]} against stated {sorted(walls)} — "
          f"an end with no wall radius beside it has nothing to be sunk into")
    if not all(-y in walls for y in (ys[0], ys[2])):
        continue
    r_lo, r_hi = walls[-ys[0]], walls[-ys[2]]
    check(f"  {sheet}: whose two ends therefore land at DIFFERENT radii",
          abs(xs[0] - xs[2]) > 1e-9 and abs(r_lo - r_hi) > 1e-9,
          f"ends {xs[0]}/{xs[2]} against walls at {r_lo}/{r_hi} — one radius "
          f"for both is the defect this recipe is teaching against")
    check(f"  {sheet}: each sunk exactly the worked embed into ITS OWN wall",
          abs((r_lo - xs[0]) - embed) < 5e-3
          and abs((r_hi - xs[2]) - embed) < 5e-3,
          f"{r_lo - xs[0]:.3f} and {r_hi - xs[2]:.3f} deep against a worked "
          f"embed of {embed}")
    # The end cap is a DISC perpendicular to the tangent, so the tilt digs
    # deeper than the embed: for sagitta s and half-chord h the circle is
    # R = (s*s + h*h) / (2*s) and the tilt is |R - s| / R. This is the sum the
    # recipe now states, run on the recipe's own numbers.
    # Measured off the MEAN of the two ends, since they no longer share an x.
    sag = xs[1] - (xs[0] + xs[2]) / 2.0
    half = abs(ys[2] - ys[0]) / 2.0
    R = (sag * sag + half * half) / (2.0 * sag)
    pen = embed + (dia / 2.0) * abs(R - sag) / R
    check(f"  {sheet}: and the worked arc stays inside its own stated wall",
          pen < wall,
          f"reaches {pen:.2f} mm into {wall} mm of wall — the recipe teaches "
          f"the defect it warns about")


section("both sheets teach the tapered profile, not the tin can")
# The example IS the instruction. Every logged vessel build sketched the same
# straight rectangle the REVOLVE recipe used to show — `poly(s, [(0,0),
# (43.5,0), (43.5,-97), (0,-97)])`, numbers swapped — while the plan it was
# executing said "Ø87.5 at the rim tapering to Ø73 at the base". Three runs,
# one silhouette, none of them the one that was designed.
def tapered(coords):
    """True when the FOOT is narrower than the RIM.

    Both sheets require height to be negative sketch-Y on xZ — there is a whole
    section below enforcing it — so the foot sits at y = max(y), which is 0,
    and the rim at y = min(y). Reading the foot off min(y) instead would invert
    the test and call every tapered profile straight.
    """
    foot = [x for x, y in coords if y == max(y for _, y in coords)]
    rim = [x for x, y in coords if y == min(y for _, y in coords)]
    return bool(foot and rim) and max(foot) < max(rim)


for sheet in MIN_BLOCKS:
    prompt = prompt_for(sheet)
    if not TEACHES_DIMENSIONS.search(prompt):
        continue
    check(f"{sheet}: names the fill ratio a straight revolve reports",
          "78.5%" in prompt)
    check(f"  {sheet}: says the taper is drawn INTO this profile, not added later",
          re.search(r"drawn\s+INTO\s+this\s+profile", prompt, re.I) is not None)

    # The enforced pair: a straight-sided profile marked WRONG, and a tapered
    # one beside it. Checking only the WRONG line would pass with the RIGHT one
    # still a rectangle, which is the exact state that produced three bad runs.
    cans = [ln for ln in prompt.splitlines()
            if _COUNTEREXAMPLE.match(ln) and "tin can" in ln]
    check(f"  {sheet}: marks the straight-sided profile WRONG", bool(cans),
          f"{len(cans)} found")
    for line in cans:
        pts = poly_points(line.split(":", 1)[1])
        check(f"  {sheet}: and the WRONG line really is straight-sided",
              bool(pts) and not tapered(pts), str(pts))
    fixed = [ln for ln in prompt.splitlines()
             if re.match(r"^\s*(?:#\s*)?RIGHT\b", ln, re.I) and "poly(" in ln]
    check(f"  {sheet}: shows a tapered profile as the corrected form",
          bool(fixed), f"{len(fixed)} found")
    for line in fixed:
        pts = poly_points(line.split(":", 1)[1])
        check(f"  {sheet}: and the RIGHT line really does taper",
              bool(pts) and tapered(pts), str(pts))

section("a parameter-only script buys nothing")
# A logged 5-step build spent step 1 creating nine user parameters and then
# hardcoded every millimetre anyway, at ~8 minutes a call. Worse, the document
# already held parameters from an earlier design, so `if itemByName(...) is
# None` skipped all nine and the state reported wall=3.5 under a plan that said
# 4 — which is the table the reviewers read.
check("geometryAgent says parameters share the base body's script",
      re.search(r"SAME script as the (?:first )?(?:feature|base body)", geo,
                re.I) is not None)
check("  ...and says a parameter-only call changes no geometry",
      re.search(r"changes no geometry", geo, re.I) is not None)
check("  ...and says to SET an existing parameter rather than skip it",
      "expression" in geo and
      re.search(r"already exists may carry", geo, re.I) is not None)

section("a feature-creating recipe must fetch its own collection")
# The HOLE recipe used `ext` from the far-away EXTRUDE block, so an agent
# copying it got NameError: ext. Every run_script gets a fresh namespace, which
# makes any cross-block shorthand a trap — and holes are the most-copied recipe
# in the sheet. The rule: a block calling <name>.createInput / .add has to
# assign <name> itself. Applied to both cheatsheets, since both teach the API.
SHORTHANDS = ("ext", "extrudes", "rev", "revolves", "comb", "feats")
for sheet in MIN_BLOCKS:
    for body, _ in code_blocks(prompt_for(sheet)):
        for shorthand in SHORTHANDS:
            if not re.search(rf"\b{shorthand}\.(createInput|add)\b", body):
                continue
            first = body.strip().splitlines()[0][:48]
            check(f"  {sheet}: `{shorthand}` assigned in-block — {first}",
                  re.search(rf"^\s*{shorthand}\s*=", body, re.M) is not None)

section("every runtime says variables do not survive a script")
# exec_globals is rebuilt per call in the add-in, so nothing assigned in one
# script exists in the next. An agent that assumes otherwise writes NameError
# scripts; only one prompt used to mention it.
for name, prompt in (("geometryAgent", geo),
                     ("materialsAgent", agents.materialsAgent.INSTRUCTIONS)):
    check(f"{name} states the namespace is fresh per script",
          "FRESH NAMESPACE" in prompt.upper())
    check(f"  {name} says to re-fetch from the document",
          "re-fetch" in prompt.lower())

section("both sheets say a Join leaves nothing to combine")
# Run 20260728_224517 swept a handle with JoinFeatureOperation, decided from
# its own thought — "it has not been joined to the mug body yet" — that the
# handle was a loose body, and spent FIVE steps (roughly 35 minutes at that
# run's per-call latency) combining the body with itself, with a collection
# holding only itself, and finally with its own edges. It was abandoned before
# the inspector. Nothing in either sheet said the join was already done.
for sheet in MIN_BLOCKS:
    prompt = prompt_for(sheet)
    if not TEACHES_DIMENSIONS.search(prompt):
        continue
    check(f"{sheet}: says a Join leaves nothing left to combine",
          re.search(r"nothing left to combine", prompt, re.I) is not None)
    check(f"  {sheet}: says to count the bodies before combining",
          "root.bRepBodies.count" in prompt)
    check(f"  {sheet}: warns against finding a body by index",
          re.search(r"never look a body up by index", prompt, re.I) is not None)


# ── an assembly is several parts, and the sheets have to say so ─────────────
# `run_script` is the ordinary path, so a rule that lives only in an action's
# template is a rule most steps never see. Three things had to reach the
# builder here, and each has a failure behind it that no measurement of the
# finished geometry can detect.
for sheet in MIN_BLOCKS:
    prompt = prompt_for(sheet)
    if not TEACHES_DIMENSIONS.search(prompt):
        continue
    check(f"{sheet}: says several parts must not be built as one body",
          re.search(r"SEVERAL PARTS ARE SEVERAL PARTS", prompt) is not None)
    # A cut or join extrude consumes every body it passes through. Harmless
    # while a design was one solid; the moment it is two, a socket bored into
    # a lid also bores the box under it and the assembly comes out fused shut
    # — reported as a successful join, with a volume that reads exactly right.
    check(f"  {sheet}: names participantBodies as what scopes an extrude",
          "participantBodies" in prompt)
    check(f"  {sheet}: says a body must be built before it is filed into a part",
          re.search(r"build .{0,30}bodies .{0,20}first|geometry first",
                    prompt, re.I) is not None,
          "every action works on root.bRepBodies, so a body moved into a "
          "component early is a body the next step cannot find")
    check(f"  {sheet}: gives the clearance ladder, per side",
          "0.2 slip" in prompt and re.search(r"PER SIDE", prompt) is not None)
    check(f"  {sheet}: says two parts built with the defaults collide",
          re.search(r"base_z_mm", prompt) is not None)

# THE FUNDAMENTALS ARE NEVER INSIDE A `<<recipe:>>` REGION. A fully-marked
# plan trims every recipe whose actions it named, and these rules apply to
# whatever the build makes — a builder writing an assembly by hand is exactly
# the case they exist for, and it is also the case that trims the most.
import pipeline as _pipe  # noqa: E402
import fusion_actions as _fa  # noqa: E402

_trimmed = _pipe._trim_recipes(prompt_for("geometryAgent"), set(_fa.ids()))
check("the assembly rules survive a fully-marked plan's trim",
      "SEVERAL PARTS ARE SEVERAL PARTS" in _trimmed
      and "participantBodies" in _trimmed,
      "a fundamentals section inside a recipe region disappears for the "
      "builds most likely to need it")

section("both cheatsheets teach the same doctrine, or one runtime keeps a fixed bug")

# `instructions.py` drives the single-agent loop and `geometryAgent` the
# pipeline, and every fix in CLAUDE.md that begins "Both cheatsheets now..."
# is a claim about the pair. Nothing checked it, and one had already drifted:
# JOINING ONE FORM TO ANOTHER — the general statement of the defect reported
# three separate times as "the handle doesn't meet the body", and correctly as
# "it's not just an issue with mug handles, it's more global" — existed only in
# geometryAgent. The single-agent sheet had the arithmetic folded inside its
# SWEEP recipe, so a build attaching a lug or a boss never read it, which is
# the more-global half of the report exactly.
#
# Each entry is a concept with a logged run behind it and a string that is only
# present where that concept is taught. Probes, not paraphrases: a check that
# matched loosely would go green on prose that merely mentions the subject.
_PARITY = [
    ("a face is picked by which way it LOOKS", "normal.z"),
    ("  ...and the bounding-box pick is named as WRONG", "max(body.faces"),
    ("an attachment OVERLAPS, it does not touch", "JOINING ONE FORM"),
    ("  ...and the embed is bounded by the WALL", "min(5.5"),
    ("  ...and a failed join is caught by the LUMP count", "lumps.count"),
    ("several parts are several parts", "SEVERAL PARTS ARE"),
    ("  ...and filing one is a one-way door", "ONE-WAY DOOR"),
    ("a cut has to leave something behind", "A CUT HAS TO LEAVE"),
    ("  ...judged on topology, not on volume", "through_holes"),
    ("a sealed vessel is reported", "top_opening_mm2"),
    ("a foot ring is not an unstable base", "base_span_mm"),
    ("the taper signature is 78.5%", "78.5"),
    ("a stacked piece continues the same sketch-Y", "body_height + neck_height"),
    ("createByReal takes internal centimetres", "createByReal"),
    ("a loop may carry arcs", "arc_poly"),
    ("  ...and corners", "round_poly"),
    ("  ...and be stated once and mirrored", "mirror_poly"),
    ("an open sketch is measured, not guessed at", "open_ends"),
]
_GEO = agents.geometryAgent.INSTRUCTIONS
_SINGLE = SINGLE_AGENT
check("both sheets are non-trivial, or every probe below is vacuous",
      len(_GEO) > 20000 and len(_SINGLE) > 20000,
      f"{len(_GEO):,} / {len(_SINGLE):,} chars")
for _label, _probe in _PARITY:
    _in_geo, _in_single = _probe in _GEO, _probe in _SINGLE
    check(f"{_label}", _in_geo and _in_single,
          "missing from " + ", ".join(
              n for n, present in (("geometryAgent", _in_geo),
                                   ("instructions.py", _in_single))
              if not present) + f" (probe {_probe!r})")


raise SystemExit(report(min_checks=279))
