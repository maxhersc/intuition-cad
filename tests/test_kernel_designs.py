"""Several designs open in the kernel at once (MAX-62), on the real kernel.

The kernel used to hold one document, so the part in it was whichever design
was built last. Switching designs in the Mac app's sidebar left it on the
wrong part and `pipeline.sync_session` read that as `FOREIGN`, which refuses a
rebuild. A request now NAMES its design (the front end's session id): the
kernel keeps the four most recently used open, each with its own history,
saves and closes the least recently used when a fifth is named, and reopens it
when it is named again.

SKIPS when no kernel is installed.
"""
import os
from pathlib import Path

from _harness import check, report, section

os.environ["AI_CAD_KERNEL_UNFENCED"] = "1"   # this module probes the kernel's internals through scripts (server.UNFENCED)
from _kernel_harness import K, TMP, names  # noqa: E402 — SKIPs without a kernel

import kernel_client  # noqa: E402

os.environ["AI_CAD_BACKEND"] = "kernel"
kernel_client.shared = lambda: K

import llm  # noqa: E402
import pipeline  # noqa: E402
import session as S  # noqa: E402


def build(design, body_name, size, *, offset=0.0):
    """One script, in *design*: a cube called *body_name*. Returns the reply."""
    return K.request(
        "execute_script", design=design, timeout=120,
        script=f"ops.extrude_rectangle(body_name={body_name!r}, "
               f"length_mm={size}, width_mm={size}, height_mm={size}, "
               f"center_x_mm={offset})")


def state_of(design):
    return K.request("get_state", design=design, timeout=60)["state"]


def volume(state, name):
    found = next((b for b in state["bodies"] if b["name"] == name), None)
    return found["volume_cm3"] if found else None


def held():
    return K.request("designs")


# ═════════════════════════════════════════════════════════════════════════════
section("Two designs, built alternately, each keep their own parts")

check("a design the kernel has never held starts empty",
      names(state_of("alpha")) == [])
build("alpha", "Cube10", 10)
build("beta", "Cube20", 20)
build("alpha", "Pin", 4, offset=50.0)
build("beta", "Lid", 6, offset=50.0)
build("alpha", "Cap", 3, offset=80.0)
build("beta", "Foot", 5, offset=80.0)
alpha, beta = state_of("alpha"), state_of("beta")
check("alpha holds exactly the parts built under alpha",
      names(alpha) == ["Cube10", "Pin", "Cap"], names(alpha))
check("beta holds exactly the parts built under beta",
      names(beta) == ["Cube20", "Lid", "Foot"], names(beta))
check("the sizes are each design's own",
      volume(alpha, "Cube10") == 1.0 and volume(beta, "Cube20") == 8.0,
      (volume(alpha, "Cube10"), volume(beta, "Cube20")))
check("each keeps its own operation log",
      len(alpha["timeline"]) == 3 and len(beta["timeline"]) == 3,
      (len(alpha["timeline"]), len(beta["timeline"])))
check("the kernel says both are open and which is active",
      held()["open"] == ["alpha", "beta"] and held()["active"] == "beta",
      held()["open"])
build("alpha", "Late", 2, offset=120.0)
check("naming a design makes it the active one",
      held()["active"] == "alpha", held()["active"])
check("a request that names no design acts on the active one, as it always did",
      "Late" in names(K.request("get_state")["state"]))

# ═════════════════════════════════════════════════════════════════════════════
section("Each design has its own undo history")

reply = K.request("revert", design="alpha", timeline_marker=1, param_names=[])
check("alpha goes back to its first step",
      reply["status"] == "success" and reply["rollback"]["undone"] == 3
      and names(reply["state"]) == ["Cube10"], reply.get("error"))
check("and beta is exactly as it was",
      names(state_of("beta")) == ["Cube20", "Lid", "Foot"],
      names(state_of("beta")))
reply = K.request("revert", design="beta", timeline_marker=2, param_names=[])
check("beta goes back to its second step, on its own history",
      reply["status"] == "success" and names(reply["state"]) == ["Cube20", "Lid"],
      reply.get("error"))
check("and alpha stays where its own revert left it",
      names(state_of("alpha")) == ["Cube10"], names(state_of("alpha")))

# ═════════════════════════════════════════════════════════════════════════════
section("A fifth design closes the least recently used, and it comes back")

for n, design in enumerate(["gamma", "delta"], start=1):
    build(design, f"Box{n}", 10 + n)
check("four designs are open", len(held()["open"]) == 4 and not held()["saved"],
      held()["open"])
# alpha was used before beta, so it is the least recently used; touch it so
# beta is, to show that use and not creation order decides.
state_of("alpha")
build("epsilon", "Fifth", 7)
now = held()
check("a fifth design closes the least recently used, not the oldest",
      "beta" in now["saved"] and "beta" not in now["open"]
      and "alpha" in now["open"], (now["open"], now["saved"]))
check("four stay open", len(now["open"]) == 4, now["open"])
check("and the closed one is really closed in FreeCAD, not just forgotten",
      now["documents"] == 4, now["documents"])
check("the closed design was saved into the store",
      any(p.suffix == ".FCStd" for p in (TMP / "store").iterdir()),
      list((TMP / "store").iterdir()))
back = state_of("beta")
check("naming it again reopens it with its geometry intact",
      names(back) == ["Cube20", "Lid"] and volume(back, "Cube20") == 8.0
      and volume(back, "Lid") == 0.216, names(back))
