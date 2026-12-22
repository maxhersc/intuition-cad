"""edit_stream.py — the local edit stream: what happened to every edit, on disk.

FRONTIER.md §6.8, "The edit stream", part 1 (MAX-33). `edit_record` keeps each
edit and what the user did with it on the design's session; this file also
appends ONE ROW PER EVENT to `edits.jsonl` beside the run ledger
(`llm.LOG_DIR`, so `AI_CAD_LOG_DIR` relocates it and the test suite never
touches the real one). Nothing is asked: the rows are written where the edit's
status changes (`pipeline._record_edit`, `decide_edit`, `undo`, a rebuild), by
comparing statuses before and after, so a new way of changing one is covered
without a new call.

NOTHING LEAVES THE MACHINE. There is no upload and no network here, and
whether this stream ever is shared is undecided (FRONTIER.md Q13, MAX-36). Until
it is, a row holds no more than the ledger already does:

  at, design      when, and the session id (plus the `.athena` file's stem)
  edit, n, kind   "e3", its place, fast | rewind | amend
  event           proposed | accepted | rejected | reverted | undone | superseded
  how             explicit | implicit | lead | newer ("" for proposed)
  actions         the recipe actions it added, removed or changed, each with
                  its slots as NUMBERS (a changed slot as from/to); a text slot
                  is recorded as "<text>", because a name or a label is the
                  user's words
  parameters      the parameters moved, numbers only, the same way
  measured        size and volume before and after
  faces           how many faces were picked (not which)
  config          the models and condition (`ledger.config_now`)

The words of the request are NOT stored, nor the plan or recipe.

The user's controls: `read` shows every row, `delete` removes them (all or one
design's), `python edit_stream.py` summarises and `--rows`, `--delete` do the
rest. `AI_CAD_EDIT_STREAM=0` stops it being written at all.

A hand change after an edit is NOT recorded: the edit module has no way to tell
one from another change made in the CAD (not built; see the PR).
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

import portable

import edit_record
import ledger
import llm

STREAM_NAME = "edits.jsonl"
#: What a text slot is recorded as.
TEXT = "<text>"
#: The events a row can carry. A status the record can reach, and "proposed".
PROPOSED = "proposed"
EVENTS = (PROPOSED, edit_record.ACCEPTED, edit_record.REJECTED,
          edit_record.REVERTED, edit_record.UNDONE, edit_record.SUPERSEDED)


def enabled() -> bool:
    return os.environ.get("AI_CAD_EDIT_STREAM", "1").strip().lower() not in {
        "0", "off", "false", "no"}


def path(log_dir: Path | None = None) -> Path:
    return (Path(log_dir) if log_dir is not None else llm.LOG_DIR) / STREAM_NAME


# ── rows ─────────────────────────────────────────────────────────────────

def _plain(value):
    """A slot value with its words taken out: numbers stay, text is `<text>`."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return TEXT


def _slots(args: dict | None) -> dict:
    return {str(k): _plain(v) for k, v in (args or {}).items()}


def actions_of(diff: dict | None, before_recipe: list | None = None,
               after_recipe: list | None = None) -> list[dict]:
    """The diff's recipe actions as rows. With the recipes (known when an edit
    is proposed) an added or removed action carries its slots too."""
    out = []
    for a in (diff or {}).get("actions") or []:
        item = {"change": a.get("change"), "action": a.get("action")}
        if a.get("change") == "changed":
            item["slots"] = [{"slot": s.get("slot"), "from": _plain(s.get("from")),
                              "to": _plain(s.get("to"))} for s in a.get("slots") or []]
        else:
            recipe, n = ((after_recipe, a.get("after_n")) if a.get("change") == "added"
                         else (before_recipe, a.get("before_n")))
            if recipe and n and 0 < n <= len(recipe):
                item["slots"] = _slots((recipe[n - 1] or {}).get("args"))
        out.append(item)
    return out


def make_row(event: str, edit: dict, *, design: str, name: str = "",
             before_recipe: list | None = None,
             after_recipe: list | None = None, config: dict | None = None) -> dict:
    """One row for *event* on *edit* (a record, as `edit_record` keeps it)."""
    diff = edit.get("diff") or {}
    measured = diff.get("measured") or {}
    return {
        "at": datetime.now().isoformat(timespec="seconds"),
        "design": design, "name": name,
        "edit": edit.get("id"), "n": edit.get("n"),
        "kind": edit.get("kind"), "level": edit.get("level"),
        "event": event, "how": edit.get("how") or "",
        "actions": actions_of(diff, before_recipe, after_recipe),
        "parameters": [{"name": p.get("name"), "from": _plain(p.get("from")),
                        "to": _plain(p.get("to"))}
                       for p in diff.get("parameters") or []],
        "measured": {"size_mm": measured.get("size_mm"),
                     "volume_cm3": measured.get("volume_cm3")},
        "faces": len(edit.get("faces") or []),
        "config": config if config is not None else ledger.config_now(),
    }


def record(row: dict, log_dir: Path | None = None) -> bool:
    """Append one row. Never raises; returns whether it was written."""
    if not enabled():
        return False
    try:
        target = path(log_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, sort_keys=True, default=str) + "\n")
        return True
    except Exception:       # noqa: BLE001 — a stream is never worth a raise
        return False


# ── the hook ─────────────────────────────────────────────────────────────

def statuses(edits: list[dict] | None) -> dict[str, str]:
    """Each edit's id -> status. Taken before a change and handed to `log_changes`."""
    return {str(e.get("id")): str(e.get("status")) for e in edits or []}


