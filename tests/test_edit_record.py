"""An edit is a record, a diff the user can judge, and a decision that is kept.

FRONTIER.md §6.10 step 1: after the lead changes the part, the user sees what
changed (which recipe actions were added, removed or changed, and the size
before and after) and accepts it, rejects it, or goes back to an earlier edit.
Each decision is outcome data (§6.8), so it is written into the record.

`edit_record` is pure functions over dicts: no model, no CAD. The fixture is
the Pi 5 case's own recipe (22 actions), so the diffs are made from the
shape a real build has: one `[user_parameters]` entry, an enclosure, ports.

Half of this module is what must NOT happen: an entry that only moved is not a
change, a rejected edit cannot be rejected again, an accepted one is not
rejected (it is reverted), a decision on an edit that is gone is refused, and
no decision writes anything before the caller says the part is where it asked.
"""

import copy
import json

from _harness import ROOT, check, report, section

import edit_record as er

PI = json.loads((ROOT / "tests" / "fixtures"
                 / "pi5_case_20261014_000458.json").read_text(encoding="utf-8"))
RECIPE = PI["recipe"]
PLAN = PI["plan"]


def body(name, lo, hi, vol, holes=0):
    return {"name": name, "volume_cm3": vol, "through_holes": holes,
            "bounding_box_mm": {"min": lo, "max": hi}}


STATE = {"bodies": [body("Base", [0, 0, 0], [92, 62, 26], 40.0, 1),
                    body("Lid", [0, 0, 26], [92, 62, 28], 11.6, 1)]}


def edited(recipe, index, **slots):
    out = copy.deepcopy(recipe)
    out[index]["args"].update(slots)
    return out


def record(n=1, kind="rewind", after=None, before_state=STATE, after_state=STATE,
           before=None):
    before = RECIPE if before is None else before
    return er.new_record(n=n, kind=kind, request="make the hole 4 mm", faces=[],
                         before_recipe=before, before_plan=PLAN,
                         after_recipe=after if after is not None else before,
                         before_state=before_state, after_state=after_state)


# ── measuring ────────────────────────────────────────────────────────────
section("measure: sizes come from the bounding boxes, and nothing is guessed")

m = er.measure(STATE)
check("each body keeps its own size", [b["size_mm"] for b in m["bodies"]]
      == [[92, 62, 26], [92, 62, 2]], m["bodies"])
check("the overall size is the union box", m["size_mm"] == [92, 62, 28], m["size_mm"])
check("the volume is the sum", abs(m["volume_cm3"] - 51.6) < 1e-9, m["volume_cm3"])
check("holes are carried", [b["holes"] for b in m["bodies"]] == [1, 1])
empty = er.measure(None)
check("no state is no bodies, no size", empty["bodies"] == [] and empty["size_mm"] is None
      and empty["volume_cm3"] is None, empty)
bare = er.measure({"bodies": [{"name": "X"}]})
check("a body with no box leaves its size None rather than zero",
      bare["bodies"][0]["size_mm"] is None and bare["size_mm"] is None, bare)
bad = er.measure({"bodies": [{"name": "X", "volume_cm3": True,
                              "through_holes": True,
                              "bounding_box_mm": {"min": [0, 0, 0], "max": ["a", 1, 1]}}]})
check("a bool is not a number and text is not a coordinate",
      bad["bodies"][0]["volume_cm3"] is None and bad["bodies"][0]["holes"] is None
      and bad["bodies"][0]["size_mm"] is None, bad)

section("diff_measures: what moved, and silence when nothing did")

taller = {"bodies": [body("Base", [0, 0, 0], [92, 62, 30], 44.0, 1),
                     body("Lid", [0, 0, 30], [92, 62, 32], 11.6, 1)]}
d = er.diff_measures(er.measure(STATE), er.measure(taller))
check("a taller part is a changed size", d["changed"] and d["size_mm"]["before"]
      == [92, 62, 28] and d["size_mm"]["after"] == [92, 62, 32], d["size_mm"])
check("only the bodies that changed are listed",
      [b["name"] for b in d["bodies"]] == ["Base"], d["bodies"])
check("the unchanged lid is not reported as moved", all(b["name"] != "Lid"
      for b in d["bodies"]))
