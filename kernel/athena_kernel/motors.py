"""Motors, hobby servos and what they drive (SIMULATION_DYNAMICS.md 4.1 and 4.3).

No FreeCAD in this file, on purpose, as in `structural.py`: every formula runs
and is tested on any machine. `drive.py` is the part that reads the kernel, and
a dynamics run can drive the same `Motor` from outside it.

THE DC MOTOR is the linear model, with inductance IGNORED:

    torque  = Kt (i - i0)           i0: the no-load current (friction)
    voltage = R i + Ke w

from a datasheet's stall torque Ts, stall current Is, no-load speed w0 and
voltage V:  R = V / Is,  Kt = Ts / (Is - i0),  Ke = (V - R i0) / w0.
Whatever the four numbers are, Kt Ke / R = Ts / w0: the torque-speed line is
straight from (0, Ts) to (w0, 0), and its slope is the motor's own damping.

A HOBBY SERVO is that motor behind its gearbox, stated at its OUTPUT shaft: a
stall torque and a speed (seconds per 60 degrees) at a voltage. The line follows
from those two; currents need a stall current, which some datasheets leave out.
Its position loop's gains are published nowhere, so they are a GUESS unless the
caller states them. Whether a servo can HOLD or LIFT a load does not depend on
them; anything about where it ends up or how it gets there does.

EVERY NUMBER IS THE CALLER'S, with a tagged source (`structural.SOURCE_TAGS`).
One with no source, or an untagged one, is KEPT as a `guess`. None is looked up.
The one number this file supplies is the guessed gain's error band,
`GUESS_ERROR_DEG`, and every answer that leans on it says it is a guess.

Units: N*m, rad/s, A, V, ohm, kg*m2, s, and degrees where a name says so.
"""
import math
from dataclasses import dataclass, field

try:
    from . import structural
except ImportError:                       # loaded by path (tests, a dynamics run)
    import importlib.util
    from pathlib import Path
    _spec = importlib.util.spec_from_file_location(
        "athena_structural", Path(__file__).with_name("structural.py"))
    structural = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(structural)

KINDS = ("dc", "servo")
#: Kilogram-force centimetres, as hobby datasheets give torque, in N*m (exact).
KGF_CM = structural.G * 0.01
#: THE GUESS for an unstated position loop: full stall torque at this much error.
#: No datasheet publishes it. It only ever reaches an answer tagged `guess`.
GUESS_ERROR_DEG = 5.0

NO_INDUCTANCE = ("DC motor model: torque = Kt (i - i0), voltage = R i + Ke w; "
                 "inductance is ignored, and so are heating, the driver's own "
                 "current limit and any change of R or Kt with temperature")
STALL_IS_NOT_CONTINUOUS = ("stall torque is the most the motor gives for a "
                           "moment, not what it can hold continuously without "
                           "overheating")

#: number field -> (what it is, must be above 0)
FIELDS = {
    "stall_torque_nm": ("stall torque, N*m", True),
    "stall_torque_kgf_cm": ("stall torque, kgf*cm", True),
    "stall_current_a": ("stall current, A", True),
    "no_load_current_a": ("no-load current, A", False),
    "no_load_speed_rpm": ("no-load speed, rev/min", True),
    "no_load_speed_rad_s": ("no-load speed, rad/s", True),
    "sec_per_60deg": ("no-load time for 60 degrees, s", True),
    "voltage_v": ("the voltage the figures are stated at, V", True),
    "supply_v": ("the voltage it is run at, V", True),
    "kp_nm_per_rad": ("position gain, N*m per rad of output error", True),
    "kd_nm_s_per_rad": ("velocity gain beyond the motor's own, N*m*s/rad", False),
    "rotor_inertia_kgm2": ("inertia at the output shaft, kg*m2", True),
}
SERVO_ONLY = ("sec_per_60deg", "kp_nm_per_rad", "kd_nm_s_per_rad")


# ── a stated number ─────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Q:
    """A number with where it came from. `tag` is one of the source tags."""
    value: float
    tag: str
    text: str

    @property
    def guess(self):
        return self.tag == "guess"


def tagged(source):
    """(tag, text) of a source as stated. None or an untagged one is a guess
    and says so: the number is kept."""
    text = " ".join(str(source or "").split())
    if not text:
        return "guess", "guess: no source stated"
    try:
        return structural.parse_source(text, "a number")
    except ValueError:
        return "guess", (f"guess: {text!r} has no source tag (start with one of "
                         f"{', '.join(structural.SOURCE_TAGS)})")


