"""The research arm's whole-design programs (`kernel/athena_kernel/geom.py`) on
the REAL kernel: shapes with known sizes, an assembly with joints, rollback on
a failed assert or error, and the restricted builtins.

Every case is a property the experiment relies on (CAD_RESEARCH.md): a program
replaces the design; a failing program leaves the previous design untouched;
joints land in the kernel's records the scorer reads; a program cannot read
the disk.
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _kernel_harness import body, fresh, run  # noqa: E402

CHECKS = 0
FAILED = []


def check(cond, what):
    global CHECKS
    CHECKS += 1
    print(("PASS  " if cond else "FAIL  ") + what)
    if not cond:
        FAILED.append(what)


def program(code):
    return run(f"geom_program({code!r})")


def joints():
    reply = run("print('J=' + repr(model.meta()['joints']))")
    text = reply.get("stdout") or ""
    return eval(text[text.find("J=") + 2:].strip().splitlines()[0])  # noqa: S307 — our own repr


fresh()

# 1. A plate with a hole: sizes and volume are exact.
r = program("""
plate = box(40, 20, 5, center=(0, 0, 2.5))
plate = plate - cylinder(6, 10, center=(10, 0, 2.5))
body("plate", plate)
assert abs(plate.volume - (40*20*5 - math.pi*9*5)) < 0.01
""")
check(r["status"] == "success", f"a plate with a hole builds ({r.get('error')})")
b = body(r["state"], "plate")
check(b is not None, "the body is in the state")
vol = 40 * 20 * 5 - math.pi * 9 * 5
got = b["volume_cm3"] * 1000 if b else None
check(got is not None and abs(got - vol) < 0.5, f"its volume is {vol:.1f} mm3 (got {got})")

# 2. A second program REPLACES the design.
r = program("""
body("cube", box(10, 10, 10).fillet(1, edges="vertical"))
""")
names = [x["name"] for x in r["state"]["bodies"]]
check(r["status"] == "success" and names == ["cube"], f"a new program replaces the design ({names})")

# 3. A failed assert rolls back: the cube is still there, untouched.
r = program("""
body("big", box(100, 100, 100))
assert 1 == 2, "the brief says one equals two"
""")
check(r["status"] == "failure", "a failed assert is a failure")
check("the brief says one equals two" in (r.get("error") or ""), "the assert's message is reported")
names = [x["name"] for x in r["state"]["bodies"]]
check(names == ["cube"], f"and the previous design is untouched ({names})")

# 4. An oversize fillet is refused with a reason.
r = program("""body("c", box(10, 10, 10).fillet(6, edges="all"))""")
check(r["status"] == "failure" and "fillet" in (r.get("error") or ""),
      f"an oversize fillet is refused ({(r.get('error') or '')[-120:]})")

# 5. No disk, no imports beyond math.
r = program("""open("/etc/hosts").read()\nbody("x", box(1,1,1))""")
check(r["status"] == "failure" and "open" in (r.get("error") or ""), "open() is not available")
r = program("""import os\nbody("x", box(1,1,1))""")
check(r["status"] == "failure" and "not allowed" in (r.get("error") or ""), "import os is refused")
r = program("""import math as m\nbody("x", box(1,1,m.sqrt(4)))""")
check(r["status"] == "success", "import math is allowed")

# 6. An assembly: a base and two links, chained revolute joints.
r = program("""
L1, L2 = 100, 80
base = cylinder(60, 10, center=(0, 0, 5))
link1 = box(L1, 20, 10, center=(L1/2, 0, 25))
link2 = box(L2, 20, 10, center=(L1 + L2/2, 0, 45))
body("base", base); body("link1", link1); body("link2", link2)
part("Base", ["base"], grounded=True)
part("Upper", ["link1"])
part("Fore", ["link2"])
joint("yaw", moving="Upper", fixed="Base", origin=(0, 0, 10), axis="z")
joint("elbow", moving="Fore", fixed="Upper", origin=(L1, 0, 40), axis="y", range=(0, 90))
assert overlap(link1, link2) == 0
assert distance(base, link1) > 0
""")
check(r["status"] == "success", f"an assembly with joints builds ({r.get('error')})")
js = joints()
check([j["name"] for j in js] == ["yaw", "elbow"], f"both joints are recorded ({[j['name'] for j in js]})")
elbow = next((j for j in js if j["name"] == "elbow"), {})
check(elbow.get("part_one") == "Fore" and elbow.get("part_two") == "Upper",
      "the elbow moves Fore relative to Upper")
check(elbow.get("axis") == "y" and elbow.get("origin") == [100.0, 0.0, 40.0],
      f"the elbow's axis and origin are as declared ({elbow.get('axis')}, {elbow.get('origin')})")
check(elbow.get("min") == 0.0 and elbow.get("max") == 90.0, "the elbow's range is recorded")
comps = {c["name"] for c in r["state"].get("components") or []}
check({"Base", "Upper", "Fore"} <= comps, f"the three parts exist ({sorted(comps)})")

# 7. A program after an assembly clears its joints.
r = program("""body("solo", box(5, 5, 5))""")
check(r["status"] == "success" and joints() == [], "a new program clears the old joints")

# 8. Assembly errors are refused with reasons.
r = program("""
body("a", box(5,5,5)); body("b", box(5,5,5, center=(10,0,0)))
part("A", ["a"]); part("B", ["b"])
joint("j", moving="B", fixed="A")
""")
check(r["status"] == "failure" and "grounded" in (r.get("error") or ""),
      "joints with no grounded part are refused")
r = program("""body("two", box(5,5,5) + box(5,5,5, center=(20,0,0)))""")
check(r["status"] == "failure" and "separate pieces" in (r.get("error") or ""),
      "a body of two separate pieces is refused")

# 9. extrude, revolve and shell give the volumes arithmetic says.
r = program("""
plate = extrude([(0,0), (30,0), (30,10), (0,10)], 4, plane="xy", at=0)
assert abs(plate.volume - 1200) < 0.01, plate.volume
ring = revolve([(10,0), (12,0), (12,5), (10,5)], axis="z")
assert abs(ring.volume - math.pi*(144-100)*5) < 0.05, ring.volume
cup = box(20, 20, 20, center=(0, 0, 10)).shell(2, open="top")
assert abs(cup.volume - (8000 - 16*16*18)) < 0.5, cup.volume
body("plate", plate); body("ring", ring.move(x=60)); body("cup", cup.move(y=60))
""")
check(r["status"] == "success", f"extrude, revolve and shell measure right ({(r.get('error') or '')[-160:]})")

# 10. The sandbox for ordinary scripts is opt-in by environment, so the
# kernel started here (without it) still allows open(); the benchmark
# sets ATHENA_SCRIPT_SANDBOX=1. Assert the switch is read where it is set.
src = (Path(__file__).resolve().parent.parent / "kernel" / "athena_kernel" / "server.py").read_text()
check('os.environ.get("ATHENA_SCRIPT_SANDBOX") == "1"' in src,
      "the kernel reads ATHENA_SCRIPT_SANDBOX for agent scripts")

print(f"\nRESULT: {'ALL PASSED' if not FAILED else f'{len(FAILED)} FAILED'} ({CHECKS} checks)")
raise SystemExit(1 if FAILED or CHECKS < 22 else 0)