same = er.diff_measures(er.measure(STATE), er.measure(copy.deepcopy(STATE)))
check("an identical part is not changed", not same["changed"] and same["bodies"] == [])
noise = copy.deepcopy(STATE)
noise["bodies"][0]["volume_cm3"] += 0.0001
noise["bodies"][0]["bounding_box_mm"]["max"][0] += 0.004
check("float noise under the tolerance is not a change",
      not er.diff_measures(er.measure(STATE), er.measure(noise))["changed"])
holed = copy.deepcopy(STATE)
holed["bodies"][1]["through_holes"] = 5
check("more holes alone is a change to that body",
      [b["name"] for b in er.diff_measures(er.measure(STATE),
                                           er.measure(holed))["bodies"]] == ["Lid"])
extra = copy.deepcopy(STATE)
extra["bodies"].append(body("Stand", [0, 0, 0], [10, 10, 10], 1.0))
d = er.diff_measures(er.measure(STATE), er.measure(extra))
check("a new body is `added`, with its measure", d["bodies"][0]["change"] == "added"
      and d["bodies"][0]["after"]["size_mm"] == [10, 10, 10], d["bodies"])
d = er.diff_measures(er.measure(extra), er.measure(STATE))
check("a body that went is `removed`", d["bodies"][0]["change"] == "removed", d["bodies"])
check("no state on either side does not raise",
      er.diff_measures(None, None)["changed"] is False)

# ── the recipe ───────────────────────────────────────────────────────────
section("diff_recipes: added, removed and changed, and nothing that only moved")

check("the fixture is a real recipe", len(RECIPE) == 22
      and RECIPE[0]["action"] == "user_parameters")
check("the same recipe differs in nothing", er.diff_recipes(RECIPE, RECIPE) == [])
check("a recipe with only seq and timeline bookkeeping changed differs in nothing",
      er.diff_recipes(RECIPE, [dict(e, seq=e["seq"] + 100, timeline_before=9,
                                    plan_step=3) for e in RECIPE]) == [])

hole = next(i for i, e in enumerate(RECIPE) if e["action"] == "hole")
wider = edited(RECIPE, hole, dia_mm=4.5)
c = er.diff_recipes(RECIPE, wider)
check("one number changed is one `changed` entry", len(c) == 1
      and c[0]["change"] == "changed" and c[0]["action"] == "hole", c)
check("it names the slot, old and new", c[0]["slots"] == [
    {"slot": "dia_mm", "from": 2.0, "to": 4.5}], c[0]["slots"])
check("and says it in words", "dia_mm 2 → 4.5" in c[0]["line"], c[0]["line"])
check("it carries the entry's number before and after (the lead's numbering)",
      c[0]["before_n"] == hole + 1 == c[0]["after_n"], c[0])

added = copy.deepcopy(RECIPE)
cb = {"seq": 500, "action": "counterbore",
      "args": {"body_name": "Lid", "dia_mm": 4.5, "depth_mm": 1.5}, "plan_step": 7}
added.insert(10, cb)
c = er.diff_recipes(RECIPE, added)
check("an inserted entry is one `added` entry, and the ones after it that only "
      "moved are not reported", len(c) == 1 and c[0]["change"] == "added", c)
check("its number is where it landed", c[0]["after_n"] == 11 and c[0]["before_n"] is None)
check("its line says what it is", c[0]["line"].startswith("added [counterbore]")
      and "dia_mm=4.5" in c[0]["line"], c[0]["line"])

gone = copy.deepcopy(RECIPE)
removed_entry = gone.pop(hole)
c = er.diff_recipes(RECIPE, gone)
check("a deleted entry is one `removed` entry", len(c) == 1
      and c[0]["change"] == "removed" and c[0]["before_n"] == hole + 1
      and c[0]["after_n"] is None, c)

both = copy.deepcopy(gone)
both.insert(3, cb)
kinds = sorted(x["change"] for x in er.diff_recipes(RECIPE, both))
check("an add and a remove in one edit are both reported", kinds == ["added", "removed"],
      kinds)

mixed = edited(RECIPE, hole, dia_mm=4.5)
mixed.insert(len(mixed), cb)
kinds = [x["change"] for x in er.diff_recipes(RECIPE, mixed)]
check("changed and added in one edit come out in recipe order",
      kinds == ["changed", "added"], kinds)

