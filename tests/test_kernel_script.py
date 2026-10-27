"""Guarded scripts in the REAL kernel (MAX-45).

`test_kernel_guard` proves the arithmetic on dictionaries. This is where it
meets FreeCAD: a script is sent with `expect`, the kernel takes snapshots
before and after, and a miss aborts the script's own transaction. What is
asserted is the thing the arithmetic cannot show: that a rolled-back script
leaves the design EXACTLY as it was (bodies, volumes, the operation log), and
that the silent failures the kernel has been measured to have (a shell that
returns the solid unchanged, a fillet that returns an invalid one, a cut that
splits a body, a fuse that fills a hole) are each caught.

SKIPS when no kernel is installed.
"""
import json

from _harness import check, report, section

from _kernel_harness import K, body, fresh, ok, run


def guarded(script, **expect):
    return K.request("execute_script", script=script, expect=expect, timeout=120)


def snapshot_of(state):
    """The design as a person would compare it: every body's numbers and the
    length of the operation log."""
    return json.dumps({"bodies": [(b["name"], b["volume_cm3"], b["face_count"],
                                   b["bounding_box_mm"]) for b in state["bodies"]],
                       "log": len(state["timeline"])}, sort_keys=True)


def seed():
    fresh()
    return ok("add_body('Plate', Part.makeBox(60, 40, 10))\n"
              "set_body('Plate', body('Plate').cut(Part.makeCylinder(4, 10, V(10, 10, 0))))"
              )["state"]


section("a script whose declaration holds is kept, with the numbers")
before = seed()
check("the seed is a plate with one hole",
      body(before, "Plate")["through_holes"] == 1, body(before, "Plate"))
reply = guarded("set_body('Plate', body('Plate').cut(Part.makeBox(5, 5, 5)))",
                volume="decrease", openings="same")
check("a cut declared as a decrease succeeds",
      reply["status"] == "success", reply.get("error"))
post = reply.get("postconditions") or {}
check("  ...and reports the volume it measured",
      post.get("held") and post["measured"]["volume_mm3"]["delta"] == -125.0, post)
check("  ...and the part really changed",
      round(body(reply["state"], "Plate")["volume_cm3"] * 1000) ==
      round(body(before, "Plate")["volume_cm3"] * 1000) - 125)

section("a script that misses its declaration is rolled back, exactly")
before = seed()
frozen = snapshot_of(before)
reply = guarded("set_body('Plate', body('Plate'))", volume="decrease")
check("a 'shell' that returned the solid unchanged is refused",
      reply["status"] == "failure" and reply["postconditions"]["held"] is False,
      reply.get("error"))
check("  ...with the declared direction and both numbers",
      "declared a decrease" in reply["error"] and "+0.000" in reply["error"],
      reply["error"])
check("  ...and the design is exactly as it was, operation log included",
      snapshot_of(reply["state"]) == frozen
      and snapshot_of(K.request("get_state")["state"]) == frozen)
check("  ...and the rollback is the transaction's, not a reconstruction",
      reply["rollback"]["aborted"] is True)

reply = guarded("set_body('Plate', body('Plate').cut(Part.makeBox(30, 100, 100, V(15, -10, -10))))",
                volume="decrease")
check("a cut that splits the plate in two is refused, naming both counts",
      reply["status"] == "failure" and "1 to 2 disjoint pieces" in reply["error"],
      reply.get("error"))
check("  ...and the plate is whole again",
      snapshot_of(reply["state"]) == frozen)
reply = guarded("set_body('Plate', body('Plate').cut(Part.makeBox(30, 100, 100, V(15, -10, -10))))",
                volume="decrease", lumps={"count": 2, "body": "Plate"})
check("  ...but declared as two pieces, it is kept",
      reply["status"] == "success", reply.get("error"))

before = seed()
reply = guarded("plug = Part.makeCylinder(4, 10, V(10, 10, 0))\n"
                "set_body('Plate', body('Plate').fuse(plug).removeSplitter())",
                volume="increase")
check("a fuse that fills the plate's hole is refused with the hole count",
      reply["status"] == "failure" and "through-holes went 1 -> 0" in reply["error"],
      reply.get("error"))
