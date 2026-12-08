"""`simulate("drive", ...)`: can the motors hold and lift it, and how hard can
it push? (SIMULATION_DYNAMICS.md 4.1 and 4.3.) Static: no time is stepped.

For a pose, or every sample of a sweep:

    demand     the load each joint must hold, read from `mechanics.statics`
               (gravity, payload, stated force), never worked out again here
    transmit   carried to the motor's shaft through the gear links (their
               ratio; their `efficiency` where the record has one, else 1, said)
               and any transmission the caller states for that motor
    compare    with the motor's stall torque (`motors.py`)
    current    torque / Kt plus the no-load current
    sag        for a servo, how far off its target it settles: on the position
               gains, which are a guess unless stated

and, at one pose, the force a tip can push with, from the motors' stall torques
through the Jacobian of the joint chain.

READS AND NEVER WRITES, as `statics` does. Every figure stated is USED and the
verdict (HOLDS, CANNOT HOLD) is given on the numbers, whatever their source; a
figure that is the caller's own estimate (`guess`), and an efficiency not stated
(taken as 1), are named in `why` as information (SOURCES_INFORM.md). A MISSING
number never refuses: the answer says INCOMPLETE (no mass) or NOT MEASURED (no
motor figures) and names it, and a sweep cut short never says it holds.

Nothing here reads a project: the harness (`motor_settings.py`) turns a
component of `electrical.json` into its figures before the call arrives.
"""
import itertools
import math
import time

from . import motors as mm
from . import structural
from .model import KernelError

HOLDS, CANNOT = "holds", "cannot_hold"
INCOMPLETE, NOT_MEASURED = "incomplete", "not_measured"

#: Most poses a `grid` sweep tests.
MAX_GRID_POSES = 2000
#: A load or a Jacobian entry under this is none (N*m, N, m).
ZERO = 1e-9

AXIS_DIRECTIONS = ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))

ASSUMPTIONS = [
    mm.NO_INDUCTANCE, mm.STALL_IS_NOT_CONTINUOUS,
    "static: each demand is `statics`' load at a pose (gravity and the stated "
    "loads), with no acceleration, bearing friction or cable pull",
    "gear links carry torque by their ratio (virtual work); an efficiency is "
    "applied as the motor LIFTING the load (demand divided by it). That friction "
    "may help hold a load still is not claimed",
    "a motor's holding current is its shaft torque / Kt plus its no-load current "
    "(winding current of the DC model; what a supply delivers to a PWM driver "
    "can be less)",
    "a motor with no link and no stated transmission drives its joint directly",
    "a sweep's worst is the worst of the poses sampled, which can be a little "
    "under the true worst between them",
]


def _r(value, places=8):
    return None if value is None else round(float(value), places) + 0.0


def _num(value):
    return f"{value:.4g}"


# ── what the caller stated ──────────────────────────────────────────────────