late = edited(RECIPE, hole, dia_mm=4.5)
late.insert(1, cb)
late.pop(len(late) - 2)
order = [(x["change"], x["after_n"], x["before_n"]) for x in er.diff_recipes(RECIPE, late)]
check("changes come out in the recipe's order: an add near the top before a "
      "change below it, and a removal where it was",
      [o[0] for o in order] == ["added", "changed", "removed"], order)

tiny_a = [{"action": "hole", "args": {"d": 1}}, {"action": "chamfer", "args": {"r": 1}}]
tiny_b = [{"action": "chamfer", "args": {"r": 2}}]
check("a removal that comes first is listed first, even beside the change after it",
      [x["change"] for x in er.diff_recipes(tiny_a, tiny_b)] == ["removed", "changed"],
      er.diff_recipes(tiny_a, tiny_b))

split = copy.deepcopy(RECIPE)
split[hole]["args"] = dict(split[hole]["args"], more_centers_mm=[[1, 2]])
c = er.diff_recipes(RECIPE, split)
check("a slot that appears is a change from nothing",
      c[0]["slots"][0] == {"slot": "more_centers_mm", "from": None, "to": [[1, 2]]}, c)
check("the diff did not touch its inputs", RECIPE == PI["recipe"] and split is not RECIPE)
check("no recipe on either side does not raise",
      er.diff_recipes(None, None) == [] and len(er.diff_recipes(None, RECIPE)) == 22)

section("parameters: the dimension that moved, found in the recipe")

lid = edited(RECIPE, 0, values_mm=[92, 62, 28, 2, 4])
moved = er.diff_parameters(RECIPE, lid)
check("a parameter value that moved", moved == [
    {"name": "lid_thickness", "from": "2", "to": "4"}], moved)
check("the other four did not", len(moved) == 1)
check("a comma-separated string is read the same as a list",
      er.parameters_of([{"action": "user_parameters",
                         "args": {"names": "a, b", "values_mm": "1, 2"}}])
      == {"a": "1", "b": "2"})
check("a later entry for the same name wins", er.parameters_of([
    {"action": "user_parameters", "args": {"names": ["a"], "values_mm": [1]}},
    {"action": "user_parameters", "args": {"names": ["a"], "values_mm": [2]}}])
      == {"a": "2"})
check("a recipe with no parameters step has none", er.parameters_of(
    [e for e in RECIPE if e["action"] != "user_parameters"]) == {})
check("a parameter that was added is moved from None", er.diff_parameters(
    RECIPE, edited(RECIPE, 0, names=RECIPE[0]["args"]["names"] + ["x"],
                   values_mm=RECIPE[0]["args"]["values_mm"] + [3]))
      == [{"name": "x", "from": None, "to": "3"}])

section("the diff and its sentence")

diff = er.make_diff(RECIPE, lid, er.measure(STATE), er.measure(taller))
check("a diff has actions, parameters and the measured effect",
      set(diff) == {"actions", "parameters", "measured", "summary"}, set(diff))
check("the sentence counts what changed", "1 changed" in diff["summary"], diff["summary"])
check("and the parameter", "1 parameter moved" in diff["summary"], diff["summary"])
check("and the size, before and after",
      "size 92 × 62 × 28 mm → 92 × 62 × 32 mm" in diff["summary"], diff["summary"])
check("and the volume", "volume 51.6 → 55.6 cm³" in diff["summary"], diff["summary"])
quiet = er.make_diff(RECIPE, RECIPE, er.measure(STATE), er.measure(STATE))
check("an edit that changed nothing says so, and the size it stayed",
      quiet["summary"] == "no recipe step changed; size unchanged at 92 × 62 × 28 mm",
      quiet["summary"])
check("the whole diff is JSON", json.loads(json.dumps(diff)) == diff)

# ── records ──────────────────────────────────────────────────────────────
section("a record: pending, with the part it found")

rec = record(1, after=wider)
check("a new edit is pending with its id and place", rec["id"] == "e1"
      and rec["n"] == 1 and rec["status"] == er.PENDING and rec["decided_at"] == "")
check("a rewind is level 2 and an amend level 3",
      rec["level"] == 2 and record(2, "amend")["level"] == 3
      and record(3, "fast")["level"] == 2)