check("  ...and the hole is still there",
      body(reply["state"], "Plate")["through_holes"] == 1)
reply = guarded("plug = Part.makeCylinder(4, 10, V(10, 10, 0))\n"
                "set_body('Plate', body('Plate').fuse(plug).removeSplitter())",
                volume="increase", openings="lost")
check("  ...and kept when the loss is declared",
      reply["status"] == "success", reply.get("error"))

before = seed()
reply = guarded("add_body('Second', Part.makeBox(5, 5, 5, V(100, 0, 0)))",
                volume="increase")
check("a body added without declaring it is refused, naming it",
      reply["status"] == "failure" and "new: Second" in reply["error"], reply.get("error"))
check("  ...and it is not in the design",
      [b["name"] for b in reply["state"]["bodies"]] == ["Plate"])
reply = guarded("add_body('Second', Part.makeBox(5, 5, 5, V(100, 0, 0)))",
                volume="increase", bodies=2)
check("  ...and kept when the count is declared",
      reply["status"] == "success" and len(reply["state"]["bodies"]) == 2, reply.get("error"))

before = seed()
reply = guarded("set_body('Plate', body('Plate').cut(Part.makeBox(5, 5, 5)))",
                volume="decrease",
                bbox=[{"body": "Plate", "z": [10, 10], "x": [59, 61]}])
check("a declared extent that holds keeps the script",
      reply["status"] == "success", reply.get("error"))
reply = guarded("set_body('Plate', body('Plate').cut(Part.makeBox(100, 100, 3, V(-10, -10, 7))))",
                volume="decrease", bbox=[{"body": "Plate", "z": [10, 10]}])
check("a cut that lowers the plate past its declared height is refused with the extent",
      reply["status"] == "failure" and "z extent is 7.000 mm" in reply["error"],
      reply.get("error"))

section("an invalid solid is refused even when nothing else was declared")
before = seed()
frozen = snapshot_of(before)
# A fillet bigger than the part: the kernel has been measured to return an
# invalid solid for this (CAD_BACKEND.md, section 9).
script = ("s = body('Plate')\n"
          "set_body('Plate', s.makeFillet(30, [e for e in s.Edges][:4]))")
reply = guarded(script, volume="any")
check("an oversize fillet is refused", reply["status"] == "failure",
      reply.get("error"))
check("  ...whether it raised or returned an invalid solid, the part is untouched",
      snapshot_of(reply["state"]) == frozen, reply.get("error"))

# An open shell closed into a "solid": the kernel hands back a shape that is
# not valid, and only the validity check says so.
reply = guarded("sh = Part.Shell(Part.makeBox(10, 10, 10).Faces[:5])\n"
                "set_body('Plate', Part.Solid(sh))", volume="any")
check("a body replaced by an invalid solid is refused, with its volume",
      reply["status"] == "failure" and "valid: 'Plate' is not a valid solid" in reply["error"],
      reply.get("error"))
check("  ...even though the declaration said nothing about validity",
      reply["postconditions"]["violated"][0].startswith("valid:")
      and snapshot_of(reply["state"]) == frozen)

section("what is not guarded is left alone, and a bad declaration runs nothing")
before = seed()
reply = run("set_body('Plate', body('Plate'))")
check("a script with no `expect` runs exactly as it always did",
      reply["status"] == "success" and "postconditions" not in reply)
reply = guarded("add_body('Never', Part.makeBox(1, 1, 1))", volume="bigger")
check("a declaration that cannot be read runs NOTHING",
      reply["status"] == "failure" and "was NOT run" in reply["error"]
      and "Never" not in [b["name"] for b in reply["state"]["bodies"]], reply.get("error"))
check("  ...and says it did not roll back, because nothing ran",
      reply["rollback"]["aborted"] is False)
reply = guarded("raise ValueError('boom')", volume="any")
check("a script that raises is rolled back as it always was",
      reply["status"] == "failure" and "boom" in reply["error"]
      and reply["rollback"]["aborted"] is True)

raise SystemExit(report(min_checks=27))
