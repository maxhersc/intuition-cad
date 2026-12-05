"""Propeller thrust from a stated table (SIMULATION_DYNAMICS.md section 5, tier A).

A `mechanics` query, reached through the same `measure` request and as
read-only: a pose is computed, never applied, and nothing is written.

    thrust(motors, table)   total thrust, thrust-to-weight, the hover setting and
                            current, and each motor's force as a load where it acts

There is no flow solver. The thrust is the table's, the weight is `mass`'s, and
the rest is statics. The rules and the arithmetic are in `aero_inputs.py`.
"""
import math

import FreeCAD as App
import Part

from . import aero_inputs as inputs
from . import structural

THRUST_ASSUMPTIONS = (
    "STATIC thrust from the stated tables, linear between rows and never extrapolated: no "
    "airspeed, no ground effect, no battery sag, and no effect of the frame or of one "
    "propeller on another",
    "a table holds for its own motor, propeller, voltage and air; it is as good as its source",
    "grams of thrust are grams-force, g = 9.80665 m/s2; gravity acts along -Z",
    "propeller reaction torque and gyroscopic loads are not included",
)

MOTOR_FIELDS = ("name", "body", "at", "axis", "table", "faces")


def _r(value, places=4):
    return round(float(value), places) + 0.0


def _pt(p):
    return [_r(c) for c in p]


def _motors(motors, table, scene, p):
    if not isinstance(motors, list) or not motors:
        raise inputs.NotMeasured("`motors` is a list of {name, body, at, axis}: where each "
                                 "motor's thrust acts and which way it pushes")
    shared = None if table is None else inputs.read_table(table, "`table`")
    shapes = p.shapes()
    out, names = [], set()
    for n, entry in enumerate(motors):
        label = f"`motors[{n}]`"
        if not isinstance(entry, dict) or set(entry) - set(MOTOR_FIELDS):
            raise inputs.NotMeasured(f"{label} is {{{', '.join(MOTOR_FIELDS)}}}")
        name = str(entry.get("name") or f"motor{n + 1}")
        if name in names:
            raise inputs.NotMeasured(f"two motors are named {name!r}")
        names.add(name)
        body = entry.get("body")
        if body not in shapes:
            raise inputs.NotMeasured(f"{label}: {body!r} is not a body. The bodies are "
                                     f"{sorted(shapes)}")
        try:
            at = structural.point(entry.get("at"), f"{label}.at")
        except ValueError as exc:
            raise inputs.NotMeasured(str(exc)) from None
        axis = inputs.unit(entry.get("axis"), f"{label}.axis")
        own = entry.get("table")
        read = shared if own is None else inputs.read_table(own, f"{label}.table")
        if read is None:
            raise inputs.NotMeasured(f"{label} has no thrust table: give `table` for all "
                                     f"motors, or its own")
        part = p.part_of(body)
        world_axis = axis
        if part:
            v = p.motions[part].Rotation.multVec(App.Vector(*axis))
            world_axis = (v.x, v.y, v.z)
        where = p.carried(at, body)
        off = shapes[body].distToShape(Part.Vertex(App.Vector(*where)))[0]
        if any(s.isInside(App.Vector(*where), 1e-6, True) for s in shapes[body].Solids):
            off = 0.0
        out.append({"name": name, "body": body, "at": at, "world_at": where, "axis": axis,
                    "world_axis": world_axis, "table": read, "faces": entry.get("faces"),
                    "off": off})
    return out


def _loads(motors, settings, com):
    """Each motor's force at its setting, and what they add up to."""
    rows, total, moment, current = [], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0], 0.0
    for m, x in zip(motors, settings):
        thrust = inputs.read_at(m["table"], x)
        amps = inputs.read_at(m["table"], x, "current_a")
        force = tuple(thrust * a for a in m["world_axis"])
        row = {"motor": m["name"], "body": m["body"], m["table"]["against"]: _r(x),
               "thrust_n": _r(thrust, 6),
               "current_a": None if amps is None else _r(amps),
               "at_mm": _pt(m["world_at"]), "force_n": [_r(c, 6) for c in force]}
        if m["faces"] is not None:
            # `stress` reads the body as built, so the force is in the as-built frame
            row["stress_load"] = {"faces": m["faces"],
                                  "force_n": [_r(thrust * a, 6) for a in m["axis"]]}
        rows.append(row)
        total = [t + f for t, f in zip(total, force)]
        if com is not None:
            lever = structural.sub(m["world_at"], com)
            moment = [a + b / 1000.0 for a, b in zip(moment, structural.cross(lever, force))]
        current = None if current is None or amps is None else current + amps
    out = {"motors": rows, "total_force_n": [_r(c, 6) for c in total],
           "total_thrust_n": _r(sum(r["thrust_n"] for r in rows), 6),
           "upward_thrust_n": _r(total[2], 6),
           "total_current_a": None if current is None else _r(current)}
    if com is not None:
        out["moment_about_com_nm"] = [_r(c, 6) for c in moment]
    return out


