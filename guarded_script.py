"""
guarded_script.py — the `script` tool's harness half (FRONTIER.md 6.1, MAX-45).

The escape hatch for when no catalog action fits: the vase's ribs failed for
lack of one. The agent writes kernel Python and DECLARES the change it makes
(`expect`); the kernel runs it in its own transaction and checks the declared
postconditions inside it (`kernel/athena_kernel/guard.py`), so a violated one
rolls the script back with the numbers. This file is what is on Intuition CAD's side
of that boundary, and it has no model and no CAD:

    the declaration the tool takes, and the sentence a result is told in
    the SHAPE of a script (which kernel calls it makes, in order), and the log
    of those shapes, so a pattern that recurs becomes a catalog or core-API
    candidate (`python guarded_script.py` lists them)

A script that succeeds is a recipe entry whose action is `script`, with the code
and the declaration as its args, so `rewind`, `undo` and a reopened `.athena`
file replay it like any other step. Its postconditions are checked again on
every replay: a change earlier in the recipe that breaks what the script
declared makes the replay fail, naming the script, instead of silently building
a different part.
"""

from __future__ import annotations

import ast
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

#: The recipe action id a script is recorded under. Not a catalog action: the
#: catalog's operations are typed, and a script is the thing they are not.
ACTION = "script"

#: Where shapes are appended, beside the ledger in the log directory.
LOG_NAME = "script_shapes.jsonl"

#: Names a script can use without importing them (the kernel's `script_globals`
#: that are modules or namespaces). A call through one is named in full; a call
#: on anything else (a variable) is named by its method alone.
NAMESPACES = ("Part", "App", "math", "ops", "model", "helpers", "assembly",
              "measure", "pick")

#: Shapes seen this many times are reported as candidates by `recurring`.
CANDIDATE_MIN = 3

EXPECT_HELP = """\
`expect` is the change this script makes, declared. After it runs the kernel
checks it; a miss rolls the whole script back and says why with the numbers.
  volume    REQUIRED. "increase" | "decrease" | "same" | "any", or an object
            {"change": ..., "body": name, "min_delta_mm3": n, "max_delta_mm3": n,
            "min_mm3": n, "max_mm3": n} to bound the amount. Of the whole
            design, or of `body`. "any" is a declaration too, and is logged.
  bodies    how many bodies there are AFTERWARDS: a number, or {"delta": n} or
            {"min": n, "max": n}. Left out: the count must not change.
  bbox      [{"body": name, "x": [min, max], "y": [...], "z": [...]}]: extents
            in mm, either end null. Left out: not checked.
  lumps     {"count": pieces, "body": name}. Left out: no body you touched may
            end in more disjoint pieces than it had.
  openings  "same" | "added" | "lost" | "any": the through-holes of the bodies
            you touched. Left out: they must stay the same.
ALWAYS CHECKED: every body you touched is a valid solid.
The script runs with the kernel's names already in scope (`ops`, `pick`,
`measure`, `model`, `Part`, `App`, `V`, `add_body`, `set_body`, `body`, ...)."""


def check_declaration(expect) -> str:
    """Why a declaration cannot be sent, or ''. The kernel reads the rest."""
    if not isinstance(expect, dict) or not expect:
        return ("`expect` is required: declare the change this script makes. "
                "At least `volume` (increase, decrease, same or any).")
    if "volume" not in expect:
        return ("`expect.volume` is required: say which way the volume moves "
                "(increase, decrease, same), or `any` if it genuinely cannot "
                "be said.")
    return ""


def result_text(response: dict, *, clip=lambda s, n=1800: str(s)[-n:]) -> tuple[str, bool]:
    """(text, is_error) for the model, from the kernel's reply to a guarded run."""
    post = response.get("postconditions") or {}
    if response.get("status") == "success":
        measured = post.get("measured") or {}
        vol = measured.get("volume_mm3") or {}
        said = ""
        if "before" in vol:
            said = (f" Volume {vol['before']:g} -> {vol['after']:g} mm3"
                    + (f" ({vol['delta']:+g})" if "delta" in vol else "") + ".")
        out = (response.get("stdout") or "").strip()
        return ("OK, and every declared postcondition held." + said
                + (f"\nstdout: {clip(out, 600)}" if out else "")), False
    if post.get("violated"):
        return ("ROLLED BACK: the script ran but its postconditions were not "
                "met, and the part is exactly as it was.\n- "
                + "\n- ".join(post["violated"])
                + "\nFix the script, or correct `expect` if the declaration "
                  "was wrong, and send it again."), True
    return f"FAILED, and the part is unchanged: {clip(response.get('error'))}", True


