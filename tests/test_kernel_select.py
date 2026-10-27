"""Selectors on the real kernel: faces, edges and bodies picked by what they
are (FRONTIER.md 6.7, item 2; MAX-26).

Every body here is a box, a cylinder or a wedge whose faces and edges can be
counted by hand; none is a kind of part. What the tests keep true:

* A SELECTOR PICKS WHAT IT SAYS, AND ONLY THAT. A 40 x 20 x 10 plate with a
  Ø6 hole has 7 faces and 14 edges (12 straight, 2 circles; the bore's seam is not an edge); each filter is checked against the
  number and the size that arithmetic gives, and against its opposite
  (`concave=True` finds the bore, `False` finds nothing; `+z` is one face,
  `z` is two on a plate with a bottom).
* A SELECTOR THAT MATCHES NOTHING, OR THE WRONG NUMBER, IS A REFUSAL that
  says which filter emptied it. A silent empty selection would make every
  finishing step that used it succeed having done nothing.
* THE EXPRESSION IS NEVER EVALUATED. A call to anything but faces, edges or
  bodies, an attribute, an import, a name, a lambda are each refused by name.
* `made_by` NAMES THE OPERATION THAT MADE OR LAST RESHAPED A FACE, and it
  survives a rolled-back script, a snapshot revert and a part being moved.
* The operations that take faces or edges (fillet, chamfer, shell, face
  pocket) give the same part from a selector as from their own words, and a
  refused selector changes nothing.

Every check was broken on purpose; the list is in the PR.

SKIPS when no kernel is installed.
"""
import json
import math
import os

os.environ["AI_CAD_BACKEND"] = "kernel"     # before fusion_actions is imported

from _harness import check, report, section

import fusion_actions

from _kernel_harness import SLOW, fresh, ok, refused, run  # noqa: E402


def probe(setup, expressions, kind=None):
    """Run *setup* in the kernel, then each selector on body `B`; the
    answers as [{n, text, trail, error}]. Each probe starts a new design."""
    fresh()
    script = setup + '''
import json
obj = model.get_body("B"); sh = model.shape_of(obj)
out = []
for e in %r:
    try:
        s = pick.select(sh, e, obj)
        out.append({"n": len(s), "desc": pick.describe(s) if len(s) else "",
                    "trail": s.trail, "kind": s.kind})
    except KernelError as exc:
        out.append({"error": str(exc)})
print("ANSWERS" + json.dumps(out))
''' % (list(expressions),)
    reply = run(script)
    if reply["status"] != "success":
        return [{"error": "script failed: " + str(reply["error"])}] * len(expressions)
    line = next(l for l in reply["stdout"].splitlines() if l.startswith("ANSWERS"))
    return json.loads(line[len("ANSWERS"):])


def n_of(answer):
    return answer.get("n") if "error" not in answer else None


PLATE = '''
ops.extrude_rectangle("B", 40, 20, 10)
ops.hole("B", 0, 0, 6)
'''

# ═════════════════════════════════════════════════════════════════════════════
section("Faces of a 40 x 20 x 10 plate with a Ø6 hole: 7 faces, 14 edges")
fresh()
cases = [
    ('faces()', 7),
    ('faces(normal="+z")', 1), ('faces(normal="-z")', 1),
    ('faces(normal="z")', 2),                       # either way
    ('faces(normal="x")', 2), ('faces(normal="+x")', 1),
    ('faces(normal="top")', 1), ('faces(normal=(0, 0, 1))', 1),
    ('faces(normal="+y", at="max y")', 1),
    ('faces(at="max z")', 1), ('faces(at="min z")', 1),
    ('faces(at="min x")', 1), ('faces(at="z=10")', 1), ('faces(at="z=5")', 0),
    ('faces(reaches="max z")', 6),                  # top, 4 sides and the bore
    ('faces(kind="plane")', 6), ('faces(kind="cylinder")', 1),
    ('faces(kind=["plane", "cylinder"])', 7),
    ('faces(kind="cylinder", dia=6)', 1), ('faces(kind="cylinder", dia=5)', 0),
    ('faces(kind="cylinder", dia=(5.9, 6.1))', 1),
    ('faces(kind="cylinder", concave=True)', 1),
    ('faces(kind="cylinder", concave=False)', 0),
    ('faces(axis="z")', 1), ('faces(axis="x")', 0),
    ('faces(area=(190, 210))', 2),                  # the two 20 x 10 ends
    ('faces(area=(399, None))', 4),                 # 2 sides + top + bottom
    ('faces(area=200)', 2),
    ('faces(within=(15, -5, 0, 25, 5, 10))', 1),
    ('faces(nearest=(20, 0, 5))', 1),
    ('faces(adjacent_to=faces(normal="+z"))', 5),   # 4 sides + the bore
    ('faces(adjacent_to=faces(normal="+z")) - faces(kind="cylinder")', 4),
    ('faces(normal="+z") | faces(normal="-z")', 2),
    ('faces(normal="z") & faces(at="max z")', 1),
    ('faces(normal="+x", count=1)', 1),
    ('faces(normal="x", count=(1, 3))', 2),
    ('faces(normal="x", tol_deg=0.5)', 2),
]
answers = probe(PLATE, [c[0] for c in cases])
for (text, want), got in zip(cases, answers):
    check(f"{text}  ->  {want}", n_of(got) == want, got)

