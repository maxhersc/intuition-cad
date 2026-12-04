"""A bought body is its own part, mounted on what carries it (PART_KINDS.md,
step 3), on the real kernel and through the real MCP server.

The step 9 arm built a servo as a fourth body of the link that carries it
(`add_body("Servo3", ...)` beside `UpperArm` and its lids), so `state`, `bom` and
`integrate` could not tell a thing to print from a thing to buy. Here:

    mount(servo, on=link, by=[screws])     a rigid joint, `mount_<servo>`, that also
                                           says what holds it; the servo is its own
                                           part, and moves with its carrier
    held                                   reads it: screws in `by` that reach both
                                           sides hold the servo; a mount that names
                                           none says it is held only by its pocket;
                                           screws named that reach nothing are said;
                                           a bought body with no mount is named
    a design's own mount                   (loose bodies, `on` a body) is kept with
                                           the design and made when an assembly
                                           places it: `<name>.<servo>` is a part
                                           of its own, `use(...)` gives it back in
                                           `.mounted`, and the joint a servo drives
                                           is declared on that part

SKIPS when no kernel is installed.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from _harness import ROOT, check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ.pop("AI_CAD_KERNEL_UNFENCED", None)

import llm  # noqa: E402
import program_recipe as pr  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-kinds-mount-"))
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log",
                              home=TMP / "home", store=TMP / "store")
kernel_client.shared = lambda: KERNEL


def build(code):
    r = pr.run(code, llm.run_script_in_fusion)
    if r["status"] != "success":
        print("BUILD FAILED:", (r.get("error") or "")[-500:])
    return r


def held(**args):
    try:
        return llm.measure("held", **args), ""
    except llm.PipelineError as exc:
        return None, str(exc)


def part(state, name):
    return next((c for c in state.get("components", []) if c["name"] == name), None)


def joint(state, name):
    return next((j for j in state.get("joints", []) if j["name"] == name), None)


# A plate with a pocket, a bought block in it with ears, an M3 through the ear
# into the plate (the geometry of test_kernel_held's TABBED).
PLATE = '''
plate = Part.makeBox(60, 40, 10).cut(Part.makeBox(20, 12, 6, V(20, 14, 4)))
add_body("Plate", plate)
'''
EARS = '''
block = Part.makeBox(20, 12, 6, V(20, 14, 4)).fuse(Part.makeBox(30, 12, 2, V(15, 14, 10)))
block = block.cut(Part.makeCylinder(1.7, 4, V(17.5, 20, 9)))
add_body("Block", block, kind="bought", library="towerpro-sg90")
'''
POCKET = '''
add_body("Block", Part.makeBox(20, 12, 6, V(20, 14, 4)), kind="bought", library="towerpro-sg90")
'''
SCREW = '''
add_body("Screw", library_part("iso-4762-m3", length_mm=10).at((17.5, 20, 12)))
'''
HAND = '''
s = Part.makeCylinder(1.5, 10, V(17.5, 20, 2)).fuse(Part.makeCylinder(2.75, 3, V(17.5, 20, 12)))
add_body("Screw", s)
'''
BASE = '''
make_part("Base", ["Plate"], grounded=True)
'''

section("a servo mounted by a screw that reaches both sides")
r = build(PLATE + EARS + SCREW + BASE + 'mount("Block", on="Base", by=["Screw"])\n')
st = r.get("state") or {}
check("a program mounts a bought block on a part, by a library screw", r["status"] == "success",
      (r.get("error") or "")[-400:])
check("the block is its own part, a bought one, named for it",
      (part(st, "Block") or {}).get("bodies") == ["Block"]
      and (part(st, "Block") or {}).get("kind") == "bought", part(st, "Block"))
check("  ...beside the base, which is made (nobody said otherwise)",
      (part(st, "Base") or {}).get("kind") == "made", part(st, "Base"))
j = joint(st, "mount_Block") or {}
check("a rigid joint says it is carried by the base, and by what",
      j.get("motion") == "rigid" and j.get("occurrence_one") == "Block"
      and j.get("occurrence_two") == "Base"
      and j.get("mount") == {"body": "Block", "by": ["Screw"], "why": ""}, j)
got, err = held()
check("held: the screw reaches the block and the plate, so the mount is held",
      got and got["ok"], got and got["loose"] or err)
row = ((joint_row := next((x for x in (got or {}).get("joints", [])
                           if x["joint"] == "mount_Block"), None)) or {}).get("mount") or {}
check("  ...and the answer says it, in its own words",
      row.get("holding") == ["Screw"] and not row.get("not_holding")
      and "is held to Base by Screw" in row.get("says", ""), row)
check("  ...a bought body with a mount is not named as unmounted",
      (got or {}).get("unmounted_bought") == [], got and got.get("unmounted_bought"))

section("a servo that only sits in its pocket")
r = build(PLATE + POCKET + BASE + 'mount("Block", on="Base")\n')
got, err = held()
check("a mount that names nothing is a finding: the block lifts out +z",
      got and got["ok"] is False and [x["id"] for x in got["loose"]] == ["mount_Block"], got or err)
text = got["loose"][0]["text"] if got else ""
check("  ...which says nothing was named to hold it, what counts, and how screws are named",
      "nothing named to hold it" in text and "library fastener" in text and "by=[" in text
      and "pocket" not in text, text)
check("  ...and that it can come away +z",
      "+z" in text, text)

section("screws named that reach nothing, and a screw drawn by hand")
r = build(PLATE + POCKET + HAND.replace("17.5, 20", "50, 35") + BASE
          + 'mount("Block", on="Base", by=["Screw"])\n')
got, err = held()
text = got["loose"][0]["text"] if got and got["loose"] else ""
check("a screw named in `by` that does not reach both sides is said, and the block is loose",
      got and got["ok"] is False and "none of them reaches both" in text, text or err)
r = build(PLATE + EARS + HAND + BASE + 'mount("Block", on="Base", by=["Screw"])\n')
got, err = held()
text = got["loose"][0]["text"] if got and got["loose"] else ""
check("a screw drawn by hand holds nothing here, as it never did: no thread is modelled",
      got and got["ok"] is False and "none of them reaches both" in text, text or err)

section("a screw that reaches only what hangs from the mounted body is not holding it")
# a block lying on a flat plate; an arm jointed to the block reaches past it and
# is screwed into the plate, 5 mm clear of the block
HANGING = '''
add_body("Plate", Part.makeBox(60, 40, 10).cut(Part.makeCylinder(1.25, 10, V(50, 20, 0))))
add_body("Block", Part.makeBox(20, 12, 6, V(20, 14, 10)), kind="bought", library="towerpro-sg90")
arm = Part.makeBox(35, 12, 2, V(20, 14, 16)).fuse(Part.makeBox(10, 12, 6, V(45, 14, 10)))
add_body("Arm", arm.cut(Part.makeCylinder(1.7, 8, V(50, 20, 10))))
add_body("Screw", library_part("iso-4762-m3", length_mm=10).at((50, 20, 18)))
make_part("Base", ["Plate"], grounded=True)
make_part("Link", ["Arm"])
mount("Block", on="Base", by=["Screw"])
joint("elbow", moving="Link", fixed="Block", kind="revolute", origin=(30, 20, 16), axis="z")
'''
r = build(HANGING)
got, err = held()
row = next((x.get("mount") for x in (got or {}).get("joints", [])
            if x["joint"] == "mount_Block"), None) or {}
check("the screw through the arm is not said to hold the block it never touches",
      r["status"] == "success" and row.get("holding") == [] and row.get("not_holding") == ["Screw"]
      and "none of them reaches both" in row.get("says", ""), row or err)

section("a bought body nobody mounted is named, and held as before")
build(PLATE + POCKET + BASE.replace('["Plate"]', '["Plate", "Block"]'))
got, err = held()
check("the block in the base's own part is held as a made body is: lifts out +z",
      got and got["ok"] is False and got["unmounted_bought"] == ["Block"], got or err)
check("  ...and the summary says it has no mount, with the call to make one",
      "Bought and with no `mount`" in got["summary"] and "Block" in got["summary"]
      and "mount(body, on=" in got["summary"], got["summary"])

section("what a mount moves with: the carrier, through the pose chain")
r = build('''
add_body("Base", Part.makeBox(40, 40, 5, V(-20, -20, -5)))
add_body("Bar", Part.makeBox(60, 10, 4, V(0, -5, 0)))
add_body("Servo", Part.makeBox(10, 8, 6, V(40, -4, 4)), kind="bought", library="towerpro-sg90",
         mass_g=9, mass_source="datasheet: SG90 page")
make_part("Ground", ["Base"], grounded=True)
make_part("Link", ["Bar"])
joint("swing", moving="Link", fixed="Ground", kind="revolute", origin=(0, 0, 0), axis="z",
      range=(-90, 90))
mount("Servo", on="Link")
''')
check("a mounted servo on a swinging link builds", r["status"] == "success",
      (r.get("error") or "")[-400:])
at0 = {b["name"]: b["com_mm"] for b in llm.measure("mass")["bodies"]}
at90 = {b["name"]: b["com_mm"] for b in llm.measure("mass", pose={"swing": 90})["bodies"]}
check("at rest the servo's centre is where it was built: (45, 0, 7)",
      all(abs(a - b) < 1e-3 for a, b in zip(at0["Servo"], (45, 0, 7))), at0["Servo"])
check("turn the link 90 degrees and the servo goes with it: (0, 45, 7), the bar's own end too",
      all(abs(a - b) < 1e-3 for a, b in zip(at90["Servo"], (0, 45, 7)))
      and abs(at90["Bar"][1] - 30) < 1e-3, (at90["Servo"], at90["Bar"]))
r = build('''
add_body("Base", Part.makeBox(40, 40, 5, V(-20, -20, -5)))
add_body("Bar", Part.makeBox(60, 10, 4, V(0, -5, 0)))
add_body("Servo", Part.makeBox(10, 8, 6, V(40, -4, 4)), kind="bought")
make_part("Ground", ["Base"], grounded=True)
make_part("Link", ["Bar", "Servo"])
joint("swing", moving="Link", fixed="Ground", kind="revolute", origin=(0, 0, 0), axis="z")
mount("Servo", on="Link")
''')
st = r.get("state") or {}
check("a body that shares a part with others and is mounted is taken out of it, in place",
      r["status"] == "success" and (part(st, "Link") or {}).get("bodies") == ["Bar"]
      and (part(st, "Servo") or {}).get("bodies") == ["Servo"]
      and (joint(st, "mount_Servo") or {}).get("occurrence_two") == "Link",
      (r.get("error") or "")[-300:])
said = ""
r = build('add_body("A", Part.makeBox(1, 1, 1))\nmount("A", on="Nowhere")\n')
check("a mount on something that is neither a part nor a body is a mistake, said with what exists",
      r["status"] != "success" and "the part or body that carries it" in (r.get("error") or ""),
      (r.get("error") or "")[-300:])
r = build('add_body("A", Part.makeBox(1, 1, 1))\nadd_body("B", Part.makeBox(1, 1, 1, V(2, 0, 0)))\n'
          'mount("A", on="B", by=["Ghost"])\n')
check("  ...and so is a screw that is no body", r["status"] != "success"
      and "'Ghost'" in (r.get("error") or ""), (r.get("error") or "")[-300:])

section("a mount declared before its carrier is filed is made in the same design")
r = build(PLATE + POCKET + 'mount("Block", on="Plate")\n' + BASE)
st = r.get("state") or {}
check("the carrier filed after the mount: the block is its own part, joined to the carrier's",
      (part(st, "Block") or {}).get("bodies") == ["Block"]
      and (joint(st, "mount_Block") or {}).get("occurrence_two") == "Base",
      (r.get("error") or "")[-300:] or st.get("joints"))
got, err = held()
check("  ...so held tests it, and the block floating in its pocket is not passed",
      got and got["ok"] is False and [x["id"] for x in got["loose"]] == ["mount_Block"],
      got and got["summary"] or err)
r = build(PLATE + POCKET + 'mount("Block", on="Plate")\n'
          + BASE.replace('["Plate"]', '["Plate", "Block"]'))
st = r.get("state") or {}
check("both filed together after the mount: the block is taken out into its own part",
      (part(st, "Base") or {}).get("bodies") == ["Plate"]
      and (part(st, "Block") or {}).get("bodies") == ["Block"]
      and (joint(st, "mount_Block") or {}).get("occurrence_two") == "Base",
      (r.get("error") or "")[-300:] or st.get("components"))
r = build(PLATE + POCKET + 'add_body("Arm", Part.makeBox(30, 4, 2, V(24, 18, 10)))\n'
          + 'mount("Block", on="Plate")\n' + BASE + 'make_part("Arm", ["Arm"])\n'
          + 'joint("horn", moving="Arm", fixed="Block", kind="revolute", origin=(24, 20, 10), '
            'axis="z")\n')
st = r.get("state") or {}
check("the joint the mounted body drives can be declared on it, later in the same program",
      r["status"] == "success" and (joint(st, "horn") or {}).get("occurrence_two") == "Block"
      and (joint(st, "mount_Block") or {}).get("occurrence_two") == "Base",
      (r.get("error") or "")[-300:])
THREE = ('add_body("C", Part.makeBox(10, 10, 10))\n'
         'add_body("B", Part.makeBox(10, 10, 10, V(10, 0, 0)))\n'
         'add_body("A", Part.makeBox(10, 10, 10, V(20, 0, 0)))\n')
r = build(THREE + 'mount("A", on="B")\nmount("B", on="C")\n'
          'make_part("Base", ["C", "B", "A"], grounded=True)\n')
st = r.get("state") or {}
check("a chain of mounts is made carrier first: A on B's own part, B on the base",
      (joint(st, "mount_A") or {}).get("occurrence_two") == "B"
      and (joint(st, "mount_B") or {}).get("occurrence_two") == "Base",
      (r.get("error") or "")[-300:] or st.get("joints"))
r = build(THREE + 'mount("A", on="B")\nmount("B", on="A")\n'
          'make_part("Base", ["C", "B", "A"], grounded=True)\n')
check("a loop of mounts is left alone, the program still builds, and it is said",
      r["status"] == "success" and not (r.get("state") or {}).get("joints")
      and "round in a loop" in (r.get("stdout") or ""),
      (r.get("error") or r.get("stdout") or "")[-300:])
r = build(PLATE + POCKET + 'make_part("Servo", ["Block"], grounded=True)\n'
          + 'mount("Block", on="Plate")\n')
check("a mount no part can carry yet is kept, and the build says so",
      r["status"] == "success" and "'Block' on 'Plate' is not made here" in (r.get("stdout") or ""),
      (r.get("stdout") or r.get("error") or "")[-300:])
got, err = held()
check("  ...and so does held, which does not claim the block has no mount",
      got and "the mount is not tested: Block on Plate" in got["summary"]
      and got.get("unmounted_bought", []) == []
      and "Bought and with no `mount`" not in got["summary"], got and got["summary"] or err)
r = build(PLATE + POCKET + 'add_body("Lid", Part.makeBox(5, 5, 5, V(100, 0, 0)))\n'
          + 'mount("Block", on="Lid")\n' + BASE + 'mount("Block", on="Base")\n'
          + 'make_part("Cover", ["Lid"])\n')
st = r.get("state") or {}
check("a mount made later replaces the pending one: the old one is not made over it",
      r["status"] == "success" and [j["name"] for j in st.get("joints") or []] == ["mount_Block"]
      and (joint(st, "mount_Block") or {}).get("occurrence_two") == "Base",
      (r.get("error") or "")[-300:] or st.get("joints"))

section("a mount that names no screws, blocked only by a part hanging from the block")
# the block lies in a pocket and would lift out +z; an arm jointed to it lies on
# the plate and a roof over its tip stops the whole group, so the group cannot move
ROOFED = '''
plate = Part.makeBox(60, 40, 10).cut(Part.makeBox(20, 12, 6, V(20, 14, 4)))
plate = plate.fuse(Part.makeBox(5, 20, 10, V(55, 10, 10))).fuse(Part.makeBox(20, 20, 8, V(45, 10, 12)))
plate = plate.cut(Part.makeBox(1, 1, 1, V(0, 0, 0)))
add_body("Plate", plate)
add_body("Block", Part.makeBox(20, 12, 6, V(20, 14, 4)), kind="bought", library="towerpro-sg90")
add_body("Arm", Part.makeBox(29, 12, 2, V(25, 14, 10)))
make_part("Base", ["Plate"], grounded=True)
make_part("Link", ["Arm"])
mount("Block", on="Base")
joint("elbow", moving="Link", fixed="Block", kind="revolute", origin=(30, 20, 10), axis="z")
'''
r = build(ROOFED)
got, err = held()
row = next((x.get("mount") for x in (got or {}).get("joints", [])
            if x["joint"] == "mount_Block"), None) or {}
check("held does not call the mount held: nothing named holds it, only the arm is in the way",
      r["status"] == "success" and got and got["ok"] is False
      and any(x["id"] == "mount_Block" for x in got["loose"]), (r.get("error") or "")[-300:] or got or err)
check("  ...and says the block alone lifts out +z and that the arm is what stops the group",
      "nothing named to hold it" in row.get("says", "") and "Block alone" in row.get("says", "")
      and "+z" in row.get("says", "") and "Arm" in row.get("says", ""), row)

section("mounts that close a loop of joints are said, and left out of the joints")
LOOPB = '''
add_body("A", Part.makeBox(10, 10, 10))
add_body("B", Part.makeBox(10, 10, 10, V(30, 0, 0)))
add_body("C", Part.makeBox(10, 10, 10, V(60, 0, 0)))
'''
for what, code in [
        ("two filed parts mounted on each other",
         'make_part("PA", ["A"])\nmake_part("PB", ["B"])\nmount("A", on="PB")\nmount("B", on="PA")\n'),
        ("a pending mount whose carrier is filed later, then mounted back",
         'mount("A", on="B")\nmake_part("PA", ["A"])\nmount("B", on="A")\n'),
        ("three parts in a ring",
         'make_part("PA", ["A"])\nmake_part("PB", ["B"])\nmake_part("PC", ["C"])\n'
         'mount("A", on="PB")\nmount("B", on="PC")\nmount("C", on="PA")\n')]:
    r = build(LOOPB + code)
    st = r.get("state") or {}
    check(f"{what}: the build succeeds and says it would close a loop",
          r["status"] == "success" and "would close a loop of joints" in (r.get("stdout") or ""),
          (r.get("error") or "")[-300:] or (r.get("stdout") or "")[-400:])
    got, err = held()
    check("  ...the joints are a tree, so held can be asked",
          got is not None and "loop" not in err, err[:300])
    pend = [x["body"] for x in (got or {}).get("pending_mounts", [])]
    check("  ...and the mount that was not made is kept and named", len(pend) == 1, pend)


section("mounting a body again replaces the earlier mount")
OTHER = 'add_body("Other", Part.makeBox(5, 5, 5, V(100, 0, 0)))\n'
r = build(PLATE + POCKET + OTHER + BASE + 'make_part("Cover", ["Other"])\n'
          'mount("Block", on="Base")\nmount("Block", on="Cover")\n')
st = r.get("state") or {}
check("one mount joint, to the part named last",
      [(j["name"], j["occurrence_two"]) for j in st.get("joints") or []]
      == [("mount_Block", "Cover")], (r.get("error") or "")[-300:] or st.get("joints"))
check("  ...and the build says the earlier one was replaced",
      "replaces the mount of 'Block' on 'Base'" in (r.get("stdout") or ""),
      (r.get("stdout") or "")[-400:])
r = build(PLATE + POCKET + OTHER + BASE + 'mount("Block", on="Base")\n'
          'mount("Block", on="Other")\n')
st = r.get("state") or {}
check("a later mount that has to wait still replaces the earlier one",
      r["status"] == "success" and not st.get("joints")
      and "'Block' on 'Other' is not made here" in (r.get("stdout") or ""),
      (r.get("error") or "")[-300:] or st.get("joints"))

section("a mounted body whose own part is grounded is still reported as the mounted one")
GROUNDED = ('make_part("Block", ["Block"], grounded=True)\n'
            'make_part("Base", ["Plate"])\n')
r = build(PLATE + POCKET + GROUNDED + 'mount("Block", on="Base")\n')
got, err = held()
row = next((j["mount"] for j in (got or {}).get("joints", []) if j.get("mount")), {})
check("held says the block is mounted on the base, not the base on the block",
      row.get("body") == "Block" and row.get("on") == "Base"
      and row.get("says", "").startswith("Block is mounted on Base"), row or err)
check("  ...asks whether the BLOCK comes away: it lifts out +z, though the plate rests on the table",
      got and got["ok"] is False and "it can still come away +z" in row.get("says", "")
      and "Block is mounted on Base" in got["loose"][0]["text"],
      got and got["summary"] or err)
r = build(PLATE + EARS + SCREW + GROUNDED + 'mount("Block", on="Base", by=["Screw"])\n')
got, err = held()
row = next((j["mount"] for j in (got or {}).get("joints", []) if j.get("mount")), {})
check("  ...and screwed down, it is held to the base by the screw",
      got and got["ok"] and row.get("says") == "Block is held to Base by Screw",
      got and got["summary"] or err)

# ═════════════════════════════════════════════════════════════════════════════
# Through the real server: a design mounts a body, an assembly places the design.
# ═════════════════════════════════════════════════════════════════════════════
PROJECT = TMP / "robot"
(PROJECT / "parts").mkdir(parents=True)
(PROJECT / "assemblies").mkdir()

UPPER = '''P = {"L": 70}
add_body("Link", Part.makeBox(P["L"], 20, 10).cut(Part.makeBox(24, 13, 6, V(10, 3.5, 4))))
add_body("Servo", Part.makeBox(23, 12.2, 6, V(10, 3.9, 4)), kind="bought", library="towerpro-sg90",
         mass_g=9, mass_source="datasheet: SG90 page")
mount("Servo", on="Link")
ops.set_material("pla", ["Link"])
'''
FORE = '''add_body("Bar", Part.makeBox(50, 10, 6))
ops.set_material("pla", ["Bar"])
'''
ASM = '''up = use("parts/upper.py", name="Upper", grounded=True)
fore = use("parts/fore.py", at=(80, 5, 2), name="Fore")
assert up.mounted == {"Servo": "Upper.Servo"}, up.mounted
up2 = use("parts/upper.py", at=(0, 60, 0), name="Upper2")
assert up2.mounted == {"Servo": "Upper2.Servo"}, up2.mounted
joint("elbow", moving=fore, fixed=up.mounted["Servo"], kind="revolute", origin=(80, 10, 7),
      axis="z", range=(-45, 45))
'''


class Client:
    def __init__(self, workspace):
        env = {k: v for k, v in os.environ.items()
               if k not in ("ATHENA_ARM", "AI_CAD_AUTHORING", "ATHENA_BRIEF")}
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "athena_mcp.py"), "serve",
             "--workspace", str(TMP / workspace)], cwd=str(PROJECT),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, env=env)
        self.n = 0
        self.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "test", "version": "0"}})

    def send(self, method, params=None):
        self.n += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method,
                                          "params": params or {}}) + "\n")
        self.proc.stdin.flush()
        return json.loads(self.proc.stdout.readline())

    def call(self, tool, **arguments):
        reply = self.send("tools/call", {"name": tool, "arguments": arguments})
        if "error" in reply:
            return True, reply["error"]["message"]
        result = reply["result"]
        return result["isError"], "\n".join(b.get("text", "") for b in result["content"])

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=90)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def write(rel, text):
    path = PROJECT / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


write("parts/upper.py", UPPER)
write("parts/fore.py", FORE)
write("assemblies/arm.py", ASM)
started = time.monotonic()
c = Client("ws-m")
try:
    section("a design mounts a body; an assembly places it")
    bad, text = c.call("build", design="parts/upper.py")
    check("the design builds with the mount recorded (its bodies are loose: `on` is a body)",
          not bad and "Built parts/upper.py" in text, text[:300])
    bad, text = c.call("build", design="assemblies/arm.py")
    check("the assembly builds: the servo is `Upper.Servo`, a part of its own",
          not bad and "Built assemblies/arm.py" in text, text[:600])
    bad, text = c.call("state", design="arm")
    check("state: the placed design is a part, the servo is a bought part beside it, the forearm a third (and a second copy of the design with its own)",
          not bad and "Parts (5)" in text and "Upper.Servo" in text and "Upper:" in text
          and "Fore:" in text, text[-900:])
    check("  ...and the same design placed twice mounts its servo twice, each its own part",
          "Upper2.Servo" in text and "mount_Upper2.Servo" in text and "mount_Upper.Servo" in text,
          text[-900:])
    check("  ...joined by the mount (rigid, to Upper) and by the elbow the servo drives",
          "mount_Upper.Servo" in text and "Upper.Servo <-rigid-> Upper" in text.replace("  ", " ")
          or "mount_Upper.Servo: Upper.Servo <-rigid-> Upper" in text, text[-600:])
    check("  ...and the elbow is declared on the servo, not on the link beside it",
          "elbow: Fore <-revolute-> Upper.Servo" in text, text[-600:])
    bad, text = c.call("simulate", design="arm", query="mass")
    check("the servo's mass is the 9 g it was stated with, counted once, as a datasheet's",
          not bad and "9" in text and "datasheet: SG90 page" in text, text[:600])
    c.call("accept", design="arm", items=[{"id": "reach", "says": "the arm is 130 mm long",
                                           "kind": "size", "axis": "longest", "mm": 130, "tol_mm": 1}])
    bad, text = c.call("check", design="arm")
    check("held reads the mount: the servo has none holding it, and says so by name",
          not bad and "nothing named to hold it" in text and "mount_Upper.Servo" in text, text[:900])
    bad, text = c.call("simulate", design="arm", query="sweep", args={"joints": ["elbow"]})
    check("the elbow sweeps (the forearm turns about the servo's shaft, with the arm still)",
          not bad, text[:300])
    section("a mount that is already a joint is carried through use(), at any depth")
    write("parts/filed.py", '''add_body("Link", Part.makeBox(70, 20, 10))
add_body("Servo", Part.makeBox(23, 12.2, 6, V(10, 3.9, 10)), kind="bought")
make_part("Base", ["Link"], grounded=True)
mount("Servo", on="Base", why="a press fit")
''')
    write("assemblies/one.py", 'f = use("parts/filed.py", name="F", grounded=True)\n'
          'assert f.mounted == {"Servo": "F.Servo"}, f.mounted\n')
    bad, text = c.call("build", design="assemblies/one.py")
    check("a design that filed its own parts (the mount is a joint there) mounts its servo "
          "when it is placed", not bad and "Built assemblies/one.py" in text
          and "(part F.Servo)" in text, text[:600])
    write("assemblies/mid.py", 'u = use("parts/upper.py", name="U", grounded=True)\n')
    write("assemblies/top.py", 'm = use("assemblies/mid.py", name="Mid", grounded=True)\n'
          'assert m.mounted == {"U.Servo": "Mid.U.Servo"}, m.mounted\n')
    bad, text = c.call("build", design="assemblies/top.py")
    check("  ...and so does an assembly that places an assembly that placed the design",
          not bad and "Built assemblies/top.py" in text and "(part Mid.U.Servo)" in text,
          text[:600])
    bad, text = c.call("state", design="top")
    check("  ...joined to the part that carries it there",
          not bad and "mount_Mid.U.Servo: Mid.U.Servo <-rigid-> Mid" in text, text[-600:])

    section("the bill of materials by kind, through the server")
    (PROJECT / "electrical.json").write_text(json.dumps({"components": {
        "servo": {"kind": "servo", "part": "towerpro-sg90", "count": 2, "body": "Upper.Servo",
                  "mass_g": {"value": 9, "source": "datasheet"}},
        "psu": {"kind": "regulator", "mass_g": {"value": 30, "source": "guess"}}}}), encoding="utf-8")
    bad, text = c.call("bom", design="arm")
    table = (PROJECT / "build" / "bom.md").read_text(encoding="utf-8")
    check("bom answers with what to make and what to buy",
          not bad and "To make " in text and ", buy 2 (1 line)" in text, text[:500])
    check("  ...the two servos (one design placed twice) are ONE line to buy, count 2, 9 g each, "
          "stated with its source, and a stand-in for the library's SG90",
          "2 x Upper.Servo [towerpro-sg90] (bought" in text and "### Buy\n" in table
          and "datasheet: SG90 page" in table and "(stand-in)" in table, text[:900])
    check("  ...the links nobody gave a kind are read as made and NAMED",
          "Kind not stated, so read as MADE:" in text and "Upper.Link" in text and "Fore.Bar" in text,
          text[:900])
    check("  ...the electrical component that names its body is counted once, there, "
          "and the one that does not is counted in the electrical section only",
          "counted in Upper.Servo (bought)" in table and "would count it twice" not in table
          and "Electrical components: 3 in 2 lines" in text, text[:1200])
    check("  ...and the electrical total is the psu's 30 g alone, a guess, not the servos twice",
          "Total mass of these 30.00 g" in table, table[-900:])
finally:
    c.close()

raise SystemExit(report(min_checks=53))