class _Drive:
    """One motor on one joint, with what stands between them."""

    def __init__(self, joint, spec, scene):
        record = scene.joints[joint]
        self.joint, self.motion = joint, record["motion"]
        self.notes, self.problem = [], ""
        self.count, self.component, self.body = 1, None, None
        self.reduction = self.lead = self.eta = None
        self.has_transmission = False
        if not isinstance(spec, dict):
            self.motor = mm.Motor()
            self.problem = (f"{spec!r} names a component, and no electrical.json was read "
                            f"for this call: state the motor's figures")
            return
        spec = dict(spec)
        self.component = spec.pop("component", None)
        self.body = spec.pop("body", None)
        unresolved = spec.pop("unresolved", None)
        count = spec.pop("count", 1)
        if isinstance(count, int) and not isinstance(count, bool) and count >= 1:
            self.count = count
        else:
            self.notes.append(f"`count` {count!r} is not a whole number of 1 or more; read as 1")
        transmission = spec.pop("transmission", None)
        what = f"the motor on {joint!r}"
        self.motor = mm.motor(spec, what)
        self.notes += self.motor.notes
        if unresolved:
            self.problem = str(unresolved)
        if self.body is not None:
            names = {o.Label for o in scene.bodies} | {p for p in scene.part.values() if p}
            if self.body not in names:
                self.notes.append(f"component {self.component!r} says it is body {self.body!r}, "
                                  f"which this design does not have")
        if transmission is not None:
            self._transmission(transmission, what)
        if self.motion == "slider" and self.lead is None and not self.problem:
            self.problem = ("a rotary motor on a slider needs "
                            "`transmission.travel_mm_per_rev` (a leadscrew's lead, or a "
                            "belt's travel per turn) with its source, or put the motor on "
                            "a joint linked to the slider")
        if self.motion in ("ball", "rigid"):
            self.problem = f"{joint!r} is a {self.motion} joint: no motor torque is worked out for it"
        if self.motor.stall_torque is None and not self.problem:
            self.problem = ("no stall torque: state `stall_torque_nm` (or "
                            "`stall_torque_kgf_cm`) with its source")

    def _transmission(self, raw, what):
        if not isinstance(raw, dict):
            self.notes.append(f"{what}: `transmission` is {{reduction | travel_mm_per_rev, "
                              f"efficiency, source}}; it was not used")
            return
        keys = ("reduction", "travel_mm_per_rev", "efficiency")
        stray = sorted(set(raw) - set(keys) - {f"{k}_source" for k in keys} - {"source"})
        if stray:
            self.notes.append(f"{what}: `transmission` has no field {stray[0]!r}; it was not read")
        got = {}
        for key in keys:
            q, why = mm.quantity(raw.get(key), key, raw.get(f"{key}_source") or raw.get("source"))
            if why:
                self.notes.append(f"{what}: {why}")
            if q is not None:
                got[key] = q
        eta = got.get("efficiency")
        if eta is not None and eta.value > 1:
            self.notes.append(f"{what}: an efficiency of {eta.value:g} is above 1; it was not used")
            eta = None
        if self.motion == "slider":
            self.lead = got.get("travel_mm_per_rev")
            if "reduction" in got:
                self.notes.append(f"{what}: a slider takes `travel_mm_per_rev`; `reduction` "
                                  f"was not read")
        else:
            self.reduction = got.get("reduction")
            if "travel_mm_per_rev" in got:
                self.notes.append(f"{what}: `travel_mm_per_rev` belongs to a slider; not read")
        self.eta = eta
        self.has_transmission = self.lead is not None or self.reduction is not None or eta is not None

    @property
    def per_motor_rad(self):
        """Joint SI (rad or m) per radian of the motor."""
        if self.motion == "slider":
            return self.lead.value / 1000.0 / (2 * math.pi)
        return 1.0 / (self.reduction.value if self.reduction else 1.0)

    @property
    def eta_value(self):
        return self.eta.value if self.eta else 1.0

    @property
    def stall_at_joint(self):
        """The most the motor(s) give at the joint, N*m or N."""
        return self.motor.stall_torque * self.count * self.eta_value / self.per_motor_rad

    def guesses(self):
        out = [f"{self.joint} motor {n}" for n in self.motor.guessed(*self.motor.torque_fields())]
        for name, q in (("reduction", self.reduction), ("travel_mm_per_rev", self.lead),
                        ("efficiency", self.eta)):
            if q is not None and q.guess:
                out.append(f"{self.joint} transmission {name}")
        return out

    def unstated(self):
        return ([f"the transmission of {self.joint}"]
                if self.has_transmission and self.eta is None else [])

    def transmission_out(self):
        if not self.has_transmission:
            return None
        out = {}
        for name, q in (("reduction", self.reduction), ("travel_mm_per_rev", self.lead),
                        ("efficiency", self.eta)):
            if q is not None:
                out[name] = {"value": q.value, "source": q.text}
        if self.eta is None:
            out["efficiency"] = {"value": 1.0, "source": "not stated: taken as 1"}
        return out


def _links(scene, notes):
    """The design's live links as `motors.train` reads them."""
    out = []
    for k in scene.meta.get("links", []):
        if k.get("is_suppressed"):
            continue
        ratio = (float(k["value_two"]) / float(k["value_one"])
                 * (-1.0 if k.get("is_reversed") else 1.0))
        raw = k.get("efficiency")
        eta, guessed, source = None, False, None
        if raw is not None:
            q, why = mm.quantity(raw, "efficiency", k.get("efficiency_source"))
            if why:
                notes.append(f"link {k['name']!r}: {why}")
            elif q.value > 1:
                notes.append(f"link {k['name']!r}: an efficiency of {q.value:g} is above 1; "
                             f"it was not used")
            else:
                eta, guessed, source = q.value, q.guess, q.text
        out.append({"name": k["name"], "joint_one": k["joint_one"], "joint_two": k["joint_two"],
                    "ratio": ratio, "efficiency": eta, "guessed": guessed, "source": source})
    return out