answers = probe(PLATE, ['faces(normal="+z")', 'faces(kind="cylinder")'])
check("the description names the count, the kind, the size and the place",
      "1 face: 1 plane of 771.7 mm2" in answers[0]["desc"]
      and "z 10.0..10.0" in answers[0]["desc"], answers[0]["desc"])
check("a cylinder is described by its area (pi x 6 x 10 = 188.5)",
      "1 cylinder of 188.5 mm2" in answers[1]["desc"], answers[1]["desc"])

# ═════════════════════════════════════════════════════════════════════════════
section("Edges of the same plate")
edge_cases = [
    ('edges()', 14),
    ('edges(parallel="z")', 4), ('edges(parallel="x")', 4),
    ('edges(parallel="y")', 4), ('edges(perpendicular="z")', 8),
    ('edges(parallel="z", reaches="max z")', 4),
    ('edges(parallel="z", at="max z")', 0),         # they stand, not lie, there
    ('edges(at="max z")', 5),                       # 4 sides + the bore's circle
    ('edges(at="max z", kind="line")', 4), ('edges(at="min z", kind="line")', 4),
    ('edges(kind="circle")', 2), ('edges(kind="circle", dia=6)', 2),
    ('edges(kind="circle", dia=7)', 0), ('edges(kind="circle", at="max z")', 1),
    ('edges(kind="circle", closed=True)', 2), ('edges(kind="line", closed=True)', 0),
    ('edges(axis="z")', 2), ('edges(axis="x")', 0),
    ('edges(length=40)', 4), ('edges(length=(15, 25))', 6),   # 4 x 20 and 2 circles of 18.8
    ('edges(length=(None, 11))', 4 + 2),            # the 4 posts + 2 circles?
    ('edges(of=faces(normal="+z"))', 5),
    ('edges(of=faces(normal="+z"), kind="line", count=4)', 4),
    ('edges(of=faces(kind="cylinder"))', 2),
    ('edges(between=(faces(normal="+z"), faces(normal="+x")))', 1),
    ('edges(between=(faces(normal="z"), faces(normal="x")))', 4),
    ('edges(between=(faces(normal="+z"), faces(kind="cylinder")))', 1),
    ('edges(between=(faces(normal="+x"), faces(normal="-x")))', 0),
    ('edges(smooth=True)', 0), ('edges(smooth=False)', 14),
    ('edges(within=(19, -1, 4, 21, 1, 6))', 0),
    ('edges(nearest=(20, 0, 10))', 1),
    ('edges(of=faces(normal="+z")) - edges(kind="circle")', 4),
]
answers = probe(PLATE, [c[0] for c in edge_cases])
for (text, want), got in zip(edge_cases, answers):
    if text == 'edges(length=(None, 11))':
        # posts are 10 long and the circles 18.85: only the 4 posts are < 11
        want = 4
    check(f"{text}  ->  {want}", n_of(got) == want, got)

answers = probe(PLATE, ['edges(parallel="z")'])
check("four posts of 10 mm: 'x 4 lines of 10.0 mm' in the description",
      "4 lines of 10.0 mm" in answers[0]["desc"], answers[0]["desc"])

# ═════════════════════════════════════════════════════════════════════════════
section("A boss is convex, a bore is concave; a sloped face is not 'up'")
BOSS = '''
ops.extrude_rectangle("B", 40, 20, 10)
add_body("Pin", Part.makeCylinder(4, 8, V(0, 0, 10), V(0, 0, 1)))
ops.combine("B", "Pin", "join")
'''
answers = probe(BOSS, ['faces(kind="cylinder", concave=False)',
                       'faces(kind="cylinder", concave=True)',
                       'faces(kind="cylinder", dia=8)'])
check("a boss: concave=False finds it", n_of(answers[0]) == 1, answers[0])
check("a boss: concave=True finds nothing", n_of(answers[1]) == 0, answers[1])
check("a boss: dia is the diameter, not the radius", n_of(answers[2]) == 1,
      answers[2])

WEDGE = '''
add_body("B", Part.makeBox(30, 20, 10))
sh = body("B")
# tilt the whole body 5 degrees about Y so its top face leans
shape = sh.copy(); shape.rotate(V(0, 0, 0), V(0, 1, 0), 5)
set_body("B", shape)
'''
answers = probe(WEDGE, ['faces(normal="+z")', 'faces(normal="+z", tol_deg=6)',
                        'faces(normal="+z", tol_deg=4)'])
check("a face leaning 5 degrees is not +z at the default 1 degree",
      n_of(answers[0]) == 0, answers[0])
check("...it is at 6", n_of(answers[1]) == 1, answers[1])
check("...and not at 4", n_of(answers[2]) == 0, answers[2])

