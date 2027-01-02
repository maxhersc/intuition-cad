"""SEVERAL DESIGNS IN ONE WORLD (`world: {designs: {name: {...}}}`, docs/sim/world.md): each was made
ready in its own kernel as `motion` makes one (`motion(world={"prepare": True})`), and here they become
one export and one run for the engine, so that the joints, motors, springs, drives and controllers of
every one of them are the engine's own and not a copy's.

NAMES. The design the call is about keeps its names. Those of another are put behind its name there:
the part `Base` of `dock` is `dock/Base`, its joint `dock/Lid`, its controller `dock`. The same design
may be there many times under different names.

NOTHING IS ASSUMED BETWEEN THEM: two designs that touch at the start are tested for contact like any
two things, and no controller sees another's readings or commands.

No FreeCAD and no MuJoCo: dicts in, dicts out."""
import math
import os

#: Of another design's `motion` arguments, those that are the whole world's and not its own.
SHARED = ("duration_s", "dt_s", "gravity", "frame_acceleration", "samples", "time_limit_s", "world",
          "load_case", "tip", "collisions")
PLACE = ("at_mm", "yaw_deg", "turn")


def turn_of(spec):
    """The quaternion (w, x, y, z) a place states."""
    if spec.get("turn") is not None:
        q = [float(x) for x in spec["turn"]]
        size = math.sqrt(sum(x * x for x in q))
        if len(q) != 4 or size < 1e-9:
            raise ValueError("`turn` is a quaternion [w, x, y, z]")
        return [x / size for x in q]
    half = math.radians(float(spec.get("yaw_deg") or 0.0)) / 2
    return [math.cos(half), 0.0, 0.0, math.sin(half)]


def turned(q, v):
    w, x, y, z = q
    t = [2 * (y * v[2] - z * v[1]), 2 * (z * v[0] - x * v[2]), 2 * (x * v[1] - y * v[0])]
    return [v[0] + w * t[0] + y * t[2] - z * t[1], v[1] + w * t[1] + z * t[0] - x * t[2],
            v[2] + w * t[2] + x * t[1] - y * t[0]]


def _behind(name, export):
    """*export* with every name of it behind *name*."""
    def n(x):
        return None if x is None else f"{name}/{x}"
    out = dict(export)
    out["bodies"] = {n(b): {**r, "part": n(r.get("part"))} for b, r in export["bodies"].items()}
    out["parts"] = [{**p, "name": n(p["name"]), "bodies": [n(b) for b in p["bodies"]],
                     **({"subtree": [n(s) for s in p["subtree"]]} if p.get("subtree") else {})}
                    for p in export["parts"]]
    out["loose"] = [{**r, "name": n(r["name"]), "bodies": [n(b) for b in r["bodies"]]}
                    for r in export.get("loose", [])]
    out["joints"] = [{**j, "name": n(j["name"]), "moving": n(j["moving"]), "fixed": n(j["fixed"])}
                     for j in export["joints"]]
    out["links"] = [{**k, "name": n(k["name"]), "driver": n(k["driver"]), "driven": n(k["driven"])}
                    for k in export.get("links", [])]
    return out


def controllers_of(run):
    """{name: controller} of a run: "" is the one `controller` states."""
    return {**({"": run["controller"]} if run.get("controller") else {}), **(run.get("controllers") or {})}


def _controller_behind(name, c):
    return {**c, "sensors": {k: ({**s, "joint": f"{name}/{s['joint']}"} if s.get("joint") else s)
                             for k, s in (c.get("sensors") or {}).items()},
            "actuators": {k: {**a, "joint": f"{name}/{a['joint']}"} for k, a in (c.get("actuators") or {}).items()}}


def record(j):
    """A joint of the export as `motion` words it."""
    return {"motion": j.get("motion"), "part_one": j["moving"], "part_two": j["fixed"]}


def together(export, run, designs):
    """(export, run) of the design of the call with *designs* {name: {request, at_mm, yaw_deg, turn}}
    beside it. Raises ValueError."""
    export, run = dict(export), dict(run)
    export["parts"], export["joints"] = list(export["parts"]), list(export["joints"])
    export["bodies"], export["links"] = dict(export["bodies"]), list(export.get("links", []))
    export["loose"] = list(export.get("loose", []))
    run["controllers"] = dict(run.get("controllers") or {})
    own = [p["name"] for p in export["parts"]]
    run["design_of"] = {x: "" for x in own} | {f"loose:{r['name']}": "" for r in export["loose"]}
    run["placed"], run["base_of"], run["slip_of"] = {}, {p: run.get("base", "auto") for p in own}, {}
    for key in ("drives", "friction", "damping", "springs", "start"):
        run[key] = dict(run.get(key) or {})
    convex = run.get("convex") or []
    convex = list(export["bodies"]) if convex is True else list(convex)
    for name, spec in designs.items():
        there, its = _behind(name, spec["request"]["export"]), spec["request"]["run"]
        at, q = [float(x) for x in spec.get("at_mm") or (0, 0, 0)], turn_of(spec)
        for key in ("parts", "joints", "links", "loose"):
            export[key] += there[key]
        export["bodies"].update(there["bodies"])
        for p in there["parts"]:
            run["design_of"][p["name"]] = name
            run["base_of"][p["name"]] = its.get("base", "auto")
            run["slip_of"][p["name"]] = float(its.get("table_friction") or 0.0)
        for r in there["loose"]:
            run["design_of"][f"loose:{r['name']}"] = name
            run["slip_of"][f"loose:{r['name']}"] = float(its.get("table_friction") or 0.0)
        run["placed"][name] = at + q
        for key in ("drives", "friction", "damping", "start"):
            run[key].update({f"{name}/{k}": v for k, v in (its.get(key) or {}).items()})
        for k, s in (its.get("springs") or {}).items():
            s = dict(s)
            if s.get("joint"):
                s["joint"] = f"{name}/{s['joint']}"
            if s.get("between"):        # (an end on the ground is where the design was built, moved with it)
                s["between"] = [{**e, "body": f"{name}/{e['body']}"} if e.get("body") else
                                {**e, "at": [a + b for a, b in zip(at, turned(q, e["at"]))]} for e in s["between"]]
            run["springs"][f"{name}/{k}"] = s
        for who, c in controllers_of(its).items():
            run["controllers"][f"{name}/{who}" if who else name] = _controller_behind(name, c)
        also = its.get("convex") or []
        convex += list(there["bodies"]) if also is True else [f"{name}/{b}" for b in also]
        export["complete"] = export.get("complete", True) and there.get("complete", True)
        for key in ("missing", "guessed", "floating"):
            export[key] = list(export.get(key) or []) + [f"{name}/{x}" for x in there.get(key) or []]
        # a body's mesh is found from its own export's folder
        for b in there["bodies"]:
            export["bodies"][b] = {**export["bodies"][b], "mesh": os.path.join(there["folder"], there["bodies"][b]["mesh"])}
    if convex:
        run["convex"] = convex
    return export, run