class _Train:
    """The motors that hold one set of linked joints (one joint, with no link)."""

    def __init__(self, drives, motions, links):
        self.drives = drives
        self.root = drives[0].joint
        self.links = {k["name"]: k for k in links}
        self.carried = mm.train(self.root, motions, links)
        self.own = {d.joint: mm.train(d.joint, motions, links) for d in drives}

    def capacity(self):
        """(the most the motors with a figure give together at the root, N*m or
        N; the motors with none)."""
        total, without = 0.0, []
        for d in self.drives:
            if d.problem:
                without.append(d)
                continue
            at = self.carried[d.joint]
            total += d.stall_at_joint * abs(at["gain"]) * at["eta"]
        return total, without


def _used_links(carried, loads):
    """The links on the way to a joint that carries a load."""
    names = []
    for joint, c in carried.items():
        if abs(loads.get(joint, 0.0)) > ZERO:
            names += [n for n in c["links"] if n not in names]
    return names


# ── one pose ────────────────────────────────────────────────────────────────

def _own(row):
    """A joint's OWN load. Since gear links carry efficiency (`transmission.py`),
    statics puts on a driver's row what its driven joints need through the link
    as well, keeping the joint's own load as `own_load`; this module reflects the
    train itself (`motors.reflect`), so reading the total would count a driven
    joint's load twice."""
    own = row.get("own_load")
    return row["load"] if own is None else own


def _hold(train, rows):
    """The verdict of one train at one pose, from statics' *rows* {joint: row}."""
    loads = {j: _own(rows[j]) for j in train.carried if j in rows}
    util = {}                           # motor -> its share of stall, alone
    demand = {}                         # motor -> (signed at its joint, ideal)
    for d in train.drives:
        carried = train.own[d.joint]
        at_joint = mm.reflect(carried, loads)
        ideal = mm.reflect(carried, loads, lossless=True)
        demand[d.joint] = (at_joint, ideal)
        if not d.problem:
            stall = d.stall_at_joint
            util[d.joint] = (abs(at_joint) / stall) if stall > 0 else \
                (math.inf if abs(at_joint) > ZERO else 0.0)
    missing = [m for j in train.carried if j in rows for m in rows[j]["missing"]]
    guesses = [g for j in train.carried if j in rows for g in rows[j]["guessed"]]
    used = _used_links(train.carried, loads)
    guesses += [f"link {n} efficiency" for n in used if train.links[n]["guessed"]]
    unstated = [f"link {n}" for n in used if train.links[n]["efficiency"] is None]
    for d in train.drives:
        guesses += d.guesses()
        unstated += d.unstated()
    guesses = sorted(set(guesses))
    unstated = sorted(set(unstated))
    without = [d for d in train.drives if d.problem]
    together = None
    if util:
        if any(u <= ZERO for u in util.values()):
            together = 0.0
        else:
            share = sum(1.0 / u for u in util.values() if not math.isinf(u))
            together = (1.0 / share) if share > 0 else math.inf
    why, would = [], None
    nothing = all(abs(v[1]) <= ZERO for v in demand.values())
    if together is None:
        status = NOT_MEASURED
        why += [d.problem for d in without]
    elif missing:
        status = INCOMPLETE
        why.append(f"no mass for {', '.join(sorted(set(missing)))}, which can add load of "
                   f"either sign, so neither verdict is proved")
    elif nothing:
        status = HOLDS                   # nothing to hold, whatever the motor is
    elif together > 1 + 1e-9:
        bound = all(mm.one_signed(train.own[d.joint], loads) for d in train.drives)
        if without:
            status = NOT_MEASURED
            why += [f"another motor of this train has no figures: {d.problem}" for d in without]
        else:
            status = CANNOT
        if unstated:
            why.append(f"efficiency not stated for {', '.join(unstated)}: taken as 1, which "
                       + ("only reads the demand low" if bound else
                          "can read the demand either way, since the loads oppose"))
    else:
        status = HOLDS
        if unstated:
            why.append(f"efficiency not stated for {', '.join(unstated)}: taken as 1, so the "
                       f"demand is a lower bound; it still holds if those efficiencies "
                       f"multiply to at least {together:.2f}")
    if guesses and status != NOT_MEASURED:
        why.append(f"the caller's own estimate: {', '.join(guesses)}")
    return {"loads": loads, "demand": demand, "util": util, "together": together,
            "status": status, "would": would, "why": why, "guesses": guesses,
            "unstated": unstated, "complete": not missing}


