"""Whether the design holds together: a body in its part, a joint's two sides.

`held` slides each piece a short way along each axis and asks whether anything
is in the way. A servo in a cradle open at the top lifts straight out; a link
laid against a servo's face comes off sideways. Both read as held to every
other check, because a joint is a record and a part is a list of bodies, so
nothing else ever asked. This is the local-freedom test of assembly planning,
done with the kernel's booleans, and it READS AND NEVER WRITES, like the rest
of `mechanics`.

What it tests:

    a body in its part       every body (or group of bodies `bonded` together)
                             against the other bodies of the same part; a body
                             in no part is an object of its own, not tested
    a joint                  everything the joint carries (the mover and all
                             outboard of it) against everything else; a slider
                             or cylindrical joint is meant to slide along its
                             axis, so that direction is not asked

A piece is HELD when moving it `move_mm` along each of +-X, +-Y, +-Z (and a
joint's own axis when it is slanted) makes it overlap something it did not
overlap before. Anything less is a direction it can leave by.

A library FASTENER (a body built from a `fastener` entry by `library_part` or
`place_part`) is taken as held by its thread, since no thread is modelled and
a tapped hole reads as an overlap. It moves with the side it is screwed into,
stays with the side it is screwed into, and a bolt with its nut through both
sides stays put and holds both. A screw drawn by hand is a body like any other
and can back out.

What it does not test, and every answer says so: a twist (a piece turning
free about some axis), an escape along a diagonal, a sub-group of bodies
leaving together, and anything friction, glue or a press fit holds. The last
the caller may state in `bonded` ([[body, body, why]]): those move as one and
are echoed back as stated, not measured.

And whether it can be TAKEN APART, which is whether it can be put together
(exp4, 2026-11-28: nine of ten designs passed the slide test by sealing each
servo inside solid plastic). With every fastener out, a body (or a bonded
group) that slides clear of everything left along one of +-X, +-Y, +-Z is
taken out, and again, until one is left; bodies left that none of can leave
are SEALED IN, and fail. Taking one out never traps another, so if any such
order exists this finds one. Every body counts here, in a part or not, since
a servo sealed in a box is sealed whatever the parts say. A clip or snap
that flexes to let a piece in is the caller's to state in `snap` ([[body,
body, why]]): those two do not block each other here (they still do in the
slide test), echoed back as stated. Each unit is first tried at the slide
test's own `move_mm`, then at the steps, so a pair the slide test measured
there is read back rather than measured again.

Speed (2026-12-18): whether a move is blocked is the same whichever pair is
asked first, so `_Scene.gains` asks what is kept or settled by boxes and
meshes first and the exact booleans after, fewest faces first, stopping at
the first hit; what two bodies share at rest is asked only when the moved
overlap could gain; a fastener cluster's `near` distances are measured only
when read. Cold, on the 2026-12-04 benchmark gearboxes, about half the time.

Speed (2026-12-23), for a design of many bodies (an 85-body robot dog took
55 s cold and ran past its caller's 60 s wait): each body's box is read once
rather than on every pair of every step (`_Scene.box`); a pair whose boxes
cannot meet at a distance is not asked there (`_Scene.window`); and the pair
that blocked a unit in a direction blocks it in every later round while the
obstacle is still there, so the take-apart does not slide into it again
(`_Apart.blocked`). None of the three changes what is measured.

The time limit: the whole of `held` runs under one limit (`HELD_SECONDS`, or
`time_limit_s`), and the kernel stops itself at it: the slide tests run first,
then the take-apart, and what was measured is reported while each piece, joint
or body that was not is named as NOT MEASURED. Running out of time never reads
as held. The caller waits longer than the limit (`llm.measure`).
"""
import time
import functools
import math

import FreeCAD as App

from . import contact, diskcache, kinds, measure, mechanics, model
from .model import KernelError

#: How far a piece is slid, mm. A fit's clearance is well under this; a piece
#: with more play than this rattles, and is not held.
MOVE_MM = 1.5
#: Overlap gained beyond what the two had at rest that counts as a hit, mm3.
HIT_MM3 = 0.5
#: A fastener this close to a body (mm) passes through it or bears on it.
NEAR_MM = 0.6
#: The longest step of a take-apart slide, mm; a piece thinner than twice it
#: along the way it goes is stepped at half its own thickness, so it cannot
#: step over a wall.
APART_STEP_MM = 2.0
APART_MIN_STEP_MM = 0.25
#: How long the whole of `held` (the slide tests and the take-apart) may run
#: before it stops and says what it did not measure, s; `time_limit_s` asks for
#: another, at most `MOST_SECONDS`.
HELD_SECONDS = 120.0
MOST_SECONDS = 600.0
#: The clock the limit is read from (a test counts its readings instead).
_clock = time.monotonic
#: A pair is passed over at a distance only when its boxes there are farther
#: apart than this, mm: far more than a box can differ between a shape and a
#: moved copy of it, so only pairs that share nothing are passed over.
BOX_MARGIN_MM = 1.0
#: A body whose lowest point is within this of z = 0 (mm) rests on the table, so
#: it cannot be slid down. Z is up and the table is the plane z = 0, as in every
#: brief of this project; a body hovering above it or sunk below it is not
#: supported by it.
TABLE_TOL_MM = 0.05
#: The library category whose bodies are held by their thread.
FASTENER = "fastener"
STAMP = "library"

_AXES = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0),
         "-y": (0, -1, 0), "+z": (0, 0, 1), "-z": (0, 0, -1)}