# ═════════════════════════════════════════════════════════════════════════════
section("Refusals say which filter emptied the selection")
answers = probe(PLATE, [
    'faces(normal="+z", at="min z")',
    'faces(kind="sphere")',
    'faces(normal="+z", count=2)',
    'edges(kind="line", count=(1, 3))',
    'faces(banana=1)',
    'faces(normal="sideways")',
    'faces(at="top")',
    'faces(area="big")',
    'faces(normal=foo)',
    'faces(1)',
    'cube()',
    'faces(normal="+z"',
    '',
    'faces() | edges()',
    'faces() + faces()',
    '__import__("os").system("true")',
    'faces(normal=open("/etc/passwd"))',
    'faces(normal=(lambda: 1)())',
    'faces(within=(1, 2, 3))',
    'faces(made_by="NoSuchFeature")',
    'faces(made_by=True)',
    'faces(adjacent_to=edges())',
    'edges(of=edges())',
    'edges(between=(faces(),))',
    'faces(**{"normal": "+z"})',
    'faces(normal="+z", normal="-z")',
    'faces(tol="x")',
])
bad = {i: a for i, a in enumerate(answers)}
check("a selection can be empty; the trail says which filter emptied it",
      n_of(bad[0]) == 0 and bad[0]["trail"] == [
          ["all faces", 7], ["normal='+z'", 1], ["at='min z'", 0]], bad[0])
check("no sphere on this plate (an empty selection is returned, not raised)",
      n_of(bad[1]) == 0, bad[1])
check("count=2 on a one-face selection is refused, with the trail and what it did match",
      "matched 1 faces, not the 2 you expected" in bad[2].get("error", "")
      and "1 face" in bad[2]["error"], bad[2])
check("count=(1, 3) on four lines is refused",
      "matched" in bad[3].get("error", "") and "4" in bad[3]["error"], bad[3])
check("an unknown filter lists the real ones",
      "no filter 'banana'" in bad[4].get("error", "")
      and "normal" in bad[4]["error"] and "made_by" in bad[4]["error"], bad[4])
check("a direction that is not one says what is accepted",
      "not a direction" in bad[5].get("error", ""), bad[5])
check("a plane that is not one says what is accepted",
      "not a plane" in bad[6].get("error", ""), bad[6])
check("a non-numeric area is refused", "area" in bad[7].get("error", ""), bad[7])
check("a bare name is not a value", "selector" in bad[8].get("error", "")
      or "not a" in bad[8].get("error", ""), bad[8])
check("positional arguments are refused", "named arguments only"
      in bad[9].get("error", ""), bad[9])
check("an unknown selector name is refused", "not a selector"
      in bad[10].get("error", ""), bad[10])
check("a syntax error says where", "cannot read the selector"
      in bad[11].get("error", ""), bad[11])
check("an empty selector is refused", "empty" in bad[12].get("error", ""),
      bad[12])
check("faces and edges cannot be combined",
      "cannot combine" in bad[13].get("error", ""), bad[13])
check("only - | & combine selections", "combine selections"
      in bad[14].get("error", ""), bad[14])
for index, what in ((15, "an import"), (16, "a call to open"),
                    (17, "a lambda")):
    check(f"{what} is refused, never run", "error" in bad[index], bad[index])
check("a box needs six numbers", "box" in bad[18].get("error", ""), bad[18])
check("made_by with a name nothing in the log has lists the log",
      "nothing in the log is called" in bad[19].get("error", ""), bad[19])
check("made_by=True is not a step", "made_by" in bad[20].get("error", ""),
      bad[20])
check("adjacent_to wants faces", "needs faces" in bad[21].get("error", ""),
      bad[21])
check("of wants faces", "needs faces" in bad[22].get("error", ""), bad[22])
check("between wants two selectors", "between" in bad[23].get("error", ""),
      bad[23])
check("** is refused", "error" in bad[24], bad[24])
check("a filter given twice is refused", "twice" in bad[25].get("error", ""),
      bad[25])
check("a tolerance must be a number", "tol" in bad[26].get("error", ""),
      bad[26])

# ═════════════════════════════════════════════════════════════════════════════
section("`resolve`: the entry point the operations use refuses an empty pick")
fresh()
reply = run(PLATE + '''
obj = model.get_body("B"); sh = model.shape_of(obj)
for expr, kind in (('faces(kind="sphere")', "faces"),
                   ('faces(normal="+z")', "edges"),
                   ('edges(kind="line", count=3)', "edges")):
    try:
        pick.resolve(sh, expr, kind, obj, "the test")
        print("NO REFUSAL for", expr)
    except KernelError as exc:
        print("REFUSED:", str(exc).replace("\\n", " "))
''')
lines = [l for l in (reply["stdout"] or "").splitlines()
         if l.startswith(("REFUSED", "NO REF"))]
if not lines:
    print("   script failed:", reply["error"])
check("three picks, three refusals", len(lines) == 3 and all(
    l.startswith("REFUSED") for l in lines), lines)