def thrust(motors=None, table=None, setting=None, pose=None, masses=None, extra=None,
           air_density_kg_m3=None, air_density_source=None):
    """What propellers give a design, from a STATIC THRUST TABLE the caller states.

    `table` {rows: [{throttle | rpm, thrust_g | thrust_n, current_a}], source,
    voltage_v, disc_diameter_mm} for one motor and propeller pair; `motors`
    [{name, body, at, axis, table, faces}]: where each thrust acts (as built, it
    moves with the body) and the direction it pushes. `setting` is one throttle or
    rpm, in the table's own unit. `masses`, `extra`, `pose` as for `mass`. With
    `disc_diameter_mm` and a sourced air density, momentum theory's ideal hover
    power is given as a lower bound."""
    from . import mechanics
    try:
        scene = mechanics.Scene()
        p = scene.at(pose)
        used = _motors(motors, table, scene, p)
        density = inputs.optional(air_density_kg_m3, air_density_source, "air_density_kg_m3")
        wanted = (None if setting is None else
                  inputs.number(setting, "setting", nonneg=True))
        try:
            items, missing, _ = mechanics.mass_model(p, masses, extra)
        except ValueError as exc:
            raise inputs.NotMeasured(str(exc)) from None
    except inputs.NotMeasured as exc:
        return inputs.not_measured(str(exc), assumptions=list(THRUST_ASSUMPTIONS))
    grams, com = structural.combine(
        [(i["mass_g"], i["com"]) for i in items if i["mass_g"] is not None])
    weight = structural.weight_n(grams)
    guessed = [f"the thrust table of {m['name']}" for m in used if m["table"]["tag"] == "guess"]
    guessed += [i["name"] for i in items if i.get("tag") == "guess"]
    warnings = []
    for m in used:
        if m["off"] > 1.0:
            warnings.append(f"`at` of {m['name']} is {m['off']:.1f} mm from its body {m['body']}")
        if m["table"]["falls"]:
            warnings.append(f"the table of {m['name']} has thrust FALLING as the setting rises")

    peak = _loads(used, [inputs.strongest(m["table"])["x"] for m in used], com)
    out = {"measured": True, "pose": {k: _r(v) for k, v in p.wanted.items()},
           "mass_g": _r(grams), "weight_n": _r(weight, 6),
           "com_mm": None if com is None else _pt(com), "complete": not missing,
           "missing": missing,
           "tables": [{"motor": m["name"], "against": m["table"]["against"],
                       "source": m["table"]["source"], "voltage_v": m["table"]["voltage_v"],
                       "range": [m["table"]["rows"][0]["x"], m["table"]["rows"][-1]["x"]]}
                      for m in used],
           "highest": peak}
    words = [f"{len(used)} motor(s) at their table's most thrust: {peak['total_thrust_n']:.3f} N "
             f"in all, {peak['upward_thrust_n']:.3f} N upward"]

    # thrust to weight
    if grams <= 0:
        out["thrust_to_weight"] = None
        words.append("thrust-to-weight NOT MEASURED: nothing has a mass")
    else:
        ratio = peak["upward_thrust_n"] / weight
        out["thrust_to_weight"] = _r(ratio)
        out["thrust_to_weight_is"] = "upper bound" if missing else "measured"
        words.append(f"thrust-to-weight {ratio:.3f} (upward thrust over {grams:.1f} g)"
                     + (f", INCOMPLETE: no mass for {', '.join(missing)}, so this is an UPPER "
                        f"BOUND" if missing else ""))

    # hover
    try:
        if grams <= 0:
            raise inputs.NotMeasured("nothing has a mass, so there is no weight to hold")
        x, notes = inputs.hover_setting(
            [(m["table"], m["world_axis"][2]) for m in used], weight)
        warnings += notes
        hover = _loads(used, [x] * len(used), com)
        against = used[0]["table"]["against"]
        hover.update({"status": "lower bound" if missing else "measured",
                      "against": against, "setting": _r(x, 6)})
        amps = hover["total_current_a"]
        text = f"hover at {against} {x:.4g}"
        text += (f", {amps:.3f} A in all" if amps is not None else
                 ", current NOT MEASURED (a row it needs has no current_a)")
        if missing:
            text += " (LOWER BOUNDS: the weight is incomplete)"
        side = math.hypot(*hover["total_force_n"][:2])
        twist = math.sqrt(sum(c * c for c in hover.get("moment_about_com_nm", [0.0])))
        if side > 1e-6 or twist > 1e-6:
            text += (f"; at one setting for all, {side:.4f} N is left over sideways and "
                     f"{twist:.5f} N*m about the centre of mass, so it would not hover still")
        words.append(text)
        _ideal(hover, used, density, words, guessed, warnings)
        out["hover"] = hover
    except inputs.NotMeasured as exc:
        out["hover"] = {"status": "NOT MEASURED", "reason": str(exc)}
        words.append(f"hover NOT MEASURED: {exc}")

    if wanted is not None:
        outside = [m["name"] for m in used if inputs.read_at(m["table"], wanted) is None]
        if outside:
            reason = (f"{wanted:g} is outside the table of {', '.join(outside)}, and nothing is "
                      f"extrapolated")
            out["at_setting"] = {"status": "NOT MEASURED", "reason": reason}
            words.append(f"at setting {wanted:g}: NOT MEASURED, {reason}")
        else:
            out["at_setting"] = dict(_loads(used, [wanted] * len(used), com), status="measured",
                                     setting=wanted)
            at = out["at_setting"]
            words.append(f"at setting {wanted:g}: {at['total_thrust_n']:.3f} N in all"
                         + ("" if at["total_current_a"] is None else
                            f", {at['total_current_a']:.3f} A"))
    if guessed:
        words.append(f"GUESSED: {', '.join(guessed)}")
    out.update(guessed=guessed, warnings=warnings,
               assumptions=list(THRUST_ASSUMPTIONS)
               + ["each load's `force_n` is the force ON the body at `at_mm`; `stress_load` "
                  "(when the motor names `faces`) is the same force in the body's as-built "
                  "frame, for `stress` loads"])
    out["summary"] = ". ".join(words + warnings)
    return out