ASSUMPTIONS = [
    "the table is the plane z = 0 (Z up): a body resting on it (lowest point "
    "within 0.05 mm of it) cannot be slid down; nothing else is taken as ground",
    "each piece is slid along +-X, +-Y and +-Z (and a slanted joint's own "
    "axis); a twist, a diagonal escape and several bodies leaving together "
    "are not tested",
    "a library fastener is held by its thread (no thread is modelled, so a "
    "tapped hole reads as an overlap); a screw drawn by hand can back out",
    "friction, glue and a press fit hold nothing here unless stated in "
    "`bonded`, which is reported as stated, not measured",
    "taken apart with the fasteners out, one body (or bonded group) at a time, "
    "each slid clear along +-X, +-Y or +-Z in steps of at most 2 mm; a twist, "
    "a diagonal, a flexing clip (unless stated in `snap`) and two bodies "
    "leaving together are not tried",
]

#: What the test counts as holding, said after anything that is loose: facts
#: about what it sees, never how to hold a piece, which is the designer's.
COUNTS = ("A library fastener (`library_part`, or `place_part`) is counted as "
          "held by its thread; friction, glue and a press fit are not seen "
          "unless stated in `bonded`, nor a clip that flexes unless stated in "
          "`snap`")


def _refuse(fn):
    @functools.wraps(fn)
    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ValueError as exc:
            raise KernelError(str(exc)) from None
    return run


class _OutOfTime(Exception):
    """The time limit passed. From `_Scene.free`: the directions already found
    free and those not tested."""

    def __init__(self, free=(), untested=()):
        super().__init__()
        self.free, self.untested = list(free), list(untested)


def category(obj):
    record = model.stamp_of(obj, STAMP)
    return record.get("category") if isinstance(record, dict) else None


class _Sets:
    """Union-find over body names."""

    def __init__(self, names):
        self.up = {n: n for n in names}

    def find(self, n):
        while self.up[n] != n:
            self.up[n] = self.up[self.up[n]]
            n = self.up[n]
        return n

    def join(self, a, b):
        self.up[self.find(a)] = self.find(b)

    def groups(self, names):
        out = {}
        for n in names:
            out.setdefault(self.find(n), []).append(n)
        return [sorted(g) for g in out.values()]


def _bonded(raw, names):
    if raw in (None, []):
        return []
    if not isinstance(raw, list):
        raise ValueError("`bonded` is a list of [body, body, why]")
    out = []
    for entry in raw:
        if (not isinstance(entry, (list, tuple)) or len(entry) != 3
                or not all(isinstance(x, str) for x in entry)):
            raise ValueError("every `bonded` entry is [body, body, why]")
        a, b, why = entry[0], entry[1], " ".join(entry[2].split())
        for n in (a, b):
            if n not in names:
                raise ValueError(f"`bonded` names {n!r}, which is not a body. "
                                 f"The bodies are {sorted(names)}")
        if len(why) < 2:     # any short reason counts ("foam tape"); it is echoed as stated
            raise ValueError(f"bonding {a!r} and {b!r} needs a reason: say what holds them "
                             f"(foam tape; glued with epoxy; a 0.1 mm press fit)")
        out.append({"a": a, "b": b, "why": why})
    return out