check("an empty pick names the trail and what the body has",
      "matched no faces" in lines[0] and "all faces 7 → kind='sphere' 0"
      in lines[0] and "7 faces" in lines[0], lines[0])
check("faces where edges are wanted: the refusal offers edges(of=...)",
      "picks faces" in lines[1] and "edges(of=" in lines[1], lines[1])

# ═════════════════════════════════════════════════════════════════════════════
section("Bodies")
fresh()
reply = run('''
import json
add_body("LidTop", Part.makeBox(10, 10, 2, V(0, 0, 20)))
add_body("LidBack", Part.makeBox(10, 10, 4, V(30, 0, 20)))
add_body("Base", Part.makeBox(40, 40, 18))
r = {}
for key, e in (("glob", 'bodies(name="Lid*")'), ("one", 'bodies(name="Base")'),
               ("list", 'bodies(name=["Base", "LidTop"])'),
               ("vol", 'bodies(volume=(300, 500))'), ("near", 'bodies(nearest=(31, 1, 21))'),
               ("within", 'bodies(within=(25, -5, 15, 45, 15, 30))'),
               ("top", 'bodies(at="max z")'), ("none", 'bodies(name="Nope")'),
               ("diff", 'bodies(name="*") - bodies(name="Lid*")')):
    try:
        r[key] = pick.bodies(e).ids
    except KernelError as exc:
        r[key] = "REFUSED " + str(exc)
print("R" + json.dumps(r))
''')
r = json.loads(next(l for l in reply["stdout"].splitlines() if l.startswith("R{"))[1:])
check("a pattern picks two lids", sorted(r["glob"]) == ["LidBack", "LidTop"], r["glob"])
check("an exact name picks one", r["one"] == ["Base"], r["one"])
check("a list of names", sorted(r["list"]) == ["Base", "LidTop"], r["list"])
check("volume 300..500 is the 10 x 10 x 4 lid (400) only",
      r["vol"] == ["LidBack"], r["vol"])
check("nearest a point picks the body whose centre is closest",
      r["near"] == ["LidBack"], r["near"])
check("within a box on the centre", r["within"] == ["LidBack"], r["within"])
check("at='max z' is the body whose box reaches the design's top",
      sorted(r["top"]) == ["LidBack", "LidTop"] or r["top"] == ["LidBack"],
      r["top"])
check("no match is a refusal naming the design's bodies",
      str(r["none"]).startswith("REFUSED") and "Base" in r["none"], r["none"])
check("without: everything but the lids", r["diff"] == ["Base"], r["diff"])

# ═════════════════════════════════════════════════════════════════════════════
section("made_by: the operation that made or last reshaped a face")
fresh()
ok(PLATE)
reply = run('''
import json
obj = model.get_body("B"); sh = model.shape_of(obj)
def count(e):
    return len(pick.select(sh, e, obj))
log = [e["entity_type"] for e in model.timeline()]
print("R" + json.dumps({
  "log": log,
  "made1": count("faces(made_by=1)"), "made2": count("faces(made_by=2)"),
  "named": count('faces(made_by="HoleFeature")'),
  "ext": count('faces(made_by="ExtrudeFeature")'),
  "both": count('faces(made_by=[1, 2])'),
  "sides_kept": count('faces(made_by=1, normal="x")'),
  "top_reshaped": count('faces(made_by=2, normal="+z")'),
  "bore": count('faces(made_by=2, kind="cylinder")'),
}))
''')
r = json.loads(next(l for l in reply["stdout"].splitlines() if l.startswith("R{"))[1:])
check("the log is extrude then hole", r["log"] == ["ExtrudeFeature", "HoleFeature"], r["log"])
check("the four sides the hole never touched are still the extrude's",
      r["made1"] == 4, r)
check("the top, the bottom and the bore belong to the hole", r["made2"] == 3, r)
check("a feature NAME selects the same faces as its step number",
      r["named"] == 3 and r["ext"] == 4, r)
check("a list of steps is every face", r["both"] == 7, r)
check("the unchanged ends keep step 1", r["sides_kept"] == 2, r)
check("the top the hole reshaped is the hole's", r["top_reshaped"] == 1, r)
check("the bore is the hole's", r["bore"] == 1, r)

# a fillet: everything it adds, and everything it reshapes, is its own
fresh()
reply = run('''
import json
ops.extrude_rectangle("B", 40, 20, 10)
ops.fillet_edges("B", 2, "vertical")
obj = model.get_body("B"); sh = model.shape_of(obj)
c = lambda e: len(pick.select(sh, e, obj))
print("R" + json.dumps({"total": c("faces()"), "m1": c("faces(made_by=1)"),
   "m2": c("faces(made_by='FilletFeature')"),
   "round": c("faces(made_by=2, kind='cylinder', concave=False)"),
   "ends": c("faces(made_by=1, normal='z')")}))
''')
r = json.loads(next(l for l in reply["stdout"].splitlines() if l.startswith("R{"))[1:])
check("rounding the four vertical edges: 10 faces", r["total"] == 10, r)
check("...the four rounds are the fillet's", r["round"] == 4, r)
check("...and so is every other face: it shortened the sides and changed "
      "the outline of the top and bottom, so nothing keeps step 1",
      r["m2"] == 10 and r["m1"] == 0, r)