check("it keeps the user's words", rec["request"] == "make the hole 4 mm")
check("its snapshot is the recipe before, as a copy",
      rec["before"]["recipe"] == RECIPE and rec["before"]["recipe"] is not RECIPE
      and rec["before"]["plan"] == PLAN)
RECIPE[0]["args"]["values_mm"][0] = 1
check("a later change to the live recipe does not reach the snapshot",
      rec["before"]["recipe"][0]["args"]["values_mm"][0] == 92)
RECIPE[0]["args"]["values_mm"][0] = 92
try:
    record(1, kind="replan")
    refused = False
except ValueError:
    refused = True
check("an edit of a kind that is not an edit is refused", refused)
check("picked faces travel with it", er.new_record(
    n=1, kind="rewind", request="x", faces=[{"kind": "planar"}], before_recipe=RECIPE,
    before_plan=PLAN, after_recipe=RECIPE, before_state=STATE,
    after_state=STATE)["faces"] == [{"kind": "planar"}])
pub = er.public(rec)
check("the app is not sent the snapshot", "before" not in pub)
check("but is told it can be put back", pub["restorable"] is True)
check("the app is sent the diff", pub["diff"] == rec["diff"])

section("begin: a newer edit accepts a pending one, and the list is bounded")

edits: list = []
a, b = record(1, after=wider), record(2, after=lid)
er.begin(edits, a)
check("the first edit is pending", edits[0]["status"] == er.PENDING)
er.begin(edits, b)
check("carrying on accepts the pending one", edits[0]["status"] == er.ACCEPTED)
check("and says it was implicit, not a button", edits[0]["how"] == "implicit")
check("the new one is pending", edits[1]["status"] == er.PENDING)
check("an implicitly accepted edit can still be put back", edits[0]["before"])

many: list = []
for i in range(1, er.MAX_LIVE_EDITS + 4):
    er.begin(many, record(i))
check("the list keeps every record", len(many) == er.MAX_LIVE_EDITS + 3)
check("but only the newest MAX_LIVE_EDITS can be put back",
      len(er.live(many)) == er.MAX_LIVE_EDITS)
check("the oldest give up their snapshot, not their record",
      many[0]["before"] is None and many[0]["status"] == er.ACCEPTED)
check("and the app is told they cannot be put back",
      er.public(many[0])["restorable"] is False)

section("accept")

edits = []
er.begin(edits, record(1, after=wider))
dec = er.plan_decision(edits, "e1", er.ACCEPT)
check("accepting asks for no change to the part", dec.ok and dec.restore is None)
check("and has not written anything yet", edits[0]["status"] == er.PENDING)
er.commit(edits, dec)
check("committing records it as an explicit accept", edits[0]["status"] == er.ACCEPTED
      and edits[0]["how"] == "explicit" and edits[0]["decided_at"])
check("an accepted edit cannot be accepted again",
      not er.plan_decision(edits, "e1", er.ACCEPT).ok)
pending = [record(1)]
check("a decision that is not one is refused even on a pending edit",
      not er.plan_decision(pending, "e1", "approve").ok
      and "approve" in er.plan_decision(pending, "e1", "approve").message)
check("an edit that is not there is refused with its id",
      "e9" in er.plan_decision(edits, "e9", er.ACCEPT).message)
check("a decision that is not one is refused",
      not er.plan_decision(edits, "e1", "approve").ok)

section("reject: the part goes back to what the edit found")

edits = []
first = record(1, after=wider)
er.begin(edits, first)
dec = er.plan_decision(edits, "e1", er.REJECT)
check("rejecting a pending edit restores its `before`", dec.ok
      and dec.restore["recipe"] == RECIPE and dec.restore["plan"] == PLAN)
check("the restore is a copy", dec.restore["recipe"] is not first["before"]["recipe"])
check("nothing is recorded until the part is back", edits[0]["status"] == er.PENDING)
er.commit(edits, dec)
check("committing marks it rejected, explicitly",
      edits[0]["status"] == er.REJECTED and edits[0]["how"] == "explicit")
