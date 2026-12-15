"""Gears: involute spur gears, double gears, the links that make them turn
together, and whole trains.

A gear carries its own numbers. Every level of a gear body (one for a plain
gear, more for a double gear) is stamped with its module, tooth count,
centre, phase and height, and every later step READS those back rather than
re-deriving them: where a meshing gear goes, where its joint sits, what
ratio a link carries.

Two parts hinged together and two parts merely touching are the same bodies,
and two gears whose joints are linked and two gears spinning through each
other are ALSO the same bodies. So nothing here is trusted because it built.
A mesh is measured (the volume the two gears share must be zero), and a link
is DRIVEN: the pair is turned through fractions of a tooth pitch, both ways
round, and the direction in which the teeth do not collide is the one kept.

On Fusion a train was a macro, rendered as one script of a dozen catalog
pieces. Here it is a function that calls the same operations, and the server
runs it in one transaction, so a train still either builds whole or not at
all.
"""
import math

import Part

from . import assembly, helpers, model, opcache, transmission
from .helpers import V
from .model import KernelError

#: The fit of an axle in its gear's bore, per side: ASSEMBLY_FIT's free fit.
AXLE_FIT_MM = 0.35
MAX_LEVELS = 6
#: How far a hand-placed gear may be from the exact meshing distance and
#: still be taken to mesh.
MESH_SLACK_MM = 0.05
#: Fractions of a tooth pitch a linked pair is driven through. A quarter
#: pitch is in the list because turning both gears HALF a pitch the wrong way
#: lines a tooth up with a gap again and reads clean.
DRIVE_FRACTIONS = (0.25, 0.5, 0.75, 1.3)


# ── the tooth profile ───────────────────────────────────────────────────────

def gear_outline(m, z, pa_deg, backlash, phase_deg, cx, cy):
    """The involute outline as (x, y) points, and (pitch, base, tip, root)
    radii. The points are None when the teeth come to a point before the tip
    circle."""
    a = math.radians(pa_deg)
    rp = m * z / 2.0
    rb = rp * math.cos(a)
    ra = rp + m
    rf = rp - 1.25 * m

    def inv(t):
        return math.tan(t) - t

    psi_p = math.pi / (2.0 * z) - (backlash / 2.0) / rp

    def psi(r):
        r = max(r, rb)
        return psi_p + inv(a) - inv(math.acos(min(1.0, rb / r)))

    if psi(ra) <= 0.0 or rf <= 0.0:
        return None, (rp, rb, ra, rf)
    r0 = max(rb, rf)
    n = 8
    radii = [r0 + (ra - r0) * i / (n - 1.0) for i in range(n)]
    pitch = 2.0 * math.pi / z
    ph = math.radians(phase_deg)
    polar = []
    for k in range(int(z)):
        c = ph + k * pitch
        if rf < rb:
            polar.append((rf, c - psi(rb)))
        for r in radii:
            polar.append((r, c - psi(r)))
        polar.append((ra, c))
        for r in reversed(radii):
            polar.append((r, c + psi(r)))
        if rf < rb:
            polar.append((rf, c + psi(rb)))
        polar.append((rf, c + pitch / 2.0))
    points = [(cx + r * math.cos(t), cy + r * math.sin(t)) for r, t in polar]
    return points, (rp, rb, ra, rf)


def shoelace(points):
    total = 0.0
    for i in range(len(points)):
        x0, y0 = points[i]
        x1, y1 = points[(i + 1) % len(points)]
        total += x0 * y1 - x1 * y0
    return abs(total) / 2.0


def mesh_phase(theta_deg, partner_phase_deg, z1, z2):
    """The phase that puts a z2 gear's tooth in a z1 partner's gap, when the
    new gear sits at *theta_deg* from the partner."""
    tau1 = 360.0 / z1
    d1 = (theta_deg - partner_phase_deg) % tau1
    return (theta_deg + 180.0 + d1 * z1 / z2 - (360.0 / z2) / 2.0) % 360.0


# ── what a gear knows about itself ──────────────────────────────────────────

def _offset(obj):
    """How far the part a body is filed in was moved when it was filed."""
    part = model.part_of(obj)
    if part is None:
        return (0.0, 0.0, 0.0)
    rest = model.meta().get("rest", {}).get(part.Label)
    base = (assembly._placement_from(rest) if rest else part.Placement).Base
    return (base.x, base.y, base.z)


def levels(obj):
    """Every gear level on a body, lowest first, in world coordinates at
    rest. [] when the body is not a gear."""
    raw = model.stamp_of(obj, "gear")
    if not raw:
        return []
    dx, dy, dz = _offset(obj)
    out = []
    for level in (raw if isinstance(raw, list) else [raw]):
        level = dict(level)
        level["cx"] += dx
        level["cy"] += dy
        level["z_lo"] += dz
        level["z_hi"] += dz
        out.append(level)
    return sorted(out, key=lambda g: g["z_lo"])


def _stamp(obj, world_levels):
    dx, dy, dz = _offset(obj)
    stored = []
    for level in world_levels:
        level = dict(level)
        level["cx"] -= dx
        level["cy"] -= dy
        level["z_lo"] -= dz
        level["z_hi"] -= dz
        stored.append(level)
    model.stamp(obj, "gear", stored)


def level_at(obj, z_lo, z_hi):
    """The level of a gear that shares the height z_lo..z_hi, or None."""
    for level in levels(obj):
        if z_lo < level["z_hi"] - 0.01 and z_hi > level["z_lo"] + 0.01:
            return level
    return None


def every_level(but=None):
    return [(obj, level) for obj in model.bodies() if obj.Label != but
            for level in levels(obj)]


def _shares_height(lo, hi, level):
    return lo < level["z_hi"] - 0.01 and hi > level["z_lo"] + 0.01


def _inside(shape, x, y, z):
    return shape.isInside(V(x, y, z), 1e-6, True)


def _edge(test, inside, outside, steps=40):
    """Bisect between a value where *test* holds and one where it does not."""
    for _ in range(steps):
        mid = (inside + outside) / 2.0
        if test(mid):
            inside = mid
        else:
            outside = mid
    return inside


def _teeth(value, what="teeth"):
    if abs(value - round(value)) > 1e-9 or value < 10 or value > 200:
        raise KernelError(
            f"{what} must be a whole number from 10 to 200, got {value} — "
            f"below 10 an involute tooth is undercut away at its root and "
            f"the gear will not turn smoothly")
    return int(round(value))


def _level_solid(points, z, thickness, bore, cx, cy):
    """One level's solid from its outline: a pure function of its arguments,
    so one the program has built before is remembered (`opcache`)."""
    return opcache.memo(
        "level_solid", (repr(points), repr((z, thickness, bore, cx, cy))),
        lambda: _make_level_solid(points, z, thickness, bore, cx, cy))