def quantity(raw, name, source=None, positive=True):
    """(Q or None, sentence or ''). *raw* is a number, or {value, source, ref}
    as `electrical.json` writes a rating; *source* stands for it when it has
    none. A value that cannot be one is not used, with a sentence."""
    if raw is None:
        return None, ""
    ref = ""
    if isinstance(raw, dict):
        stray = sorted(set(raw) - {"value", "source", "ref", "note", "unit"})
        if stray:
            return None, f"`{name}` has no field {stray[0]!r}; it was not used"
        source = raw.get("source") or source
        ref = str(raw.get("ref") or "")
        raw = raw.get("value")
        if raw is None:
            return None, f"`{name}` states no value"
    try:
        value = structural.number(raw, name, positive=positive, nonneg=not positive)
    except ValueError as exc:
        return None, f"{exc}; it was not used"
    tag, text = tagged(source)
    if ref:
        text = f"{text}; {ref}"
    return Q(value, tag, text), ""


# ── the motor ───────────────────────────────────────────────────────────────

@dataclass
class Motor:
    """A DC motor, or a servo stated at its output shaft, AT THE VOLTAGE IT IS
    RUN AT. A figure that could not be had is None and named in `missing`."""
    kind: str = "dc"
    stall_torque: float = None            # N*m
    no_load_speed: float = None           # rad/s
    stall_current: float = None           # A
    no_load_current: float = None         # A; None: not stated, read as 0
    voltage: float = None                 # V, what the figures above are at
    rotor_inertia: float = None           # kg*m2 at the output shaft
    kp: float = None                      # N*m/rad
    kd: float = None                      # N*m*s/rad
    stated: dict = field(default_factory=dict)       # field -> Q, as stated
    notes: list = field(default_factory=list)

    # constants

    @property
    def i0(self):
        return self.no_load_current or 0.0

    @property
    def resistance(self):
        if self.voltage is None or not self.stall_current:
            return None
        return self.voltage / self.stall_current

    @property
    def kt(self):
        if (self.stall_torque is None or not self.stall_current
                or self.stall_current <= self.i0):
            return None
        return self.stall_torque / (self.stall_current - self.i0)

    @property
    def ke(self):
        r = self.resistance
        if r is None or not self.no_load_speed:
            return None
        ke = (self.voltage - r * self.i0) / self.no_load_speed
        return ke if ke > 0 else None

    @property
    def damping(self):
        """The slope of the torque-speed line, Ts / w0 = Kt Ke / R, N*m*s/rad."""
        if not self.stall_torque or not self.no_load_speed:
            return None
        return self.stall_torque / self.no_load_speed

    # the line

    def torque_at_speed(self, speed, drive=1.0):
        """The torque at *speed* (rad/s) with *drive* (-1 to 1) of the voltage.
        Linear past both ends: backdriven it exceeds stall (and the current
        stall current), which a real driver may not allow."""
        d = self._need_damping()
        drive = max(-1.0, min(1.0, drive))
        return drive * self.stall_torque - d * speed

    def torque_envelope(self, speed):
        """(least, most) torque the motor can give at *speed*."""
        return self.torque_at_speed(speed, -1.0), self.torque_at_speed(speed, 1.0)

    def speed_at_torque(self, load):
        """The steady speed lifting *load* (N*m, opposing) at full voltage;
        below 0 the load drives the motor backwards."""
        d = self._need_damping()
        return (self.stall_torque - load) / d

    def current_for_torque(self, torque):
        """The winding current that gives *torque*: |torque| / Kt + i0. None
        without a stall current."""
        kt = self.kt
        if kt is None:
            return None
        return abs(torque) / kt + self.i0

    def current_at_speed(self, speed, volts=None):
        """i = (V - Ke w) / R. None without the currents."""
        r, ke = self.resistance, self.ke
        if r is None or ke is None:
            return None
        return ((self.voltage if volts is None else volts) - ke * speed) / r

    def electrical_input(self, torque, speed):
        """What the motor asks of its supply to give *torque* at *speed* (both
        in the direction of motion): {current_a (winding), volts (R i + Ke w),
        power_w, supply_current_a}. The supply current is a lossless PWM
        driver's, power / supply voltage; a motor being driven by its load
        gives none back here (0). None without the currents, or when it asks
        for more voltage than there is (`volts` says how much)."""
        r, ke = self.resistance, self.ke
        current = self.current_for_torque(torque)
        if r is None or ke is None or current is None:
            return None
        signed = math.copysign(current, torque) if torque else current
        volts = r * signed + ke * speed
        power = volts * signed
        enough = abs(volts) <= self.voltage * (1 + 1e-9)
        return {"current_a": current, "volts": volts, "power_w": power,
                "supply_current_a": max(0.0, power) / self.voltage if enough else None}

    # time

    def time_constant(self, inertia):
        """J R / (Kt Ke) = J w0 / Ts, seconds, for *inertia* J at the output."""
        return structural.number(inertia, "inertia", positive=True) / self._need_damping()

    def step_response(self, t, inertia, drive=1.0, load=0.0):
        """From rest at t = 0 with the voltage switched on, inductance ignored
        and the load constant: (speed rad/s, angle rad) at *t*. First order:
        w = wf (1 - exp(-t/tau)), angle = wf (t - tau (1 - exp(-t/tau))).
        A motor stalled by its load reads a negative final speed (backdriven);
        friction does not hold it still in this model."""
        tau = self.time_constant(inertia)
        final = (drive * self.stall_torque - load) / self._need_damping()
        grown = -math.expm1(-t / tau)
        return final * grown, final * (t - tau * grown)

    def _need_damping(self):
        d = self.damping
        if d is None:
            raise ValueError("this motor has no torque-speed line: it needs a "
                             "stall torque and a no-load speed")
        return d

    # the position loop

    def gains(self):
        """The position loop: {kp_nm_per_rad, kd_nm_s_per_rad, guessed [names],
        sources {name: text}}. None for a plain DC motor with no gain stated,
        or where there is no stall torque to guess from."""
        if self.kind != "servo" and self.kp is None:
            return None
        guessed, sources = [], {}
        kp, kd = self.kp, self.kd
        if kp is None:
            if not self.stall_torque:
                return None
            kp = self.stall_torque / math.radians(GUESS_ERROR_DEG)
            guessed.append("kp_nm_per_rad")
            sources["kp_nm_per_rad"] = (f"guess: full stall torque at {GUESS_ERROR_DEG:g} "
                                        f"degrees of error; no datasheet publishes it")
        else:
            sources["kp_nm_per_rad"] = self.stated["kp_nm_per_rad"].text
            if self.stated["kp_nm_per_rad"].guess:
                guessed.append("kp_nm_per_rad")
        if kd is None:
            kd = 0.0
            guessed.append("kd_nm_s_per_rad")
            sources["kd_nm_s_per_rad"] = ("guess: no velocity gain beyond the motor's "
                                          "own torque-speed slope")
        else:
            sources["kd_nm_s_per_rad"] = self.stated["kd_nm_s_per_rad"].text
            if self.stated["kd_nm_s_per_rad"].guess:
                guessed.append("kd_nm_s_per_rad")
        return {"kp_nm_per_rad": kp, "kd_nm_s_per_rad": kd, "guessed": guessed,
                "sources": sources}

    def servo_torque(self, target, angle, speed):
        """The torque a position servo gives (angles in rad at the output):
        kp (target - angle) - kd speed, held inside the torque-speed line."""
        g = self.gains()
        if g is None:
            raise ValueError("this motor has no position loop")
        want = g["kp_nm_per_rad"] * (target - angle) - g["kd_nm_s_per_rad"] * speed
        low, high = self.torque_envelope(speed)
        return max(low, min(high, want))

    # what an answer leans on

    def guessed(self, *names):
        """Of the stated fields *names*, those whose source is a guess."""
        return [n for n in names if n in self.stated and self.stated[n].guess]

    def torque_fields(self):
        """The stated fields the stall torque at the run voltage rests on."""
        out = [n for n in ("stall_torque_nm", "stall_torque_kgf_cm") if n in self.stated]
        if self._scaled:
            out += [n for n in ("voltage_v", "supply_v", "stall_current_a",
                                "no_load_current_a") if n in self.stated]
        return out

    def current_fields(self):
        return self.torque_fields() + [
            n for n in ("stall_current_a", "no_load_current_a") if n in self.stated
            and n not in self.torque_fields()]

    _scaled: bool = False

    def describe(self):
        """The figures and the constants, for an answer."""
        def r(v):
            return None if v is None else float(f"{v:.6g}")
        return {"type": self.kind, "stall_torque_nm": r(self.stall_torque),
                "no_load_speed_rad_s": r(self.no_load_speed),
                "voltage_v": r(self.voltage),
                "stall_current_a": r(self.stall_current),
                "no_load_current_a": r(self.no_load_current),
                "kt_nm_per_a": r(self.kt), "ke_v_s_per_rad": r(self.ke),
                "resistance_ohm": r(self.resistance),
                "sources": {n: q.text for n, q in self.stated.items()}}


