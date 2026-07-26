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
import re
import textwrap

from _harness import check, report, section

import agents
from llm import _ANGLE_TYPOS, _BARE_HELPERS

#: Minimum parseable code blocks per builder. geometryAgent carries the whole
#: Fusion cheatsheet; materialsAgent has one narrow job and one snippet.
MIN_BLOCKS = {"geometryAgent": 5, "materialsAgent": 1}


def _parse(lines):
    body = textwrap.dedent("\n".join(lines))
    try:
        return body, ast.parse(body)
    except SyntaxError:
        return None


def code_blocks(text):
    """Every run of lines in the prompt that parses as Python.

    Telling code from prose in a prompt is a heuristic, and the obvious one —
    "take each indented region and parse it" — silently drops the blocks that
    matter most here. The cheatsheet interleaves prose and code at the same
    indent (a heading, two lines of explanation, then the example), so a whole
    region fails to parse and gets skipped, taking the REVOLVE example with
    it. That is a test that cannot fail on the code it exists to check.

    So: within each region, find the longest contiguous run that parses,
    then keep searching the remainder. Prose is skipped; code is not.
    """
    regions, current = [], []
    for line in text.splitlines() + [""]:
        if line.strip() and line.startswith("  "):
            current.append(line)
        elif current:
            regions.append(current)
            current = []

    blocks = []
    for region in regions:
        start = 0
        while start < len(region):
            best = None
            for end in range(len(region), start + 1, -1):   # longest first
                found = _parse(region[start:end])
                if found and any(isinstance(n, (ast.Assign, ast.Expr, ast.For,
                                                ast.If, ast.FunctionDef))
                                 for n in found[1].body):
                    best = (found, end)
                    break
            if best:
                blocks.append(best[0])
                start = best[1]
            else:
                start += 1
    return blocks


for name, minimum in MIN_BLOCKS.items():
    text = agents.AGENTS[name].INSTRUCTIONS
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


# Calls with no numeric coordinates are the signature line — `poly(sketch,
# [(x,y), ...])` — not examples, so they carry nothing to validate.
poly_calls = [pts for pts in
              (poly_points(a) for a in re.findall(r"poly\(\s*\w+\s*,\s*\[([^\]]+)\]", geo))
              if pts]
check("poly() examples with real coordinates are present",
      len(poly_calls) >= 2, f"{len(poly_calls)} examples")

for i, coords in enumerate(poly_calls, 1):
    label = f"example {i} {coords}"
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

check("it warns that a base at x=0 makes a cone",
      "makes a cone" in geo or "not a taper" in geo)

section("units guidance survives")
check("states internal units are centimetres", "CENTIMETRES" in geo.upper())
check("distinguishes mm() from val_mm()", "NOT interchangeable" in geo)

section("a feature-creating recipe must fetch its own collection")
# The HOLE recipe used `ext` from the far-away EXTRUDE block, so an agent
# copying it got NameError: ext. Every run_script gets a fresh namespace, which
# makes any cross-block shorthand a trap — and holes are the most-copied recipe
# in the sheet. The rule: if a block calls ext.createInput / ext.add, it has to
# assign `ext` itself.
for body, _ in code_blocks(geo):
    if not re.search(r"\bext\.(createInput|add)\b", body):
        continue
    first = body.strip().splitlines()[0][:56]
    check(f"  block gets its own `ext`: {first}",
          re.search(r"^\s*ext\s*=", body, re.M) is not None)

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

raise SystemExit(report())