_REAL_OVERLAP = assembly.overlap_mm3


def _overlap(one, two):
    """`assembly.overlap_mm3`, remembered by the exact shapes. Only the real
    function is remembered: one that has been replaced (a test's fake) is
    called every time, so what it says is what the check sees."""
    if assembly.overlap_mm3 is not _REAL_OVERLAP:
        return assembly.overlap_mm3(one, two)
    return opcache.memo("overlap_mm3", opcache.keyed((one, two)),
                        lambda: assembly.overlap_mm3(one, two))


def _valid(shape):
    return opcache.memo("is_valid", opcache.keyed((shape,)), shape.isValid)


def _fuse_clean(shape, tools):
    """`helpers.one_solid(shape.fuse(tools))`, remembered by the exact shapes."""
    tools = list(tools)
    return opcache.memo(
        "fuse_clean", opcache.keyed([shape] + tools),
        lambda: helpers.one_solid(shape.fuse(tools if len(tools) > 1 else tools[0])))


def _make_level_solid(points, z, thickness, bore, cx, cy):
    ring = [V(x, y, z) for x, y in points]
    solid = Part.Face(Part.makePolygon(ring + [ring[0]])).extrude(
        V(0, 0, thickness))
    if bore:
        solid = solid.cut(Part.makeCylinder(bore / 2.0, thickness + 2.0,
                                            V(cx, cy, z - 1.0)))
    return helpers.one_solid(solid)


def _clear_below(gear, frame, run, body_name, frame_name):
    """Prove the running clearance: the gear moved down by it touches
    nothing."""
    low = gear.copy()
    low.translate(V(0, 0, -(run - 0.01)))
    hit = _overlap(low, frame)
    print(f"  runs {run} mm clear of {frame_name}: shifted down that far it "
          f"touches {hit:.3f} mm3")
    if hit > 0.001:
        raise KernelError(
            f"{body_name!r} is less than {run} mm above {frame_name!r} "
            f"somewhere under it ({hit:.2f} mm3 would touch) — a moving gear "
            f"must run clear of its frame")


# ── spur_gear ───────────────────────────────────────────────────────────────