check("and it keeps its name, so a revert recorded in it is not refused",
      back["design_name"] == "Athena", back["design_name"])
now = held()
check("and then something else is the one closed",
      "beta" in now["open"] and len(now["open"]) == 4 and len(now["saved"]) == 1,
      (now["open"], now["saved"]))
build("beta", "Again", 2, offset=150.0)
# Beta had two steps when it was closed. Going back to ONE is a step only the
# history recorded before the close can find: the file holds the last state.
reply = K.request("revert", design="beta", timeline_marker=1, param_names=[],
                  design_name="Athena")
check("a reopened design still has its undo history, from before it was closed",
      reply["status"] == "success" and names(reply["state"]) == ["Cube20"],
      reply.get("error"))
for design in ("alpha", "gamma", "delta", "epsilon"):
    state_of(design)
check("every design kept its own part through the shuffle",
      names(state_of("alpha")) == ["Cube10"]
      and names(state_of("gamma")) == ["Box1"]
      and names(state_of("delta")) == ["Box2"]
      and names(state_of("epsilon")) == ["Fifth"],
      [names(state_of(d)) for d in ("alpha", "gamma", "delta", "epsilon")])

# ═════════════════════════════════════════════════════════════════════════════
section("Starting over, saving and closing a design touch only that design")

reply = K.request("new_document", design="gamma", label="Fresh")
check("a new document for a design replaces only that design's",
      reply["status"] == "success" and names(reply["state"]) == []
      and names(state_of("delta")) == ["Box2"], reply.get("error"))
saved_to = TMP / "alpha-copy.FCStd"
reply = K.request("save_document", design="alpha", path=str(saved_to))
check("a design is saved under its own name",
      reply["status"] == "success" and saved_to.exists(), reply.get("error"))
reply = K.request("open_document", design="zeta", path=str(saved_to))
check("a saved file opens as another design",
      reply["status"] == "success" and names(reply["state"]) == ["Cube10"],
      reply.get("error"))
check("and the original is untouched",
      names(state_of("alpha")) == ["Cube10"])
reply = K.request("close_document", design="zeta")
check("a design closes", reply["status"] == "success" and reply["closed"] is True
      and "zeta" not in held()["open"], reply.get("error"))
check("closing one the kernel never held is said so",
      K.request("close_document", design="nobody")["closed"] is False)
check("a document that is not an Intuition CAD design is refused",
      K.request("open_document", design="bad",
                path=str(Path(__file__)))["status"] == "failure")

# ═════════════════════════════════════════════════════════════════════════════
section("sync_session: switching designs is not FOREIGN")

llm.ensure_fusion_ready()


def built_session(design, body_name, size):
    """A session whose design was built through the real bridge functions."""
    llm.use_design(design)
    llm.send_request_to_fusion("new_document")
    reply = llm.run_script_in_fusion(
        f"ops.extrude_rectangle(body_name={body_name!r}, length_mm={size}, "
        f"width_mm={size}, height_mm={size})")
    sess = S.DesignSession(id=design, brief=f"a cube called {body_name}")
    sess.snapshot = S.snapshot(reply["state"])
    return sess


mug = built_session("sync-mug", "MugBody", 30)
box = built_session("sync-box", "BoxBody", 40)
check("the kernel is now holding the box, the last thing built",
      names(K.request("get_state")["state"]) == ["BoxBody"])

verdict = pipeline.sync_session(mug)
check("back on the mug after building the box: MATCH, not FOREIGN",
      verdict.kind == S.MATCH, verdict)
check("  and the session is on its design",
      mug.sync == S.MATCH and mug.snapshot["bodies"] == ["MugBody"], mug.sync)
check("  the kernel is now on the mug",
      held()["active"] == "sync-mug", held())
verdict = pipeline.sync_session(box)
check("and the box is MATCH after that",
      verdict.kind == S.MATCH and held()["active"] == "sync-box", verdict)

# The failure this replaces, kept as the control: ask without naming the
# design and the kernel answers with whatever it used last.
real = pipeline._direct_kernel_at
pipeline._direct_kernel_at = lambda sess: None
llm.use_design(None)
try:
    unnamed = pipeline.sync_session(mug)
finally:
    pipeline._direct_kernel_at = real
check("control: with no design named it is the old FOREIGN",
      unnamed.kind == S.FOREIGN, unnamed)

ghost = S.DesignSession(id="sync-mug", brief="x")
ghost.snapshot = {"bodies": ["Ghost"], "volumes": {}, "parameters": {},
                  "timeline": 1}
verdict = pipeline.sync_session(ghost)
check("a document that holds none of the session's parts is still FOREIGN",
      verdict.kind == S.FOREIGN, verdict)

# ═════════════════════════════════════════════════════════════════════════════
section("The kernel dying takes none of the open designs with it")

build("alpha", "BeforeCrash", 3, offset=200.0)
build("delta", "BeforeCrash", 3, offset=200.0)
reply = K.request("execute_script", design="delta",
                  script="import os\nos._exit(7)")
check("a script that kills the kernel is reported as a crash",
      reply["status"] == "failure" and reply.get("crashed") is True,
      reply.get("error"))
check("the design that crashed is back at its last good step",
      names(state_of("delta")) == ["Box2", "BeforeCrash"],
      names(state_of("delta")))
check("and so is another design that was open",
      names(state_of("alpha")) == ["Cube10", "BeforeCrash"],
      names(state_of("alpha")))

raise SystemExit(report(min_checks=38))