def motor(spec, what="the motor"):
    """A `Motor` from *spec*: {type: dc | servo, <fields of FIELDS>, source}.
    Each field is a number or {value, source}; `source` (or `<field>_source`)
    stands for those without their own. Never raises: what cannot be used is a
    sentence in `notes` and the figure stays missing."""
    m = Motor()
    if not isinstance(spec, dict):
        m.notes.append(f"{what} must be an object of its figures")
        return m
    kind = str(spec.get("type") or "").strip().lower()
    if not kind:
        kind = "servo" if spec.get("sec_per_60deg") is not None else "dc"
        m.notes.append(f"{what} states no `type`: read as {kind}")
    if kind not in KINDS:
        m.notes.append(f"{what}: `type` {kind!r} is none of {', '.join(KINDS)}; read as dc")
        kind = "dc"
    m.kind = kind
    known = set(FIELDS) | {f"{n}_source" for n in FIELDS} | {"type", "source"}
    stray = sorted(set(spec) - known)
    if stray:
        m.notes.append(f"{what}: not a motor figure and not read: {', '.join(stray)}")
    blanket = spec.get("source")
    for name, (_, positive) in FIELDS.items():
        if kind != "servo" and name == "sec_per_60deg":
            if spec.get(name) is not None:
                m.notes.append(f"{what}: `sec_per_60deg` belongs to a servo; not read")
            continue
        q, why = quantity(spec.get(name), name, spec.get(f"{name}_source") or blanket,
                          positive=positive)
        if why:
            m.notes.append(f"{what}: {why}")
        if q is not None:
            m.stated[name] = q
    s = {n: q.value for n, q in m.stated.items()}

    def one_of(names_values, label):
        got = [(n, v) for n, v in names_values if v is not None]
        if not got:
            return None
        if len(got) > 1 and any(abs(v - got[0][1]) > 0.02 * abs(got[0][1])
                                for _, v in got[1:]):
            m.notes.append(f"{what}: {label} is stated more than once and they "
                           f"disagree ({', '.join(f'{n} = {v:.5g}' for n, v in got)}, "
                           f"in the same unit); the first is used")
        for n, _ in got[1:]:
            m.stated.pop(n, None)
        return got[0][1]

    m.stall_torque = one_of(
        [("stall_torque_nm", s.get("stall_torque_nm")),
         ("stall_torque_kgf_cm", s["stall_torque_kgf_cm"] * KGF_CM
          if "stall_torque_kgf_cm" in s else None)], "the stall torque")
    m.no_load_speed = one_of(
        [("no_load_speed_rad_s", s.get("no_load_speed_rad_s")),
         ("no_load_speed_rpm", s["no_load_speed_rpm"] * math.pi / 30.0
          if "no_load_speed_rpm" in s else None),
         ("sec_per_60deg", math.radians(60.0) / s["sec_per_60deg"]
          if "sec_per_60deg" in s else None)], "the no-load speed")
    m.stall_current = s.get("stall_current_a")
    m.no_load_current = s.get("no_load_current_a")
    m.voltage = s.get("voltage_v")
    m.rotor_inertia = s.get("rotor_inertia_kgm2")
    m.kp, m.kd = s.get("kp_nm_per_rad"), s.get("kd_nm_s_per_rad")
    if m.stall_current is not None and m.stall_current <= m.i0:
        m.notes.append(f"{what}: the stall current ({m.stall_current:g} A) is not above "
                       f"the no-load current ({m.i0:g} A), so no current is worked out")
        m.stall_current = None
        m.stated.pop("stall_current_a", None)
    if "supply_v" in s:
        _run_at(m, s["supply_v"], what)
    return m


