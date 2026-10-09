"""
Athena Action Runner — Fusion 360 add-in.

Dual-protocol watcher:

  NEW (agentic)  fusion_request.json  →  execute_script | get_state
                 fusion_response.json  ←  state + stdout + render

  LEGACY         latest_actions.json  →  flat action list (backward compat)
                 execution_result.json ←  success/failure result

The new protocol drives the LLM agentic loop; the legacy protocol keeps
test_fusion_watch.py working without changes.
"""

import adsk.core
import adsk.fusion
import importlib.util
import io
import json
import math
import os
import sys
import threading
import time
import traceback
from contextlib import redirect_stdout


# ─── Event IDs ──────────────────────────────────────────────────────────────
EVENT_REQUEST   = "ai_CAD_handle_request"       # new agentic event
EVENT_ACTIONS   = "ai_CAD_action_runner_execute"  # legacy action event

POLL_SECONDS  = 0.5
RENDER_WIDTH  = 1280
RENDER_HEIGHT = 720

# ─── Paths ───────────────────────────────────────────────────────────────────
ADDIN_DIR = os.path.dirname(__file__)
PROJECT_PATH_FILE = os.path.join(ADDIN_DIR, "project_path.txt")

if os.path.exists(PROJECT_PATH_FILE):
    with open(PROJECT_PATH_FILE, "r", encoding="utf-8") as _f:
        PROJECT_ROOT = _f.read().strip()
else:
    PROJECT_ROOT = os.path.abspath(os.path.join(ADDIN_DIR, "..", ".."))

if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# New protocol
REQUEST_PATH      = os.path.join(PROJECT_ROOT, "fusion_request.json")
REQUEST_TMP_PATH  = REQUEST_PATH + ".tmp"
RESPONSE_PATH     = os.path.join(PROJECT_ROOT, "fusion_response.json")
RESPONSE_TMP_PATH = RESPONSE_PATH + ".tmp"
# Written the moment a request is picked up, and again when Fusion's main
# thread starts it. The Python side reads it only on a timeout, to say WHICH
# fault it was: no ack for the request means this add-in never saw it (stopped,
# or watching another checkout), an ack means Fusion has it and has not
# finished. Keep the name in sync with llm.ACK_PATH.
ACK_PATH          = os.path.join(PROJECT_ROOT, "fusion_ack.json")
ACK_TMP_PATH      = ACK_PATH + ".tmp"

# Legacy protocol (kept for backward compat)
ACTIONS_PATH      = os.path.join(PROJECT_ROOT, "latest_actions.json")
ACTIONS_TMP_PATH  = ACTIONS_PATH + ".tmp"
RESULT_PATH       = os.path.join(PROJECT_ROOT, "execution_result.json")
RESULT_TMP_PATH   = RESULT_PATH + ".tmp"

# Shared
RENDER_PATH  = os.path.join(PROJECT_ROOT, "latest_render.png")
# Orthographic companions to RENDER_PATH. The Python side stitches these into
# a contact sheet for design review; keep the filenames in sync with
# llm.RENDER_VIEW_PATHS.
RENDER_VIEW_PATHS = {
    "front": os.path.join(PROJECT_ROOT, "latest_render_front.png"),
    "right": os.path.join(PROJECT_ROOT, "latest_render_right.png"),
    "top":   os.path.join(PROJECT_ROOT, "latest_render_top.png"),
}
STATUS_PATH  = os.path.join(PROJECT_ROOT, "ai_cad_action_runner.log")
COMMAND_VARIABLES_PATH = os.path.join(PROJECT_ROOT, "command_variables.py")

# ─── Module-level Fusion handles ─────────────────────────────────────────────
app          = None
ui           = None
stop_event   = None
watcher_thread = None
handlers     = []

# State shared between background watcher thread and event handlers
_pending_request     = None          # dict: the request to process next
_pending_request_lock = threading.Lock()
_last_seen_request_id = None         # avoids re-processing same request
_last_actions_mtime  = None          # legacy: tracks latest_actions.json mtime


# ═══════════════════════════════════════════════════════════════════════════
# Logging
# ═══════════════════════════════════════════════════════════════════════════

def timestamp():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def log(message):
    line = f"{timestamp()} {message}"
    try:
        with open(STATUS_PATH, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        pass
    try:
        if app:
            app.log(f"ai_CAD_action_runner: {line}")
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════════════════════
# Atomic JSON I/O
# ═══════════════════════════════════════════════════════════════════════════

def write_json_atomic(path, tmp_path, payload):
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)
    os.replace(tmp_path, path)


def write_ack(request_id, stage):
    """Record that *request_id* reached this add-in, and how far.

    *stage* is "picked_up" (the watcher thread accepted it) or "started"
    (Fusion's main thread began handling it). The pickup time is carried over
    from the earlier write for the same request, so the Python side can say how
    long ago the add-in first saw it. Best-effort by construction: this is a
    diagnostic for a timeout, and a request must never fail because its
    receipt could not be written.
    """
    try:
        now = time.time()
        previous = read_json_safe(ACK_PATH)
        picked_up_at = now
        if (isinstance(previous, dict)
                and previous.get("request_id") == request_id
                and isinstance(previous.get("picked_up_at"), (int, float))):
            picked_up_at = previous["picked_up_at"]
        payload = {
            "request_id":   request_id,
            "stage":        stage,
            "picked_up_at": picked_up_at,
            "pid":          os.getpid(),
            "project_root": PROJECT_ROOT,
        }
        if stage == "started":
            payload["started_at"] = now
        write_json_atomic(ACK_PATH, ACK_TMP_PATH, payload)
    except Exception as exc:
        log(f"ack: could not write {ACK_PATH}: {exc}")