def spur_gear(body_name, module_mm, teeth, thickness_mm, bore_dia_mm=0.0,
              base_z_mm=0.0, center_x_mm=None, center_y_mm=None,
              rotation_deg=None, mesh_with=None, mesh_angle_deg=0.0,
              pressure_angle_deg=20.0, backlash_mm=0.15, axle_into=None,
              running_clearance_mm=0.5):
    """An involute spur gear, optionally placed to mesh with another and
    stood on an axle fused into a frame."""
    m, pa, bl = float(module_mm), float(pressure_angle_deg), float(backlash_mm)
    t, bz, bore = float(thickness_mm), float(base_z_mm), float(bore_dia_mm)
    run = float(running_clearance_mm)
    z = _teeth(teeth)
    if not 14.5 <= pa <= 25.0:
        raise KernelError(
            f"pressure_angle_deg {pa} is outside 14.5-25; 20 is the standard "
            f"and meshing gears must share it")
    if bl < 0 or bl > 0.25 * m:
        raise KernelError(
            f"backlash_mm {bl} must be between 0 and a quarter of the module "
            f"({0.25 * m:.2f} mm); 0.1-0.2 suits printed gears")
    if bore < 0:
        raise KernelError(f"bore_dia_mm {bore} cannot be negative")
    if run < 0:
        raise KernelError(f"running_clearance_mm {run} cannot be negative")
    taken = model.find_body(body_name)
    if taken is not None:
        part = model.part_of(taken)
        raise KernelError(
            f"a body named {body_name!r} already exists"
            + (f", filed in the part {part.Label!r}" if part else "")
            + " — building it again puts a second gear through the first. "
              "If the gear is there, it is built")
    cx, cy, phase = center_x_mm, center_y_mm, rotation_deg
    partner = level = None
    centre_distance = None
    if mesh_with is not None:
        partner = model.find_body(mesh_with)
        if partner is None:
            gears = [o.Label for o in model.bodies() if levels(o)]
            raise KernelError(
                f"mesh_with names {mesh_with!r}, which is not a body. The "
                f"gears in the design are {gears}")
        partner_levels = levels(partner)
        if not partner_levels:
            raise KernelError(
                f"{mesh_with!r} is not a gear spur_gear built, so its module, "
                f"tooth count, centre and phase are unknown and a mesh cannot "
                f"be placed. Build it with spur_gear too")
        level = level_at(partner, bz, bz + t) or partner_levels[0]
        if abs(level["module"] - m) > 1e-6:
            raise KernelError(
                f"{mesh_with!r} has module {level['module']} mm and this "
                f"gear {m} mm — gears only mesh when their modules are equal")
        if abs(level["pressure_angle_deg"] - pa) > 1e-6:
            raise KernelError(
                f"{mesh_with!r} has a {level['pressure_angle_deg']} deg "
                f"pressure angle and this gear {pa} deg — meshing gears must "
                f"share it")
        centre_distance = m * (level["teeth"] + z) / 2.0
        theta = float(mesh_angle_deg)
        dx = level["cx"] + centre_distance * math.cos(math.radians(theta))
        dy = level["cy"] + centre_distance * math.sin(math.radians(theta))
        if cx is not None or cy is not None:
            if (abs((cx if cx is not None else dx) - dx) > MESH_SLACK_MM
                    or abs((cy if cy is not None else dy) - dy) > MESH_SLACK_MM):
                raise KernelError(
                    f"a gear meshing with {mesh_with!r} at {theta} deg must "
                    f"sit at ({dx:.2f}, {dy:.2f}) — centre distance "
                    f"{centre_distance:.2f} mm = module x (teeth + teeth) / 2 "
                    f"— and the step states ({cx}, {cy}). Leave the centre "
                    f"out and it is derived")
        if phase is not None:
            raise KernelError(
                "rotation_deg is derived for a meshing gear — its teeth have "
                "to fall between its partner's. Leave it out")
        cx, cy = dx, dy
        phase = mesh_phase(theta, level["phase_deg"], level["teeth"], z)
    cx = 0.0 if cx is None else float(cx)
    cy = 0.0 if cy is None else float(cy)

    # Stand clear of the frame BEFORE anything is placed against a height:
    # the gear is lifted to its running clearance over the frame's highest
    # point anywhere under its tip circle.
    frame_obj = None
    if axle_into is not None:
        frame_obj = model.find_body(axle_into)
        if frame_obj is None:
            raise KernelError(
                f"axle_into names {axle_into!r}, which is not a body — build "
                f"the frame first")
        frame = model.shape_of(frame_obj)
        fb = model.bbox(frame)
        tip = m * (z / 2.0 + 1.0)
        reach = (bz + t) - (fb.ZMin - 1.0)
        if reach > 0:
            under = frame.common(Part.makeCylinder(
                tip, reach, V(cx, cy, fb.ZMin - 1.0)))
            if under.Volume > 1e-9:
                top = model.bbox(under).ZMax
                need = top + run
                if bz < need - 1e-6:
                    if need - bz > 3.0:
                        raise KernelError(
                            f"{axle_into!r} reaches z {top:.2f} under this "
                            f"gear and the gear's underside is stated at z "
                            f"{bz:.2f} — the gear would be buried in its "
                            f"frame. Stand it at base_z_mm {need:.2f} or "
                            f"higher ({run} mm running clearance above the "
                            f"frame)")
                    print(f"  LIFTED {need - bz:.2f} mm: {axle_into} reaches "
                          f"z {top:.2f} under this gear, so it stands at z "
                          f"{need:.2f} to run {run} mm clear")
                    bz = need

    if partner is not None and not _shares_height(bz, bz + t, level):
        raise KernelError(
            f"{mesh_with!r} spans z {level['z_lo']:.2f}..{level['z_hi']:.2f} "
            f"and this gear would span z {bz:.2f}..{bz + t:.2f} — they do "
            f"not share a plane, so their teeth never touch. Give base_z_mm "
            f"so the faces overlap")
    if partner is None:
        # Placed by hand: check it against every gear already there.
        for other, og in every_level():
            if not _shares_height(bz, bz + t, og):
                continue
            d = math.hypot(cx - og["cx"], cy - og["cy"])
            a = og["module"] * (og["teeth"] + z) / 2.0
            reach = (og["module"] * (og["teeth"] / 2.0 + 1)
                     + m * (z / 2.0 + 1))
            if (abs(d - a) <= MESH_SLACK_MM and abs(og["module"] - m) < 1e-6
                    and abs(og["pressure_angle_deg"] - pa) < 1e-6):
                if phase is not None:
                    raise KernelError(
                        f"this gear sits at the meshing distance from "
                        f"{other.Label!r}, so its teeth have to be phased "
                        f"into that gear's gaps — leave rotation_deg out, or "
                        f"state mesh_with {other.Label!r}")
                partner, level, centre_distance = other, og, a
                phase = mesh_phase(
                    math.degrees(math.atan2(cy - og["cy"], cx - og["cx"])),
                    og["phase_deg"], og["teeth"], z)
                print(f"  placed at the meshing distance from {other.Label}, "
                      f"so phased to mesh with it")
                break
            if d < MESH_SLACK_MM:
                raise KernelError(
                    f"this gear is on {other.Label!r}'s axle at the same "
                    f"height, so the two are one gear through another. A "
                    f"DOUBLE gear — a second gear fixed on the same axle — "
                    f"is stack_gear onto {other.Label!r} with its base_z_mm "
                    f"above or below it; inside a train, write it as "
                    f"lower/upper teeth in gear_train")
            if d < reach - MESH_SLACK_MM:
                raise KernelError(
                    f"this gear's centre is {d:.2f} mm from "
                    f"{other.Label!r}'s and their tips reach {reach:.2f}, so "
                    f"the teeth run into each other — yet meshing needs "
                    f"exactly {a:.2f}. Build it with mesh_with "
                    f"{other.Label!r} and mesh_angle_deg, and leave the "
                    f"centre out")
    phase = 0.0 if phase is None else float(phase)

    points, (rp, rb, ra, rf) = gear_outline(m, z, pa, bl, phase, cx, cy)
    if points is None:
        raise KernelError(
            f"with {z} teeth at module {m} and {bl} mm backlash the teeth "
            f"come to a point before the tip circle — use more teeth or less "
            f"backlash")
    if bore and bore / 2.0 > rf - m:
        raise KernelError(
            f"a {bore} mm bore leaves less than one module of rim under the "
            f"teeth (root diameter {2 * rf:.2f} mm). Use a bore of at most "
            f"{2 * (rf - m):.1f} mm, or more teeth")
    gear = _level_solid(points, bz, t, bore, cx, cy)
    if gear.isNull() or not _valid(gear) or len(gear.Solids) != 1:
        raise KernelError(f"the tooth profile of {body_name!r} did not make "
                          f"one valid solid")
    want = (shoelace(points) - math.pi * (bore / 2.0) ** 2) * t
    box = model.bbox(gear)
    print(f"spur gear {body_name}: module {m:g}, {z} teeth, pitch "
          f"Ø{2 * rp:.2f}, tip Ø{2 * ra:.2f}, root Ø{2 * rf:.2f}, centre "
          f"({cx:.2f}, {cy:.2f}), z {box.ZMin:.2f}..{box.ZMax:.2f}, phase "
          f"{phase:.3f} deg, bore Ø{bore:g}; volume {gear.Volume:.1f} mm3 of "
          f"{want:.1f}")
    if abs(gear.Volume - want) > 1e-3 * want:
        raise KernelError(
            f"{body_name!r} weighs {gear.Volume:.1f} mm3 where its outline "
            f"says {want:.1f} — the tooth profile or the bore did not build "
            f"as drawn")
    low = ra * math.cos(math.pi / z) - 0.05
    for label, reach in (("-x", cx - box.XMin), ("+x", box.XMax - cx),
                         ("-y", cy - box.YMin), ("+y", box.YMax - cy)):
        if not low <= reach <= ra + 0.05:
            raise KernelError(
                f"{body_name!r} reaches {reach:.2f} mm from its centre "
                f"toward {label}, where its tip radius is {ra:.2f} — the "
                f"gear is not where it was drawn")

    new_frame = None
    if frame_obj is not None:
        if not bore:
            raise KernelError("an axle needs a bore to pass through; give "
                              "bore_dia_mm")
        axle_dia = bore - 2.0 * AXLE_FIT_MM
        if axle_dia < 2.0:
            raise KernelError(
                f"a {bore} mm bore leaves a {axle_dia:.2f} mm axle at "
                f"{AXLE_FIT_MM} per side, too thin to print; use a bore of "
                f"at least {2.0 + 2 * AXLE_FIT_MM:.1f} mm")
        bottom = fb.ZMin
        if not _inside(frame, cx, cy, bottom + 0.01):
            over = fb.XMin < cx < fb.XMax and fb.YMin < cy < fb.YMax
            raise KernelError(
                f"{axle_into!r} has a HOLE at this gear's centre "
                f"({cx:.2f}, {cy:.2f}). axle_into IS the axle — it is fused "
                f"into solid frame there, so the frame must not be drilled "
                f"at a gear's centre. Build the gear on frame with no hole "
                f"under it"
                if over else
                f"the gear's centre ({cx:.2f}, {cy:.2f}) is not over "
                f"{axle_into!r}, so its axle would stand on nothing — make "
                f"the frame cover every gear centre")
        if bz - 0.2 <= bottom + 0.01:
            raise KernelError(
                f"the gear's underside at z {bz:.2f} is not above "
                f"{axle_into!r}, which starts at z {bottom:.2f} — an axle "
                f"stands UP from its frame into the gear")
        if _inside(frame, cx, cy, bz - 0.2):
            raise KernelError(
                f"{axle_into!r} is solid at z {bz - 0.2:.2f} under the "
                f"gear's centre, and the gear's underside is at z {bz:.2f} "
                f"— the gear must stand clear of its frame to turn. Raise "
                f"base_z_mm")
        # The frame's surface under the gear, found on the gear's own axis:
        # once another gear has stood its axle, the frame's bounding box top
        # is that axle's tip.
        top = _edge(lambda h: _inside(frame, cx, cy, h),
                    bottom + 0.01, bz - 0.2)
        start = top - min(1.0, (top - bottom) / 2.0)
        end = bz + t + 1.0
        axle = Part.makeCylinder(axle_dia / 2.0, end - start,
                                 V(cx, cy, start))
        new_frame = _fuse_clean(frame, [axle])
        gained = new_frame.Volume - frame.Volume
        want_gain = math.pi * (axle_dia / 2.0) ** 2 * (end - top)
        print(f"  axle Ø{axle_dia:.2f} stands on {axle_into} from z "
              f"{top:.2f} to {end:.2f}; {axle_into} gained {gained:.1f} mm3 "
              f"of {want_gain:.1f}")
        if (not _valid(new_frame) or len(new_frame.Solids) != 1
                or abs(gained - want_gain) > 0.01 * want_gain + 0.5):
            raise KernelError(
                f"the axle added {gained:.1f} mm3 to {axle_into!r} where it "
                f"should add {want_gain:.1f} — it did not fuse to the frame "
                f"as a single pin")
        rub = _overlap(gear, new_frame)
        if rub > 0.01:
            raise KernelError(
                f"{body_name!r} shares {rub:.2f} mm3 with {axle_into!r} — "
                f"the gear is not clear of its axle and frame")
        if run > 0:
            _clear_below(gear, new_frame, run, body_name, axle_into)

    if partner is not None:
        shared = _overlap(gear, model.shape_of(partner))
        print(f"  MESHES with {partner.Label} ({int(level['teeth'])} teeth) "
              f"at centre distance {centre_distance:.2f} mm: {body_name} "
              f"turns {level['teeth'] / z:.4g} x as far, the OPPOSITE way; "
              f"teeth overlap {shared:.3f} mm3")
        if shared > 0.01:
            raise KernelError(
                f"{body_name!r} and {partner.Label!r} share {shared:.2f} "
                f"mm3 — their teeth collide as placed, so the phase is "
                f"wrong. This is a catalog bug: report it")

    if new_frame is not None:
        model.set_shape(frame_obj, new_frame)
    obj = model.add_body(body_name, gear)
    _stamp(obj, [{"module": m, "teeth": float(z), "cx": cx, "cy": cy,
                  "phase_deg": phase, "pressure_angle_deg": pa, "z_lo": bz,
                  "z_hi": bz + t, "backlash_mm": bl}])
    model.log("ExtrudeFeature", base="Gear", body=body_name, teeth=z)
    print(f"  JOINT IT revolute about z at ({cx:.2f}, {cy:.2f}, {bz:.2f}) — "
          f"joint at_gear {body_name} states exactly this")


