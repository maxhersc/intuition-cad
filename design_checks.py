"""What the one agent's `check` says about the solids, and two helpers the
recipe replay reads parameters with.

This file was the ten-agent pipeline's rulebook: ~9,900 lines of design rules
as arithmetic over a plan dict and a state dict (proportions, families,
finishing, the D1-D9 rubric), run by the design gate, the geometry review and
the shadow workspace. The pipeline was removed (PIPELINE_REMOVAL.md) and the
rulebook with it; its history is in `docs/notes/design-checks.md`. What is left:

  * `physical_findings`: facts about the solids the one agent's `check`
    reports, never a rule about what a part should be, never blocking;
  * `_dim_name` and `_eval_coord`: a parameter name reduced for comparison and
    a coordinate evaluated over a plan's own parameters (`recipe_runs`,
    `rewind_edit`);
  * `Finding` and `blocking_texts`.

No model and no CAD.
"""

import ast
import re
from dataclasses import dataclass

@dataclass(frozen=True)
class Finding:
    """One measured fact about a plan or a built part.

    *code* is the D1–D9 rubric code, so a finding lands in the same vocabulary
    the reviewers already use rather than inventing a second one.
    """

    code: str
    text: str
    blocking: bool = False

def _eval_coord(text: str, params: dict) -> float | None:
    """One coordinate, which may be a number, a parameter name, or arithmetic.

    Evaluated over the plan's OWN parameter table and nothing else, so no
    number is ever invented: a name the plan never declared makes the whole
    coordinate unreadable, and the point is dropped exactly as it was before.
    Parsed with `ast` rather than `eval` — these strings are written by a
    model, and a step is prose that happens to contain brackets.
    """
    text = text.strip()
    if not text:
        return None
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError:
        return None

    def walk(node):
        if isinstance(node, ast.Constant):
            return float(node.value) if isinstance(node.value, (int, float)) \
                and not isinstance(node.value, bool) else None
        if isinstance(node, ast.Name):
            # A COORDINATE MAY BE ZERO OR NEGATIVE. This read through
            # `_number`, which only passes a positive size, so on a box built
            # round the origin a parameter like `usb_c_y = 0` or `eth_x = -20`
            # was unreadable: the builder's `center_y_mm: "usb_c_y"` was
            # refused as not a number (20261011_080957), and every point
            # naming one was dropped from the checks without a word.
            found = params.get(_dim_name(node.id))
            if isinstance(found, bool) or not isinstance(found, (int, float)):
                return None
            return float(found) if found == found and abs(found) != float("inf") else None
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd,
                                                                 ast.USub)):
            inner = walk(node.operand)
            if inner is None:
                return None
            return -inner if isinstance(node.op, ast.USub) else inner
        if isinstance(node, ast.BinOp) and isinstance(
                node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            left, right = walk(node.left), walk(node.right)
            if left is None or right is None:
                return None
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            return left / right if right else None
        return None

    return walk(tree.body)

def _dim_name(name) -> str:
    """A dimension name reduced for comparison: case and separators only."""
    return re.sub(r"[^a-z0-9]", "", str(name).lower())

def physical_findings(state: dict | None) -> list[Finding]:
    """What the one agent's `check` reports from the state: facts about the
    solids, never a rule about what a part should be. Never blocking.

    The rest of this file is the ten-agent pipeline's rulebook, written for
    models that missed what they had not been told to look for (a fillet pass,
    a family's proportions, a plan's markers). The one agent runs on Sonnet or
    Opus with no plan dict and no families: in every benchmark run through
    2026-11-28 the only findings it ever saw were a Fusion add-in message
    (147 runs) and "no fillet anywhere" blocking `done` (116 runs), which made
    gearboxes round edges to get past it. A body in several pieces is a fact
    worth saying; whether it matters is the model's call.
    """
    findings = []
    for body in (state or {}).get("bodies") or []:
        if not isinstance(body, dict):
            continue
        lumps = body.get("disjoint_lumps")
        if isinstance(lumps, int) and not isinstance(lumps, bool) and lumps > 1:
            findings.append(Finding(
                "pieces",
                f"'{body.get('name', '?')}' is one body in {lumps} disconnected "
                f"pieces: they share no material.",
                blocking=False))
        info = body.get("kind_info") or {}
        drift = info.get("shape_drift") or {}
        if body.get("kind") == "bought" and drift.get("drifted"):
            findings.append(Finding(
                "shape_drift",
                f"'{body.get('name', '?')}' is a bought part and differs from the library "
                f"part it stands for: {drift.get('text', '')}. A stand-in the brief asked "
                f"for is fine; a bought part's real shape is the library's.",
                blocking=False))
        if body.get("kind") == "bought" and info.get("unresolved"):
            findings.append(Finding(
                "shape_drift",
                f"'{body.get('name', '?')}' is a bought part stood in for "
                f"{info.get('stands_for')!r}, which could not be read: "
                f"{info['unresolved']}. Its shape is not compared with anything.",
                blocking=False))
    return findings

#: How many bodies the wall line names one by one; the rest are counted, with
#: the least of them, so a design of thirty bodies stays one readable line.
FACT_WALLS = 6
#: How many overlapping pairs are named one by one.
FACT_PAIRS = 6


def facts_on() -> bool:
    """Whether `check` says what it measured unasked (`measured_facts`).
    `AI_CAD_FACTS=1` or `0` decides; unset, it is on for the product and off in
    a research arm (`ATHENA_ARM`), which stays what it was measured as (the
    same rule as `one_agent.held_gate`)."""
    import os
    value = os.environ.get("AI_CAD_FACTS", "").strip()
    if value in ("0", "1"):
        return value == "1"
    return not os.environ.get("ATHENA_ARM", "").strip()


def _place(point) -> str:
    try:
        return "(" + ", ".join(f"{float(c):.1f}".rstrip("0").rstrip(".")
                               if abs(float(c)) >= 0.05 else "0"
                               for c in point) + ")"
    except (TypeError, ValueError):
        return "(?)"


def measured_facts(state: dict | None, measure) -> list[str]:
    """What `check` measures WITHOUT being asked: every pair of bodies that
    share volume as built, and the thinnest wall of each made body, each with
    where. Facts with no threshold and no verdict; never blocking.

    The 2026-12-04 diagnosis (`/Users/Shared/athena-bench/quality/
    DIAGNOSIS.md`) found the largest group of scorer failures were faults the
    kernel answers in one call and the model never asked about: a 0.40 mm
    floor under a screw in a hub, a servo sunk 14.5 mm3 into its pocket, an
    output shaft sunk 143.8 mm3 into a boss. *measure* is `llm.measure` (or a
    fake); a measurement that cannot be made is said NOT MEASURED, never
    silence and never an exception.
    """
    bodies = [b for b in (state or {}).get("bodies") or [] if isinstance(b, dict)]
    if not bodies:
        return []
    library = {b.get("name") for b in bodies
               if b.get("library") or b.get("kind") == "hardware"}
    lines = []
    try:
        got = measure("interference") or {}
        pairs = [p for p in got.get("pairs") or [] if isinstance(p, dict)]
        thread = [p for p in pairs if p.get("a") in library or p.get("b") in library]
        rest = sorted((p for p in pairs if p not in thread),
                      key=lambda p: -float(p.get("volume_mm3") or 0))

        def pair(p):
            parts = (p.get("a_component"), p.get("b_component"))
            where = (f" [parts {parts[0]} / {parts[1]}]" if all(parts)
                     and parts[0] != parts[1] else
                     f" [both in {parts[0]}]" if parts[0] else "")
            return (f"{p.get('a')} and {p.get('b')} {float(p.get('volume_mm3') or 0):.1f} "
                    f"mm3 near {_place(p.get('centroid_mm') or ())}{where}")
        if rest:
            line = ("Bodies that share volume as built: "
                    + "; ".join(pair(p) for p in rest[:FACT_PAIRS])
                    + (f"; and {len(rest) - FACT_PAIRS} more pair(s)"
                       if len(rest) > FACT_PAIRS else ""))
        else:
            line = "No two bodies share volume as built"
        if thread:
            line += (f" ({len(thread)} library fastener overlap(s) with what they "
                     f"screw into left out: no thread is modelled)")
        lines.append(line + ".")
    except Exception as exc:    # noqa: BLE001 — a fact that could not be measured
        lines.append(f"Shared volume as built: NOT MEASURED ({exc}).")
    try:
        got = measure("wall_thickness") or {}
        per = got.get("bodies") if isinstance(got.get("bodies"), list) else [got]
        found = sorted((w for w in per if isinstance(w, dict)
                        and w.get("min_mm") is not None),
                       key=lambda w: float(w["min_mm"]))
        reached = {w.get("body") for w in found}
        missed = [w.get("body") for w in per if isinstance(w, dict)
                  and w.get("body") and w.get("body") not in reached]
        missed += [b for b in got.get("cut_short") or [] if b not in missed
                   and b not in reached]
        named = [f"{w.get('body')} {float(w['min_mm']):.2f} mm at "
                 f"{_place(w.get('at_mm') or ())}" for w in found[:FACT_WALLS]]
        line = ("Thinnest wall of each made body (sampled: a wall the rays miss "
                "reads thicker, never thinner): "
                + ("; ".join(named) if named else "none found"))
        if len(found) > FACT_WALLS:
            line += (f"; {len(found) - FACT_WALLS} more body(ies), each at least "
                     f"{float(found[FACT_WALLS]['min_mm']):.2f} mm")
        if missed:
            line += "; not reached in the time limit: " + ", ".join(missed)
        passed = [f"{k.get('body')} ({k.get('kind')})" for k in got.get("skipped_kind") or []
                  if isinstance(k, dict) and k.get("body") not in library]
        if passed:
            line += "; not measured, not made here: " + ", ".join(passed)
        lines.append(line + ".")
    except Exception as exc:    # noqa: BLE001
        lines.append(f"Thinnest wall: NOT MEASURED ({exc}).")
    # How each body is made, measured for the bodies that SAY (`add_body(process=)`;
    # TOPOLOGY.md section 12): nothing is asked of a body that states no process.
    stated = [b.get("name") for b in bodies
              if b.get("process") in ("machined", "cast", "molded")]
    if stated:
        try:
            got = measure("make") or {}
            said = [r for r in got.get("bodies") or [] if isinstance(r, dict)
                    and r.get("body") in stated]
            words = []
            for r in said:
                if not r.get("measured"):
                    words.append(f"{r.get('body')} ({r.get('process')}): "
                                 f"{r.get('note') or 'NOT MEASURED'}")
                elif r.get("process") in ("molded", "cast"):
                    words.append(f"{r['body']} ({r['process']}) pulled {r.get('pull')}: "
                                 f"{r.get('undercut_mm2', 0):g} mm2 undercut, "
                                 f"{r['pulls'][0]['draft_bands']['under_0.5_deg_mm2']:g} mm2 "
                                 f"under 0.5 deg of draft")
                else:
                    sharp = r.get("sharp_inside_corners")
                    words.append(f"{r['body']} (machined): {r.get('unreachable_mm2', 0):g} "
                                 f"mm2 no tool axis reaches"
                                 + (f", {sharp} sharp inside corner(s) no tool cuts sharp"
                                    if isinstance(sharp, int) else ""))
            if words:
                lines.append("How the bodies that state a process can be made (sampled; "
                             "`simulate make` gives places): " + "; ".join(words) + ".")
        except Exception as exc:    # noqa: BLE001
            lines.append(f"How the bodies can be made: NOT MEASURED ({exc}).")
    return lines


def blocking_texts(findings: list[Finding]) -> list[str]:
    """The findings the harness enforces, as review issues."""
    return [f"{f.code}: {f.text}" for f in findings if f.blocking]