check("a rejected edit gives up its snapshot", edits[0]["before"] is None)
check("it is no longer something to go back to", er.live(edits) == [])
check("it cannot be rejected twice", not er.plan_decision(edits, "e1", er.REJECT).ok)
check("nor reverted to", not er.plan_decision(edits, "e1", er.REVERT, er.BEFORE).ok)
check("its record, with its diff, is kept", edits[0]["diff"]["actions"])

edits = []
er.begin(edits, record(1, after=wider))
er.begin(edits, record(2, after=lid, before=wider))
check("an edit that was implicitly accepted is not rejected",
      "revert" in er.plan_decision(edits, "e1", er.REJECT).message)
check("only the newest edit is pending", [e["status"] for e in edits]
      == [er.ACCEPTED, er.PENDING])

section("revert: to any earlier edit, after it or before it")

edits = []
r1 = record(1, after=wider)
r2 = record(2, after=lid, before=wider)
r3 = record(3, after=lid, before=lid)
for r in (r1, r2, r3):
    er.begin(edits, r)
dec = er.plan_decision(edits, "e1", er.REVERT, er.AFTER)
check("back to AFTER edit 1 restores the part edit 2 found",
      dec.ok and dec.restore["recipe"] == wider)
check("and reverts edits 2 and 3, not 1", [m[0] for m in dec.marks] == ["e2", "e3"]
      and {m[1] for m in dec.marks} == {er.REVERTED}, dec.marks)
er.commit(edits, dec)
check("edit 1 stays accepted", edits[0]["status"] == er.ACCEPTED)
check("later ones are reverted and let go of their snapshots",
      [e["status"] for e in edits[1:]] == [er.REVERTED, er.REVERTED]
      and all(e["before"] is None for e in edits[1:]))
check("the part is now as edit 1 left it, so there is nothing newer to revert to",
      not er.plan_decision(edits, "e1", er.REVERT, er.AFTER).ok)
check("and the only live edit is the first", [e["id"] for e in er.live(edits)] == ["e1"])

edits = []
for r in (record(1, after=wider), record(2, after=lid, before=wider)):
    er.begin(edits, r)
dec = er.plan_decision(edits, "e1", er.REVERT, er.BEFORE)
check("back to BEFORE edit 1 restores the part edit 1 found",
      dec.ok and dec.restore["recipe"] == RECIPE)
check("both edits are reverted, and none is called rejected",
      [m[1] for m in dec.marks] == [er.REVERTED, er.REVERTED], dec.marks)
check("the app can ask for the state before the very first edit, and the part is "
      "then back to the build", dec.restore["plan"] == PLAN)
check("revert refuses a place that is not one",
      not er.plan_decision(edits, "e1", er.REVERT, "sideways").ok)

edits = []
for r in (record(1), record(2, before=wider)):
    er.begin(edits, r)
dec = er.plan_decision(edits, "e2", er.REJECT)
check("rejecting the newest of two marks only that one", dec.ok
      and dec.marks == [("e2", er.REJECTED, "explicit")], dec.marks)

section("undo, and a new design")

edits = []
for r in (record(1), record(2)):
    er.begin(edits, r)
check("the lead's undo takes back the newest live edit", er.mark_undone(edits) == "e2")
check("recorded as undone by the lead", edits[1]["status"] == er.UNDONE
      and edits[1]["how"] == "lead")
check("the one before it is still live", [e["id"] for e in er.live(edits)] == ["e1"])
check("with nothing live there is nothing to undo", er.mark_undone([]) == ""
      and er.mark_undone(None) == "")
check("a design built from scratch supersedes what was live",
      er.supersede_all(edits) == 1 and edits[0]["status"] == er.SUPERSEDED
      and edits[0]["how"] == "newer" and er.live(edits) == [])
check("and does it once", er.supersede_all(edits) == 0)

section("an edit the app cannot put back")

edits = [dict(record(1), before=None)]
check("an edit with no snapshot is refused with why",
      "older than" in er.plan_decision(edits, "e1", er.REJECT).message)
done = [dict(record(1), status=er.REJECTED, before=None)]
check("one already decided says what it is", "rejected" in
      er.plan_decision(done, "e1", er.REVERT, er.BEFORE).message)
check("history is every record, snapshots stripped",
      len(er.history(edits)) == 1 and "before" not in er.history(edits)[0])
check("history of nothing is nothing", er.history(None) == [])

raise SystemExit(report(min_checks=100))