# ── stack_gear ──────────────────────────────────────────────────────────────

def stack_gear(onto, teeth, thickness_mm, base_z_mm, module_mm=None,
               rotation_deg=None, backlash_mm=0.15, axle_into=None,
               running_clearance_mm=0.5):
    """A second gear fixed on the same axle as an existing one: a DOUBLE
    gear. The new level sits above or below, joined by a hub."""
    obj = model.find_body(onto)
    if obj is None:
        raise KernelError(
            f"no body named {onto!r}. Build the first level with spur_gear "
            f"first")
    have = levels(obj)
    if not have:
        raise KernelError(
            f"{onto!r} is not a gear spur_gear built, so its axle, tooth "
            f"count and bore are unknown. Build it with spur_gear first")
    if len(have) >= MAX_LEVELS:
        raise KernelError(f"{onto!r} already has {len(have)} levels")
    base = have[0]
    m = base["module"] if module_mm is None else float(module_mm)
    z = _teeth(teeth)
    t, bz, bl = float(thickness_mm), float(base_z_mm), float(backlash_mm)
    pa, cx, cy = base["pressure_angle_deg"], base["cx"], base["cy"]
    if bl < 0 or bl > 0.25 * m:
        raise KernelError(
            f"backlash_mm {bl} must be between 0 and a quarter of the module")
    top = max(g["z_hi"] for g in have)
    bottom = min(g["z_lo"] for g in have)
    if bz >= top - 0.01:
        above, gap_lo, gap_hi = True, top, bz
    elif bz + t <= bottom + 0.01:
        above, gap_lo, gap_hi = False, bz + t, bottom
    else:
        raise KernelError(
            f"{onto!r}'s levels span z {bottom:.2f}..{top:.2f} and the new "
            f"level would span z {bz:.2f}..{bz + t:.2f} — stack it at or "
            f"above z {top:.2f}, or with its top at or below z {bottom:.2f}")
    if gap_hi - gap_lo > 20.0:
        raise KernelError(
            f"a {gap_hi - gap_lo:.1f} mm hub between the levels is a shaft, "
            f"not a double gear — stack the level within 20 mm")
    number = len(have) + 1
    shape = model.shape_of(obj)
    # The bore is READ off the gear, not restated: a later step may have
    # opened it out.
    mid = (base["z_lo"] + base["z_hi"]) / 2.0
    root0 = base["module"] * (base["teeth"] / 2.0 - 1.25)
    if _inside(shape, cx, cy, mid):
        bore = 0.0
    else:
        bore = round(2.0 * _edge(
            lambda r: not _inside(shape, cx + r, cy, mid), 0.0, root0), 3)
    points, (rp, rb, ra, rf) = gear_outline(m, z, pa, bl, 0.0, cx, cy)
    if points is None:
        raise KernelError(
            f"with {z} teeth at module {m} the teeth come to a point before "
            f"the tip circle — use more teeth")
    if bore and bore / 2.0 > rf - m:
        raise KernelError(
            f"the axle bore Ø{bore:.2f} leaves less than one module of rim "
            f"under the new level's teeth (root Ø{2 * rf:.2f}) — use more "
            f"teeth")
    neighbour = min(have, key=lambda g: abs(g["z_hi"] - gap_lo) if above
                    else abs(g["z_lo"] - gap_hi))
    root_nb = neighbour["module"] * (neighbour["teeth"] / 2.0 - 1.25)
    hub_r = min(rf, root_nb) - 0.5 * m
    if hub_r < bore / 2.0 + 1.0:
        raise KernelError(
            f"no room for a hub between the levels: the smaller root radius "
            f"{min(rf, root_nb):.2f} mm leaves under 1 mm of wall round the "
            f"Ø{bore:.2f} bore — use more teeth on the smaller level")

    phase, mate = rotation_deg, None
    for other, og in every_level(but=onto):
        if not _shares_height(bz, bz + t, og):
            continue
        d = math.hypot(cx - og["cx"], cy - og["cy"])
        a = og["module"] * (og["teeth"] + z) / 2.0
        reach = og["module"] * (og["teeth"] / 2.0 + 1) + m * (z / 2.0 + 1)
        if abs(d - a) <= MESH_SLACK_MM and abs(og["module"] - m) < 1e-6:
            if phase is not None:
                raise KernelError(
                    f"the new level sits at the meshing distance from "
                    f"{other.Label!r}, so its phase is derived — leave "
                    f"rotation_deg out")
            mate = other
            phase = mesh_phase(
                math.degrees(math.atan2(cy - og["cy"], cx - og["cx"])),
                og["phase_deg"], og["teeth"], z)
            continue
        if d < reach - MESH_SLACK_MM:
            raise KernelError(
                f"the new level would run into {other.Label!r}: centres "
                f"{d:.2f} mm apart and their tips reach {reach:.2f} at the "
                f"same height. Move the level to another height, or change "
                f"the teeth")
    phase = 0.0 if phase is None else float(phase)
    points, radii = gear_outline(m, z, pa, bl, phase, cx, cy)

    level = _level_solid(points, bz, t, bore, cx, cy)
    # The hub reaches half a millimetre into each level so the three share a
    # volume, and stays inside both roots so it adds material only in the gap.
    hub = Part.makeCylinder(hub_r, (gap_hi + 0.5) - (gap_lo - 0.5),
                            V(cx, cy, gap_lo - 0.5))
    if bore:
        hub = hub.cut(Part.makeCylinder(bore / 2.0, gap_hi - gap_lo + 3.0,
                                        V(cx, cy, gap_lo - 1.5)))
    result = _fuse_clean(shape, [level, hub])
    if result.isNull() or not _valid(result) or len(result.Solids) != 1:
        raise KernelError(
            f"joining the new level into {onto!r} left "
            f"{len(result.Solids)} pieces — the level and hub did not fuse "
            f"into the gear")
    level_v = (shoelace(points) - math.pi * (bore / 2.0) ** 2) * t
    hub_v = math.pi * (hub_r ** 2 - (bore / 2.0) ** 2) * (gap_hi - gap_lo)
    gain = result.Volume - shape.Volume
    print(f"DOUBLE GEAR {onto}: level {number} of {z} teeth, module {m:g}, "
          f"tip Ø{2 * radii[2]:.2f}, z {bz:.2f}..{bz + t:.2f}, on the same "
          f"axle at ({cx:.2f}, {cy:.2f}); hub Ø{2 * hub_r:.2f} over z "
          f"{gap_lo:.2f}..{gap_hi:.2f}; gained {gain:.1f} mm3 of "
          f"{level_v + hub_v:.1f}")
    if abs(gain - (level_v + hub_v)) > 0.003 * (level_v + hub_v) + 0.5:
        raise KernelError(
            f"{onto!r} gained {gain:.1f} mm3 where the level and hub add "
            f"{level_v + hub_v:.1f} — the level did not build where it was "
            f"drawn")

    new_frame = frame_obj = None
    if axle_into is not None:
        frame_obj = model.find_body(axle_into)
        if frame_obj is None:
            raise KernelError(
                f"axle_into names {axle_into!r}, which is not a body")
        if not bore:
            raise KernelError("an axle needs a bore to pass through")
        frame = model.shape_of(frame_obj)
        if not _inside(frame, cx, cy, mid):
            raise KernelError(
                f"{axle_into!r} has no axle through {onto!r} — stand it "
                f"with spur_gear axle_into on the first level")
        ceiling = max(top, bz + t)
        axle_top = _edge(lambda h: _inside(frame, cx, cy, h),
                         mid, ceiling + 5.0)
        axle_r = _edge(lambda r: _inside(frame, cx + r, cy, mid),
                       0.0, bore / 2.0)
        want_top = ceiling + 1.0
        new_frame = frame
        if axle_top < want_top - 0.05:
            new_frame = _fuse_clean(frame, [Part.makeCylinder(
                axle_r, want_top - axle_top + 0.5,
                V(cx, cy, axle_top - 0.5))])
            if not _valid(new_frame) or len(new_frame.Solids) != 1:
                raise KernelError("the axle extension did not fuse into the "
                                  "frame")
            print(f"  axle Ø{2 * axle_r:.2f} carried up from z "
                  f"{axle_top:.2f} to {want_top:.2f} through the new level")
        elif not _inside(frame, cx, cy, bz + t / 2.0):
            raise KernelError(
                f"the axle does not pass through the new level at z "
                f"{bz:.2f}..{bz + t:.2f}")
        rub = _overlap(result, new_frame)
        if rub > 0.01:
            raise KernelError(
                f"{onto!r} shares {rub:.2f} mm3 with {axle_into!r} — the new "
                f"level is not clear of its axle and frame")
        run = float(running_clearance_mm)
        if not above and run > 0:
            _clear_below(result, new_frame, run, onto, axle_into)
    if mate is not None:
        shared = _overlap(result, model.shape_of(mate))
        print(f"  the new level MESHES with {mate.Label}; teeth overlap "
              f"{shared:.3f} mm3")
        if shared > 0.01:
            raise KernelError(
                f"the new level and {mate.Label!r} share {shared:.2f} mm3 — "
                f"their teeth collide as placed")

    if new_frame is not None and new_frame is not frame:
        model.set_shape(frame_obj, new_frame)
    model.set_shape(obj, result)
    _stamp(obj, have + [{"module": m, "teeth": float(z), "cx": cx, "cy": cy,
                         "phase_deg": phase, "pressure_angle_deg": pa,
                         "z_lo": bz, "z_hi": bz + t, "backlash_mm": bl}])
    model.log("JoinFeature", base="GearLevel", body=onto, teeth=z)
    print("  levels now: " + ", ".join(
        f"{int(g['teeth'])} teeth at z {g['z_lo']:.2f}..{g['z_hi']:.2f}"
        for g in levels(obj)))
    print(f"  ONE PART, ONE JOINT: file {onto} as a part and joint it "
          f"revolute at_gear {onto} — both levels turn together")