def log_changes(sess, before: dict[str, str], *, before_recipe: list | None = None,
                after_recipe: list | None = None,
                log_dir: Path | None = None) -> int:
    """Write a row for every edit of *sess* that is new or changed status since
    *before* (`statuses`). Returns how many rows were written. Never raises.

    A new edit is `proposed`, and ANY other edit that moved at the same time
    (an implicit accept of the one before it) gets its own row. Demo edits are
    not the user's and are skipped.
    """
    if not enabled():
        return 0
    try:
        config = ledger.config_now()
        design = str(getattr(sess, "id", "") or "")
        name = Path(sess.file).stem if getattr(sess, "file", None) else ""
        written = 0
        for e in sess.edits or []:
            if e.get("demo"):
                continue
            was = before.get(str(e.get("id")))
            if was is None:
                events = [PROPOSED]
                if e.get("status") != edit_record.PENDING:
                    events.append(str(e.get("status")))
            elif was != e.get("status"):
                events = [str(e.get("status"))]
            else:
                continue
            for event in events:
                row = make_row(event, e, design=design, name=name,
                               before_recipe=before_recipe if event == PROPOSED else None,
                               after_recipe=after_recipe if event == PROPOSED else None,
                               config=config)
                written += record(row, log_dir)
        return written
    except Exception:       # noqa: BLE001
        return 0


# ── the user's view ──────────────────────────────────────────────────────

def read(log_dir: Path | None = None) -> list[dict]:
    """Every readable row, oldest first. A line that does not parse is skipped."""
    try:
        text = path(log_dir).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return []
    rows = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def delete(design: str | None = None, log_dir: Path | None = None) -> int:
    """Delete the records: all of them, or only the design with this session id.
    Returns how many rows went."""
    rows = read(log_dir)
    keep = [r for r in rows if design is not None and r.get("design") != design]
    gone = len(rows) - len(keep)
    target = path(log_dir)
    try:
        if not keep:
            target.unlink(missing_ok=True)
        else:
            tmp = target.with_suffix(".tmp")
            tmp.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in keep),
                           encoding="utf-8")
            portable.replace(tmp, target)
    except OSError:
        return 0
    return gone


def outcomes(rows: list[dict]) -> dict[tuple[str, str], dict]:
    """Each edit's latest row, keyed (design, edit id), carrying its actions.

    Only the proposal row has the actions' slots, but every row has the action
    ids, which is all the counts need, so the latest row is enough.
    """
    last: dict[tuple[str, str], dict] = {}
    for r in rows:
        last[(str(r.get("design")), str(r.get("edit")))] = r
    return last


def summary(rows: list[dict]) -> dict[str, dict[str, int]]:
    """Per action id, the edits that touched it by where each one ended:
    {action: {proposed, accepted, rejected, reverted, undone, superseded}}.
    An edit still `proposed` is waiting for a decision. An edit that touches an
    action twice counts once for it."""
    out: dict[str, dict[str, int]] = {}
    for r in outcomes(rows).values():
        for action in {a.get("action") for a in r.get("actions") or []}:
            if not action:
                continue
            counts = out.setdefault(str(action), {e: 0 for e in EVENTS})
            counts[r.get("event") if r.get("event") in counts else PROPOSED] += 1
    return out


def format_summary(rows: list[dict]) -> list[str]:
    """The summary as a table, plus the edits no action was recorded for."""
    last = outcomes(rows)
    lines = [f"{len(rows)} event(s) on {len(last)} edit(s)."]
    table = summary(rows)
    if table:
        cols = [e for e in EVENTS]
        head = f"{'action':<26}" + "".join(f"{c[:9]:>11}" for c in cols)
        lines += ["", head]
        for action in sorted(table):
            lines.append(f"{action:<26}" + "".join(f"{table[action][c]:>11}"
                                                   for c in cols))
    bare = sum(1 for r in last.values() if not r.get("actions"))
    if bare:
        lines.append(f"\n{bare} edit(s) changed no recipe action (a parameter only "
                     "or nothing measurable).")
    return lines


def main(argv: list[str] | None = None) -> int:
    """`python edit_stream.py` — what you did with the edits Intuition CAD proposed."""
    import argparse

    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("--log-dir", default=None,
                        help="where the run logs live (default: self_correction_logs/)")
    parser.add_argument("--rows", action="store_true",
                        help="print every record instead of the summary")
    parser.add_argument("--delete", action="store_true",
                        help="delete the records (all, or only --design's)")
    parser.add_argument("--design", default=None,
                        help="with --delete: only this design's session id")
    args = parser.parse_args(argv)
    log_dir = Path(args.log_dir) if args.log_dir else None

    if args.delete:
        n = delete(args.design, log_dir)
        print(f"Deleted {n} record(s)"
              + (f" of design {args.design}" if args.design else "")
              + f" from {path(log_dir)}.")
        return 0
    rows = read(log_dir)
    if not rows:
        print(f"No edits recorded yet ({path(log_dir)}).")
        print("A record is appended whenever an edit is proposed, accepted, "
              "rejected, undone or reverted. Nothing leaves this machine.")
        return 0
    if args.rows:
        for r in rows:
            print(json.dumps(r, sort_keys=True))
        return 0
    for line in format_summary(rows):
        print(line)
    print(f"\nRecords: {path(log_dir)}  (--rows shows them, --delete removes them)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