def _severity(result):
    rank = {HOLDS: 0, INCOMPLETE: 1, NOT_MEASURED: 2, CANNOT: 3}[result["status"]]
    if result["would"] == CANNOT:
        rank = 2.5
    return rank


def _weight(result):
    """How bad a pose is for ordering: the share of stall, else the demand."""
    if result["together"] is not None:
        return result["together"]
    return max((abs(v[0]) for v in result["demand"].values()), default=0.0)


# ── the sweep ───────────────────────────────────────────────────────────────

def _poses(scene, pose, sweep, steps, mode, notes):
    """The poses to test (the caller's own, or the sweep's samples) and what
    is swept."""
    from . import mechanics
    base = scene._values(pose)
    if sweep in (None, False):
        return [base], []
    names = None if sweep is True else sweep
    names = mechanics._one_per_train(scene, names)
    if mode not in ("each", "together", "grid"):
        raise KernelError("`mode` is each (one joint at a time), together (all in lockstep) "
                          "or grid (every combination)")
    n = int(structural.number(steps, "steps", positive=True))
    seqs = mechanics._sequences(scene, names, pose, 1 if mode == "grid" else n,
                                "together" if mode == "together" else "each")
    capped = mechanics._one_turn(scene, seqs)
    if capped:
        notes.append(f"{', '.join(capped)}: swept over one turn")
    for cut in getattr(scene, "cut_to_train", []):
        notes.append(f"{cut['joint']}: swept {cut['range'][0]:g} to {cut['range'][1]:g}, "
                     f"what keeps every joint it is linked to inside its limits")
    swept = [{"joint": j, "from": _r(a), "to": _r(b)} for s in seqs
             for j, (a, b) in s["ends"].items()]
    poses = []
    if mode == "grid":
        k = len(swept)
        fit = n
        while fit > 1 and (fit + 1) ** k > MAX_GRID_POSES:
            fit -= 1
        if (fit + 1) ** k > MAX_GRID_POSES:
            raise KernelError(f"a grid over {k} joints is more than {MAX_GRID_POSES} poses "
                              f"even at one step: name fewer joints")
        if fit != n:
            notes.append(f"the grid was cut to {fit} steps a joint, to test at most "
                         f"{MAX_GRID_POSES} poses")
        n = fit
        axes = [[(s["joint"], s["from"] + (s["to"] - s["from"]) * i / n) for i in range(n + 1)]
                for s in swept]
        poses = [dict(base, **dict(combo)) for combo in itertools.product(*axes)]
    else:
        for s in seqs:
            poses += [mechanics._values_at(s, i / s["n"]) for i in range(s["n"] + 1)]
    for s in swept:
        s["steps"] = n
    return poses, swept


# ── the tip ─────────────────────────────────────────────────────────────────

def _chain(scene, part):
    """The joints between *part* and the ground, as `pose_state` walks them."""
    out, seen = [], set()
    while part is not None and part not in seen:
        seen.add(part)
        record = next((j for j in scene.meta["joints"]
                       if j["part_one"] == part and not j.get("is_suppressed")), None)
        if record is None:
            break
        out.append(record["name"])
        part = record["part_two"]
    return out


def _tips(tip):
    if tip is None:
        return None
    if not isinstance(tip, dict):
        raise KernelError("`tip` is {body, at [x, y, z] as built, direction [x, y, z] or "
                          "directions [[x, y, z], ...]}")
    stray = sorted(set(tip) - {"body", "at", "direction", "directions"})
    if stray:
        raise KernelError(f"`tip` has no field {stray[0]!r}. Its fields are body, at, "
                          f"direction, directions")
    raw = tip.get("directions")
    if raw is None:
        raw = [tip["direction"]] if tip.get("direction") is not None else list(AXIS_DIRECTIONS)
    if not isinstance(raw, list) or not raw:
        raise KernelError("`tip.directions` is a list of [x, y, z]")
    out = []
    for n, d in enumerate(raw):
        v = structural.point(d, f"tip.directions[{n}]")
        size = math.sqrt(structural.dot(v, v))
        if size <= ZERO:
            raise KernelError("a direction of length 0 points nowhere")
        out.append(tuple(c / size for c in v))
    return tip.get("body"), structural.point(tip.get("at"), "tip.at"), out


def _column(row, p):
    """d(tip)/d(joint) in m per rad (or m per m), from statics' row."""
    axis = row["axis_world"]
    if row["motion"] == "slider":
        return tuple(axis)
    arm = structural.sub(p, row["origin_world_mm"])
    c = structural.cross(axis, arm)
    return (c[0] / 1000.0, c[1] / 1000.0, c[2] / 1000.0)