def read_json_safe(path):
    """Return parsed JSON or None on any error."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


# ═══════════════════════════════════════════════════════════════════════════
# Design state export
# ═══════════════════════════════════════════════════════════════════════════

def _is_planar(face):
    """Whether *face* is planar, tolerating API-surface differences.

    Three ways to ask, tried in order of how well-specified they are. This is
    layered rather than picking one because the check runs only inside Fusion
    and cannot be exercised by the repo's tests — a single strict form that
    turned out to read differently in some build would silently report every
    body as having no flat base.
    """
    geom = face.geometry
    try:
        return geom.surfaceType == adsk.core.SurfaceTypes.PlaneSurfaceType
    except Exception:
        pass
    try:
        return adsk.core.Plane.cast(geom) is not None
    except Exception:
        pass
    try:
        return geom.objectType == adsk.core.Plane.classType()
    except Exception:
        return False


def _base_footprint_mm2(body):
    """Area (mm²) of planar faces on the body's lowest Z, or None if unknown.

    A bounding box cannot tell a mug from a cone — both are Ø60 x 100. What
    distinguishes them is whether the thing can stand up, which is exactly
    this number: a cone balanced on its apex has a footprint of ~0. Reviewers
    get a deterministic stance check instead of inferring it from a render.

    None means "could not tell", and is deliberately NOT 0. If _is_planar ever
    fails to recognise anything inside a given Fusion build, every body would
    report 0 and the inspector would fail every part for having no base —
    a false alarm on exactly the parts this is meant to protect. So a body
    with several faces and not one planar face anywhere is treated as
    undetectable rather than as a spike.
    """
    try:
        bottom_z = body.boundingBox.minPoint.z
        tol = 0.01                      # cm — planar-face coplanarity slack
        area = 0.0
        planar_seen = 0
        for face in body.faces:
            if not _is_planar(face):
                continue
            planar_seen += 1
            fbb = face.boundingBox
            if abs(fbb.maxPoint.z - bottom_z) <= tol and abs(fbb.minPoint.z - bottom_z) <= tol:
                area += face.area
        if planar_seen == 0 and body.faces.count > 4:
            # Genuinely planar-free solids exist (a sphere, a torus) but they
            # have few faces. Many faces and none planar means the detection
            # is not working here, not that the part is exotic.
            return None
        return round(area * 100, 2)     # cm² -> mm²
    except Exception:
        return None


def _tangent_edges(body):
    """How many of the body's edges its two faces meet TANGENTIALLY across.

    A crease and a blend are the same edge to every other number this file
    exports. `face_count`, `edge_count`, the bounding box, `bbox_fill` and the
    genus are identical for a form that flows and one assembled from stacked
    pieces with a hard ring at every junction — so a plan that asked for a
    shoulder radius and got a sharp step passed every measured check there was.

    This is the one fact that separates them, and Fusion states it outright
    rather than leaving it to be inferred from surface normals: an edge is
    tangentially connected or it is not. Zero of them on a part whose plan
    promised a blend is that blend not having been built.

    Read with getattr over both spellings, and answering None when neither is
    there. This add-in's own log carries 99 failures of `adsk` members that
    were also documented, and a member missing on some build must cost this
    one number rather than the whole state — which is also why None is
    "could not tell" and never 0, the rule `_base_footprint_mm2` follows: a
    property that silently failed must not read as a part with no blends
    anywhere on it.
    """
    try:
        edges = body.edges
        if edges.count == 0:
            return None
        seen = 0
        for edge in edges:
            flag = None
            for name in ("isTangentiallyConnected", "isTangentToAdjacentFaces"):
                value = getattr(edge, name, None)
                if isinstance(value, bool):
                    flag = value
                    break
            if flag is None:
                return None
            if flag:
                seen += 1
        return seen
    except Exception:
        return None


def _base_span_mm(body):
    """How far apart the feet are (mm), or None if unknown.

    `_base_footprint_mm2` answers "how much material touches the table", and
    that is NOT what keeps a part upright. A RECESSED FOOT RING touches only
    on a rim: on a Ø85 mug a 4 mm wide ring is 1018 mm² against a flat disc's
    5675 — 18% of the area, and MORE stable, since a rim cannot rock the way a
    nominally flat face can. Read as an area alone it is indistinguishable
    from a spike, so a part that stands on a rim reads as a part that cannot
    stand at all.

    That is not a hypothetical shape. `design_knowledge` asks for it by name:
    the Coffee mug row wants a "recessed base ~1.5 deep", the Bowl row a "foot
    ring Ø0.5 × body", and SIGNATURE_MOVES uses "a 2 mm deep recessed foot ring
    at Ø56, so the mug sits on a rim rather than a full face" as its worked
    example of a GOOD signature. So the system asks for the feature and then
    had no way to read the result as anything but a defect.

    What separates a rim from a spike is how far apart the contact points are:
    a cone's apex spans ~0 while a foot ring spans the full width of the part.
    This is that span — the widest horizontal extent of the faces the part
    actually rests on.

    Deliberately a SIBLING of _base_footprint_mm2 rather than a refactor of it:
    that function's numbers are verified against live Fusion (a cylinder at
    2827.43, a cone at 0.0) and rewriting it to share a face-picking helper
    would put verified code back in question to save eight lines. The two must
    agree on which faces count, which `tests/test_addin_helpers.py` pins.

    None means "could not tell", never 0, exactly as in _base_footprint_mm2 and
    for the same reason: planarity detection that silently fails inside some
    Fusion build must not read as a part with no base.
    """
    try:
        bottom_z = body.boundingBox.minPoint.z
        tol = 0.01                      # cm — planar-face coplanarity slack
        lo_x = hi_x = lo_y = hi_y = None
        planar_seen = 0
        for face in body.faces:
            if not _is_planar(face):
                continue
            planar_seen += 1
            fbb = face.boundingBox
            if abs(fbb.maxPoint.z - bottom_z) > tol or abs(fbb.minPoint.z - bottom_z) > tol:
                continue
            lo_x = fbb.minPoint.x if lo_x is None else min(lo_x, fbb.minPoint.x)
            hi_x = fbb.maxPoint.x if hi_x is None else max(hi_x, fbb.maxPoint.x)
            lo_y = fbb.minPoint.y if lo_y is None else min(lo_y, fbb.minPoint.y)
            hi_y = fbb.maxPoint.y if hi_y is None else max(hi_y, fbb.maxPoint.y)
        if planar_seen == 0 and body.faces.count > 4:
            return None
        if lo_x is None:
            return 0.0                  # measured, and nothing rests anywhere
        return round(max(hi_x - lo_x, hi_y - lo_y) * 10, 2)   # cm -> mm
    except Exception:
        return None


def _top_opening_mm2(body):
    """Area (mm²) of the hole in the body's top face, or None if unknown.

    A SHELLED CAVITY AND AN OPEN VESSEL ARE THE SAME VOLUME. Shelling a
    cylinder without removing the top face leaves a sealed void: bbox_fill
    lands at 0.17 where a correct mug lands at 0.15, so the hollow check
    cannot tell them apart and passes both. The observed part was a closed
    canister with a floating handle — not a mug, and unprintable, since
    nothing can get out of a sealed cavity.

    What distinguishes them is topology, not size. The rim of an open vessel
    is an ANNULUS — an outer loop and an inner one — while a closed top is a
    plain disc with a single loop. So: take the highest up-facing planar face
    and measure the area its inner loops enclose, via the difference between
    the loops' bounding areas and the face's own area.

    0.0 means "measured, and it is closed". None means "could not tell" and is
    deliberately not 0.0, for the same reason as _base_footprint_mm2: a part
    with a shaped or non-planar rim is unusual, not defective, and reporting
    it as sealed would fail a correct design.
    """
    try:
        top_z = body.boundingBox.maxPoint.z
        tol = 0.01                       # cm — coplanarity slack, as above
        best = None
        for face in body.faces:
            if not _is_planar(face):
                continue
            fbb = face.boundingBox
            if abs(fbb.maxPoint.z - top_z) > tol or abs(fbb.minPoint.z - top_z) > tol:
                continue
            if best is None or face.area > best.area:
                best = face
        if best is None:
            return None                  # no flat top at all — a dome, a cone
        # loops.count > 1 means the face has a hole in it. Its area is what the
        # outer loop would enclose minus the face's own material area, which
        # avoids evaluating loop geometry directly — that differs across
        # surface types and cannot be exercised by the repo's tests.
        if best.loops.count <= 1:
            return 0.0                   # a solid disc: sealed
        outer = None
        for loop in best.loops:
            if loop.isOuter:
                outer = loop
                break
        if outer is None:
            return None
        obb = outer.boundingBox
        span_x = obb.maxPoint.x - obb.minPoint.x
        span_y = obb.maxPoint.y - obb.minPoint.y
        # An ellipse inscribed in the outer loop's box is the right model for
        # the round rims this actually sees; for a rectangular rim it
        # under-reports, which errs toward silence rather than a false alarm.
        gross = math.pi / 4.0 * span_x * span_y
        opening = gross - best.area
        if opening <= 0:
            return None                  # model disagrees with the face; say so
        return round(opening * 100, 2)   # cm² -> mm²
    except Exception:
        return None


def _body_info(body):
    """Serialise one BRep body to a state dict."""
    bb = body.boundingBox
    dims = [(bb.maxPoint.x - bb.minPoint.x),
            (bb.maxPoint.y - bb.minPoint.y),
            (bb.maxPoint.z - bb.minPoint.z)]
    bbox_vol = dims[0] * dims[1] * dims[2]
    return {
        "name":          body.name,
        "volume_cm3":    round(body.volume, 4),
        "is_solid":      body.isSolid,
        "face_count":    body.faces.count,
        "edge_count":    body.edges.count,
        # How much of its own bounding box the body fills. ~1.0 is a block,
        # ~0.5 a cylinder, ~0.17 a cone; a shelled vessel is well under a
        # solid one of the same size, which is how "was it ever hollowed?"
        # becomes a number rather than a guess.
        "bbox_fill":     round(body.volume / bbox_vol, 3) if bbox_vol > 1e-9 else None,
        "base_footprint_mm2": _base_footprint_mm2(body),
        # How far apart the feet are. The AREA above cannot tell a deliberate
        # foot ring from a spike — a Ø85 mug's 4 mm rim is 18% of a flat
        # disc's area and stands better — so this is the number that decides
        # stance. Full-width span with a small area is a rim, not a defect.
        "base_span_mm":       _base_span_mm(body),
        # How many edges the faces meet TANGENTIALLY across. A crease and a
        # blend are the same edge to every other number here — same face
        # count, same edge count, same box, same genus — so this is the only
        # one that can tell a form that flows from one assembled out of
        # stacked pieces.
        "tangent_edges":      _tangent_edges(body),
        "top_opening_mm2":    _top_opening_mm2(body),
        # Holes THROUGH the solid: 0 means a handle came out a plate, not a
        # loop you can get fingers through.
        "through_holes":      _genus(body),
        # How many DISCONNECTED pieces this one body is in. 1 is a part;
        # more than 1 is a part that falls apart when it is made.
        "disjoint_lumps":     _lump_count(body),
        "max_overhang_deg":   _max_overhang_deg(body),
        "bounding_box_mm": {
            "min": [round(bb.minPoint.x * 10, 3),
                    round(bb.minPoint.y * 10, 3),
                    round(bb.minPoint.z * 10, 3)],
            "max": [round(bb.maxPoint.x * 10, 3),
                    round(bb.maxPoint.y * 10, 3),
                    round(bb.maxPoint.z * 10, 3)],
        },
    }


#: The sketch curve collections, in the order a reader wants them. Read with
#: getattr rather than assumed: this add-in's own log carries 99 failures of
#: `adsk` members that were also documented, and a collection missing on some
#: build must cost that one line of the breakdown rather than the whole state.
_CURVE_KINDS = (
    ("lines", "sketchLines"),
    ("arcs", "sketchArcs"),
    ("circles", "sketchCircles"),
    ("ellipses", "sketchEllipses"),
    ("splines", "sketchFittedSplines"),
    ("control_splines", "sketchControlPointSplines"),
    ("elliptical_arcs", "sketchEllipticalArcs"),
    ("conics", "sketchConicCurves"),
)

#: How many profile areas are exported. A text sketch has one region per closed
#: letter loop, so an uncapped list is dozens of numbers in a prompt whose
#: growth this project measures as one of two causes of runs failing to finish.
#: The COUNT is always exact; only the list is bounded.
_PROFILE_AREAS_SHOWN = 6


def _curve_breakdown(sketch):
    """How many of each kind of curve the sketch holds, or None."""
    try:
        curves = sketch.sketchCurves
    except Exception:
        return None
    found = {}
    for label, member in _CURVE_KINDS:
        try:
            count = getattr(curves, member).count
        except Exception:
            continue
        if count:
            found[label] = count
    return found


def _open_ends(sketch):
    """How many endpoints are the end of an ODD number of curves.

    Zero is a sketch whose open curves all meet end to end — the condition a
    profile needs, and the one thing the old five-field export could not say.
    `profile_count` is downstream of it and answers a different question: a
    sketch with a gap AND a stray circle still reports a profile, and a sketch
    drawn as a deliberately open sweep path reports none while being perfectly
    correct.

    None rather than 0 whenever it cannot be told, the rule `_base_footprint_mm2`
    already follows: a count that silently failed must not read as a sketch
    that closes.
    """
    try:
        curves = list(sketch.sketchCurves)
    except Exception:
        return None
    degree = {}
    for curve in curves:
        try:
            start, end = curve.startSketchPoint, curve.endSketchPoint
        except Exception:
            continue                 # a circle or an ellipse has no ends
        if start is None or end is None:
            continue
        try:
            for point in (start.geometry, end.geometry):
                key = (round(point.x, 6), round(point.y, 6))
                degree[key] = degree.get(key, 0) + 1
        except Exception:
            return None
    return sum(1 for count in degree.values() if count % 2)


def _profile_areas_mm2(sketch):
    """The area of each profile the sketch closes into, in mm2, or None.

    A profile COUNT says a region exists and nothing about which one: a loop
    that closed the wrong way, or one region where two were meant, reads
    identically. The area is what tells them apart, and it is the number a
    builder can compare against the outline it thought it drew.
    """
    try:
        profiles = list(sketch.profiles)
    except Exception:
        return None
    areas = []
    for profile in profiles[:_PROFILE_AREAS_SHOWN]:
        try:
            areas.append(round(profile.areaProperties().area * 100.0, 2))
        except Exception:
            return None              # could-not-measure, never a zero area
    return areas


def _sketch_info(sketch):
    """Serialise one sketch to a state dict."""
    try:
        plane_name = sketch.referencePlane.name if sketch.referencePlane else "Unknown"
    except Exception:
        plane_name = "Unknown"
    return {
        "name":          sketch.name,
        "plane":         plane_name,
        "profile_count": sketch.profiles.count,
        "curve_count":   sketch.sketchCurves.count,
        "is_visible":    sketch.isVisible,
        "curves":        _curve_breakdown(sketch),
        "open_ends":     _open_ends(sketch),
        "profile_areas_mm2": _profile_areas_mm2(sketch),
    }


def _param_info(param):
    """Serialise one user parameter to a state dict."""
    return {
        "name":       param.name,
        "value_mm":   round(param.value * 10, 4),   # cm → mm
        "expression": param.expression,
        "unit":       param.unit,
        "comment":    param.comment or "",
    }


def _lump_count(body):
    """How many disconnected pieces this body is in, or None if it cannot say.

    A body in more than one lump is a body in more than one PIECE: they share
    no material and nothing holds them together, so the part falls apart the
    moment it is made. It is a COUNT rather than a measurement, so there is no
    threshold to argue about and no tolerance to get wrong.

    IT HAS NEVER BEEN SEEN TO FIRE, and that is worth stating rather than
    assuming. This was added believing a join between two solids that do not
    overlap returns ONE body holding two lumps. Measured against Fusion
    2704.1.53 it does not: a swept handle whose ends stop short of the wall is
    left as a SECOND BODY, and a `combine` join of two disjoint solids leaves
    two bodies as well. So the BODY COUNT is what catches that failure, not
    this. Kept anyway, for the reason `_literal_in_typed_slot` is kept in
    `llm.check_script`: the claim is certain rather than heuristic, the
    false-positive rate is zero by construction, and a check that never fires
    costs nothing.

    None when the collection is not available, so an older or unusual body
    reads as "could not tell" rather than as one connected piece — silence
    from a check that never ran must not pass for a clean result.
    """
    try:
        count = body.lumps.count
    except Exception:
        return None
    return count if isinstance(count, int) and count > 0 else None


def _genus(body):
    """How many holes go THROUGH the solid, or None if the counts do not add up.

    "A handle/grip is a loop you can get fingers through, not a flat plate" is
    a rule both builder prompts state and nothing could check: a handle swept
    into a loop and a slab stuck on the side are both one joined body with a
    sensible bounding box, and every measured check passes either. What tells
    them apart is topology — a loop makes the solid genus 1.

    Euler-Poincare for a BRep solid:  V - E + 2F - L = 2(S - G),  so
    G = S - (V - E + 2F - L)/2, with L counting every loop on every face.

    This is exact arithmetic on counts, but only if Fusion's representation is
    the one the formula assumes — a periodic face carries a seam edge and its
    vertices, and a build that omitted them would come out off by one. So the
    result is returned only when it is a non-negative integer, and
    `fusion_selftest.py` pins it against a block (0) and a block with a hole
    bored through it (1). Anything else is None, and the checks stay silent.
    """
    try:
        vertices = body.vertices.count
        edges = body.edges.count
        faces = body.faces.count
        loops = sum(face.loops.count for face in body.faces)
        try:
            shells = body.shells.count or 1
        except Exception:
            shells = 1
        doubled = 2 * shells - (vertices - edges + 2 * faces - loops)
        if doubled % 2 or doubled < 0:
            return None          # not the representation the formula assumes
        return doubled // 2
    except Exception:
        return None


def _max_overhang_deg(body):
    """Steepest unsupported down-facing angle from vertical, or None.

    PROCESS_RULES: "Overhangs beyond 45 deg from vertical need support". A
    vertical wall is 0 deg and a flat ceiling is 90; the face resting on the
    build plate is excluded, since it is supported by definition rather than
    being the worst overhang on every part.

    Planar faces only. A cylindrical underside has a continuously varying
    angle and its worst point is not readable from one normal, so including it
    would report a number that is not the maximum — worse than reporting none.
    """
    try:
        bottom_z = body.boundingBox.minPoint.z
        tol = 0.01                       # cm, as elsewhere
        worst = None
        for face in body.faces:
            if not _is_planar(face):
                continue
            fbb = face.boundingBox
            if abs(fbb.maxPoint.z - bottom_z) <= tol:
                continue                 # sits on the plate; supported
            try:
                normal = face.geometry.normal
                nz = -normal.z if face.isParamReversed else normal.z
            except Exception:
                continue
            if nz >= 0:
                continue                 # faces up or sideways, not an overhang
            angle = math.degrees(math.asin(min(1.0, -nz)))
            if worst is None or angle > worst:
                worst = angle
        return None if worst is None else round(worst, 1)
    except Exception:
        return None


def _radius_mm(holder):
    """A radius in mm off a fillet edge set, or None.

    Layered for the same reason `_is_planar` is: this runs only inside Fusion
    and the repo's tests cannot exercise it, so a single strict form that read
    differently in some build would silently report every part as having no
    fillets. `.radius` is documented as a ModelParameter (value in internal
    cm), but a variable-radius set exposes `.startRadius` instead, and a
    ValueInput-shaped `.radius` has no `.value` at all.
    """
    for attr in ("radius", "startRadius", "endRadius"):
        try:
            found = getattr(holder, attr)
        except Exception:
            continue
        if found is None:
            continue
        for read in (lambda f: f.value, lambda f: float(f)):
            try:
                value = read(found)
            except Exception:
                continue
            if isinstance(value, (int, float)) and value > 0:
                return round(value * 10, 3)      # cm -> mm
    return None


def _fillet_radii_mm(design):
    """Every fillet radius in the design, in mm, sorted. None if unreadable.

    D7 in the defect rubric is "a scatter of unrelated radii", and until this
    existed nothing could see a single one of them: the timeline reported that
    a FilletFeature was PRESENT and never how big it was, so the whole of edge
    treatment past "is there any fillet at all" was judged by eye.

    [] means "looked, and there are no fillets" — which `_finishing_findings`
    already reports from the timeline. None means "could not read them", and
    is deliberately not [] so an API shape this does not recognise degrades to
    silence rather than to a false "no fillets" on a finished part.
    """
    try:
        radii = []
        seen_any = False
        for feature in design.rootComponent.features.filletFeatures:
            seen_any = True
            sets = None
            for attr in ("edgeSets", "filletEdgeSets"):
                try:
                    sets = getattr(feature, attr)
                    break
                except Exception:
                    continue
            for edge_set in (sets or []):
                value = _radius_mm(edge_set)
                if value is not None:
                    radii.append(value)
        if seen_any and not radii:
            return None          # fillets exist but none read — an API shape
        return sorted(radii)     # gap, not a part without fillets
    except Exception:
        return None


#: Fusion's JointTypes enum, read as INTEGERS rather than by member name.
#:
#: This add-in's own log carries 41 failures of `VisualStyles has no attribute
#: 'ShadedWithEdgesVisualStyle'` and 58 of `deleteMe`, which is why `_enum`
#: exists — adsk member NAMES are not stable across Fusion builds. The
#: underlying integers of a released enum are, because they are what serialised
#: documents carry. So the value is read and mapped here, and an integer this
#: table does not know degrades to `"type_7"` rather than to a wrong word.
_JOINT_TYPE_NAMES = {
    0: "rigid", 1: "revolute", 2: "slider", 3: "cylindrical",
    4: "pin_slot", 5: "planar", 6: "ball",
}


def _occurrence_bodies(occurrence):
    """The bodies of one occurrence, as PROXIES in assembly space.

    `occurrence.bRepBodies` are proxies: the same geometry the component
    holds, reported through the occurrence's own transform. That is the
    difference between a part's position in the assembly and its position in
    its own sketch, and it is the one that matters here — every measured check
    in this system reads a bounding box, and a part moved 50 mm up must
    measure as being 50 mm up. `occurrence.component.bRepBodies` would report
    every part sitting at the origin on top of each other.
    """
    try:
        return list(occurrence.bRepBodies)
    except Exception:
        return []


def _component_info(occurrence):
    """Serialise one occurrence — a PART in the assembly sense."""
    info = {}
    try:
        info["name"] = occurrence.name
    except Exception:
        info["name"] = "?"
    try:
        info["component_name"] = occurrence.component.name
    except Exception:
        info["component_name"] = info["name"]
    try:
        info["body_count"] = len(_occurrence_bodies(occurrence))
    except Exception:
        info["body_count"] = None
    # Where the part sits in the assembly.
    #
    # DO NOT READ TWO PARTS AT THE ORIGIN AS A DEFECT. This comment used to
    # call that "the signature of an assembly that was created and never
    # positioned", which is exactly backwards for the way this system builds:
    # eleven catalog actions place their own geometry by a z coordinate, and
    # `make_component`'s offset call is guarded by `dx or dy or dz` because
    # Fusion's parametric mode can refuse it outright — so the ORDINARY,
    # CORRECT path files parts that are already in the right place and leaves
    # every occurrence transform at the identity. A check written on that
    # signature would report a fault in every correct assembly this system
    # can make. It is exported as description: it says where a part sits,
    # which is worth telling whoever reads the state, and it is not evidence
    # of anything on its own.
    try:
        t = occurrence.transform.translation
        info["origin_mm"] = [round(t.x * 10, 3), round(t.y * 10, 3),
                             round(t.z * 10, 3)]
    except Exception:
        info["origin_mm"] = None
    try:
        info["is_grounded"] = bool(occurrence.isGrounded)
    except Exception:
        info["is_grounded"] = None
    return info


def _joint_info(joint):
    """Serialise one joint — a part's DEGREES OF FREEDOM, not its geometry.

    This is the one piece of design state no measurement of a body can
    recover. Two parts that touch and two parts that are hinged together are
    the same bodies in the same places; what separates them is a relationship
    Fusion holds separately, and until it is exported "does this mechanism
    move" is not a question anything here can ask.
    """
    info = {}
    try:
        info["name"] = joint.name
    except Exception:
        info["name"] = "?"
    motion_type = None
    try:
        motion_type = joint.jointMotion.jointType
    except Exception:
        motion_type = None
    if motion_type is None:
        info["motion"] = None
    else:
        info["motion"] = _JOINT_TYPE_NAMES.get(motion_type, "type_%s" % motion_type)
    for key, attr in (("occurrence_one", "occurrenceOne"),
                      ("occurrence_two", "occurrenceTwo")):
        try:
            other = getattr(joint, attr)
            info[key] = other.name if other else None
        except Exception:
            info[key] = None
    try:
        info["is_suppressed"] = bool(joint.isSuppressed)
    except Exception:
        info["is_suppressed"] = None
    return info


def _motion_link_info(link):
    """Serialise one motion link — two joints that move TOGETHER.

    A gear train is three parts jointed to a frame and the links between
    their joints; without the links each gear spins on its own and the teeth
    pass through each other. Nothing about the bodies, the parts or the joints
    says which of those a design is, so this is exported the way the joints
    are: as the one statement of the relationship no measurement recovers.
    """
    info = {}
    try:
        info["name"] = link.name
    except Exception:
        info["name"] = "?"
    for key, attr in (("joint_one", "jointOne"), ("joint_two", "jointTwo")):
        try:
            joint = getattr(link, attr)
            info[key] = joint.name if joint else None
        except Exception:
            info[key] = None
    for key, attr in (("value_one", "valueOne"), ("value_two", "valueTwo")):
        try:
            info[key] = getattr(link, attr).expression
        except Exception:
            info[key] = None
    try:
        info["is_reversed"] = bool(link.isReversed)
    except Exception:
        info["is_reversed"] = None
    try:
        info["is_suppressed"] = bool(link.isSuppressed)
    except Exception:
        info["is_suppressed"] = None
    return info


def _timeline_info(item, index):
    try:
        entity_type = type(item.entity).__name__
    except Exception:
        entity_type = "Unknown"
    return {
        "index":          index,
        "name":           item.name,
        "entity_type":    entity_type,
        # bool() for `_joint_info`'s reason, and it was missing here: SWIG
        # hands back whatever the binding produces, and the readers of this
        # flag test it by IDENTITY against True — so a truthy non-bool would
        # be read as applied by one caller and as rolled back by another.
        "is_rolled_back": bool(item.isRolledBack),
    }


def export_design_state(design):
    """
    Return a dict describing the current Fusion design state: bodies,
    sketches, user parameters, and timeline.  Never raises — errors on
    individual items are embedded in the result as {"error": "..."}.
    """
    state = {}

    # Design name
    try:
        state["design_name"] = design.rootComponent.name
    except Exception:
        state["design_name"] = "Unknown"

    root = design.rootComponent

    # Bodies.
    #
    # THIS USED TO READ `root.bRepBodies` AND NOTHING ELSE, which was correct
    # for exactly as long as every build put every body in the root component.
    # The moment one moves into a sub-component — which is what `make_component`
    # does, and what an assembly IS — that loop returns fewer bodies, or none,
    # and says so without complaint. Every measured check in this system reads
    # this list: bbox_fill, base_footprint_mm2, base_span_mm, top_opening_mm2,
    # through_holes, disjoint_lumps, the envelope. A part built into a
    # component would have been reported as a design containing no bodies at
    # all, and the checks would have gone quiet rather than failing — the
    # silently-inert failure this project has already paid for twice (a stale
    # add-in making D4 and D6 inert; a string `design_intent` returning a clean
    # sheet from every check in check_plan).
    #
    # So root's own bodies come first, exactly as before, and then every
    # occurrence's. `component` names which part each body belongs to, and is
    # None for a body sitting loose in the root — which is every body in every
    # logged run to date, so a single-part build's state is unchanged.
    bodies = []
    try:
        for body in root.bRepBodies:
            try:
                info = _body_info(body)
            except Exception as exc:
                info = {"name": getattr(body, "name", "?"), "error": str(exc)}
            info["component"] = None
            bodies.append(info)
    except Exception:
        pass
    # `allOccurrences` is FLAT and recursive, so a part nested inside a
    # sub-assembly is reported once rather than missed. A component instanced
    # twice yields its bodies twice, which is correct: two instances are two
    # physical parts, and an assembly of four identical legs must not measure
    # as one leg.
    try:
        for occurrence in root.allOccurrences:
            try:
                where = occurrence.name
            except Exception:
                where = "?"
            for body in _occurrence_bodies(occurrence):
                try:
                    info = _body_info(body)
                except Exception as exc:
                    info = {"name": getattr(body, "name", "?"), "error": str(exc)}
                info["component"] = where
                bodies.append(info)
    except Exception:
        pass
    state["bodies"] = bodies

    # Components and joints — the assembly, as distinct from the geometry.
    #
    # Both are [] for a design that has neither, which is every logged run in
    # the record, so nothing downstream sees a change until a build actually
    # makes a part.
    components = []
    try:
        for occurrence in root.allOccurrences:
            try:
                components.append(_component_info(occurrence))
            except Exception as exc:
                components.append({"name": "?", "error": str(exc)})
    except Exception:
        pass
    state["components"] = components

    # Joints live on the component that owns them. The `joint` action puts
    # every one it makes on the ROOT component, which is where an assembly's
    # own joints belong, so root's list is the whole of what this system
    # builds; a joint made inside a sub-assembly by hand is walked too rather
    # than silently missed.
    joints = []
    try:
        holders = [root]
        try:
            holders.extend(o.component for o in root.allOccurrences)
        except Exception:
            pass
        seen = set()
        for holder in holders:
            try:
                for joint in holder.joints:
                    info = _joint_info(joint)
                    key = (info.get("name"), info.get("occurrence_one"),
                           info.get("occurrence_two"))
                    if key in seen:
                        continue
                    seen.add(key)
                    joints.append(info)
            except Exception:
                continue
    except Exception:
        pass
    state["joints"] = joints

    # Motion links, walked the way the joints are and for their reason.
    links = []
    try:
        holders = [root]
        try:
            holders.extend(o.component for o in root.allOccurrences)
        except Exception:
            pass
        seen = set()
        for holder in holders:
            try:
                for link in holder.motionLinks:
                    info = _motion_link_info(link)
                    key = (info.get("name"), info.get("joint_one"),
                           info.get("joint_two"))
                    if key in seen:
                        continue
                    seen.add(key)
                    links.append(info)
            except Exception:
                continue
    except Exception:
        pass
    state["motion_links"] = links

    # Sketches. The ROOT's own first, then every occurrence's — the same walk
    # the bodies already make, and for the same reason: a sketch inside a
    # component was invisible to the state entirely, so a build that filed its
    # parts lost the sketches with them and the count silently dropped rather
    # than failing. `allOccurrences` is flat and recursive, so a sketch in a
    # sub-assembly is reported once.
    sketches = []
    try:
        for sketch in root.sketches:
            try:
                info = _sketch_info(sketch)
            except Exception as exc:
                info = {"name": getattr(sketch, "name", "?"), "error": str(exc)}
            info["component"] = None
            sketches.append(info)
    except Exception:
        pass
    try:
        for occurrence in root.allOccurrences:
            try:
                where = occurrence.name
            except Exception:
                where = "?"
            try:
                inner = list(occurrence.component.sketches)
            except Exception:
                continue
            for sketch in inner:
                try:
                    info = _sketch_info(sketch)
                except Exception as exc:
                    info = {"name": getattr(sketch, "name", "?"),
                            "error": str(exc)}
                info["component"] = where
                sketches.append(info)
    except Exception:
        pass
    state["sketches"] = sketches

    # User parameters
    params = []
    try:
        for param in design.userParameters:
            try:
                params.append(_param_info(param))
            except Exception as exc:
                params.append({"name": getattr(param, "name", "?"), "error": str(exc)})
    except Exception:
        pass
    state["parameters"] = params

    # Timeline
    timeline = []
    try:
        tl = design.timeline
        for i in range(tl.count):
            try:
                timeline.append(_timeline_info(tl.item(i), i))
            except Exception:
                timeline.append({"index": i, "name": "?", "entity_type": "?"})
    except Exception:
        pass
    state["timeline"] = timeline

    # Edge treatment, as numbers rather than as "a FilletFeature exists".
    state["fillet_radii_mm"] = _fillet_radii_mm(design)

    return state


# ═══════════════════════════════════════════════════════════════════════════
# Script execution
# ═══════════════════════════════════════════════════════════════════════════

def _snapshot_param_names(design):
    """Return the set of user-parameter names currently in the design."""
    names = set()
    try:
        for param in design.userParameters:
            try:
                names.add(param.name)
            except Exception:
                pass
    except Exception:
        pass
    return names


MAX_ROLLBACK_STEPS = 500   # stop a pathological rollback from spinning forever


def _delete_timeline_entry(item):
    """Delete whatever a timeline entry represents.

    A TimelineObject is only a *handle* — in this Fusion API it has no
    deleteMe(); the deletable thing is the entity it wraps (a Sketch, an
    ExtrudeFeature, ...). Calling item.deleteMe() raised AttributeError on
    every single rollback, so failed scripts silently left their partial work
    (typically an empty sketch) in the design and each retry piled on another.
    """
    entity = None
    try:
        entity = item.entity
    except Exception:
        entity = None
    if entity is not None and hasattr(entity, "deleteMe"):
        return bool(entity.deleteMe())
    # Some Fusion builds do expose it on the timeline object — try as fallback.
    if hasattr(item, "deleteMe"):
        return bool(item.deleteMe())
    return False


def _rollback_script_changes(design, timeline_before, param_names_before):
    """
    Undo timeline features and user parameters added since *timeline_before* /
    *param_names_before*.  Returns a rollback report dict.
    """
    rollback_info = {
        "attempted":        True,
        "complete":         True,
        "timeline_removed": 0,
        "params_removed":   0,
        "remaining":        [],
    }

    # 1. Timeline features (newest first)
    try:
        if design.timeline.count > timeline_before:
            log(f"execute_user_script: rollback removing timeline items "
                f"{timeline_before} to {design.timeline.count - 1}")
            # Deleting an entity can take more than one timeline entry with it
            # (a feature and its sketch, say), so re-read the count each pass
            # instead of walking fixed indices.
            guard = 0
            while design.timeline.count > timeline_before and guard < MAX_ROLLBACK_STEPS:
                guard += 1
                before_count = design.timeline.count
                item = design.timeline.item(before_count - 1)
                try:
                    item_name = item.name
                except Exception:
                    item_name = f"index_{before_count - 1}"
                try:
                    _delete_timeline_entry(item)
                except Exception as e:
                    log(f"execute_user_script: failed to rollback {item_name}: {e}")
                removed_now = before_count - design.timeline.count
                if removed_now > 0:
                    rollback_info["timeline_removed"] += removed_now
                else:
                    # Nothing came off — stop rather than spin on the same entry.
                    rollback_info["remaining"].append(f"timeline:{item_name}")
                    break
    except Exception as e:
        log(f"execute_user_script: fatal error during timeline rollback: {e}")

    # 2. User parameters added during the script
    try:
        new_params = _snapshot_param_names(design) - param_names_before
        for name in sorted(new_params):
            try:
                param = design.userParameters.itemByName(name)
                if param is None:
                    continue
                if param.isDeletable and param.deleteMe():
                    rollback_info["params_removed"] += 1
                else:
                    rollback_info["remaining"].append(f"param:{name}")
            except Exception as e:
                log(f"execute_user_script: failed to rollback param {name!r}: {e}")
                rollback_info["remaining"].append(f"param:{name}")
    except Exception as e:
        log(f"execute_user_script: fatal error during param rollback: {e}")

    # 3. Verify cleanup
    if design.timeline.count > timeline_before:
        rollback_info["complete"] = False
        for i in range(timeline_before, design.timeline.count):
            try:
                item_name = design.timeline.item(i).name
                tag = f"timeline:{item_name}"
                if tag not in rollback_info["remaining"]:
                    rollback_info["remaining"].append(tag)
            except Exception:
                tag = f"timeline:index_{i}"
                if tag not in rollback_info["remaining"]:
                    rollback_info["remaining"].append(tag)

    remaining_params = _snapshot_param_names(design) - param_names_before
    if remaining_params:
        rollback_info["complete"] = False
        for name in remaining_params:
            tag = f"param:{name}"
            if tag not in rollback_info["remaining"]:
                rollback_info["remaining"].append(tag)

    if rollback_info["remaining"]:
        rollback_info["complete"] = False

    log(f"execute_user_script: rollback "
        f"timeline_removed={rollback_info['timeline_removed']} "
        f"params_removed={rollback_info['params_removed']} "
        f"complete={rollback_info['complete']}")
    return rollback_info


#: What a suppressed dialog says in the script's stdout, so the builder reads
#: the message it meant to show instead of hearing nothing.
MESSAGE_BOX_NOTE = "messageBox not shown: nobody watches Fusion during a run"


def _suppress_message_box(out):
    """Make UserInterface.messageBox print into *out* for one script.

    Returns what _restore_message_box() needs, or None when nothing was
    replaced. Never raises: a script must run whether or not this works.

    A message box is MODAL. It stops Fusion's main thread until somebody clicks
    it, and during a run nobody is looking at Fusion: its window is on another
    Space and the user is in the terminal. So the script never returns, no
    response is written, and the pipeline dies on its 90 s timeout with a
    message about the add-in not running. Models write
    `except: ui.messageBox(traceback.format_exc())` out of Fusion's own sample
    template: 63 calls in the logged scripts, in 9 runs, 6 of them runs that
    ended on that timeout. Replacing the CLASS attribute covers every way a
    script reaches it (`ui`, `app.userInterface`,
    `Application.get().userInterface`); all three were checked against Fusion
    2704.1.53, and all three resolved to the replacement.
    """
    try:
        cls = adsk.core.UserInterface
        real = cls.__dict__.get("messageBox")
        if real is None:
            return None
        ok = getattr(getattr(adsk.core, "DialogResults", None), "DialogOK", 0)

        def message_box(self, text, *args, **kwargs):
            out.write(f"[{MESSAGE_BOX_NOTE}] {text}\n")
            return ok

        cls.messageBox = message_box
        return cls, real
    except Exception as exc:
        log(f"messageBox guard: not installed ({exc})")
        return None


def _restore_message_box(saved):
    """Put back what _suppress_message_box() replaced. None is a no-op."""
    if not saved:
        return
    cls, real = saved
    try:
        cls.messageBox = real
    except Exception as exc:
        log(f"messageBox guard: could not restore ({exc})")


def execute_user_script(script_str, design):
    """
    Execute *script_str* in a sandboxed environment that already contains
    the standard Fusion objects and mm-helper functions.

    Returns (stdout_text, error_text, rollback_info).
    stdout_text is always a str; error_text is None on success;
    rollback_info is a dict on failure (or None on success).
    """
    root = design.rootComponent

    # Pre-inject helpers so the LLM script never has to import or redefine them
    def _mm(v):
        return float(v) / 10.0

    def _p3d(x, y, z=0):
        return adsk.core.Point3D.create(float(x) / 10.0,
                                        float(y) / 10.0,
                                        float(z) / 10.0)

    def _val_mm(v):
        return adsk.core.ValueInput.createByString(f"{float(v)} mm")

    def _val_deg(d):
        return adsk.core.ValueInput.createByString(f"{float(d)} deg")

    def _loop_points_problem(flat, close, who):
        """Why *flat* cannot bound one region, or None if nothing is wrong.

        Shared by poly() and arc_poly() so the two cannot drift apart: every
        refusal here is about the POINT LIST rather than about which kind of
        curve joins the points, and arc_poly checks its arcs by sampling them
        into a list of exactly this shape. *who* names the caller because the
        caller is what the builder has to fix.
        """
        if len(flat) < 2:
            return f"{who} needs at least 2 points"
        if close and len(flat) < 3:
            return (
                f"{who} got {len(flat)} point(s) with close=True: a closed "
                "loop needs at least 3 to enclose any area. Two points "
                "closed back on themselves draw the same segment twice, "
                "which Fusion reports as 0 profiles with no clue why."
            )
        edges = list(zip(flat, flat[1:] + (flat[:1] if close else [])))
        for i, (a, b) in enumerate(edges):
            if abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) < 1e-6:
                return (
                    f"{who} point {i} and the next one are both "
                    f"({a[0]:g}, {a[1]:g}) mm: that is a zero-length "
                    "segment. Remove the duplicate — a repeated coordinate "
                    "usually means two dimensions that were meant to differ "
                    "came out equal."
                )
        return None

    def _crossing_problem(flat, close, who, label=None):
        """The first pair of non-adjacent segments that cross, or None.

        A loop that crosses itself does NOT fail to close — it closes into
        more than one region, and profile_of() then has no way to know which
        one was meant. *label* renders a segment index for the message, so a
        sampled arc can name the point its edge left rather than a meaningless
        sample number.
        """
        edges = list(zip(flat, flat[1:] + (flat[:1] if close else [])))
        if label is None:
            def label(i):
                return f"edge {i} ({edges[i][0]!r}->{edges[i][1]!r})"

        def _orient(a, b, c):
            val = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            return 0 if abs(val) < 1e-9 else (1 if val > 0 else -1)

        def _on_segment(a, b, c):
            return (min(a[0], b[0]) - 1e-6 <= c[0] <= max(a[0], b[0]) + 1e-6
                    and min(a[1], b[1]) - 1e-6 <= c[1] <= max(a[1], b[1]) + 1e-6)

        def _crosses(p1, p2, p3, p4):
            o1, o2 = _orient(p1, p2, p3), _orient(p1, p2, p4)
            o3, o4 = _orient(p3, p4, p1), _orient(p3, p4, p2)
            if o1 != o2 and o3 != o4:
                return True
            return ((o1 == 0 and _on_segment(p1, p2, p3))
                    or (o2 == 0 and _on_segment(p1, p2, p4))
                    or (o3 == 0 and _on_segment(p3, p4, p1))
                    or (o4 == 0 and _on_segment(p3, p4, p2)))

        n = len(edges)
        for i in range(n):
            for j in range(i + 1, n):
                if j == i + 1 or (close and i == 0 and j == n - 1):
                    continue  # adjacent edges share a vertex; that is normal
                if _crosses(*edges[i], *edges[j]):
                    return (
                        f"{who}'s outline crosses itself between "
                        f"{label(i)} and {label(j)}: the loop is not simple, "
                        "so Fusion will close it into more than one profile "
                        "with no way to tell which piece was intended. Check "
                        "the point ORDER — a closed outline's points must run "
                        "around it in one direction, never jumping across to "
                        "a non-adjacent side."
                    )
        return None

    def _poly(sketch, points, close=True):
        """Draw a polyline through *points* (mm (x, y) pairs) that is CLOSED.

        Drawing a profile as independent addByTwoPoints calls is the single
        most common way a generated script fails: one endpoint is off, the
        loop never closes, sketch.profiles stays empty, and the revolve dies
        with an opaque "Bad index parameter". Chaining consecutive points and
        wrapping back to the first makes an open loop impossible.

        Two further failure modes build SUCCESSFULLY and silently wrong, so
        both are refused here rather than left for Fusion to resolve on its
        own: two consecutive points at the same spot (a zero-length segment,
        which Fusion may fold into a degenerate near-zero-area profile with
        no error at all) and a loop whose edges cross themselves — which does
        not fail to close, it closes into MORE than one profile, and
        profile_of() has no way to know which one was meant.

        STRAIGHT LINES ONLY. For an outline with a rounded end, a curved
        flank or a filleted corner, use arc_poly() or round_poly() — chaining
        the curves by hand is the failure this helper exists to prevent, one
        curve type over.
        """
        raw = [(float(x), float(y)) for x, y in points]
        problem = _loop_points_problem(raw, close, "poly()")
        if problem:
            raise ValueError(problem)
        if close:
            problem = _crossing_problem(raw, close, "poly()")
            if problem:
                raise ValueError(problem)

        pts = [adsk.core.Point3D.create(x / 10.0, y / 10.0, 0.0) for x, y in raw]
        lines = sketch.sketchCurves.sketchLines
        pairs = list(zip(pts, pts[1:]))
        if close:
            pairs.append((pts[-1], pts[0]))
        for a, b in pairs:
            lines.addByTwoPoints(a, b)
        return sketch

    #: Below this, an arc is within a hair of its own chord: the three points
    #: Fusion is given are collinear to within its sketch tolerance, and it
    #: either refuses them or silently folds the arc back to a straight line.
    #: A straight edge is what omitting the bulge already means, so a bulge
    #: this small is always a mistake rather than a very shallow curve.
    _ARC_MIN_BULGE_MM = 0.01

    #: How many chords each arc is sampled into for the self-intersection
    #: check. The chords lie INSIDE the arc, so a sampled crossing means the
    #: real curves cross or come within a fraction of a millimetre of it.
    _ARC_SAMPLES = 16

    def _arc_geometry(a, b, bulge):
        """(arc midpoint, centre, radius) for the arc from *a* to *b*.

        *bulge* is the SAGITTA in mm — how far the middle of the edge stands
        out from the straight chord — signed POSITIVE to the LEFT of the
        direction of travel. That is the same word and the same sign
        convention `revolve_curved_profile` already uses for a silhouette.
        """
        dx, dy = b[0] - a[0], b[1] - a[1]
        chord = math.hypot(dx, dy)
        ux, uy = dx / chord, dy / chord
        nx, ny = -uy, ux                       # left normal
        mid = ((a[0] + b[0]) / 2.0 + nx * bulge,
               (a[1] + b[1]) / 2.0 + ny * bulge)
        half = chord / 2.0
        radius = (bulge * bulge + half * half) / (2.0 * abs(bulge))
        offset = (bulge * bulge - half * half) / (2.0 * bulge)
        centre = ((a[0] + b[0]) / 2.0 + nx * offset,
                  (a[1] + b[1]) / 2.0 + ny * offset)
        return mid, centre, radius

    def _arc_samples(a, b, bulge, count):
        """*count* points along the arc from *a* to *b*, endpoints included."""
        mid, centre, radius = _arc_geometry(a, b, bulge)

        def _ang(p):
            return math.atan2(p[1] - centre[1], p[0] - centre[0])

        def _wrap(t):
            return (t + math.pi) % (2.0 * math.pi) - math.pi

        start = _ang(a)
        to_end = _wrap(_ang(b) - start)
        to_mid = _wrap(_ang(mid) - start)
        # The arc is the way round that PASSES THROUGH the midpoint. A bulge
        # past a semicircle sweeps the long way, and reading it as the short
        # way would sample a curve on the wrong side of the chord entirely.
        if to_end == 0.0 or (to_mid > 0.0) != (to_end > 0.0) \
                or abs(to_mid) > abs(to_end):
            to_end -= math.copysign(2.0 * math.pi, to_end or 1.0)
        return [(centre[0] + radius * math.cos(start + to_end * i / count),
                 centre[1] + radius * math.sin(start + to_end * i / count))
                for i in range(count + 1)]

    def _arc_poly(sketch, points, close=True):
        """A closed outline of LINES AND ARCS, from mm points that may bulge.

        poly() draws straight segments and nothing else, which is why every
        outline this system could build was a polygon: a D-section, a
        teardrop, a slot end, a cam, a tab with a rounded nose all had to be
        hand-written as a chain of addByTwoPoints/addByThreePoints calls with
        the endpoints matched by hand — which is the way a generated script
        most often fails to close.

        Each point is ``(x, y)`` or ``(x, y, bulge)``. The bulge belongs to
        the edge LEAVING that point and is the SAGITTA in mm: how far the
        middle of that edge stands out from the straight chord, POSITIVE to
        the LEFT of the direction of travel. A point with no bulge is joined
        to the next by a straight line, so a list of plain pairs draws exactly
        what poly() would.

        Carries poly()'s refusals unchanged, with the crossing test run over
        the arcs SAMPLED into chords. That is a detector rather than a proof:
        16 chords per arc catch a point-order mistake or an arc swung across
        the shape, and profile_of()'s own "closed into N profiles" refusal
        remains the backstop for anything finer.
        """
        raw = []
        for i, point in enumerate(points):
            item = tuple(point)
            if len(item) == 2:
                raw.append((float(item[0]), float(item[1]), 0.0))
            elif len(item) == 3:
                raw.append((float(item[0]), float(item[1]), float(item[2])))
            else:
                raise ValueError(
                    f"arc_poly() point {i} is {point!r}: every point is "
                    "(x, y) for a straight edge or (x, y, bulge) for a curved "
                    "one, both in mm — nothing else.")
        flat = [(x, y) for x, y, _bulge in raw]
        problem = _loop_points_problem(flat, close, "arc_poly()")
        if problem:
            raise ValueError(problem)

        n_edges = len(raw) if close else len(raw) - 1
        if not close and raw[-1][2]:
            raise ValueError(
                f"arc_poly() point {len(raw) - 1} carries a bulge of "
                f"{raw[-1][2]:g} mm, but with close=False no edge LEAVES the "
                "last point for it to curve. Drop the bulge, or close the "
                "loop.")
        for i in range(n_edges):
            bulge = raw[i][2]
            if bulge and abs(bulge) < _ARC_MIN_BULGE_MM:
                raise ValueError(
                    f"arc_poly() point {i} carries a bulge of {bulge:g} mm, "
                    f"under the {_ARC_MIN_BULGE_MM} mm an arc needs to be one: "
                    "three points that close to collinear are a degenerate "
                    "arc, which Fusion either refuses or silently folds back "
                    "to the chord. Omit the bulge for a straight edge, or "
                    "state a curve big enough to be drawn.")

        sampled, owner = [], []
        for i in range(n_edges):
            a, b = flat[i], flat[(i + 1) % len(flat)]
            bulge = raw[i][2]
            if not bulge:
                sampled.append(a)
                owner.append(i)
                continue
            # Every sample but the last: the next edge contributes its own
            # start point, and the closing edge wraps to sample 0.
            for point in _arc_samples(a, b, bulge, _ARC_SAMPLES)[:-1]:
                sampled.append(point)
                owner.append(i)
        if not close:
            sampled.append(flat[-1])
            owner.append(n_edges)

        def _label(index):
            edge = owner[index]
            kind = "the arc" if raw[edge][2] else "the edge"
            return (f"{kind} leaving point {edge} "
                    f"({flat[edge][0]:g}, {flat[edge][1]:g})")

        problem = _crossing_problem(sampled, close, "arc_poly()", _label)
        if problem:
            raise ValueError(problem)

        def _pt(point):
            return adsk.core.Point3D.create(point[0] / 10.0, point[1] / 10.0, 0.0)

        lines = sketch.sketchCurves.sketchLines
        arcs = sketch.sketchCurves.sketchArcs
        for i in range(n_edges):
            a, b = flat[i], flat[(i + 1) % len(flat)]
            bulge = raw[i][2]
            if bulge:
                mid, _centre, _radius = _arc_geometry(a, b, bulge)
                arcs.addByThreePoints(_pt(a), _pt(mid), _pt(b))
            else:
                lines.addByTwoPoints(_pt(a), _pt(b))
        return sketch

    def _round_poly(sketch, points, radius, close=True):
        """Draw the outline `round_loop()` computes, with its corners rounded.

        The geometry is `round_loop()`'s; this is the drawing of it, so the two
        cannot disagree about where a rounded corner goes.
        """
        return _arc_poly(sketch, _round_loop(points, radius, close=close),
                         close=close)

    def _round_loop(points, radius, close=True):
        """A closed outline whose corners are rounded to *radius* mm.

        EDGE_TREATMENT asks for the outside corners of a part to be rounded,
        and rounding the OUTLINE is not the same job as filleting the solid:
        the curve is drawn into the profile, so the extrude carries it up the
        whole height for free and no finishing pass has to find four tall
        vertical edges among the holes and pockets added since.

        The corners are computed as tangent arcs and handed to arc_poly(),
        rather than drawn square and then chased with sketchArcs.addFillet.
        `extrude_rectangle` does it the second way and has to re-read the line
        collection after every corner because addFillet TRIMS what it joins;
        that loop can also come up short and leave a part-rounded outline. An
        arc computed from the two edge directions cannot.

        A vertex whose two edges are nearly in line is left alone — the
        rounding there is smaller than the tolerance it would be drawn with —
        and a radius that will not fit between two corners is REFUSED, naming
        the largest one that does.

        *radius* is ONE number for every corner, or a SEQUENCE of one radius
        per point where 0 leaves that corner square. A single number cannot
        state a heel R3 under a shoulder R8, and — the case that forced this —
        it cannot leave a corner ALONE. A revolved half-profile closes its loop
        by returning down the axis, so two of its corners are the return path
        rather than part of the silhouette; rounding those draws a shape the
        plan never asked for, and at r=0 the arc can cross the axis outright
        and revolve into a solid that self-intersects.
        """
        raw = []
        for i, point in enumerate(points):
            item = tuple(point)
            if len(item) != 2:
                raise ValueError(
                    f"round_loop() point {i} is {point!r}: every point is a "
                    "plain (x, y) pair in mm. A corner radius and a per-edge "
                    "bulge are two different shapes — use arc_poly() to state "
                    "the curves yourself.")
            raw.append((float(item[0]), float(item[1])))
        # AFTER the points, because the per-corner form is length-checked
        # against them and because a malformed point is the more useful thing
        # to be told about first.
        if isinstance(radius, (int, float)):
            radii = [float(radius)] * len(raw)
        else:
            try:
                radii = [float(r) for r in radius]
            except TypeError:
                raise ValueError(
                    f"round_loop() radius {radius!r} is neither a number nor "
                    "a sequence of one radius per point.") from None
            if len(radii) != len(raw):
                raise ValueError(
                    f"round_loop() was given {len(radii)} radii for "
                    f"{len(raw)} points. A per-corner radius list carries one "
                    "entry per point, in the same order; use 0 to leave a "
                    "corner square.")
        for _i, _r in enumerate(radii):
            if _r < 0:
                raise ValueError(
                    f"round_loop() radius {_r:g} mm at point {_i} is "
                    "negative. A corner rounds inward or not at all.")
        if not any(radii):
            raise ValueError(
                "round_loop() was given no radius at all — for square corners "
                "use poly().")
        problem = _loop_points_problem(raw, close, "round_loop()")
        if problem:
            raise ValueError(problem)

        count = len(raw)
        first, last = (0, count) if close else (1, count - 1)
        trims = [0.0] * count
        sagittas = [0.0] * count
        for index in range(first, last):
            radius = radii[index]
            if not radius:
                continue                      # asked for square; leave it
            before = raw[(index - 1) % count]
            here = raw[index]
            after = raw[(index + 1) % count]
            ux, uy = before[0] - here[0], before[1] - here[1]
            vx, vy = after[0] - here[0], after[1] - here[1]
            un, vn = math.hypot(ux, uy), math.hypot(vx, vy)
            ux, uy, vx, vy = ux / un, uy / un, vx / vn, vy / vn
            interior = math.acos(max(-1.0, min(1.0, ux * vx + uy * vy)))
            if interior > math.pi - 1e-3:
                continue                      # already straight; nothing to round
            if interior < 1e-3:
                raise ValueError(
                    f"round_loop() point {index} at "
                    f"({here[0]:g}, {here[1]:g}) mm doubles back on itself — "
                    "its two edges point the same way, so there is no corner "
                    "to round. Check the point order.")
            trims[index] = radius / math.tan(interior / 2.0)
            half_chord = radius * math.cos(interior / 2.0)
            # Signed by which way the outline TURNS here: a left turn rounds
            # with an arc bowing right of travel, and vice versa. Getting this
            # backwards draws the corner inside out — a bite out of the part
            # where a round was asked for, which builds and reports success.
            turn = (here[0] - before[0]) * (after[1] - here[1]) \
                - (here[1] - before[1]) * (after[0] - here[0])
            magnitude = radius - math.sqrt(
                max(0.0, radius * radius - half_chord * half_chord))
            sagittas[index] = -math.copysign(magnitude, turn)

        for index in range(count if close else count - 1):
            nxt = (index + 1) % count
            here, there = raw[index], raw[nxt]
            span = math.hypot(there[0] - here[0], there[1] - here[1])
            used = trims[index] + trims[nxt]
            if used > span + 1e-9:
                scale = span / used
                raise ValueError(
                    f"round_loop() cannot round point {index} to "
                    f"R{radii[index]:g} mm and point {nxt} to R{radii[nxt]:g} "
                    f"mm: the corners would each eat into the {span:.2f} mm "
                    f"edge between them and meet ({used:.2f} mm of trim for "
                    f"{span:.2f} mm of edge). Scaled back to fit, that pair is "
                    f"about R{radii[index] * scale:.2f} mm and "
                    f"R{radii[nxt] * scale:.2f} mm.")

        built = []
        for index in range(count):
            here = raw[index]
            if not trims[index]:
                built.append((here[0], here[1]))
                continue
            before = raw[(index - 1) % count]
            after = raw[(index + 1) % count]
            ux, uy = before[0] - here[0], before[1] - here[1]
            vx, vy = after[0] - here[0], after[1] - here[1]
            un, vn = math.hypot(ux, uy), math.hypot(vx, vy)
            trim = trims[index]
            built.append((here[0] + ux / un * trim, here[1] + uy / un * trim,
                          sagittas[index]))
            built.append((here[0] + vx / vn * trim, here[1] + vy / vn * trim))
        return built

    def _mirror_poly(sketch, points, axis="y"):
        """One HALF of a symmetric outline, drawn as the whole closed loop.

        A symmetric part stated twice is a part that can be symmetric in one
        half and not the other: every coordinate exists in two places, and a
        change to one of them is a silhouette nobody chose. Stating the half
        and reflecting it makes that impossible.

        *points* run from one end of the mirror line to the other, and BOTH
        ends must sit ON it — that is what makes the reflected half close the
        loop rather than leave a gap across the axis. ``axis="y"`` mirrors
        left-to-right (x -> -x), ``axis="x"`` top-to-bottom (y -> -y).

        Points may carry a bulge exactly as arc_poly()'s do, and the value is
        unchanged by the reflection: mirroring flips left for right and the
        return leg is travelled backwards, so the two flips cancel.
        """
        if axis not in ("x", "y"):
            raise ValueError(
                f"mirror_poly() axis {axis!r} must be 'y' to mirror left for "
                "right (x -> -x) or 'x' to mirror top for bottom (y -> -y).")
        raw = []
        for i, point in enumerate(points):
            item = tuple(point)
            if len(item) == 2:
                raw.append((float(item[0]), float(item[1]), 0.0))
            elif len(item) == 3:
                raw.append((float(item[0]), float(item[1]), float(item[2])))
            else:
                raise ValueError(
                    f"mirror_poly() point {i} is {point!r}: every point is "
                    "(x, y) or (x, y, bulge) in mm, as arc_poly() takes them.")
        if len(raw) < 3:
            raise ValueError(
                f"mirror_poly() got {len(raw)} point(s): a half-outline needs "
                "at least 3 — one on the mirror line at each end and at least "
                "one off it, or the reflection encloses no area.")
        across = 0 if axis == "y" else 1
        for end in (0, len(raw) - 1):
            if abs(raw[end][across]) > 1e-6:
                raise ValueError(
                    f"mirror_poly() point {end} at ({raw[end][0]:g}, "
                    f"{raw[end][1]:g}) mm is {abs(raw[end][across]):g} mm off "
                    f"the {axis} mirror line. Both ENDS of the half-outline "
                    "have to sit on it — they are where the reflected half "
                    "joins back on, and a gap there is a loop that never "
                    "closes.")
        if all(abs(point[across]) <= 1e-6 for point in raw):
            raise ValueError(
                "mirror_poly() got a half-outline lying entirely ON the "
                f"{axis} mirror line: reflecting it draws the same straight "
                "line back over itself and encloses nothing. At least one "
                "point has to stand off the line.")

        def _flip(point):
            if axis == "y":
                return (-point[0], point[1])
            return (point[0], -point[1])

        # Out along the half, then back along its reflection. The bulge stated
        # on an edge belongs to the point it LEAVES, so the return leg's point
        # i carries the bulge of the outward edge that arrives at it.
        built = [(x, y, bulge) for x, y, bulge in raw[:-1]]
        built.append((raw[-1][0], raw[-1][1], raw[-2][2]))
        for i in range(len(raw) - 2, 0, -1):
            flipped = _flip(raw[i])
            built.append((flipped[0], flipped[1], raw[i - 1][2]))
        return _arc_poly(sketch, built, close=True)

    def _profile_of(sketch, index=-1):
        """The sketch's profile, with an error that says what to actually fix.

        With no explicit index, this asserts the sketch closes into exactly
        ONE profile — true for a correctly closed loop and false the moment
        stray leftover geometry or a self-intersecting poly() splits it into
        more. Picking item(0) anyway would silently build whichever region
        Fusion happened to order first, with no error and every measured
        check downstream reading a plausible, wrong body. Pass an index
        explicitly only once profiles.count has actually been checked and a
        deliberate choice is being made.
        """
        count = sketch.profiles.count
        if count == 0:
            raise RuntimeError(
                f"Sketch '{sketch.name}' has {sketch.sketchCurves.count} curve(s) "
                "but 0 profiles: the curves do not form a closed loop, so there "
                "is nothing to extrude or revolve. Fix the endpoints so each "
                "curve ENDS exactly where the next one BEGINS (use poly() for "
                "straight-sided loops, and give arcs the same start/end points "
                "as their neighbours). Do NOT try to close it by adding an "
                "extra line across the shape — that makes a different, wrong "
                "profile."
            )
        if index == -1:
            if count > 1:
                raise RuntimeError(
                    f"Sketch '{sketch.name}' closed into {count} profiles, "
                    "not 1 — its curves enclose more than one region "
                    "(self-intersecting segments, or stray geometry left "
                    "over from an earlier attempt). profile_of() will not "
                    "guess which one was meant: fix the sketch so it closes "
                    "into a single loop, or call profile_of(sketch, INDEX) "
                    "once sketch.profiles.count has been checked and a "
                    "specific one is genuinely wanted."
                )
            index = 0
        elif index >= count:
            raise RuntimeError(
                f"Sketch '{sketch.name}' has {count} profile(s); index {index} "
                "is out of range. Index 0 is the outermost loop."
            )
        return sketch.profiles.item(index)

    exec_globals = {
        # Fusion modules
        "adsk":   adsk,
        # Live objects
        "app":    app,
        "ui":     ui,
        "design": design,
        "root":   root,
        # Helpers
        "mm":      _mm,
        "p3d":     _p3d,
        "val_mm":  _val_mm,
        "val_deg": _val_deg,
        "poly":        _poly,
        "arc_poly":    _arc_poly,
        "round_poly":  _round_poly,
        "round_loop":  _round_loop,
        "mirror_poly": _mirror_poly,
        "profile_of":  _profile_of,
    }

    stdout_buf = io.StringIO()
    error_text = None
    rollback_info = None

    timeline_before = design.timeline.count
    param_names_before = _snapshot_param_names(design)

    # Before the try, restored in its finally: a script that raises must not
    # leave the class patched for whatever runs in Fusion next.
    saved_message_box = _suppress_message_box(stdout_buf)
    try:
        # Compile first to get a useful SyntaxError if the script is bad
        code = compile(script_str, "<fusion_script>", "exec")
        with redirect_stdout(stdout_buf):
            exec(code, exec_globals)    # noqa: S102
    except Exception:
        error_text = traceback.format_exc()
        rollback_info = _rollback_script_changes(
            design, timeline_before, param_names_before
        )
    finally:
        _restore_message_box(saved_message_box)

    return stdout_buf.getvalue(), error_text, rollback_info


# ═══════════════════════════════════════════════════════════════════════════
# Viewport render capture
# ═══════════════════════════════════════════════════════════════════════════

def _enum(holder, *candidate_names):
    """First attribute of *holder* that exists, or None.

    adsk enum member names are NOT stable across Fusion builds, and this is not
    a theory: this add-in's own log carries 41 failures of
    `VisualStyles has no attribute 'ShadedWithEdgesVisualStyle'` and 58 of
    `has no attribute 'deleteMe'`. A hardcoded member name is therefore a
    liability, so ask for the ones we know of and let the caller skip the step
    rather than take the whole render pass down with an AttributeError.
    """
    for name in candidate_names:
        member = getattr(holder, name, None)
        if member is not None:
            return member
    return None


def _fit_viewport(viewport):
    """Force the viewport to fit and redraw before a capture. Best-effort."""
    try:
        viewport.fit()
        if hasattr(adsk, "doEvents"):
            adsk.doEvents()
    except Exception as e:
        log(f"save_render: fit failed: {e}")


def _save_view(viewport, orientation, path):
    """Point the camera at *orientation*, fit, and save to *path*.

    Setting `isFitView` and reassigning the camera only SCHEDULES the fit —
    Fusion applies it on the viewport's next redraw, which `saveAsImageFile`
    does not wait for. Calling `viewport.fit()` forces that redraw
    synchronously; `doEvents()`, where this Fusion build has it, lets the
    paint actually happen before the capture. Without both, the saved image
    can still carry whatever framing the viewport was left in by the
    previous step, which crops or shrinks the object rather than fitting it.
    """
    if orientation is None:
        return False
    camera = viewport.camera
    camera.viewOrientation = orientation
    camera.isFitView = True
    viewport.camera = camera
    _fit_viewport(viewport)
    return viewport.saveAsImageFile(path, RENDER_WIDTH, RENDER_HEIGHT) is not False


def save_render():
    """Save the active viewport to RENDER_PATH.  Returns True on success.

    Also saves front/right/top orthographic views alongside it — a single ISO
    screenshot hides the proportions and symmetry a design review has to
    judge. The ortho pass is strictly best-effort: it runs first so the
    viewport ends up back on the ISO view the user expects, and any failure
    there leaves the primary render untouched.
    """
    viewport = app.activeViewport
    if not viewport:
        log("save_render: no active viewport")
        return False

    styles = adsk.core.VisualStyles
    style = _enum(styles, "ShadedWithVisibleEdgesOnlyVisualStyle",
                  "ShadedWithEdgesVisualStyle", "ShadedVisualStyle")
    if style is None:
        log("save_render: no known VisualStyles member available; using the "
            "viewport's current style")
    else:
        try:
            viewport.visualStyle = style
        except Exception as e:
            log(f"save_render: visual style setup failed: {e}")

    # Each view gets its OWN try. They used to share one, so a single unknown
    # ViewOrientations member took all three down together and the contact sheet
    # silently never assembled — with 99 enum-name failures already in this
    # add-in's log, that was a question of when, not if.
    views = adsk.core.ViewOrientations
    for name, candidates in (
        ("front", ("FrontViewOrientation",)),
        ("right", ("RightViewOrientation",)),
        ("top",   ("TopViewOrientation",)),
    ):
        try:
            orientation = _enum(views, *candidates)
            if orientation is None:
                log(f"save_render: ViewOrientations has no {candidates[0]}; "
                    f"skipping the {name} view")
                continue
            if not _save_view(viewport, orientation, RENDER_VIEW_PATHS[name]):
                log(f"save_render: Fusion did not save the {name} view")
        except Exception as e:
            log(f"save_render: {name} view failed: {e}")

    iso = _enum(views, "IsoTopRightViewOrientation", "IsoTopLeftViewOrientation")
    if iso is None:
        log("save_render: no known iso ViewOrientations member; saving the "
            "viewport as it stands")
    try:
        if iso is not None:
            saved = _save_view(viewport, iso, RENDER_PATH)
        else:
            # No known iso orientation to set, but the object should still be
            # framed rather than left however the last step's camera sat.
            _fit_viewport(viewport)
            saved = viewport.saveAsImageFile(
                RENDER_PATH, RENDER_WIDTH, RENDER_HEIGHT) is not False
    except Exception as e:
        log(f"save_render: iso view failed: {e}")
        return False

    if not saved:
        log(f"save_render: Fusion did not save image to {RENDER_PATH}")
        return False
    return True


# ═══════════════════════════════════════════════════════════════════════════
# New-protocol response writer
# ═══════════════════════════════════════════════════════════════════════════

def write_response(request_id, status, stdout="", state=None, error=None,
                   render_updated=False, rollback=None):
    payload = {
        "request_id":     request_id,
        "status":         status,
        "stdout":         stdout or "",
        "error":          error,
        "render_updated": render_updated,
        "state":          state or {},
        "timestamp":      timestamp(),
    }
    if rollback is not None:
        payload["rollback"] = rollback
    write_json_atomic(RESPONSE_PATH, RESPONSE_TMP_PATH, payload)


# ═══════════════════════════════════════════════════════════════════════════
# New-protocol request handlers (run on Fusion main thread)
# ═══════════════════════════════════════════════════════════════════════════

def handle_execute_script(request, design):
    request_id = request.get("request_id", "?")
    script = request.get("script", "")
    log(f"execute_script: {len(script)} chars, request_id={request_id}")

    stdout_text, error_text, rollback_info = execute_user_script(script, design)

    if error_text:
        log(f"script error: {error_text[:200]}")
        state = export_design_state(design)
        write_response(request_id, "failure",
                       stdout=stdout_text, state=state, error=error_text,
                       render_updated=False, rollback=rollback_info)
        return

    # Export state and render after successful execution — unless the request
    # says not to. A batch of catalog actions asks for a render only after its
    # last action: the four camera moves cost ~7 s, and every render but the
    # last one in a batch was overwritten before anything read it.
    state = export_design_state(design)
    render_ok = save_render() if request.get("render", True) is not False else False
    write_response(request_id, "success",
                   stdout=stdout_text, state=state, error=None,
                   render_updated=render_ok)
    log(f"execute_script succeeded: {len(state.get('bodies', []))} bodies, "
        f"render={'saved' if render_ok else 'skipped'}")


def handle_get_state(request, design):
    request_id = request.get("request_id", "?")
    log(f"get_state: request_id={request_id}")
    state = export_design_state(design)
    write_response(request_id, "success",
                   stdout="", state=state, error=None, render_updated=False)
    log(f"get_state: returned {len(state.get('bodies', []))} bodies, "
        f"{len(state.get('sketches', []))} sketches")


def _revert_document_mismatch(request, design):
    """Why this revert must not run, or None if it is safe.

    The timeline_marker is only an INDEX. Applied to a document other than the
    one the baseline came from, it deletes whatever happens to sit past that
    index — which can be work this system never created. Run a build, switch
    documents, then edit that earlier message, and the revert would otherwise
    fire against the newly active design.

    A request with no design_name comes from a client older than this check;
    that is allowed through so the feature keeps working, and logged by the
    caller rather than silently ignored.
    """
    expected = (request.get("design_name") or "").strip()
    if not expected:
        return None
    try:
        actual = (design.rootComponent.name or "").strip()
    except Exception:
        return None            # cannot identify it — do not block on that alone
    if not actual or expected == actual:
        return None
    return (f"revert refused: this baseline was recorded in '{expected}' but "
            f"the active design is '{actual}'. Nothing was changed. Open "
            f"'{expected}' and retry, or discard the chat history without "
            f"reverting.")


def handle_revert(request, design):
    """
    Undo everything built since a recorded baseline.

    The GUI records a baseline (timeline length + user-parameter names) at the
    start of every design run; when the user edits an earlier message, that run
    is discarded and this rolls the design back to match. Same machinery as the
    per-script failure rollback, just spanning a whole run instead of one script.
    """
    request_id = request.get("request_id", "?")
    marker = request.get("timeline_marker")
    param_names = set(request.get("param_names") or [])

    if not isinstance(marker, int) or marker < 0:
        write_response(request_id, "failure", state=export_design_state(design),
                       error=f"revert: invalid timeline_marker {marker!r}")
        return

    refusal = _revert_document_mismatch(request, design)
    if refusal:
        log(f"revert: REFUSED — {refusal}")
        write_response(request_id, "failure",
                       state=export_design_state(design), error=refusal)
        return

    current = design.timeline.count
    log(f"revert: timeline {current} -> {marker}, "
        f"{len(param_names)} baseline params, request_id={request_id}")

    # Nothing built since the baseline — succeed without touching the design.
    if current <= marker and not (_snapshot_param_names(design) - param_names):
        state = export_design_state(design)
        write_response(request_id, "success", stdout="Nothing to revert.",
                       state=state, error=None, render_updated=False,
                       rollback={"attempted": False, "complete": True,
                                 "timeline_removed": 0, "params_removed": 0,
                                 "remaining": []})
        return

    rollback_info = _rollback_script_changes(design, marker, param_names)
    state = export_design_state(design)
    render_ok = save_render()
    write_response(request_id, "success",
                   stdout=(f"Reverted {rollback_info['timeline_removed']} feature(s) "
                           f"and {rollback_info['params_removed']} parameter(s)."),
                   state=state, error=None, render_updated=render_ok,
                   rollback=rollback_info)


# ═══════════════════════════════════════════════════════════════════════════
# Full speed while a request runs — macOS throttles a Fusion nobody is looking at
# ═══════════════════════════════════════════════════════════════════════════
#
# MEASURED, NOT ASSUMED — Fusion 2704.1.53 on Apple silicon, 2026-09-10. With
# its window on another Space, which is where it sits during an ordinary run
# because the user is in the terminal, Fusion's process is held at scheduling
# priority 4, macOS's background band, while every other GUI app sits at
# 46-61. It stays at 4 while it computes. The same script (a plate with 400
# holes, then a fillet on all 812 edges) took 87.2 s and 91.0 s in-script at
# priority 4 and 14.1 s at priority 46, with wall time equal to CPU time every
# time. So the thread was never waiting: each operation simply cost six times
# the CPU. Beginning an NSProcessInfo activity inside Fusion raised it to 46
# within a second and brought the same script to 14.2 s.
#
# That is what ended two of the last three live runs: `llm.RESPONSE_TIMEOUT_SECONDS`
# is 90, and a script that needs 15 s of Fusion's time needs 90 s of it
# throttled. Raising the timeout would only have made those runs wait out the
# throttle instead.
#
# THE ACTIVITY IS HELD PER REQUEST, NOT FOR THE ADD-IN'S LIFETIME. The throttle
# is right for an idle Fusion on a laptop; what must not be throttled is work
# somebody is waiting on. NSActivityUserInitiated is Apple's documented way to
# say that, and latency-critical is included because that pair is what was
# measured. Both are held from the moment a request is picked up until its
# response is written, including the state export and the render.
#
# AN ENHANCEMENT, NEVER A DEPENDENCY — the bargain `keepawake.py` makes on the
# Python side. Off macOS, or wherever the Objective-C runtime cannot be reached
# through ctypes, both calls do nothing and the request runs exactly as before.
# Fusion bundles no PyObjC, so the runtime is called directly, and objc_msgSend
# goes through a prototype of each method's exact signature because on arm64 it
# is not variadic.

#: NSActivityUserInitiated | NSActivityLatencyCritical — the pair measured above.
FULL_SPEED_OPTIONS = 0x00FFFFFF | 0xFF00000000

_objc = None        # the runtime pieces, once resolved; False when unavailable


def _objc_runtime():
    """What begin/end need from the Objective-C runtime, or None. Resolved once."""
    global _objc
    if _objc is None:
        _objc = False
        if sys.platform != "darwin":
            return None
        try:
            import ctypes
            import ctypes.util
            lib = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
            ctypes.cdll.LoadLibrary(
                "/System/Library/Frameworks/Foundation.framework/Foundation")
            lib.objc_getClass.restype = ctypes.c_void_p
            lib.objc_getClass.argtypes = [ctypes.c_char_p]
            lib.sel_registerName.restype = ctypes.c_void_p
            lib.sel_registerName.argtypes = [ctypes.c_char_p]
            ptr = ctypes.c_void_p

            def msg(restype, *argtypes):
                return ctypes.CFUNCTYPE(restype, ptr, ptr, *argtypes)(
                    ("objc_msgSend", lib))

            sel = lib.sel_registerName
            pinfo = msg(ptr)(lib.objc_getClass(b"NSProcessInfo"),
                             sel(b"processInfo"))
            if not pinfo:
                raise RuntimeError("NSProcessInfo.processInfo returned nil")
            _objc = {
                "sel": sel,
                "pinfo": pinfo,
                "nsstring": lib.objc_getClass(b"NSString"),
                "string": msg(ptr, ctypes.c_char_p),
                "begin": msg(ptr, ctypes.c_uint64, ptr),
                "retain": msg(ptr),
                "end": msg(None, ptr),
                "release": msg(None),
            }
        except Exception as exc:
            log(f"full speed: unavailable, requests may run throttled ({exc})")
    return _objc or None


def begin_full_speed(reason):
    """Ask macOS not to throttle Fusion until end_full_speed(). Never raises.

    Returns the activity to pass back, or None when there is none to hold.
    """
    rt = _objc_runtime()
    if rt is None:
        return None
    try:
        sel = rt["sel"]
        text = rt["string"](rt["nsstring"], sel(b"stringWithUTF8String:"),
                            reason.encode("utf-8"))
        token = rt["begin"](rt["pinfo"],
                            sel(b"beginActivityWithOptions:reason:"),
                            FULL_SPEED_OPTIONS, text)
        if not token:
            return None
        # beginActivity hands back an autoreleased object; the main loop's pool
        # would free it before the request finished.
        rt["retain"](token, sel(b"retain"))
        return token
    except Exception as exc:
        log(f"full speed: beginActivity failed ({exc})")
        return None


def end_full_speed(token):
    """Release what begin_full_speed() returned. None is a no-op. Never raises."""
    if not token:
        return
    rt = _objc_runtime()
    if rt is None:
        return
    try:
        sel = rt["sel"]
        rt["end"](rt["pinfo"], sel(b"endActivity:"), token)
        rt["release"](token, sel(b"release"))
    except Exception as exc:
        log(f"full speed: endActivity failed ({exc})")


# ═══════════════════════════════════════════════════════════════════════════
# New-protocol Custom Event Handler
# ═══════════════════════════════════════════════════════════════════════════

class HandleRequestEventHandler(adsk.core.CustomEventHandler):
    def notify(self, args):
        global _pending_request

        with _pending_request_lock:
            request = _pending_request
            _pending_request = None

        if request is None:
            return

        write_ack(request.get("request_id", "?"), "started")

        # Held for the whole request — the script, the state export and the
        # render — and released in the `finally` below. See begin_full_speed.
        activity = begin_full_speed("Athena is running a request")
        try:
            design = adsk.fusion.Design.cast(app.activeProduct)
            if not design:
                write_response(
                    request.get("request_id", "?"), "failure",
                    error="No active Fusion design. Open or create a design first."
                )
                return

            req_type = request.get("type")
            if req_type == "execute_script":
                handle_execute_script(request, design)
            elif req_type == "get_state":
                handle_get_state(request, design)
            elif req_type == "revert":
                handle_revert(request, design)
            else:
                write_response(
                    request.get("request_id", "?"), "failure",
                    error=f"Unknown request type: {req_type!r}"
                )
        except Exception as exc:
            log(f"HandleRequestEventHandler error: {exc}\n{traceback.format_exc()}")
            try:
                write_response(
                    request.get("request_id", "?") if request else "?",
                    "failure",
                    error=f"Unhandled add-in error: {exc}"
                )
            except Exception:
                pass
        finally:
            end_full_speed(activity)


# ═══════════════════════════════════════════════════════════════════════════
# Legacy protocol (latest_actions.json) — kept for backward compat
# ═══════════════════════════════════════════════════════════════════════════

def write_legacy_result(status, error=None, failed_action_index=None,
                        failed_action=None, actions_executed=0, render_path=None):
    payload = {
        "status":              status,
        "success":             status == "success",
        "timestamp":           timestamp(),
        "actions_path":        ACTIONS_PATH,
        "actions_executed":    actions_executed,
        "render_path":         render_path,
        "error":               error,
        "failed_action_index": failed_action_index,
        "failed_action":       failed_action,
    }
    write_json_atomic(RESULT_PATH, RESULT_TMP_PATH, payload)


def load_legacy_actions():
    with open(ACTIONS_PATH, "r", encoding="utf-8") as fh:
        actions = json.load(fh)
    if not isinstance(actions, list):
        raise ValueError("latest_actions.json must contain a JSON array.")
    return actions


def execute_legacy_actions(actions):
    """Execute old-style flat action list via command_variables.COMMANDS."""
    spec = importlib.util.spec_from_file_location(
        "ai_cad_command_variables_live", COMMAND_VARIABLES_PATH
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load {COMMAND_VARIABLES_PATH}")

    cv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cv)
    COMMANDS = cv.COMMANDS
    log(f"legacy: loaded commands: {', '.join(sorted(COMMANDS))}")

    if hasattr(cv, "STATE"):
        cv.STATE["current_sketch"] = None
        cv.STATE["last_body"]      = None

    for index, action in enumerate(actions):
        try:
            if not isinstance(action, dict):
                raise ValueError("Action must be a JSON object.")
            cmd = action.get("command")
            if cmd not in COMMANDS:
                raise ValueError(f"Unknown command: {cmd}")
            COMMANDS[cmd](action)
        except Exception as exc:
            msg = f"Action {index} failed: {exc}"
            log(f"legacy: {msg}\n{traceback.format_exc()}")
            write_legacy_result("failure", error=msg,
                                failed_action_index=index, failed_action=action,
                                actions_executed=index)
            return False
    return True


class LegacyExecuteActionsHandler(adsk.core.CustomEventHandler):
    def notify(self, args):
        try:
            log(f"legacy: detected update to {ACTIONS_PATH}")
            actions = load_legacy_actions()
            if not execute_legacy_actions(actions):
                return
            render_path = RENDER_PATH if save_render() else None
            write_legacy_result("success", actions_executed=len(actions),
                                render_path=render_path)
            log(f"legacy: executed {len(actions)} actions")
        except Exception as exc:
            msg = str(exc)
            log(f"legacy execution failed: {msg}\n{traceback.format_exc()}")
            write_legacy_result("failure", error=msg)


# ═══════════════════════════════════════════════════════════════════════════
# Background watcher thread
# ═══════════════════════════════════════════════════════════════════════════

def watcher():
    """Poll both request files and fire the appropriate custom event."""
    global _last_seen_request_id, _last_actions_mtime, _pending_request

    # Initialise legacy mtime
    if os.path.exists(ACTIONS_PATH) and not os.path.exists(ACTIONS_TMP_PATH):
        try:
            _last_actions_mtime = os.stat(ACTIONS_PATH).st_mtime_ns
        except Exception:
            _last_actions_mtime = None

    while not stop_event.is_set():
        # ── New protocol: fusion_request.json ────────────────────────────
        if (os.path.exists(REQUEST_PATH)
                and not os.path.exists(REQUEST_TMP_PATH)):
            request = read_json_safe(REQUEST_PATH)
            if isinstance(request, dict):
                request_id = request.get("request_id")
                if (request_id
                        and request_id != _last_seen_request_id):
                    _last_seen_request_id = request_id
                    write_ack(request_id, "picked_up")
                    with _pending_request_lock:
                        _pending_request = request
                    try:
                        app.fireCustomEvent(EVENT_REQUEST, "{}")
                    except Exception as exc:
                        log(f"watcher: fireCustomEvent(request) failed: {exc}")

        # ── Legacy protocol: latest_actions.json ─────────────────────────
        if (os.path.exists(ACTIONS_PATH)
                and not os.path.exists(ACTIONS_TMP_PATH)):
            try:
                mtime_ns = os.stat(ACTIONS_PATH).st_mtime_ns
                if _last_actions_mtime is None:
                    _last_actions_mtime = mtime_ns
                elif mtime_ns != _last_actions_mtime:
                    _last_actions_mtime = mtime_ns
                    try:
                        app.fireCustomEvent(EVENT_ACTIONS, "{}")
                    except Exception as exc:
                        log(f"watcher: fireCustomEvent(actions) failed: {exc}")
            except Exception as exc:
                log(f"watcher: legacy stat error: {exc}")

        stop_event.wait(POLL_SECONDS)


# ═══════════════════════════════════════════════════════════════════════════
# Add-in lifecycle
# ═══════════════════════════════════════════════════════════════════════════

def run(context):
    global app, ui, stop_event, watcher_thread

    app = adsk.core.Application.get()
    ui  = app.userInterface

    # ── Register custom events ──────────────────────────────────────────
    for event_id in (EVENT_REQUEST, EVENT_ACTIONS):
        try:
            app.unregisterCustomEvent(event_id)
        except Exception:
            pass

    req_event = app.registerCustomEvent(EVENT_REQUEST)
    req_handler = HandleRequestEventHandler()
    req_event.add(req_handler)
    handlers.append(req_handler)

    act_event = app.registerCustomEvent(EVENT_ACTIONS)
    act_handler = LegacyExecuteActionsHandler()
    act_event.add(act_handler)
    handlers.append(act_handler)

    # ── Start background watcher ────────────────────────────────────────
    stop_event     = threading.Event()
    watcher_thread = threading.Thread(target=watcher, daemon=True)
    watcher_thread.start()

    # ── Write startup response so llm.py knows Fusion is ready ─────────
    write_response("startup", "ready",
                   stdout="ai_CAD Action Runner started.",
                   state={}, error=None, render_updated=False)

    # Legacy startup result (backward compat for test_fusion_watch.py)
    write_legacy_result("idle")

    log(f"started — watching {REQUEST_PATH} and {ACTIONS_PATH}")

    # Execute any pre-existing request file on startup
    if (os.path.exists(REQUEST_PATH)
            and not os.path.exists(REQUEST_TMP_PATH)):
        existing = read_json_safe(REQUEST_PATH)
        if isinstance(existing, dict) and existing.get("request_id"):
            global _last_seen_request_id, _pending_request
            _last_seen_request_id = existing["request_id"]
            _pending_request      = existing
            write_ack(existing["request_id"], "picked_up")
            try:
                app.fireCustomEvent(EVENT_REQUEST, "{}")
                log("startup: fired event for pre-existing request")
            except Exception:
                pass

    # Execute any pre-existing legacy actions on startup
    if (os.path.exists(ACTIONS_PATH)
            and not os.path.exists(ACTIONS_TMP_PATH)):
        log("startup: found existing latest_actions.json; executing")
        try:
            app.fireCustomEvent(EVENT_ACTIONS, "{}")
        except Exception:
            pass


def stop(context):
    global stop_event, watcher_thread

    if stop_event:
        stop_event.set()
    if watcher_thread:
        watcher_thread.join(timeout=2)

    for event_id in (EVENT_REQUEST, EVENT_ACTIONS):
        try:
            if app:
                app.unregisterCustomEvent(event_id)
        except Exception:
            pass

    handlers.clear()
    log("stopped")