# ── motion_link ─────────────────────────────────────────────────────────────

_UNITS = {"revolute": "deg", "slider": "mm"}


def meshing_levels(one, two):
    """Every (level of one, level of two) pair that shares a height at the
    meshing distance."""
    pairs = []
    for ga in levels(one):
        for gb in levels(two):
            if abs(ga["module"] - gb["module"]) > 1e-6:
                continue
            if not _shares_height(ga["z_lo"], ga["z_hi"], gb):
                continue
            d = math.hypot(ga["cx"] - gb["cx"], ga["cy"] - gb["cy"])
            if abs(d - ga["module"] * (ga["teeth"] + gb["teeth"]) / 2.0) \
                    <= MESH_SLACK_MM:
                pairs.append((ga, gb))
    return pairs


def _gears_turned_by(record):
    """The gear bodies in the part a joint moves."""
    return [o for o in assembly.members(assembly.get_part(record["part_one"]))
            if levels(o)]


def _set_reversed(link_name, value):
    m = model.meta()
    for link in m["links"]:
        if link["name"] == link_name:
            link["is_reversed"] = bool(value)
    model.set_meta(m)


def motion_link(link_name, joint_one, joint_two, value_one=None,
                value_two=None, reversed=None, efficiency=None,
                efficiency_source=None):
    """Tie two joints together at a ratio, so driving one drives the other.

    `efficiency` (above 0, at most 1) with `efficiency_source` is what the
    transmission passes on from joint_one to joint_two; `statics` carries torque
    through the link with it. It changes no motion."""
    m = model.meta()
    j1, j2 = assembly.find_joint(joint_one, m), assembly.find_joint(joint_two, m)
    missing = [n for n, j in ((joint_one, j1), (joint_two, j2)) if j is None]
    if missing:
        raise KernelError(
            f"no joint named {missing} — the design holds "
            f"{[j['name'] for j in m['joints']]}. Make each joint with joint "
            f"first")
    if joint_one == joint_two:
        raise KernelError("a motion link ties TWO different joints together")
    if any(k["name"] == link_name for k in m["links"]):
        raise KernelError(f"a motion link named {link_name!r} already exists")
    for j in (j1, j2):
        if j["motion"] not in _UNITS:
            raise KernelError(
                f"{j['name']!r} is a {j['motion']} joint: a link joins "
                f"revolute and slider joints only")
    u1, u2 = _UNITS[j1["motion"]], _UNITS[j2["motion"]]
    pair = bodies = None
    if value_one is None and value_two is None:
        g1, g2 = _gears_turned_by(j1), _gears_turned_by(j2)
        if (j1["motion"] != "revolute" or j2["motion"] != "revolute"
                or not g1 or not g2):
            held = [j["name"] for j in (j1, j2) if any(
                levels(o) for o in assembly.members(
                    assembly.get_part(j["part_two"])))]
            raise KernelError(
                f"value_one/value_two may be left out only between two "
                f"REVOLUTE joints that each TURN a spur_gear gear; "
                f"{joint_one!r} is {j1['motion']} and turns {len(g1)} gear(s)"
                f", {joint_two!r} is {j2['motion']} and turns {len(g2)}. "
                + (f"In {held} the gear is the part that stays put: name the "
                   f"gear's part FIRST in that joint, or ground the frame. "
                   if held else "")
                + "Otherwise give both values")
        found = [(a, b, ga, gb) for a in g1 for b in g2
                 for ga, gb in meshing_levels(a, b)]
        if not found:
            ga, gb = levels(g1[0])[0], levels(g2[0])[0]
            d = math.hypot(ga["cx"] - gb["cx"], ga["cy"] - gb["cy"])
            raise KernelError(
                f"the gears on {joint_one!r} and {joint_two!r} do not mesh: "
                f"no level of one sits at the other's height at "
                f"m(z1 + z2)/2 — their centres are {d:.2f} mm apart. Link "
                f"each MESHING pair — a train of three is two links")
        if len(found) > 1:
            raise KernelError(
                f"the gears on {joint_one!r} and {joint_two!r} mesh on "
                f"{len(found)} levels at once, so the pair is locked unless "
                f"every level has the same ratio. Put the double gears' "
                f"levels at different heights")
        bodies, pair = found[0][:2], found[0][2:]
        value_one = 360.0
        value_two = 360.0 * pair[0]["teeth"] / pair[1]["teeth"]
    elif value_one is None or value_two is None or not value_one \
            or not value_two:
        raise KernelError("give both value_one and value_two, neither zero")
    value_one, value_two = float(value_one), float(value_two)
    before = len(m["links"])
    stated, stated_words = transmission.stated_efficiency(efficiency,
                                                          efficiency_source)
    m["links"].append({
        **stated,
        "name": link_name, "joint_one": joint_one, "joint_two": joint_two,
        "value_one": value_one, "value_two": value_two,
        "is_reversed": (reversed == "yes") if reversed is not None
        else pair is not None,
        "is_suppressed": False})
    model.set_meta(m)
    ratio = value_two / value_one
    worst = {}
    try:
        # DRIVEN, not trusted: turn joint_one and read joint_two back.
        step = value_one / 36.0
        got = assembly.pose({joint_one: step})
        moved = got.get(joint_two, 0.0)
        if abs(abs(moved) - abs(step * ratio)) > 1e-6 * max(1.0, abs(step * ratio)):
            raise KernelError(
                f"driving {joint_one!r} by {step:.4f} moved {joint_two!r} by "
                f"{moved:.4f}, where the link asks for {step * ratio:.4f} — "
                f"the link does not carry the motion")
        if pair is not None:
            pitch = 360.0 / pair[0]["teeth"]
            tried = [True, False] if reversed is None else [reversed == "yes"]
            kept = None
            for way in tried:
                _set_reversed(link_name, way)
                worst[way] = 0.0
                for fraction in DRIVE_FRACTIONS:
                    assembly.pose({joint_one: fraction * pitch})
                    worst[way] = max(worst[way], _overlap(
                        model.shape_of(bodies[0]), model.shape_of(bodies[1])))
                if worst[way] <= 0.01:
                    kept = way
                    break
            if kept is None:
                raise KernelError(
                    "turning the linked gears, their teeth collide "
                    + ("either way" if reversed is None else
                       f"with reversed={reversed!r}")
                    + f" (worst {max(worst.values()):.2f} mm3) — "
                    + ("the gears are not meshed where their joints put "
                       "them. Joint each gear at_gear"
                       if reversed is None else
                       "leave `reversed` out and the direction is measured"))
    finally:
        assembly.pose({})
    final = next(k for k in model.meta()["links"] if k["name"] == link_name)
    after = len(model.meta()["links"])
    print(f"motion link {link_name}: {joint_one} {value_one:g} {u1} <-> "
          f"{joint_two} {value_two:g} {u2}"
          f"{', reversed' if final['is_reversed'] else ''}; links "
          f"{before} -> {after}")
    if "efficiency" in stated:
        print(f"  efficiency {stated['efficiency']:g} from {joint_one} to "
              f"{joint_two} [{stated['efficiency_source']}]")
    if stated_words:
        print(f"  {stated_words}")
    if after != before + 1:
        raise KernelError("the motion link was not recorded")
    if pair is not None:
        print(f"  {bodies[0].Label} ({int(pair[0]['teeth'])} teeth) and "
              f"{bodies[1].Label} ({int(pair[1]['teeth'])} teeth) turned "
              f"through {DRIVE_FRACTIONS[-1]} pitches together with teeth "
              f"overlapping at most {worst[final['is_reversed']]:.3f} mm3")
    model.log("MotionLinkFeature", base="MotionLink", link=link_name)