class _Scene:
    """The posed shapes, the rest overlaps (cached) and the fasteners."""

    def __init__(self, pose, move_mm, deadline=math.inf):
        self.deadline = deadline
        self._boxes = {}
        scene = mechanics.Scene()
        self.scene = scene
        self.shapes = scene.at(pose or {}).shapes()
        self.move = move_mm
        self.fasteners = {o.Label for o in scene.bodies if category(o) == FASTENER}
        self._rest = {}
        self._sigs = {}
        self._table = None
        self._faces = {}
        # Meshes for the quick "they share nothing", and the exact answers
        # kept across queries and edits (`contact.py`).
        self.meshes = contact.Meshes()

    def tick(self):
        """Stop here when the time limit has passed. Asked before anything
        that can take long, so what is running is the only overrun."""
        if _clock() >= self.deadline:
            raise _OutOfTime

    def box(self, name):
        """The body's box where it sits, as (xmin, ymin, zmin, xmax, ymax,
        zmax). Read once: OCCT computes it on every ask, which was two thirds
        of an 85-body take-apart. Read again once the body has been meshed,
        since a shape's box is then taken from its mesh."""
        meshed = name in self.meshes._base
        got = self._boxes.get(name)
        if got is None or got[0] != meshed:
            b = self.shapes[name].BoundBox
            got = self._boxes[name] = (meshed, (b.XMin, b.YMin, b.ZMin,
                                                b.XMax, b.YMax, b.ZMax))
        return got[1]

    def window(self, m, o, d):
        """(low, high): the distances *m* can be moved along *d* at which its
        box meets *o*'s (within `BOX_MARGIN_MM`), or None when there are
        none. Outside it the two share nothing."""
        a, b = self.box(m), self.box(o)
        low, high = -math.inf, math.inf
        for k in range(3):
            near = b[k] - a[k + 3] - BOX_MARGIN_MM
            far = b[k + 3] - a[k] + BOX_MARGIN_MM
            c = d[k]
            if abs(c) < 1e-12:
                if near > 0 or far < 0:
                    return None
                continue
            lo, hi = (near / c, far / c) if c > 0 else (far / c, near / c)
            low, high = max(low, lo), min(high, hi)
        return (low, high) if low <= high else None

    def overlap(self, a, b, shape_a=None, defer=False):
        """The volume *a* (at *shape_a*, else where it sits) shares with *b*.
        With *defer*, None instead of an answer that needs the exact boolean,
        so the caller can ask the cheaper pairs first (`gains`)."""
        self.tick()
        sa = shape_a if shape_a is not None else self.shapes[a]
        sb = self.shapes[b]
        slack = 1e-6 if shape_a is None else 0.0
        if not measure._boxes_meet(sa.BoundBox, sb.BoundBox, slack):
            return 0.0
        cross = self._cross_key(a, sa, b, sb)
        crossed = cross is not None and cross in _CROSSING
        if defer:
            mode = "put off" if crossed else "defer"
        else:
            mode = "boolean" if crossed else None
        try:
            return contact.cached("volume", a, sa, b, sb, self.meshes,
                                  lambda: self._exact(a, sa, b, sb, mode))
        except _Defer:
            # not an answer: the miss is counted when the boolean is made
            contact.STATS["misses"] -= 1
            if cross is not None:
                if len(_CROSSING) >= contact.MAX_CACHED:
                    _CROSSING.clear()
                _CROSSING.add(cross)
            return None
        except KernelError:
            return HIT_MM3      # an intersection the kernel cannot make: a hit

    def _cross_key(self, a, sa, b, sb):
        """The pair at this relative placement, by both bodies' exact
        geometry, as `contact.cached` keys it; None when it cannot be."""
        ka, kb = self.meshes.key(a, sa), self.meshes.key(b, sb)
        if ka is None or kb is None:
            return None
        return (ka, kb, contact._relative(sa, sb))

    def _exact(self, a, sa, b, sb, mode=None):
        """The shared volume. *mode*: None (the meshes, then the boolean),
        `defer` (the meshes, then `_Defer` instead of the boolean), `put off`
        (`_Defer` at once: the meshes are known to cross) or `boolean`."""
        if mode in (None, "defer") and contact.apart(
                sa, self.meshes.of(a, sa), sb, self.meshes.of(b, sb)):
            return 0.0
        if mode in ("defer", "put off"):
            raise _Defer
        return measure._shared_volume(sa, sb)[1]

    def cost(self, a, b):
        """A rough price of the boolean of *a* and *b*: their faces."""
        for n in (a, b):
            if n not in self._faces:
                shape = self.shapes[n]
                try:
                    self._faces[n] = shape.countElement("Face")
                except Exception:
                    self._faces[n] = len(shape.Faces)
        return self._faces[a] + self._faces[b]

    def gains(self, pairs, shape_of):
        """The first (mover, obstacle) pair found in *pairs* that, the mover at
        `shape_of(mover)`, overlaps more than `HIT_MM3` beyond what the two
        overlapped at rest, else None. Whether there is one is the same in any
        order, so what is already known, or settled by the boxes and meshes, is asked first,
        and the exact booleans after, cheapest first, stopping at a hit."""
        later = []
        for m, o in pairs:
            now = self.overlap(m, o, shape_of(m), defer=True)
            if now is None:
                later.append((self.cost(m, o), len(later), m, o))
            elif self._gained(m, o, now):
                return m, o
        for _, _, m, o in sorted(later):
            if self._gained(m, o, self.overlap(m, o, shape_of(m))):
                return m, o
        return None

    def _gained(self, m, o, now):
        # what they shared at rest is never negative, so an overlap of no
        # more than `HIT_MM3` gains nothing and the rest is not asked
        return now > HIT_MM3 and now - self.rest(m, o) > HIT_MM3

    def sig(self, names):
        """What a test of these bodies depends on, as one hashable value: each
        body's exact geometry (a BREP hash) and where it sits, in no order.
        None when a body cannot be hashed (then nothing is kept)."""
        out = []
        for n in names:
            if n not in self._sigs:
                key = self.meshes.key(n, self.shapes[n])
                self._sigs[n] = None if key is None else \
                    (key, contact.placement_key(self.shapes[n].Placement))
            if self._sigs[n] is None:
                return None
            out.append(self._sigs[n])
        return tuple(sorted(out))

    def rest(self, a, b):
        key = (a, b) if a <= b else (b, a)
        if key not in self._rest:
            self._rest[key] = self.overlap(a, b)
        return self._rest[key]

    def near(self, a, b):
        self.tick()
        sa, sb = self.shapes[a], self.shapes[b]
        if not measure._boxes_meet(sa.BoundBox, sb.BoundBox, NEAR_MM):
            return False
        try:
            return contact.cached("distance", a, sa, b, sb, self.meshes,
                                  lambda: sa.distToShape(sb)[0]) <= NEAR_MM
        except Exception:
            return False

    def on_table(self, names=None):
        """The bodies resting on the table plane z = 0 (the lowest point
        within `TABLE_TOL_MM` of it, above or below)."""
        if self._table is None:
            self._table = sorted(
                n for n, shape in self.shapes.items()
                if abs(model.bbox(shape).ZMin) <= TABLE_TOL_MM)
        return [n for n in self._table if names is None or n in names]

    def free(self, movers, obstacles, directions):
        """The directions in *directions* the movers can go with nothing
        gained in their way. The table is in the way of anything that rests
        on it: it cannot go down."""
        # The answer is a function of the movers' and obstacles' geometry and
        # placement alone, so a test none of whose bodies changed is read
        # back (in this process or from `diskcache`) and measures nothing.
        sm, so = self.sig(movers), self.sig(obstacles)
        if sm is None or so is None:
            return self._free(movers, obstacles, directions)
        key = ("free", self.move, sm, so, tuple(directions))
        hit, kept = diskcache.get("held", key)
        if hit and isinstance(kept, list):
            return kept
        got = self._free(movers, obstacles, directions)
        diskcache.put("held", key, got)
        return got

    def _free(self, movers, obstacles, directions):
        out = []
        pairs = [(m, o) for m in movers for o in obstacles]
        down = bool(self.on_table(set(movers)))
        for i, (label, d) in enumerate(directions):
            if down and d[0] == 0 and d[1] == 0 and d[2] < 0:
                continue
            try:
                self.tick()
                live = []
                for m, o in pairs:
                    w = self.window(m, o, d)
                    if w and w[0] <= self.move <= w[1]:
                        live.append((m, o))
                v = App.Vector(*d) * self.move
                if not self.gains(live, _Shifted(self.shapes, v)):
                    out.append(label)
            except _OutOfTime:
                raise _OutOfTime(out, [k for k, _ in directions[i:]]) from None
        return out