# ─── the shape of a script ──────────────────────────────────────────────────

def _call_name(node: ast.Call) -> str:
    fn = node.func
    if isinstance(fn, ast.Name):
        return fn.id
    if not isinstance(fn, ast.Attribute):
        return "<call>"
    chain, base = [fn.attr], fn.value
    while isinstance(base, ast.Attribute):
        chain.append(base.attr)
        base = base.value
    if isinstance(base, ast.Name) and base.id in NAMESPACES:
        return ".".join([base.id] + chain[::-1])
    return "." + fn.attr                  # a method on a value: `s.makeFillet`


def shape(code: str) -> dict:
    """What a script does, without its numbers: the calls it makes, in the
    order they finish (an argument's call before the call it feeds), repeats
    counted. Two scripts that differ only in sizes share a shape.

    {"calls": ["Part.makeBox x2", ".cut", "add_body"], "key": "a1b2c3d4e5",
     "lines": 4}. A script that does not parse has the shape ["<syntax error>"].
    """
    try:
        tree = ast.parse(code or "")
    except SyntaxError:
        return {"calls": ["<syntax error>"], "key": "syntax", "lines": 0}
    calls = sorted((n for n in ast.walk(tree) if isinstance(n, ast.Call)),
                   key=lambda n: (n.end_lineno, n.end_col_offset))
    names = [_call_name(c) for c in calls]
    runs: list[list] = []
    for name in names:
        if runs and runs[-1][0] == name:
            runs[-1][1] += 1
        else:
            runs.append([name, 1])
    shown = [n if k == 1 else f"{n} x{k}" for n, k in runs]
    key = hashlib.sha1(";".join(shown).encode()).hexdigest()[:10]
    return {"calls": shown, "key": key,
            "lines": len([ln for ln in (code or "").splitlines() if ln.strip()])}


def log(log_dir, *, run: str, code: str, expect, outcome: str,
        violated: list[str] | None = None) -> bool:
    """Append one script's shape and what became of it. Never raises."""
    volume = (expect or {}).get("volume") if isinstance(expect, dict) else None
    if isinstance(volume, dict):
        volume = volume.get("change")
    row = {"at": datetime.now().isoformat(timespec="seconds"), "run": run,
           **shape(code), "outcome": outcome,
           "volume": volume if isinstance(volume, str) else None,
           "violated": sorted({v.split(":")[0] for v in (violated or [])})}
    try:
        with open(Path(log_dir) / LOG_NAME, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, sort_keys=True) + "\n")
        return True
    except OSError:
        return False


def read(log_dir) -> list[dict]:
    """Every readable row. A line that does not parse is skipped."""
    try:
        text = (Path(log_dir) / LOG_NAME).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return []
    rows = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("key"):
            rows.append(row)
    return rows


def recurring(rows: list[dict], minimum: int = CANDIDATE_MIN) -> list[dict]:
    """Shapes that recur, most often first: each a candidate for a catalog
    action or a core-API function. Counts every use, and how many held."""
    by_key: dict[str, dict] = {}
    for r in rows:
        e = by_key.setdefault(r["key"], {"key": r["key"], "calls": r.get("calls"),
                                         "uses": 0, "held": 0, "runs": set(),
                                         "violated": {}})
        e["uses"] += 1
        e["held"] += r.get("outcome") == "ok"
        e["runs"].add(r.get("run"))
        for v in r.get("violated") or []:
            e["violated"][v] = e["violated"].get(v, 0) + 1
    out = [dict(e, runs=len(e["runs"])) for e in by_key.values() if e["uses"] >= minimum]
    return sorted(out, key=lambda e: (-e["uses"], e["key"]))


def main(argv=None) -> int:
    import llm
    rows = read(llm.LOG_DIR)
    found = recurring(rows)
    print(f"{len(rows)} script(s) logged; {len(found)} shape(s) used "
          f"{CANDIDATE_MIN}+ times.")
    for e in found:
        miss = (", missed: " + ", ".join(f"{k} x{v}" for k, v in sorted(e["violated"].items()))
                if e["violated"] else "")
        print(f"  {e['uses']:>3}x in {e['runs']} run(s), {e['held']} held{miss}\n"
              f"      {' > '.join(e['calls'] or [])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
