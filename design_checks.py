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

def blocking_texts(findings: list[Finding]) -> list[str]:
    """The findings the harness enforces, as review issues."""
    return [f"{f.code}: {f.text}" for f in findings if f.blocking]