#: Pairs (as `_cross_key` gives them) the meshes could not rule apart, so the
#: answer is the boolean's: asked again, the mesh test is not made again.
_CROSSING = set()


class _Defer(Exception):
    """The answer needs the exact boolean; put off so cheaper pairs go first."""


class _Shifted:
    """Each mover's shape moved by *v*, made once (geometry shared, not
    copied)."""

    def __init__(self, shapes, v):
        self.shapes, self.v, self.done = shapes, v, {}

    def __call__(self, name):
        if name not in self.done:
            self.done[name] = self.shapes[name].translated(self.v)
        return self.done[name]


class _Cluster(dict):
    """One cluster of fasteners: `fasteners`, the bodies they are screwed
    `in`, and the bodies they pass through or bear on (`near`), which is a
    distance per body and is measured only when it is first read: a cluster
    screwed into one side or the other never needs it."""

    def __init__(self, sc, group, anchored, others):
        super().__init__(fasteners=group)
        self["in"] = anchored
        self._ask = (sc, others)

    def __missing__(self, key):
        if key != "near" or self._ask is None:
            raise KeyError(key)
        sc, others = self._ask
        self["near"] = {o for f in self["fasteners"] for o in others
                        if o not in self["in"] and sc.near(f, o)}
        self._ask = None
        return self["near"]


class _Fasteners:
    """Fasteners that touch each other (a bolt and its nut) as one cluster,
    each with the bodies it is screwed into and the bodies it passes or
    bears on."""

    def __init__(self, sc, others):
        sets = _Sets(sorted(sc.fasteners))
        names = sorted(sc.fasteners)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                if sc.rest(a, b) > HIT_MM3 or sc.near(a, b):
                    sets.join(a, b)
        self.clusters = []
        for group in sets.groups(names):
            anchored = {o for f in group for o in others if sc.rest(f, o) > HIT_MM3}
            self.clusters.append(_Cluster(sc, group, anchored, others))

    def split(self, movers, fixed):
        """(fasteners that move with *movers*, fasteners that stay, the
        clusters screwed into both sides)."""
        go, stay, both = [], [], []
        for c in self.clusters:
            in_m, in_f = c["in"] & movers, c["in"] & fixed
            if in_m and in_f:
                both.append(c)
                stay += c["fasteners"]
            elif in_m:
                go += c["fasteners"]
            elif in_f:
                stay += c["fasteners"]
            elif c["near"] & movers and not c["near"] & fixed:
                go += c["fasteners"]
            else:
                stay += c["fasteners"]
        return go, stay, both


def _snaps(raw, names):
    """`snap` as [{a, b, why}]: a clip that flexes to let one piece past the
    other, so the two do not block each other when it is taken apart."""
    if raw in (None, []):
        return []
    if not isinstance(raw, list):
        raise ValueError("`snap` is a list of [body, body, why]")
    out = []
    for entry in raw:
        if (not isinstance(entry, (list, tuple)) or len(entry) != 3
                or not all(isinstance(x, str) for x in entry)):
            raise ValueError("every `snap` entry is [body, body, why]")
        a, b, why = entry[0], entry[1], " ".join(entry[2].split())
        for n in (a, b):
            if n not in names:
                raise ValueError(f"`snap` names {n!r}, which is not a body. "
                                 f"The bodies are {sorted(names)}")
        if len(why) < 2:
            raise ValueError(f"a snap between {a!r} and {b!r} needs a reason: say what flexes "
                             f"(the lid's two 1 mm hooks flex over the rim)")
        out.append({"a": a, "b": b, "why": why})
    return out


def _span(box, d):
    """(low, high) of a box (`_Scene.box`) along an axis direction."""
    i = next(k for k in range(3) if d[k])
    lo, hi = box[i], box[i + 3]
    return (lo, hi) if d[i] > 0 else (-hi, -lo)