def _ideal(hover, used, density, words, guessed, warnings):
    """Momentum theory's ideal power at hover, only where a disc is stated."""
    discs = [(m, r) for m, r in zip(used, hover["motors"]) if m["table"]["disc_diameter_mm"]]
    if not discs:
        return
    if density is None:
        words.append("ideal hover power NOT MEASURED: state `air_density_kg_m3` with its source")
        return
    if len(discs) < len(used):
        words.append("ideal hover power NOT MEASURED: not every motor's table states "
                     "`disc_diameter_mm`")
        return
    total, electric = 0.0, 0.0
    for m, row in discs:
        watts = inputs.ideal_hover_power_w(row["thrust_n"], m["table"]["disc_diameter_mm"],
                                           density["value"])
        row["ideal_power_w"] = _r(watts)
        total += watts
        volts, amps = m["table"]["voltage_v"], row["current_a"]
        electric = None if electric is None or volts is None or amps is None \
            else electric + volts * amps
    hover["ideal_power_w"] = _r(total)
    hover["ideal_power_is"] = "lower bound"
    hover["air_density"] = density
    if density["tag"] == "guess":
        guessed.append("the air density")
    text = (f"momentum theory's IDEAL hover power for the stated discs is {total:.2f} W, a "
            f"LOWER BOUND only: a real propeller needs more")
    if electric is not None:
        hover["electrical_power_w"] = _r(electric)
        text += f" (table voltage x current gives {electric:.2f} W of input)"
        if electric < total:
            warnings.append("the table's input power is BELOW the ideal bound, which cannot be: "
                            "check the table, its voltage, the disc and the air density")
    words.append(text)