# a script that fails is rolled back, and so is the record
fresh()
ok(PLATE)
reply = run('''
ops.fillet_edges("B", 2, "vertical")
raise KernelError("rolled back on purpose")
''')
check("the failing script was refused", reply["status"] != "success")
reply = run('''
import json
obj = model.get_body("B"); sh = model.shape_of(obj)
print("R" + json.dumps({"m1": len(pick.select(sh, "faces(made_by=1)", obj)),
                        "n": len(sh.Faces), "log": len(model.timeline())}))
''')
r = json.loads(next(l for l in reply["stdout"].splitlines() if l.startswith("R{"))[1:])
check("after a rolled-back script the record is the one before it",
      r == {"m1": 4, "n": 7, "log": 2}, r)

# a revert (snapshot restore) brings the record back with the shape
fresh()
ok(PLATE)
ok('ops.fillet_edges("B", 1, "top")')
reply = run('''
import json
m = model.meta()
model.revert_to(2, [])
obj = model.get_body("B"); sh = model.shape_of(obj)
print("R" + json.dumps({"m1": len(pick.select(sh, "faces(made_by=1)", obj)),
                        "n": len(sh.Faces)}))
''')
r = json.loads(next(l for l in reply["stdout"].splitlines() if l.startswith("R{"))[1:])
check("after model.revert_to the faces and their steps are the earlier ones",
      r == {"m1": 4, "n": 7}, r)

# a body moved with its part keeps its record (it is kept in the body's frame)
fresh()
ok(PLATE)
ok('ops.make_component("Unit", "B")')
reply = run('''
import json
part = model.parts()[0]
part.Placement = App.Placement(V(100, 50, 7), App.Rotation(V(0, 0, 1), 90))
obj = model.get_body("B"); sh = model.shape_of(obj)
s = pick.select(sh, 'faces(made_by=1)', obj)
n = pick.select(sh, 'faces(normal="+x")', obj)
print("R" + json.dumps({"m1": len(s), "zmax": model.bbox(sh).ZMax, "plusx": len(n),
      "ncentre": [round(c, 3) for c in n.items()[0].CenterOfMass]}))
''')
r = json.loads(next(l for l in reply["stdout"].splitlines() if l.startswith("R{"))[1:])
check("a body in a part that was moved still has its record",
      r["m1"] == 4, r)
check("...and the selector reads WORLD coordinates: +x is the face turned from +y... "
      "the part was turned 90 degrees, so the face looking +x now sits at x=100 "
      "+ 10", r["plusx"] == 1 and abs(r["ncentre"][0] - 110) < 1e-3, r)

# a shape changed outside any operation: the record no longer describes it
fresh()
ok(PLATE)
reply = run("""
obj = model.get_body("B")
obj.Shape = Part.makeBox(5, 5, 5)          # not through model.set_shape
try:
    pick.select(model.shape_of(obj), "faces(made_by=1)", obj)
    print("NO REFUSAL")
except KernelError as exc:
    print("REFUSED " + str(exc))
""")
line = next(l for l in reply["stdout"].splitlines() if l.startswith(("REFUSED", "NO REF")))
check("a shape changed behind the kernel's back is not answered from a stale "
      "record", line.startswith("REFUSED") and "no record" in line, line)

# ...also when the faces are as many as the record holds (7), so only their
# geometry says the record is stale
fresh()
ok(PLATE)
reply = run("""
obj = model.get_body("B")
other = Part.makeBox(30, 30, 30).cut(Part.makeCylinder(4, 40, V(15, 15, -5)))
assert len(other.Faces) == 7
obj.Shape = other                          # not through model.set_shape
try:
    pick.select(model.shape_of(obj), "faces(made_by=1)", obj)
    print("NO REFUSAL")
except KernelError as exc:
    print("REFUSED " + str(exc))
""")
line = next(l for l in reply["stdout"].splitlines() if l.startswith(("REFUSED", "NO REF")))
check("a replaced shape with the same number of faces is not answered from "
      "the old record", line.startswith("REFUSED") and "no record" in line, line)

# too many faces to track: made_by says so instead of guessing
fresh()
reply = run('''
model.MAX_TRACKED_FACES = 3
try:
    ops.extrude_rectangle("B", 40, 20, 10)
    obj = model.get_body("B")
    try:
        pick.select(model.shape_of(obj), "faces(made_by=1)", obj)
        print("NO REFUSAL")
    except KernelError as exc:
        print("REFUSED " + str(exc))
finally:
    model.MAX_TRACKED_FACES = 1500
''')
line = next(l for l in reply["stdout"].splitlines() if l.startswith(("REFUSED", "NO REF")))
check("over the tracking limit, made_by refuses and says to use geometry",
      line.startswith("REFUSED") and "no record of which operation" in line
      and "normal=" in line, line)