class _Apart:
    """Take the design apart: fasteners out, then any unit that slides clear
    of what is left, until none can."""

    def __init__(self, sc, units, snaps):
        self.sc, self.units = sc, units
        # (unit, direction) -> (mover, obstacle, distance) that blocked it
        self.blocked = {}
        self.pass_through = {frozenset((x["a"], x["b"])) for x in snaps}

    def _clear(self, unit, rest):
        """The direction *unit* slides clear of *rest* by, or None. Kept by
        the geometry and placement of every body in it, so a take-apart whose
        bodies did not change (or only some did) re-asks nothing it asked."""
        su, sr = self.sc.sig(unit), self.sc.sig(rest)
        key = None
        if su is not None and sr is not None:
            skip = sorted((sorted((self.sc.sig([m])[0], self.sc.sig([o])[0]))
                           for m in unit for o in rest
                           if frozenset((m, o)) in self.pass_through))
            key = ("clear", su, sr, repr(skip))
            hit, kept = diskcache.get("held", key)
            if hit and (kept is None or kept in _AXES):
                return kept
        way = self._clear_now(unit, rest)     # raises at the time limit: not kept
        if key is not None:
            diskcache.put("held", key, way)
        return way

    def _clear_now(self, unit, rest):
        sc = self.sc
        boxes = {n: sc.box(n) for n in unit}
        pairs = [(m, o) for m in unit for o in rest
                 if frozenset((m, o)) not in self.pass_through]
        others = set(rest)
        tried = []
        for label, d in _AXES.items():
            u_lo = min(_span(boxes[n], d)[0] for n in unit)
            o_hi = max((_span(sc.box(o), d)[1] for o in rest), default=u_lo)
            tried.append((o_hi - u_lo, label, d))
        for travel, label, d in sorted(tried):
            if travel <= 0:
                return label
            # The obstacle that blocked this unit this way in an earlier round
            # is still there: the same pair at the same distance, so blocked.
            hit = self.blocked.get((tuple(unit), label))
            if hit and hit[1] in others and hit[2] < travel:
                continue
            thin = min(_span(boxes[n], d)[1] - _span(boxes[n], d)[0] for n in unit)
            step = max(APART_MIN_STEP_MM, min(APART_STEP_MM, thin / 2))
            n_steps = int(math.ceil(travel / step))
            # First the slide test's own distance, then the steps: a unit the
            # slide test already found blocked there is blocked here without
            # a new boolean (the pair at that distance is kept), and a
            # collision there that the steps would pass over is not missed.
            at = [sc.move] if sc.move < travel else []
            at += [min(k * step, travel + 0.01) for k in range(1, n_steps + 1)]
            windows = [(m, o, w) for m, o in pairs
                       for w in (sc.window(m, o, d),) if w]
            blocked = False
            for x in at:
                sc.tick()
                live = [(m, o) for m, o, w in windows if w[0] <= x <= w[1]]
                if not live:
                    continue
                v = App.Vector(*d) * x
                got = sc.gains(live, _Shifted(sc.shapes, v))
                if got:
                    self.blocked[(tuple(unit), label)] = (*got, x)
                    blocked = True
                    break
            if not blocked:
                return label
        return None

    def run(self):
        left = [list(u) for u in self.units]
        order = []
        cut = False
        vol = {n: abs(self.sc.shapes[n].Volume) for u in left for n in u}
        try:
            while len(left) > 1:
                self.sc.tick()
                taken = None
                for unit in sorted(left, key=lambda u: sum(vol[n] for n in u)):
                    rest = [n for other in left if other is not unit for n in other]
                    way = self._clear(unit, rest)
                    if way is not None:
                        taken = (unit, way)
                        break
                if taken is None:
                    break
                order.append({"bodies": taken[0], "out": taken[1]})
                left.remove(taken[0])
        except _OutOfTime:
            cut = True
        if cut:
            untried = sorted(n for u in left for n in u)
            first = ", ".join(f"{'+'.join(o['bodies'])} {o['out']}" for o in order)
            return {"ok": None, "order": order, "sealed": [],
                    "text": f"the take-apart stopped at the time limit, so whether "
                            f"{', '.join(untried)} can be put together is NOT MEASURED"
                            + (f" (taken out before that: {first})" if first else "")}
        if len(left) == 1:
            order.append({"bodies": left[0], "out": "last"})
            left = []
        sealed = sorted(n for u in left for n in u)
        text = ""
        if sealed:
            first = ", ".join(f"{'+'.join(o['bodies'])} {o['out']}" for o in order)
            text = (f"with the fasteners out, {', '.join(sealed)} cannot be taken "
                    f"apart: none of them slides clear of the others along X, Y or Z, "
                    f"so it cannot be put together either"
                    + (f" (taken out first: {first})" if first else "")
                    + ". A clip that flexes is not seen unless stated in `snap`")
        return {"ok": not sealed, "order": order, "sealed": sealed, "text": text}