def _push(scene, tip, pose, rows, trains, motions, links):
    body, at, directions = tip
    if body not in {o.Label for o in scene.bodies}:
        raise KernelError(f"`tip.body` {body!r} is not a body. The bodies are "
                          f"{sorted(o.Label for o in scene.bodies)}")
    placed = scene.at(pose)
    p = tuple(placed.carried(at, body))
    chain = _chain(scene, placed.part_of(body))
    if not chain:
        raise KernelError(f"no joint lies between {body!r} and the ground: nothing a motor "
                          f"does moves it")
    ball = [j for j in chain if scene.joints[j]["motion"] == "ball"]
    columns = {j: _column(rows[j], p) for j in chain if j in rows}
    groups = [(t, t.carried) for t in trains if any(j in t.carried for j in chain)]
    held_by = {j for _, c in groups for j in c}
    for j in columns:
        if j not in held_by:
            carried = mm.train(j, motions, links)
            groups.append((None, carried))
            held_by |= set(carried)
    out = []
    for d in directions:
        constraints, unmeasured, guesses, unstated, missing = [], [], [], [], []
        for train, carried in groups:
            root = next(iter(carried))
            loads = {j: _own(rows[j]) for j in carried if j in rows}
            turns = {j: structural.dot(columns[j], d) for j in carried if j in columns}
            held = mm.reflect(carried, loads)
            per_n = mm.reflect(carried, turns)
            if abs(held) <= ZERO and abs(per_n) <= ZERO:
                continue
            if train is None:
                unmeasured.append(f"{root} is on the way to the tip and has no motor stated")
                continue
            capacity, without = train.capacity()
            if abs(per_n) <= ZERO and abs(held) <= capacity:
                continue
            if without:
                unmeasured += [f"{m.joint}: {m.problem}" for m in without]
                continue
            constraints.append((root, held, per_n, capacity))
            both = {j: abs(loads.get(j, 0.0)) + abs(turns.get(j, 0.0)) for j in carried}
            used = _used_links(carried, both)
            guesses += [f"link {n} efficiency" for n in used if train.links[n]["guessed"]]
            unstated += [f"link {n}" for n in used if train.links[n]["efficiency"] is None]
            for m in train.drives:
                guesses += m.guesses()
                unstated += m.unstated()
            for j in carried:
                if j in rows:
                    missing += rows[j]["missing"]
                    guesses += rows[j]["guessed"]
        unmeasured += [f"{j} is a ball joint: no motor torque is worked out for it" for j in ball]
        row = {"direction": [_r(c) for c in d], "force_n": None, "least_n": None,
               "limited_by": None, "why": []}
        words = "push along (" + ", ".join(f"{c:g}" for c in row["direction"]) + "): "
        if unmeasured:
            row["status"] = NOT_MEASURED
            row["why"] = sorted(set(unmeasured))
            row["says"] = words + "NOT MEASURED: " + "; ".join(row["why"])
            out.append(row)
            continue
        found = mm.push_range(constraints)
        status = "measured"
        if missing:
            status = INCOMPLETE
            row["why"].append(f"no mass for {', '.join(sorted(set(missing)))}")
        if guesses:
            row["why"].append(f"the caller's own estimate: {', '.join(sorted(set(guesses)))}")
        if unstated:
            row["why"].append(f"efficiency not stated for {', '.join(sorted(set(unstated)))}: "
                              f"taken as 1, so the force is an upper bound")
        row["status"] = status
        if found["blocked"]:
            row["force_n"], row["limited_by"] = 0.0, found["blocked"]
            words += f"none: {', '.join(found['blocked'])} cannot hold the pose while pushing"
        else:
            row["force_n"] = _r(found["most"], 4)
            row["limited_by"] = found["most_by"]
            row["least_n"] = _r(found["least"], 4)
            if found["most"] is None:
                words += ("not limited by any motor (no joint on the way has to turn for it: "
                          "the structure takes it, which is a stress question)")
            else:
                words += f"{found['most']:.3f} N, limited at {found['most_by']}"
            if found["least"] > ZERO:
                words += (f"; the motors cannot hold this pose with the tip free: they need "
                          f"at least {found['least']:.3f} N of push against a surface "
                          f"({found['least_by']})")
        if row["why"]:
            words += (". INCOMPLETE: " if status == INCOMPLETE else ". ") + "; ".join(row["why"])
        row["says"] = words
        out.append(row)
    return {"body": body, "at_mm": [_r(c, 4) for c in p], "chain": chain, "pushes": out}