# ── assembling a train ──────────────────────────────────────────────────────

def _names(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [p.strip() for p in str(value).split(",") if p.strip()]


def _assemble(frame, names, pairs, fixed=()):
    """File the frame (grounded) and each gear, joint every gear at its own
    axle, and link each meshing pair."""
    assembly.make_component(frame, [frame] + list(fixed), grounded="yes")
    for name in names:
        assembly.make_component(name, [name])
    for name in names:
        assembly.joint(f"{name} axle", name, frame, "revolute", at_gear=name)
    for one, two in pairs:
        motion_link(f"{one}-{two} mesh", f"{one} axle", f"{two} axle")


def assemble_gears(frame_body, gears, fixed_bodies=None):
    """Make a finished design's gears MOVE: file the frame (grounded) and
    each gear, joint every gear at its axle, link each pair that meshes."""
    names, fixed = _names(gears), _names(fixed_bodies)
    if not names:
        raise KernelError("`gears` names the gear bodies to assemble")
    if len(set(names)) != len(names):
        raise KernelError(f"`gears` names a gear twice: {gears!r}")
    if frame_body in names:
        raise KernelError(
            f"{frame_body!r} is the frame and cannot also be a gear")
    have = model.body_names()
    missing = [n for n in names + [frame_body] + fixed if n not in have]
    if missing:
        raise KernelError(f"no body named {missing}; the design holds {have}")
    filed = [n for n in names + [frame_body] + fixed
             if model.part_of(model.get_body(n)) is not None]
    if filed:
        raise KernelError(
            f"{filed} are already filed in parts — a body is filed once; "
            f"assemble once, at the end")
    for name in names:
        if not levels(model.get_body(name)):
            raise KernelError(
                f"{name!r} is not a gear built with spur_gear or gear_train, "
                f"so it has no axle to turn on")
    pairs = [(a, b) for i, a in enumerate(names) for b in names[i + 1:]
             if meshing_levels(model.get_body(a), model.get_body(b))]
    alone = [n for n in names if not any(n in p for p in pairs)]
    if len(names) > 1 and alone:
        raise KernelError(
            f"{alone} mesh with none of the other gears, so nothing would "
            f"drive them — place each with mesh_with")
    print("MESHING PAIRS: " + ", ".join(f"{a}-{b}" for a, b in pairs))
    _assemble(frame_body, names, pairs, fixed)
    # Read back, never trusted.
    m = model.meta()
    parts = assembly.part_names()
    joints = {j["name"] for j in m["joints"]}
    links = {k["name"] for k in m["links"]}
    bad = [n for n in names if n not in parts or f"{n} axle" not in joints]
    bad += [f"{a}-{b} mesh" for a, b in pairs if f"{a}-{b} mesh" not in links]
    if frame_body not in parts or frame_body not in m["grounded"]:
        bad.append(f"{frame_body} grounded")
    if bad:
        raise KernelError(f"assemble_gears did not finish: {bad}")
    print(f"ASSEMBLED: {len(names)} gears turning on {frame_body}, "
          f"{len(pairs)} meshing pairs linked")


# ── gear_train ──────────────────────────────────────────────────────────────

def _shafts(teeth):
    items = _names(teeth)
    shafts = []
    for item in items:
        try:
            counts = [float(p) for p in item.split("/")]
        except ValueError:
            raise KernelError(
                f"`teeth` entries are whole numbers, or lower/upper pairs "
                f"for a double gear, e.g. 20, 40/15, 30 — got {item!r}") \
                from None
        if len(counts) not in (1, 2) or any(
                c != int(c) or c < 10 for c in counts):
            raise KernelError(
                f"`teeth` entry {item!r}: tooth counts are whole numbers of "
                f"at least 10 — one, or two (lower/upper) for a double gear")
        shafts.append(tuple(int(c) for c in counts))
    if len(shafts) < 2:
        raise KernelError(
            f"`teeth` needs two or more gears, in the order they mesh; got "
            f"{teeth!r}")
    return shafts


def gear_train(teeth, module_mm, thickness_mm=6.0, angles_deg=None,
               bore_dia_mm=5.7, center_x_mm=0.0, center_y_mm=0.0,
               frame_body=None, frame_thickness_mm=4.0,
               frame_corner_r_mm=None, base_z_mm=None,
               running_clearance_mm=0.5, name_prefix="Gear",
               level_gap_mm=1.5, assemble="yes"):
    """A whole train in one step: the plate, every gear on its axle, and
    (unless assemble='no') the parts, joints and links that make it turn."""
    shafts = _shafts(teeth)
    n = len(shafts)
    angles = ([float(a) for a in _names(angles_deg)]
              if angles_deg is not None else [0.0] * (n - 1))
    if len(angles) != n - 1:
        raise KernelError(
            f"`angles_deg` gives the direction from each gear to the next, "
            f"so {n} gears take {n - 1} angles; got {len(angles)}")
    m, thick = float(module_mm), float(thickness_mm)
    gap = float(level_gap_mm)
    doubles = any(len(s) == 2 for s in shafts)
    if doubles and gap < 1.3:
        raise KernelError(
            f"level_gap_mm {gap} is too tight: an axle stands 1 mm past its "
            f"gear, so the levels need at least 1.3 mm between them")
    # A COMPOUND TRAIN STEPS UP. A double is driven through its lower gear
    # and drives the next shaft through its upper gear, one level higher; a
    # single gear stays on the level it is driven on. Two neighbours then
    # share exactly one level. With only two levels a chain of doubles puts
    # each pair's OTHER gears at the same centre distance, where they mesh
    # as well and lock the train.
    first = [0] * n
    for k in range(n - 1):
        first[k + 1] = first[k] + (1 if len(shafts[k]) == 2 else 0)
    pair_level = [first[k + 1] for k in range(n - 1)]

    def levels_of(k):
        return [first[k], first[k] + 1] if len(shafts[k]) == 2 else [first[k]]

    def teeth_at(k, level):
        return (shafts[k][level - first[k]] if len(shafts[k]) == 2
                else shafts[k][0])

    names = [f"{name_prefix}{i}" for i in range(1, n + 1)]
    cx, cy = float(center_x_mm), float(center_y_mm)
    centres = [(cx, cy)]
    for i, angle in enumerate(angles):
        level = pair_level[i]
        d = m * (teeth_at(i, level) + teeth_at(i + 1, level)) / 2.0
        px, py = centres[-1]
        centres.append((px + d * math.cos(math.radians(angle)),
                        py + d * math.sin(math.radians(angle))))
    wheels = [(k, lv, teeth_at(k, lv)) for k in range(n) for lv in levels_of(k)]
    tip = {(k, lv): m * (z / 2.0 + 1.0) for k, lv, z in wheels}
    tips = [max(tip[(k, lv)] for lv in levels_of(k)) for k in range(n)]
    meshing = {(i, i + 1, pair_level[i]) for i in range(n - 1)}

    def on_level(level):
        return f" (level {level + 1})" if doubles else ""

    for index, (k, lv, _) in enumerate(wheels):
        for k2, lv2, _ in wheels[index + 1:]:
            if k2 == k or lv2 != lv or (min(k, k2), max(k, k2), lv) in meshing:
                continue
            apart = math.dist(centres[k], centres[k2])
            if apart < tip[(k, lv)] + tip[(k2, lv)] + 1.0:
                raise KernelError(
                    f"{names[k]} and {names[k2]} do not mesh{on_level(lv)} "
                    f"and would run into each other ({apart:.1f} mm apart, "
                    f"tips reach {tip[(k, lv)] + tip[(k2, lv)]:.1f}) — turn "
                    f"`angles_deg` so the train does not fold back on itself"
                    + (", or change the double gears' tooth counts"
                       if doubles else ""))
    # Every axle stands from the plate to 1 mm past its shaft's top level, so
    # a gear on another shaft at a level that axle passes must clear it.
    axle_r = (float(bore_dia_mm) - 2.0 * AXLE_FIT_MM) / 2.0
    for k, lv, _ in wheels:
        for i in range(n):
            if i == k or lv > max(levels_of(i)):
                continue
            apart = math.dist(centres[k], centres[i])
            if apart < tip[(k, lv)] + axle_r + 0.5:
                raise KernelError(
                    f"{names[k]}{on_level(lv)} would run into {names[i]}'s "
                    f"axle ({apart:.1f} mm from it, its tips reach "
                    f"{tip[(k, lv)]:.1f}) — turn `angles_deg` or change the "
                    f"tooth counts")
    lo_x = min(c[0] - r for c, r in zip(centres, tips))
    hi_x = max(c[0] + r for c, r in zip(centres, tips))
    lo_y = min(c[1] - r for c, r in zip(centres, tips))
    hi_y = max(c[1] + r for c, r in zip(centres, tips))
    frame = frame_body
    if frame is None:
        from . import ops
        frame = f"{name_prefix}Frame"
        margin = max(5.0, 2.0 * m)
        x0, x1, y0, y1 = (lo_x - margin, hi_x + margin,
                          lo_y - margin, hi_y + margin)
        # The plate's corners are rounded here: EDGE_TREATMENT's 0.05-0.12 x
        # the shorter side, and never more than the margin, so a corner never
        # eats into a tip circle.
        corner = frame_corner_r_mm
        if corner is None:
            corner = round(min(0.08 * min(x1 - x0, y1 - y0), margin), 1)
        ops.extrude_rectangle(
            body_name=frame, length_mm=round(x1 - x0, 3),
            width_mm=round(y1 - y0, 3), height_mm=float(frame_thickness_mm),
            corner_r_mm=float(corner), center_x_mm=round((x0 + x1) / 2, 3),
            center_y_mm=round((y0 + y1) / 2, 3))
        base_z = (float(frame_thickness_mm) if base_z_mm is None
                  else float(base_z_mm))
    else:
        if base_z_mm is None:
            raise KernelError(
                "an existing frame_body needs base_z_mm — the height of its "
                "top under the gears; the gears lift themselves to run clear")
        base_z = float(base_z_mm)
        frame_obj = model.find_body(frame)
        if frame_obj is None:
            raise KernelError(
                f"frame_body {frame!r} is not a body — build it first, or "
                f"leave frame_body out and gear_train sizes a plate itself")
        fb = model.bbox(model.shape_of(frame_obj))
        if not (lo_x >= fb.XMin - 0.01 and hi_x <= fb.XMax + 0.01
                and lo_y >= fb.YMin - 0.01 and hi_y <= fb.YMax + 0.01):
            fits = (hi_x - lo_x <= fb.XLength and hi_y - lo_y <= fb.YLength)
            dx = (fb.XMin + fb.XMax) / 2 - (lo_x + hi_x) / 2
            dy = (fb.YMin + fb.YMax) / 2 - (lo_y + hi_y) / 2
            raise KernelError(
                f"the gears run past {frame!r}: the train spans x "
                f"{lo_x:.1f}..{hi_x:.1f}, y {lo_y:.1f}..{hi_y:.1f} and "
                f"{frame!r} spans x {fb.XMin:.1f}..{fb.XMax:.1f}, y "
                f"{fb.YMin:.1f}..{fb.YMax:.1f}. "
                + (f"Centre it with center_x_mm={cx + dx:.2f} "
                   f"center_y_mm={cy + dy:.2f}." if fits else
                   f"The plate is too small for the train "
                   f"({hi_x - lo_x:.1f} x {hi_y - lo_y:.1f} needed) — leave "
                   f"frame_body out and gear_train sizes one."))
        print(f"the train spans x {lo_x:.1f}..{hi_x:.1f}, y "
              f"{lo_y:.1f}..{hi_y:.1f}, inside {frame}")
    run = float(running_clearance_mm)

    def z_level(level):
        return base_z + run + level * (thick + gap)

    for k in range(n):
        where = ({"center_x_mm": cx, "center_y_mm": cy} if k == 0 else
                 {"mesh_with": names[k - 1], "mesh_angle_deg": angles[k - 1]})
        spur_gear(body_name=names[k], module_mm=m,
                  teeth=teeth_at(k, first[k]), thickness_mm=thick,
                  bore_dia_mm=float(bore_dia_mm),
                  base_z_mm=round(z_level(first[k]), 4), axle_into=frame,
                  running_clearance_mm=run, **where)
        if len(shafts[k]) == 2:
            stack_gear(onto=names[k], teeth=teeth_at(k, first[k] + 1),
                       thickness_mm=thick,
                       base_z_mm=round(z_level(first[k] + 1), 4),
                       axle_into=frame, running_clearance_mm=run)
    if str(assemble or "yes") == "no":
        print(f"GEARS BUILT, NOT ASSEMBLED: {', '.join(names)} on {frame}. "
              f"Join anything that turns with a gear INTO that gear, then "
              f"finish with assemble_gears frame_body {frame}, gears "
              f"{','.join(names)}")
        return
    _assemble(frame, names, [(names[i - 1], names[i]) for i in range(1, n)])
    print(f"GEAR TRAIN: {n} shafts on {frame}, {n - 1} meshing pairs linked")