def _mount_row(record, sc, fast, movers, fixed, free, alone=None):
    """What a `mount` (PART_KINDS.md section 6) says about a bought body, read
    against what was measured: the body, what carries it, the screws named in
    `by` and which of them reach both sides (through the one and into the other,
    or through the one and bearing on the other), and the sentence for it."""
    body, by = record.get("body"), list(record.get("by") or [])
    carrier = record.get("carrier") or record.get("part_two")
    # "both" is the mounted body and what carries it: a screw that reaches only
    # what hangs from the body (an arm on its shaft) does not hold the body
    own = {b for b in movers if sc.scene.part.get(b) == sc.scene.part.get(body)}
    reaching = sorted({f for c in fast.clusters
                       if (c["in"] | c["near"]) & own and (c["in"] | c["near"]) & fixed
                       for f in c["fasteners"]})
    known = [b for b in by if b in sc.shapes]
    holding = [b for b in known if b in reaching]
    row = {"body": body, "on": carrier, "by": by, "holding": holding,
           "not_holding": [b for b in by if b not in holding]}
    if not by:
        row["says"] = (f"{body} is mounted on {carrier} with nothing named to hold it "
                       f"(`by` is empty): it is tested only as a made body is, against "
                       f"what is round it")
    elif not holding:
        row["says"] = (f"{body} is mounted on {carrier} by {', '.join(by)}, but none of them "
                       f"reaches both (a screw reaches both when it goes through one and "
                       f"into or against the other)")
    elif row["not_holding"]:
        row["says"] = (f"{body} is held to {carrier} by {', '.join(holding)}; "
                       f"{', '.join(row['not_holding'])} named in `by` does not reach both sides")
    else:
        row["says"] = f"{body} is held to {carrier} by {', '.join(holding)}"
    if free:
        row["says"] += f"; it can still come away {_phrase(free)}"
    elif alone and not holding:
        # Nothing named holds the body; what stops the group is a part that
        # hangs from it, so say that as well as the body alone.
        hanging = sorted(movers - own)
        row["only_by_hanging"] = True
        row["alone_free"] = list(alone)
        row["says"] += (f"; {body} alone can come away {_phrase(alone)} against what is "
                        f"round it, and the mounted group cannot move only because of "
                        f"{', '.join(hanging)}, which hangs from it")
    return row


def _mounted_side(scene, mount):
    """The parts on the mounted body's side of a mount recorded with the carrier
    as the moving part: the mounted body's own part and what other joints hang
    from it."""
    live = [j for j in scene.meta.get("joints") or []
            if not j.get("is_suppressed") and j["name"] != mount["name"]]
    side = {mount["part_two"]}
    while True:
        more = {j["part_one"] for j in live if j["part_two"] in side} - side
        if not more:
            return side
        side |= more


def _directions(extra_axis=None, skip_axis=None):
    dirs = list(_AXES.items())
    if skip_axis is not None:
        dirs = [(k, d) for k, d in dirs
                if abs(abs(sum(a * b for a, b in zip(d, skip_axis))) - 1) > 1e-3]
    if extra_axis is not None:
        aligned = any(abs(sum(a * b for a, b in zip(d, extra_axis)) - 1) < 1e-3
                      for _, d in _AXES.items())
        if not aligned:
            ax = tuple(extra_axis)
            dirs += [("+axis", ax), ("-axis", tuple(-a for a in ax))]
    return dirs


def _unit_axis(record):
    a = record.get("axis")
    if isinstance(a, str):
        a = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1), "-x": (-1, 0, 0),
             "-y": (0, -1, 0), "-z": (0, 0, -1)}.get(a.lower().lstrip("+"))
    if not a:
        return None
    n = math.sqrt(sum(c * c for c in a))
    return tuple(c / n for c in a) if n > 1e-12 else None


def _vol(shape):
    try:
        return f"{shape.Volume:.1f}"
    except Exception:
        return "unknown"


def _phrase(free):
    return ", ".join(free)


def _not_taken_apart(apart):
    return ([{"id": "apart", "what": "apart", "text": apart["text"]}]
            if apart["ok"] is None else [])


def _rest_untested(untested):
    return (f" ({_phrase(untested)} not tested: the time limit passed)"
            if untested else "")