def _run_at(m, volts, what):
    """Move the figures from the voltage they are stated at to *volts*."""
    if m.voltage is None:
        m.notes.append(f"{what}: `supply_v` is stated with no `voltage_v` for the "
                       f"figures, so they are used as they are")
        return
    if abs(volts - m.voltage) <= 1e-9 * m.voltage:
        return
    m._scaled = True
    ratio = volts / m.voltage
    r, kt, ke = m.resistance, m.kt, m.ke
    if r is not None and kt is not None:
        current = volts / r
        if current <= m.i0:
            m.notes.append(f"{what}: at {volts:g} V the motor does not overcome its "
                           f"own no-load current: no torque")
        m.stall_torque = max(0.0, kt * (current - m.i0))
        if ke is not None:
            m.no_load_speed = max(0.0, (volts - r * m.i0) / ke) or None
        m.stall_current = current
    else:
        if m.stall_torque is not None:
            m.stall_torque *= ratio
        if m.no_load_speed is not None:
            m.no_load_speed *= ratio
        if m.stall_current is not None:
            m.stall_current *= ratio
    m.notes.append(f"{what}: figures moved from {m.voltage:g} V to {volts:g} V by the DC "
                   f"model (calculated, not the datasheet's)")
    m.voltage = volts


# ── trains: motion carried by gear links, and force carried back ────────────