# ═════════════════════════════════════════════════════════════════════════════
section("fillet_edges and chamfer_edges take a selector")


def volume_after(setup, step):
    fresh()
    reply = ok(setup + step)
    return reply, next((b for b in reply["state"]["bodies"] if b["name"] == "B"), None)


BOX = 'ops.extrude_rectangle("B", 40, 20, 10)\n'
r_word, b_word = volume_after(BOX, 'ops.fillet_edges("B", 2, "vertical")')
r_sel, b_sel = volume_after(
    BOX, 'ops.fillet_edges("B", 2, edges=\'edges(parallel="z", count=4)\')')
want = 8000.0 - 4 * (1 - math.pi / 4) * 4 * 10
check("vertical edges by selector: the same part as where='vertical'",
      b_sel and b_word and abs(b_sel["volume_cm3"] - b_word["volume_cm3"]) < 1e-6
      and b_sel["face_count"] == b_word["face_count"], (b_sel, b_word))
check("...and the volume is the arithmetic (8000 - 4 x 0.2146 x 4 x 10)",
      b_sel and abs(b_sel["volume_cm3"] * 1000 - want) < 0.5,
      (b_sel and b_sel["volume_cm3"] * 1000, want))
check("the step says what the selector matched",
      "4 edges: 4 lines of 10.0 mm" in r_sel["stdout"], r_sel["stdout"])

r_word, b_word = volume_after(BOX, 'ops.chamfer_edges("B", 1, "bottom")')
r_sel, b_sel = volume_after(
    BOX, 'ops.chamfer_edges("B", 1, edges=\'edges(at="min z", kind="line")\')')
check("chamfer: the bottom loop by selector is where='bottom'",
      b_sel and b_word and abs(b_sel["volume_cm3"] - b_word["volume_cm3"]) < 1e-6,
      (b_sel, b_word))
r_top, b_top = volume_after(
    BOX, 'ops.chamfer_edges("B", 1, edges=\'edges(at="max z", kind="line")\')')
check("...and the top loop by selector is a different part of the same size",
      b_top and abs(b_top["volume_cm3"] - b_sel["volume_cm3"]) < 1e-6
      and b_top["bounding_box_mm"] == b_sel["bounding_box_mm"], b_top)

# edges no word can say: the four edges of ONE side face
r, b = volume_after(
    BOX, 'ops.fillet_edges("B", 1, edges=\'edges(of=faces(normal="+x"), kind="line")\')')
check("the edges of one side face: 4 edges, nothing a `where` word can say",
      "4 edges" in r["stdout"] and r["status"] == "success", r.get("error"))

# edges that are already round are not a failure
fresh()
reply = ok(BOX + 'ops.fillet_edges("B", 2, "vertical")')
reply = ok('ops.fillet_edges("B", 1, edges=\'edges(parallel="z")\')')
check("the seams of a round already there: 'already round', nothing changed",
      "already round" in reply["stdout"], reply["stdout"])

# a refused selector changes nothing
fresh()
ok(BOX)
before = run("import json\nprint(json.dumps(model.fingerprint(), default=str))")["stdout"]
why = refused('ops.fillet_edges("B", 2, edges=\'edges(kind="circle")\')')
check("a selector that matches no edge is refused", "matched no edges" in why, why)
after = run("import json\nprint(json.dumps(model.fingerprint(), default=str))")["stdout"]
check("...and the part is exactly as it was", before == after)
why = refused('ops.fillet_edges("B", 2, edges=\'faces(normal="+z")\')')
check("faces where edges are wanted: refused with the way out",
      "picks faces" in why and "edges(of=" in why, why)
why = refused('ops.fillet_edges("B", 2, edges=\'edges(parallel="z", count=3)\')')
check("a count that is not met is refused", "not the 3 you expected" in why, why)
# a selector replaces `where`: a call that gives both rounds the selector's edges
r_both, b_both = volume_after(
    BOX, 'ops.fillet_edges("B", 2, "top", edges=\'edges(parallel="z")\')')
r_vert, b_vert = volume_after(BOX, 'ops.fillet_edges("B", 2, "vertical")')
check("given both where and edges, the selector's edges are the ones rounded",
      b_both and b_vert and abs(b_both["volume_cm3"] - b_vert["volume_cm3"]) < 1e-6,
      (b_both, b_vert))

# a selector is read against ONE solid, so a pass that needs the kernel's
# corners-first order cannot be redone from it: refused, not mis-redone
fresh()
ok(BOX + 'ops.fillet_edges("B", 2, edges=\'edges(at="min z", kind="line")\')')
before = run("import json\nprint(json.dumps(model.fingerprint(), default=str))")["stdout"]
why = refused('ops.fillet_edges("B", 2, "vertical")')
after = run("import json\nprint(json.dumps(model.fingerprint(), default=str))")["stdout"]
rounds = run("""
obj = model.get_body("B"); sh = model.shape_of(obj)
print("R", len(pick.select(sh, 'faces(kind="cylinder", concave=False)', obj)))
""")["stdout"]
print("   (vertical after a selector-picked base loop:", why or "taken", rounds.strip(), ")")
check("vertical corners after a selector-picked base loop: either the kernel "
      "took them or the step is refused and the part is untouched -- never a "
      "part whose base loop was re-picked from the wrong words",
      bool(why) and before == after and "R 4" in rounds,
      (why, rounds))