# ── the answer ──────────────────────────────────────────────────────────────

def _motor_row(train, d, result, pose, rows):
    unit = "N" if d.motion == "slider" else "N*m"
    at_joint, ideal = result["demand"][d.joint]
    row = {"joint": d.joint, "count": d.count, "verdict": result["status"],
           "would": result["would"], "why": list(result["why"]),
           "motor": d.motor.describe(), "transmission": d.transmission_out(),
           "worst_pose": {k: _r(v, 4) for k, v in pose.items() if abs(v) > 1e-12},
           "unit": unit, "motor_supplies_at_joint": _r(-at_joint),
           "demand_joint": _r(abs(at_joint)), "demand_joint_lossless": _r(abs(ideal))}
    if d.component:
        row["component"] = d.component
    if len(train.own[d.joint]) > 1:
        row["train"] = {j: {"per_unit_of_this_joint_si": _r(c["gain"], 9),
                            "efficiency": _r(c["eta"]), "links": c["links"],
                            "load": _r(result["loads"].get(j))}
                        for j, c in train.own[d.joint].items()}
    if d.problem:
        row.update(verdict=NOT_MEASURED, would=None,
                   why=[d.problem] + [w for w in result["why"] if w != d.problem],
                   says=f"{d.joint}: demand {abs(at_joint):.4g} {unit} at the joint. "
                        f"NOT MEASURED: {d.problem}")
        return row
    m, stall = d.motor, d.motor.stall_torque
    alone = result["util"][d.joint]
    share = result["together"]
    shared = len(result["util"]) > 1
    torque = (share if not math.isinf(share) else 0.0) * stall if shared else \
        abs(at_joint) * d.per_motor_rad / d.eta_value / d.count
    of_stall = share
    row.update(demand_motor_nm=_r(torque),
               stall_motor_nm=_r(stall),
               of_stall=None if math.isinf(of_stall) else _r(of_stall, 4),
               margin_motor_nm=_r(stall - torque),
               available_joint=_r(d.stall_at_joint),
               margin_joint=_r(d.stall_at_joint - abs(at_joint)))
    if shared:
        row["shared"] = {"motors": sorted(result["util"]), "alone_of_stall": _r(alone, 4)}
    over = of_stall > 1 + 1e-9
    current = m.current_for_torque(min(torque, stall) if over else torque)
    if current is None:
        row.update(current_a=None, current_total_a=None, current_status=NOT_MEASURED,
                   current_why="no `stall_current_a` (with `no_load_current_a`), so no "
                               "current is worked out")
    else:
        why, said = [], []
        if result["status"] == INCOMPLETE and result["why"]:
            why += result["why"]
        guessed = m.guessed(*m.current_fields())
        if guessed:
            said.append(f"the caller's own estimate: {', '.join(guessed)}")
        if m.no_load_current is None:
            why.append("no `no_load_current_a`: taken as 0, so the current reads low")
        if over:
            why.append("over stall: the current shown is the stall current")
        row.update(current_a=_r(current, 4), current_total_a=_r(current * d.count, 4),
                   current_status=INCOMPLETE if why else "measured")
        if why or said:
            row["current_why"] = "; ".join(why + said)
        if m.resistance is not None:
            row["heat_w"] = _r(current * current * m.resistance, 4)
    gains = m.gains()
    if gains is not None and gains["kp_nm_per_rad"] > 0:
        error = torque / gains["kp_nm_per_rad"] * d.per_motor_rad
        sag = error * 1000.0 if d.motion == "slider" else math.degrees(error)
        names = ", ".join(f"{k} = {gains[k]:.4g} ({gains['sources'][k]})"
                          for k in ("kp_nm_per_rad", "kd_nm_s_per_rad"))
        track = {"holding_error": None if over else _r(sag, 4),
                 "unit": "mm" if d.motion == "slider" else "deg",
                 "kp_nm_per_rad": _r(gains["kp_nm_per_rad"]),
                 "kd_nm_s_per_rad": _r(gains["kd_nm_s_per_rad"]),
                 "guessed": gains["guessed"], "sources": gains["sources"]}
        if over:
            track["says"] = "no holding error: it cannot hold the load at all"
        else:
            track["says"] = (f"settles about {sag:.3g} {track['unit']} short of its target "
                             f"under this load, " + (f"RESTING ON GUESSED GAINS: {names}"
                                                     if gains["guessed"] else f"with {names}"))
        row["tracking"] = track
    verdict = {HOLDS: "HOLDS", CANNOT: "CANNOT HOLD", INCOMPLETE: "INCOMPLETE",
               NOT_MEASURED: "NOT MEASURED"}[row["verdict"]]
    pct = "far over" if math.isinf(of_stall) else f"{of_stall * 100:.0f}% of stall"
    words = (f"{d.joint}: {verdict}. Needs {torque:.4g} N*m at "
             f"{'each motor' if d.count > 1 else 'the motor'} ({abs(at_joint):.4g} {unit} at "
             f"the joint), stall {stall:.4g} N*m: {pct}")
    if row["worst_pose"]:
        words += ", at " + ", ".join(f"{k} = {v:g}" for k, v in row["worst_pose"].items())
    if row["current_a"] is not None:
        words += f"; draws {row['current_a']:.3g} A"
        if d.count > 1:
            words += f" each, {row['current_total_a']:.3g} A in all"
        if row["current_status"] == INCOMPLETE:
            words += " (incomplete)"
    if row["would"]:
        words += (f". It would {'hold' if row['would'] == HOLDS else 'NOT hold'} on the numbers "
                  f"as given")
    if row["why"]:
        words += ". " + "; ".join(row["why"])
    if "tracking" in row:
        words += f". Tracking: {row['tracking']['says']}"
    row["says"] = words
    return row