#: SI of one joint unit: rad per degree, or m per mm.
def si(motion):
    return 0.001 if motion == "slider" else math.pi / 180.0


def train(root, motions, links):
    """Every joint the motion of *root* carries through the links.

    *motions* {joint: motion}; *links* [{name, joint_one, joint_two, ratio
    (value_two / value_one, signed, in degrees or mm), efficiency (or None)}].
    Returns {joint: {gain, eta, unstated [link names], links [names]}}: gain is
    d(joint) / d(root) in SI (rad or m), eta the product of the efficiencies on
    the way, a link with none counted as 1 and named. Virtual work then gives
    the load on *root* of loads Q on the others: sum(gain Q / eta)."""
    out = {root: {"gain": 1.0, "eta": 1.0, "unstated": [], "links": []}}
    queue = [root]
    while queue:
        a = queue.pop(0)
        for link in links:
            one, two, ratio = link["joint_one"], link["joint_two"], link["ratio"]
            if one == a and two not in out:
                b, per = two, ratio
            elif two == a and one not in out:
                b, per = one, 1.0 / ratio
            else:
                continue
            if b not in motions or a not in motions:
                continue
            eta = link.get("efficiency")
            at = out[a]
            out[b] = {"gain": at["gain"] * per * si(motions[b]) / si(motions[a]),
                      "eta": at["eta"] * (eta if eta is not None else 1.0),
                      "unstated": at["unstated"] + ([] if eta is not None
                                                    else [link["name"]]),
                      "links": at["links"] + [link["name"]]}
            queue.append(b)
    return out


def reflect(carried, loads, lossless=False):
    """The load on a train's root from {joint: load} (N*m or N) on its joints.
    With *lossless* every efficiency is 1."""
    return sum(c["gain"] * loads.get(j, 0.0) / (1.0 if lossless else c["eta"])
               for j, c in carried.items())


def one_signed(carried, loads):
    """Whether every joint's share of the root's load pushes the same way, so
    taking an unstated efficiency as 1 can only read the demand LOW."""
    shares = [c["gain"] * loads.get(j, 0.0) for j, c in carried.items()]
    return not (any(s > 1e-12 for s in shares) and any(s < -1e-12 for s in shares))


# ── the force a machine can push with ───────────────────────────────────────

def push_range(constraints):
    """The pushes F >= 0 every motor allows. *constraints* [(name, held, per_n,
    capacity)]: the motor carries `held - F per_n` and may carry at most
    `capacity` either way. Returns {least, most (None: no motor limits it),
    most_by, least_by, blocked [names that cannot be satisfied at any F]}."""
    least, most, least_by, most_by, blocked = 0.0, None, None, None, []
    for name, held, per_n, capacity in constraints:
        if abs(per_n) <= 1e-9:
            if abs(held) > capacity * (1 + 1e-9) + 1e-12:
                blocked.append(name)
            continue
        low, high = sorted(((held - capacity) / per_n, (held + capacity) / per_n))
        if low > least:
            least, least_by = low, name
        if most is None or high < most:
            most, most_by = high, name
    if most is not None and most < least - 1e-9:
        blocked += [n for n in (least_by, most_by) if n and n not in blocked]
        if not blocked:
            blocked.append(most_by)
    return {"least": least, "most": most, "least_by": least_by, "most_by": most_by,
            "blocked": blocked}