@_refuse
def _held(pose=None, move_mm=MOVE_MM, bonded=None, snap=None, time_limit_s=None):
    """Which bodies can slide out of their part, which joints can slide
    apart, and whether it can be taken apart at all. Changes nothing."""
    try:
        move = float(move_mm)
    except (TypeError, ValueError):
        raise ValueError("move_mm is a number of millimetres") from None
    if not 0.05 <= move <= 20:
        raise ValueError("move_mm is between 0.05 and 20 mm")
    try:
        limit = HELD_SECONDS if time_limit_s is None else float(time_limit_s)
    except (TypeError, ValueError):
        raise ValueError("time_limit_s is a number of seconds") from None
    if not 0 <= limit <= MOST_SECONDS:
        raise ValueError(f"time_limit_s is between 0 and {MOST_SECONDS:g} s")
    sc = _Scene(pose, move, _clock() + limit)
    names = list(sc.shapes)
    bonds = _bonded(bonded, set(names))
    snaps = _snaps(snap, set(names))
    # A solid turned inside out (negative volume) or not closed answers every
    # boolean with nonsense: it is a failure of its own, named, and left out
    # of the slides (exp4 gearbox r4, 2026-11-28: three such gears passed done).
    broken = []
    for n in names:
        shape = sc.shapes[n]
        try:
            fine = contact.valid(n, shape, sc.meshes)
        except Exception:
            fine = False
        if not fine:
            broken.append({"id": n, "what": "invalid", "text":
                           f"{n} is not a valid solid (volume {_vol(shape)} mm3): its "
                           f"faces point the wrong way or do not close, so nothing "
                           f"about it can be measured. Rebuild it as a closed solid "
                           f"(`Part.Solid(Part.Shell(faces))`, then `.fix()`, or "
                           f"`.reversed()` if its volume is negative)"})
    if broken:
        bad = {b["id"] for b in broken}
        names = [n for n in names if n not in bad]
        sc.fasteners -= bad
    # A body in no part is an object of its own (a box and its separate lid),
    # not a claim that it is fixed to anything: it is neither tested nor an
    # obstacle, and is named so a forgotten servo is seen.
    unfiled = sorted(n for n in names
                     if n not in sc.fasteners and sc.scene.part.get(n) is None)
    others = [n for n in names if n not in sc.fasteners and n not in unfiled]
    # A mount no part carries yet has no joint, so nothing here tests it.
    pending = [x for x in sc.scene.meta.get("mounts") or [] if x.get("body") in names]
    paper = ("" if not pending else
             ". Mounted, but with no joint here (the mount is kept for `use(...)`), so "
             "the mount is not tested: "
             + ", ".join(f"{x['body']} on {x['on']}" for x in pending))
    base = {"move_mm": move, "assumptions": ASSUMPTIONS, "bonded": bonds,
            "snap": snaps, "fasteners": sorted(sc.fasteners), "not_in_a_part": unfiled,
            "on_table": sc.on_table(), "pending_mounts": pending}
    # Taken apart: every valid body but the fasteners, in a part or not.
    loose_bodies = [n for n in names if n not in sc.fasteners]
    bond_sets = _Sets(loose_bodies)
    for b in bonds:
        if b["a"] in bond_sets.up and b["b"] in bond_sets.up:
            bond_sets.join(b["a"], b["b"])

    def take_apart():
        apart = _Apart(sc, bond_sets.groups(loose_bodies), snaps).run() \
            if len(loose_bodies) > 1 else {"ok": True, "order": [], "sealed": [], "text": ""}
        base["apart"] = apart
        return apart, ([{"id": "apart", "what": "apart", "text": apart["text"]}]
                       if apart["ok"] is False else [])

    if len(others) < 2 and not broken:
        apart, apart_loose = take_apart()
        if not apart_loose:
            # `untested`: the bodies (fasteners aside) that could have been slid
            # against each other had they been filed in parts. Two or more means
            # the slide test had something to test and tested none of it, which
            # acceptance reads as NOT MEASURED, never a pass (live run,
            # 2026-12-09: a bracket and its wall in no part read PASS held).
            missed = _not_taken_apart(apart)
            return {**base, "ok": None if missed else True, "pieces": [], "joints": [],
                    "loose": [], "not_measured": missed,
                    "cut_short": [x["id"] for x in missed],
                    "untested": loose_bodies if len(loose_bodies) > 1 else [],
                    "summary": "fewer than two bodies filed in parts: nothing claims "
                               "to be held together"
                               + (f" ({', '.join(unfiled)} in no part, each an object "
                                  f"of its own)" if len(unfiled) > 1 else "")
                               + (f". {apart['text']}" if apart["ok"] is None else "")
                               + paper}
    else:
        apart = None            # after the slide tests, which are the quicker half
    sets = _Sets(others)
    for b in bonds:
        if b["a"] in sets.up and b["b"] in sets.up:
            sets.join(b["a"], b["b"])
    try:
        fast = _Fasteners(sc, others)
    except _OutOfTime:
        fast = None             # nothing that depends on the fasteners is measured
    members = mechanics._members(sc.scene)

    pieces, loose, missed = [], list(broken), []
    if len(others) < 2:
        others = []
    groups = {}
    for part, bodies in members.items():
        if sc.scene.part.get(bodies[0]) is None:
            continue
        groups[part] = [b for b in bodies if b in others]
    for part, bodies in groups.items():
        units = sets.groups(bodies)
        if len(units) < 2:
            continue
        for unit in units:
            m, f = set(unit), set(bodies) - set(unit)
            ident = "+".join(unit)
            where = f"in part {part}"
            both, untested = [], []
            try:
                if fast is None:
                    raise _OutOfTime
                go, stay, both = fast.split(m, f)
                free = [] if both else sc.free(sorted(m) + go, sorted(f) + stay,
                                               _directions())
            except _OutOfTime as late:
                free, untested = late.free or None, late.untested
            row = {"id": ident, "bodies": unit, "part": part, "free": free,
                   "screwed": [c["fasteners"] for c in both]}
            pieces.append(row)
            if free:
                loose.append({"id": ident, "what": "body",
                              "text": f"{ident} {where} can slide out "
                                      f"{_phrase(free)}" + _rest_untested(untested)})
            elif free is None:
                missed.append({"id": ident, "what": "body",
                               "text": f"{ident} {where} was not tested before the "
                                       f"time limit"})

    joints = []
    mounted_bodies = set()
    outboard = mechanics._outboard(sc.scene)
    for record in sc.scene.meta.get("joints") or []:
        if record.get("is_suppressed"):
            continue
        name = record["name"]
        parts_m = outboard.get(name, set())
        if record.get("mount") and record.get("carrier") == record.get("part_one"):
            # recorded the other way round (the mounted body's part is grounded):
            # the question is still whether the mounted side comes away
            parts_m = _mounted_side(sc.scene, record)
        m = {b for b in others if sc.scene.part.get(b) in parts_m}
        f = set(others) - m
        if not m or not f:
            continue
        axis = _unit_axis(record)
        slides = record.get("motion") in ("slider", "cylindrical")
        dirs = _directions(extra_axis=None if slides else axis,
                           skip_axis=axis if slides else None)
        bonded_across = [b for b in bonds if (b["a"] in m) != (b["b"] in m)]
        both, untested, alone = [], [], None
        try:
            if fast is None:
                raise _OutOfTime
            go, stay, both = fast.split(m, f)
            free = [] if (both or bonded_across) else sc.free(
                sorted(m) + go, sorted(f) + stay, dirs)
        except _OutOfTime as late:
            free, untested = late.free or None, late.untested
        if record.get("mount") and free == [] and not bonded_across and not both:
            # the mounted body's own bodies, without what hangs from it
            own = {b for b in m if sc.scene.part.get(b) == sc.scene.part.get(record.get("body"))}
            if own and own != m:
                try:
                    alone = sc.free(sorted(own), sorted(f), dirs)
                except _OutOfTime:
                    free = None     # whether it is held at all is not known
        joints.append({"joint": name, "moves": sorted(parts_m), "free": free,
                       "slides_along_axis": slides,
                       "screwed": [c["fasteners"] for c in both],
                       "bonded": bonded_across})
        if free is None:
            missed.append({"id": name, "what": "joint",
                           "text": f"joint {name} was not tested before the time limit"})
            if record.get("mount"):
                mounted_bodies.add(record.get("body"))
        elif record.get("mount"):
            mrow = _mount_row(record, sc, fast, m, f, free, alone)
            joints[-1]["mount"] = mrow
            mounted_bodies.add(record.get("body"))
            if free or mrow.get("only_by_hanging"):
                loose.append({"id": name, "what": "joint", "mount": True,
                              "text": f"{mrow['says']}{_rest_untested(untested)}. A library fastener is counted as "
                                      f"held by its thread; `mount(..., by=[...])` names "
                                      f"the screws that hold a mounted body"})
        elif free:
            loose.append({"id": name, "what": "joint",
                          "text": f"joint {name} can come apart: "
                                  f"{', '.join(sorted(parts_m))} slides off "
                                  f"{_phrase(free)}" + _rest_untested(untested)})

    if apart is None:
        apart, apart_loose = take_apart()
    n_body = sum(1 for p in pieces if p["free"]) + len(broken)
    n_joint = sum(1 for j in joints if j["free"])
    slid = list(loose)
    loose += apart_loose
    late = ""
    if missed:
        late = (f"NOT MEASURED, the time limit of {limit:g} s passed first: "
                + ", ".join(x["id"] for x in missed))
    if slid:
        n_all = len(pieces) + len(broken)
        summary = (f"NOT HELD: {n_body} of {n_all} bod{'y' if n_all == 1 else 'ies'}"
                   f" can slide out of {'its' if n_all == 1 else 'their'} part or are "
                   f"broken, and {n_joint} of {len(joints)} joint(s) can come apart, moved "
                   f"{move:g} mm. " + "; ".join(x["text"] for x in slid[:8])
                   + f". {COUNTS}")
        if late:
            summary += ". " + late
    elif late:
        done_p = sum(1 for p in pieces if p["free"] is not None)
        done_j = sum(1 for j in joints if j["free"] is not None)
        summary = (f"{late}. Of what was tested ({done_p} of {len(pieces)} bodies in "
                   f"multi-body parts, {done_j} of {len(joints)} joints) none can "
                   f"slide {move:g} mm")
    else:
        summary = (f"held: {len(pieces)} bod{'y' if len(pieces) == 1 else 'ies'} in "
                   f"multi-body parts and {len(joints)} joint(s), none can slide "
                   f"{move:g} mm in any tested direction")
    if apart_loose:
        summary += (". " if slid else ". BUT SEALED IN: ") + apart["text"]
    elif apart["ok"] is None:
        summary += ". " + apart["text"]
    elif len(apart["order"]) > 1:
        summary += (". It comes apart with the fasteners out: "
                    + ", ".join(f"{'+'.join(o['bodies'])} {o['out']}"
                                for o in apart["order"]))
    # A bought body that nothing mounts: it holds as a made body does (its
    # pocket), and the answer says it has no mount. Informs; never a failure.
    unmounted = sorted(o.Label for o in sc.scene.bodies
                       if kinds.kind_of(o)[0] == "bought" and o.Label in names
                       and o.Label not in mounted_bodies
                       and o.Label not in {x["body"] for x in pending})
    if unmounted:
        summary += (f". Bought and with no `mount`, so tested only as a made body is: "
                    f"{', '.join(unmounted)} (`mount(body, on=, by=[screws])` "
                    f"says what carries it and what holds it)")
    summary += paper
    if unfiled and joints:
        summary += (f". In no part, so not tested: {', '.join(unfiled)} (file a "
                    f"body with `make_part` to say what it is fixed to)")
    if bonds:
        summary += (". STATED, not measured: " + "; ".join(
            f"{b['a']} to {b['b']} ({b['why']})" for b in bonds))
    if snaps:
        summary += (". STATED snap, not measured: " + "; ".join(
            f"{b['a']} past {b['b']} ({b['why']})" for b in snaps))
    missed += _not_taken_apart(apart)
    return {**base, "ok": False if loose else None if missed else True,
            "pieces": pieces, "joints": joints, "loose": loose,
            "not_measured": missed, "cut_short": [x["id"] for x in missed],
            "summary": summary, "unmounted_bought": unmounted}


def held(pose=None, move_mm=MOVE_MM, bonded=None, snap=None, time_limit_s=None):
    """Which bodies can slide out of their part, which joints can slide
    apart, and whether it can be taken apart at all. Changes nothing. The
    answer's `kept` says how many exact answers were reused from earlier
    queries (`contact.cached`) and how many were computed. `ok` is None when
    nothing was found loose and something was not measured in time (`not_measured`)."""
    before = dict(contact.STATS)
    out = _held(pose, move_mm, bonded, snap, time_limit_s)
    out["kept"] = {"reused": contact.STATS["hits"] - before["hits"],
                   "measured": contact.STATS["misses"] - before["misses"]}
    return out