# ═════════════════════════════════════════════════════════════════════════════
section("shell_body removes the faces a selector picks")
SHELL_BOX = 'ops.extrude_rectangle("B", 40, 20, 10)\n'
fresh()
reply = ok(SHELL_BOX + 'ops.shell_body("B", 2, open_faces=\'faces(normal="+x")\')')
body = next(b for b in reply["state"]["bodies"] if b["name"] == "B")
check("opened at +x: cavity 38 x 16 x 6 leaves 4352 mm3",
      abs(body["volume_cm3"] * 1000 - 4352.0) < 1.0, body["volume_cm3"])
check("...one body, one piece", body["disjoint_lumps"] == 1)
fresh()
reply = ok(SHELL_BOX + 'ops.shell_body("B", 2, open_faces=\'faces(normal="x", count=2)\')')
body = next(b for b in reply["state"]["bodies"] if b["name"] == "B")
check("opened at both ends: a 40 x 16 x 6 tunnel leaves 4160 mm3",
      abs(body["volume_cm3"] * 1000 - 4160.0) < 1.0, body["volume_cm3"])
fresh()
reply = ok(SHELL_BOX + 'ops.shell_body("B", 2, open_face="top")')
word_volume = next(b for b in reply["state"]["bodies"]
                   if b["name"] == "B")["volume_cm3"]
fresh()
reply = ok(SHELL_BOX + 'ops.shell_body("B", 2, open_faces=\'faces(at="max z")\')')
check("the top picked by selector is the top picked by word",
      abs(next(b for b in reply["state"]["bodies"] if b["name"] == "B")
          ["volume_cm3"] - word_volume) < 1e-6)
fresh()
ok(SHELL_BOX)
why = refused('ops.shell_body("B", 2)')
check("neither open_face nor open_faces is refused", "not both" in why, why)
why = refused('ops.shell_body("B", 2, "top", open_faces=\'faces(normal="+x")\')')
check("both are refused", "not both" in why, why)
why = refused('ops.shell_body("B", 2, open_faces=\'faces(kind="sphere")\')')
check("a selector that matches no face is refused", "matched no faces" in why, why)
why = refused('ops.shell_body("B", 10, open_faces=\'faces(normal="+x")\')')
check("a wall of half the thin side leaves no cavity: refused",
      "leaves no cavity" in why, why)
state_before = run("import json\nprint(json.dumps(model.fingerprint(), default=str))")["stdout"]
refused('ops.shell_body("B", 10, open_faces=\'faces(normal="+x")\')')
check("...and nothing changed",
      state_before == run("import json\nprint(json.dumps(model.fingerprint(), default=str))")["stdout"])
why = refused('ops.shell_body("B", 2, open_faces=\'edges()\')')
check("edges where faces are wanted: refused", "picks edges" in why, why)

# ═════════════════════════════════════════════════════════════════════════════
section("face_pocket cuts into the face a selector picks")
POCKET = ('ops.face_pocket("B", {face}, 20, 0, 5, 6, 3, shape="rect", '
          'width_mm=10{extra})')
fresh()
reply = ok(SHELL_BOX + POCKET.format(face='"right"', extra=""))
word = next(b for b in reply["state"]["bodies"] if b["name"] == "B")["volume_cm3"]
fresh()
reply = ok(SHELL_BOX + POCKET.format(
    face="None", extra=', on_face=\'faces(normal="+x")\''))
sel = next(b for b in reply["state"]["bodies"] if b["name"] == "B")["volume_cm3"]
check("the +x face by selector is the right face by word, and removes 180 mm3",
      abs(word - sel) < 1e-9 and abs(sel * 1000 - (8000 - 180)) < 0.5, (word, sel))
fresh()
ok(SHELL_BOX)
# two faces look +x at different depths: `face="right"` takes the outer one,
# a selector takes the one it names
fresh()
ok(SHELL_BOX + 'add_body("Step", Part.makeBox(10, 20, 4, V(20, -10, 0)))\n'
   'ops.combine("B", "Step", "join")')
reply = ok('ops.face_pocket("B", None, 20, 0, 7, 6, 2, shape="rect", width_mm=4, '
           'on_face=\'faces(normal="+x", at="x=20")\')')
body = next(b for b in reply["state"]["bodies"] if b["name"] == "B")
check("the inner of two +x faces by selector: removes 6 x 4 x 2 = 48 mm3",
      abs(body["volume_cm3"] * 1000 - (8000 + 800 - 48)) < 0.5,
      body["volume_cm3"] * 1000)
fresh()
ok(SHELL_BOX)
why = refused(POCKET.format(face="None", extra=', on_face=\'faces(normal="x")\''))
check("a selector for two faces is refused: a pocket needs ONE",
      "ONE face" in why and "picked 2" in why, why)