def drive(motors=None, pose=None, payload=None, force=None, sweep=None, steps=24,
          mode="each", tip=None, masses=None, extra=None, time_limit_s=30.0,
          settings_notes=None):
    """Whether each joint's motor can hold and lift its load, and what it draws.

    `motors` {joint: {type: servo | dc, stall_torque_nm | stall_torque_kgf_cm,
    sec_per_60deg | no_load_speed_rpm | no_load_speed_rad_s, voltage_v,
    stall_current_a, no_load_current_a, supply_v, kp_nm_per_rad,
    kd_nm_s_per_rad, source, count, transmission: {reduction |
    travel_mm_per_rev, efficiency, source}}}: every figure a number or {value,
    source}, the caller's; through the harness a joint may instead name a
    component of electrical.json. `pose`, `payload`, `force`, `masses`, `extra`
    are `statics`'. `sweep`: true, or joint names / {joint, from, to}, tested at
    `steps` + 1 samples (`mode` each, together or grid). `tip` {body, at,
    direction | directions}: the force it can push with there, at `pose`."""
    try:
        return _drive(motors, pose, payload, force, sweep, steps, mode, tip, masses, extra,
                      time_limit_s, settings_notes)
    except ValueError as exc:
        raise KernelError(str(exc)) from None


def _drive(motors, pose, payload, force, sweep, steps, mode, tip, masses, extra,
           time_limit_s, settings_notes):
    from . import mechanics
    started = time.monotonic()
    limit = min(100.0, structural.number(time_limit_s, "time_limit_s", positive=True))
    scene = mechanics.Scene()
    if not scene.meta["joints"]:
        raise KernelError("there are no joints to drive: add them with `joint`")
    if motors in (None, []):
        motors = {}
    if not isinstance(motors, dict):
        raise KernelError("`motors` is {joint: {type, stall_torque_nm, ..., source}}")
    unknown = [j for j in motors if j not in scene.joints]
    if unknown:
        raise KernelError(f"`motors` names {unknown[0]!r}, which is not a joint. The joints "
                          f"are {sorted(scene.joints)}")
    notes = [str(n) for n in (settings_notes or [])]
    live = [j for j in scene.meta["joints"] if not j.get("is_suppressed")]
    motions = {j["name"]: j["motion"] for j in live}
    gone = [j for j in motors if j not in motions]
    notes += [f"{j} is suppressed: its motor was not read" for j in gone]
    links = _links(scene, notes)
    drives = [_Drive(j, spec, scene) for j, spec in motors.items() if j in motions]
    for d in drives:
        notes += d.notes
    trains, taken = [], {}
    for d in drives:
        if d.joint in taken:
            continue
        reach = mm.train(d.joint, motions, links)
        group = [x for x in drives if x.joint in reach]
        for x in group:
            taken[x.joint] = True
        trains.append(_Train(group, motions, links))
    if any(len(t.drives) > 1 for t in trains):
        notes.append("motors on one linked train are taken to share its load in proportion "
                     "to their stall torques, which their controllers must manage")
    powered = {j for t in trains for j in t.carried}
    pushing = _tips(tip)

    poses, swept = _poses(scene, pose, sweep, steps, mode, notes)
    worst = [None] * len(trains)          # (result, pose, rows) of the heaviest pose
    sternest = [None] * len(trains)       # the same, of the severest verdict
    unpowered, tested, cut = {}, 0, False
    for values in poses:
        if tested and time.monotonic() - started > limit:
            cut = True
            break
        answer = mechanics.statics(pose=values, payload=payload, force=force, masses=masses,
                                   extra=extra)
        rows = {r["joint"]: r for r in answer["joints"]}
        tested += 1
        for i, t in enumerate(trains):
            result = _hold(t, rows)
            entry = (result, answer["pose"], rows)
            if worst[i] is None or _weight(result) > _weight(worst[i][0]) + 1e-12:
                worst[i] = entry
            if sternest[i] is None or (_severity(result), _weight(result)) > \
                    (_severity(sternest[i][0]), _weight(sternest[i][0]) + 1e-12):
                sternest[i] = entry
        for name, r in rows.items():
            if name in powered:
                continue
            seen = unpowered.get(name)
            if seen is None or r["load_abs"] > seen["load"]:
                unpowered[name] = {"joint": name, "load": r["load_abs"], "unit": r["unit"],
                                   "complete": r["complete"],
                                   "pose": {k: _r(v, 4) for k, v in answer["pose"].items()
                                            if abs(v) > 1e-12}}
    if cut:
        notes.append(f"the sweep was CUT at {limit:g} s: {tested} of {len(poses)} poses were "
                     f"tested, so nothing is said to hold over the whole range")

    out_rows = []
    for i, t in enumerate(trains):
        result, at, rows = worst[i]
        stern = sternest[i][0]
        if _severity(stern) > _severity(result):
            result, at, rows = sternest[i]
        if cut and result["status"] == HOLDS:
            result = dict(result, status=INCOMPLETE, would=HOLDS,
                          why=result["why"] + ["the sweep was cut short"])
        for d in t.drives:
            out_rows.append(_motor_row(t, d, result, at, rows))

    loose = [u for u in unpowered.values() if u["load"] > ZERO or not u["complete"]]
    verdicts = [r["verdict"] for r in out_rows]
    if CANNOT in verdicts:
        holds = False
    elif verdicts and all(v == HOLDS for v in verdicts) and not loose and not cut:
        holds = True
    else:
        holds = None
    out = {"pose": {k: _r(v, 4) for k, v in scene.at(pose).wanted.items()},
           "swept": swept, "poses_tested": tested, "poses_asked": len(poses),
           "cut_short": cut, "motors": out_rows, "unpowered": loose, "holds": holds,
           "assumptions": list(ASSUMPTIONS)}
    if pushing is not None:
        at_pose = mechanics.statics(pose=pose, payload=payload, force=force, masses=masses,
                                    extra=extra)["joints"]
        out["tip"] = _push(scene, pushing, pose, {r["joint"]: r for r in at_pose}, trains,
                           motions, links)
        out["assumptions"].append(
            "the tip's force is the most the motors' STALL torques allow along each "
            "direction, with gravity and the stated loads already carried, at `pose` only; "
            "a pure force (no moment) at the point, no friction at the contact")
        if swept:
            notes.append("the tip's force is at `pose` only, not over the sweep")
    out["notes"] = notes
    lines = []
    if not out_rows:
        lines.append("no motor is stated, so nothing is said to hold. State `motors` "
                     "{joint: figures with a source}")
    elif holds:
        lines.append(f"every stated motor holds and lifts its load at "
                     f"{'the ' + str(tested) + ' poses tested' if swept else 'this pose'} "
                     f"(under stall torque, which is not a continuous rating)")
    elif holds is False:
        lines.append("NOT every motor can hold its load")
    else:
        lines.append("NOT PROVED that every motor holds its load")
    lines += [r["says"] for r in out_rows]
    for u in loose:
        lines.append(f"{u['joint']}: no motor stated; it must hold up to {u['load']:.4g} "
                     f"{u['unit']}" + ("" if u["complete"] else " (incomplete: a mass is missing)"))
    if pushing is not None:
        lines += [p["says"] for p in out["tip"]["pushes"]]
    if notes:
        lines.append("notes: " + "; ".join(notes))
    out["summary"] = "\n".join(lines)
    return out