why = refused(POCKET.format(face="None", extra=''))
check("neither face nor on_face is refused", "give the face" in why, why)
reply = ok('''
add_body("Tilt", Part.makeBox(30, 20, 10))
s = body("Tilt").copy(); s.rotate(V(0, 0, 0), V(0, 1, 0), 20); set_body("Tilt", s)
''')
why = refused('ops.face_pocket("Tilt", None, 5, 0, 5, 4, 1, shape="rect", width_mm=4, '
              'on_face=\'faces(normal="+z", tol_deg=30)\')')
check("a face that leans 20 degrees is refused: a pocket needs a face square "
      "to an axis", "square to x, y or z" in why, why)
fresh()
ok('add_body("Cyl", Part.makeCylinder(20, 30))')
why = refused('ops.face_pocket("Cyl", None, 20, 0, 15, 4, 1, shape="rect", width_mm=4, '
              'on_face=\'faces(kind="cylinder")\')')
check("a round face is refused: a pocket is cut into a FLAT face",
      "FLAT face" in why, why)

# ═════════════════════════════════════════════════════════════════════════════
section("the catalog: slots, rendering, and what Fusion is told")
backend_was = os.environ.get("AI_CAD_BACKEND")
fil = fusion_actions.get("fillet_edges")
sel_slot = fil.slot("edges")
check("fillet_edges has a selector slot that is kernel-only and optional",
      sel_slot and sel_slot.kind == "selector" and sel_slot.kernel_only
      and not sel_slot.required)
call = fusion_actions.render(fil, {"body_name": "B", "radius_mm": 2,
                                   "edges": 'edges(parallel="z")'})
check("on the kernel it renders as ONE call with the selector a literal",
      call == "ops.fillet_edges(body_name='B', radius_mm=2.0, where='all', "
              "edges='edges(parallel=\"z\")')", call)
check("an injection attempt is a string literal, never code",
      fusion_actions.render(fil, {"body_name": "B", "radius_mm": 2,
                                  "edges": "x'); import os; ('"}).count("ops.") == 1)
for bad, why in (("", "empty"), ("a\nb", "newline"), ("x" * 401, "400")):
    try:
        fusion_actions.render(fil, {"body_name": "B", "radius_mm": 2, "edges": bad})
        got = "rendered"
    except fusion_actions.ActionError as exc:
        got = str(exc)
    check(f"a selector that is {why} is refused at the catalog", why in got
          or got != "rendered", got)
shell = fusion_actions.get("shell_body")
call = fusion_actions.render(shell, {"body_name": "B", "wall_mm": 2,
                                     "open_faces": 'faces(normal="+x")'})
check("shell_body needs no open_face on the kernel when open_faces is given",
      "open_face=None" in call and "open_faces='faces(" in call, call)
check("the builder is shown the selector guide on the kernel",
      "SELECTORS pick faces or edges" in fusion_actions.builder_view({"fillet_edges"}))

kernel_filters = json.loads(next(l for l in run(
    "import json\nprint('F' + json.dumps({k: sorted(v) for k, v in "
    "pick.FILTERS.items()}))")["stdout"].splitlines() if l.startswith("F{"))[1:])
guide = fusion_actions.SELECTOR_GUIDE
check("the kernel has filters for faces, edges and bodies",
      set(kernel_filters) == {"faces", "edges", "bodies"}, kernel_filters)
missing = [(k, f) for k, names in kernel_filters.items() for f in names
           if f not in guide]
check("the guide the builder is shown names every filter the kernel has",
      not missing, missing)
check("...and every option", all(o in guide for o in ("count", "tol_deg")))

os.environ["AI_CAD_BACKEND"] = "fusion"
try:
    try:
        fusion_actions.render(fil, {"body_name": "B", "radius_mm": 2,
                                    "edges": 'edges(parallel="z")'})
        refusal = ""
    except fusion_actions.ActionError as exc:
        refusal = str(exc)
    check("on Fusion a kernel-only slot is refused, in words",
          "exists only on Athena's own CAD kernel" in refusal, refusal)
    try:
        fusion_actions.render(shell, {"body_name": "B", "wall_mm": 2})
        missing_msg = ""
    except fusion_actions.ActionError as exc:
        missing_msg = str(exc)
    check("on Fusion open_face is still required", "open_face" in missing_msg,
          missing_msg)
    check("on Fusion the builder is not shown the selector slot or guide",
          "edges:" not in fusion_actions.builder_view({"fillet_edges"})
          and "SELECTORS" not in fusion_actions.builder_view({"fillet_edges"}))
    script = fusion_actions.render(fil, {"body_name": "B", "radius_mm": 2})
    check("...and Fusion's template renders as it always did",
          "filletFeatures" in script)
finally:
    os.environ["AI_CAD_BACKEND"] = backend_was or "kernel"

check("nothing in this module ran slowly", not SLOW, SLOW)
raise SystemExit(report(min_checks=170))
