"""The document: named bodies, parts, parameters and the operation log.

One FreeCAD document holds one Intuition CAD design. Everything Intuition CAD itself needs
to remember about it (parameters, the log, joints) is one JSON string on a
single hidden object, so a transaction rolls it back together with the
geometry and it is saved in the same file.

Every lookup is BY NAME and names are unique across the whole document, loose
or filed. A second body under a taken name is refused here rather than quietly
renamed: Fusion's silent `MugBody (1)` is how one logged run shelled the
previous run's body.
"""
import hashlib
import json
import math
import os
import re
import tempfile
from collections import OrderedDict

import FreeCAD as App
import Part

META = "AthenaMeta"
KIND = "AthenaKind"

class KernelError(ValueError):
    """A refusal written for whoever sent the request."""

    fault_kind = "validation"      # the usage counts' bucket (faults.py)


# ── documents ───────────────────────────────────────────────────────────────
#
# The kernel is one FreeCAD process and FreeCAD holds several documents, so a
# design is one document and a request names the design it is for (the front
# end's session id). The MOST RECENTLY USED `MAX_OPEN` stay open, each with its
# own history; the least recently used is saved into the store folder and
# closed when another is needed, and reopens, geometry intact, the next time it
# is named. A request that names no design acts on whatever is active, as it
# always did.

#: How many designs stay open. The client sets it (ATHENA_KERNEL_MAX_OPEN) so
#: the figure it plans crash recovery around is the one the kernel keeps.
MAX_OPEN = max(1, int(os.environ.get("ATHENA_KERNEL_MAX_OPEN") or 4))

_OPEN = OrderedDict()    # design id -> document name, least recently used first
_SAVED = OrderedDict()   # design id -> {"path": file, "history": snapshots}


def safe_name(design):
    """A file-name stem for a design id: readable, and never shared by two."""
    design = str(design)
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", design)[:48] or "design"
    return f"{stem}-{hashlib.sha1(design.encode('utf-8')).hexdigest()[:8]}"


def store_dir():
    """Where a design that is closed to make room is kept."""
    path = os.environ.get("ATHENA_KERNEL_STORE") or os.path.join(
        tempfile.gettempdir(), f"athena-designs-{os.getpid()}")
    os.makedirs(path, exist_ok=True)
    return path


def autosave_path(design=None):
    """Where the design is saved after every script that succeeded, or None."""
    base = os.environ.get("ATHENA_KERNEL_AUTOSAVE")
    if not base:
        return None
    if design is None:
        return base
    stem, ext = os.path.splitext(base)
    return f"{stem}-{safe_name(design)}{ext}"


def new_document(label="Athena"):
    """A fresh, empty design, made the active one."""
    doc = App.newDocument("Athena")
    doc.Label = label
    doc.UndoMode = 1
    holder = doc.addObject("App::FeaturePython", META)
    holder.addProperty("App::PropertyString", "Data", "Athena", "")
    holder.Data = json.dumps(_empty_meta())
    doc.recompute()
    doc.clearUndos()
    App.setActiveDocument(doc.Name)
    _HISTORY[doc.Name] = [snapshot(doc)]
    return doc


def _live(design):
    """The open document registered for *design*, or None (forgetting it when
    something outside this module closed it)."""
    name = _OPEN.get(design)
    if name is None:
        return None
    found = App.listDocuments().get(name)
    if found is None:
        del _OPEN[design]
    return found


def _close(design):
    """Close *design*'s document and forget its history and any saved copy."""
    found = _live(design)
    if found is not None:
        _OPEN.pop(design, None)
        _HISTORY.pop(found.Name, None)
        App.closeDocument(found.Name)
    saved = _SAVED.pop(design, None)
    if saved is not None:
        try:
            os.remove(saved["path"])
        except OSError:
            pass


def _evict(design):
    """Save *design* into the store and close its document. A design that
    cannot be saved stays open: losing one is worse than holding a fifth."""
    found = _live(design)
    path = os.path.join(store_dir(), safe_name(design) + ".FCStd")
    try:
        found.saveCopy(path)
    except Exception as exc:
        raise KernelError(
            f"could not save the least recently used design to make room "
            f"({exc}); it was left open") from exc
    _SAVED[design] = {"path": path, "label": found.Label,
                      "history": _HISTORY.pop(found.Name, None)}
    del _OPEN[design]
    App.closeDocument(found.Name)


def _make_room(keep):
    while len(_OPEN) >= MAX_OPEN:
        victim = next((d for d in _OPEN if d != keep), None)
        if victim is None:
            return
        _evict(victim)


def _register(design, document):
    _OPEN[design] = document.Name
    _OPEN.move_to_end(design)
    App.setActiveDocument(document.Name)
    return document


def _open_file(path):
    opened = App.openDocument(path)
    opened.UndoMode = 1
    if opened.getObject(META) is None:
        App.closeDocument(opened.Name)
        raise KernelError(f"{path} is not an Intuition CAD design")
    return opened


def activate(design, create=True):
    """Make *design*'s document the active one, and the most recently used.

    A design that was closed to make room is reopened from the store. A design
    the kernel has never held gets a fresh document when *create* is true, and
    is refused otherwise.
    """
    found = _live(design)
    if found is None and design in _SAVED:
        _make_room(design)
        saved = _SAVED.pop(design)
        found = _open_file(saved["path"])
        found.Label = saved["label"]      # opening labels it by its file name
        _HISTORY[found.Name] = saved["history"] or [snapshot(found)]
    if found is None:
        if not create:
            raise KernelError(f"the kernel holds no design called {design!r}")
        _make_room(design)
        found = new_document()
    return _register(design, found)


def new_design(design, label="Athena"):
    """A fresh, empty document for *design*, replacing whatever it held."""
    _close(design)
    _make_room(design)
    return _register(design, new_document(label))


def open_design(design, path):
    """*path* opened as *design*'s document, replacing whatever it held."""
    _close(design)
    _make_room(design)
    opened = _open_file(path)
    history(opened)
    return _register(design, opened)


def close_design(design):
    """Close *design* for good. False when the kernel held no such design."""
    held = _live(design) is not None or design in _SAVED
    _close(design)
    return held


def designs():
    """What is open (least recently used first) and what is saved in the store."""
    return {"open": [d for d in list(_OPEN) if _live(d) is not None],
            "saved": list(_SAVED), "max_open": MAX_OPEN,
            "documents": len(App.listDocuments())}


def active_design():
    """The design id whose document is active, or None."""
    current = App.ActiveDocument
    for design, name in _OPEN.items():
        if current is not None and name == current.Name:
            return design
    return None


def doc():
    """The active design, created on first use."""
    current = App.ActiveDocument
    if current is None or current.getObject(META) is None:
        current = new_document()
    return current


def _empty_meta():
    return {"params": {}, "timeline": [], "joints": [], "links": [],
            "counters": {}, "grounded": []}


def meta(document=None):
    document = document or doc()
    holder = document.getObject(META)
    try:
        data = json.loads(holder.Data)
    except Exception:
        data = {}
    base = _empty_meta()
    base.update(data if isinstance(data, dict) else {})
    return base


def set_meta(data, document=None):
    document = document or doc()
    document.getObject(META).Data = json.dumps(data)


# ── the operation log ───────────────────────────────────────────────────────

def log(entity_type, base=None, **data):
    """Record one operation. Returns the entry's name, e.g. `Fillet2`.

    The log is what the state reports as `timeline`: its length is how the
    harness tells a script that built something from one that did not, and
    its entity types are how the checks know a fillet or a shell has run.
    """
    m = meta()
    base = base or entity_type.replace("Feature", "")
    n = m["counters"].get(base, 0) + 1
    m["counters"][base] = n
    entry = {"name": f"{base}{n}", "entity_type": entity_type}
    entry.update(data)
    m["timeline"].append(entry)
    set_meta(m)
    return entry["name"]


def timeline():
    return list(meta()["timeline"])


# ── bodies ──────────────────────────────────────────────────────────────────

def _is_body(obj):
    return getattr(obj, KIND, None) == "body"


def _is_part(obj):
    return getattr(obj, KIND, None) == "part"


def bodies(document=None):
    """Every body object, loose or filed, in creation order."""
    document = document or doc()
    return [o for o in document.Objects if _is_body(o)]


def parts(document=None):
    document = document or doc()
    return [o for o in document.Objects if _is_part(o)]


def body_names():
    return [o.Label for o in bodies()]


def param(name):
    """A parameter's value, in mm (or its plain number when it has no unit).

    There is one unit here, so there is nothing to convert: the number that
    was set is the number that comes back.
    """
    params = meta()["params"]
    if name not in params:
        raise KernelError(
            f"no parameter named {name!r}. The parameters are "
            f"{sorted(params) if params else 'none yet'}")
    return float(params[name]["value_mm"])


def find_body(name):
    for obj in bodies():
        if obj.Label == name:
            return obj
    return None


def part_of(obj):
    """The part a body is filed in, or None when it is loose."""
    try:
        parent = obj.getParentGeoFeatureGroup()
    except Exception:
        parent = None
    return parent if parent is not None and _is_part(parent) else None


def get_body(name):
    """The body called *name*, or a refusal that says what does exist."""
    obj = find_body(name)
    if obj is None:
        have = body_names()
        raise KernelError(
            f"no body named {name!r}. The design holds "
            f"{have if have else 'no bodies yet'}.")
    return obj


def shape_of(obj_or_name):
    """A body's solid in WORLD coordinates (a copy, safe to operate on)."""
    obj = get_body(obj_or_name) if isinstance(obj_or_name, str) else obj_or_name
    shape = obj.Shape.copy()
    try:
        shape.Placement = obj.getGlobalPlacement()
    except Exception:
        pass
    return shape


def _to_local(obj, world_shape):
    """*world_shape* expressed in the frame of the part *obj* is filed in."""
    parent = part_of(obj)
    local = world_shape.copy()
    if parent is not None:
        try:
            outer = parent.getGlobalPlacement()
            local.Placement = outer.inverse().multiply(local.Placement)
        except Exception:
            pass
    return local


def add_body(name, shape):
    """A new body called *name*. Refused when the name is taken."""
    if not isinstance(name, str) or not name.strip():
        raise KernelError("a body needs a name")
    if find_body(name) is not None:
        raise KernelError(
            f"a body named {name!r} already exists. Names are unique: pick "
            f"another name, or change the existing body instead of building "
            f"a second one beside it. The design holds {body_names()}.")
    obj = doc().addObject("Part::Feature", "Body")
    obj.addProperty("App::PropertyString", KIND, "Athena", "")
    setattr(obj, KIND, "body")
    obj.Label = name
    obj.Shape = shape
    if obj.Label != name:
        got = obj.Label
        doc().removeObject(obj.Name)
        raise KernelError(
            f"the body was labelled {got!r}, not {name!r}: that name is "
            f"already used by something else in the document")
    track_faces(obj)
    return obj


def set_shape(obj_or_name, world_shape):
    """Replace a body's solid, given in WORLD coordinates."""
    obj = get_body(obj_or_name) if isinstance(obj_or_name, str) else obj_or_name
    obj.Shape = _to_local(obj, world_shape)
    track_faces(obj)
    return obj


# ── which operation made a face ─────────────────────────────────────────────
#
# Direct modelling keeps no feature tree, so a face has no history of its own:
# after a boolean the kernel hands back a solid and nothing says which faces
# are new. `made_by` in a selector (pick.py) needs that, so each body carries
# one record per face, `[surface, area, cx, cy, cz, step]`, in its own frame.
# On every change of shape a face that matches a record of the shape before it
# (same surface kind, same area, same centre) keeps its step; any other face
# is new or reshaped and gets the step of the operation running now. So a step
# means "the last operation that made or changed this face": the top of a
# plate that a pocket was cut into belongs to the pocket, not to the plate.
#
# `step` is the 1-based position in the operation log of the entry the running
# operation writes next (`len(timeline) + 1`); every operation changes the
# shape and then logs once, so the two agree. An operation that logs nothing is
# credited to the next one that does.

#: Above this many faces nothing is recorded (a perforated surface has
#: thousands) and `made_by` says so rather than answering from a stale record.
MAX_TRACKED_FACES = 1500

#: Two faces are the same face when their centres are within this many mm and
#: their areas within 1e-5 of each other, relative.
_SAME_MM = 2e-4


def _face_record(face):
    c = face.CenterOfMass
    return [type(face.Surface).__name__, face.Area, c.x, c.y, c.z]


def _cell(x, y, z):
    s = 5e-2
    return (math.floor(x / s), math.floor(y / s), math.floor(z / s))


def track_faces(obj):
    """Record, for each face of *obj*, the step that made it. Never raises:
    a body whose faces cannot be read is simply untracked."""
    try:
        shape = obj.Shape
        faces = shape.Faces
        if len(faces) > MAX_TRACKED_FACES:
            stamp(obj, "faces", None)
            return
        step = len(meta()["timeline"]) + 1
        old = stamp_of(obj, "faces") or []
        grid = {}
        for entry in old:
            grid.setdefault(_cell(entry[2], entry[3], entry[4]), []).append(entry)
        out = []
        for face in faces:
            rec = _face_record(face)
            found = None
            cx, cy, cz = _cell(rec[2], rec[3], rec[4])
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for dz in (-1, 0, 1):
                        for entry in grid.get((cx + dx, cy + dy, cz + dz), ()):
                            if (entry[0] == rec[0]
                                    and abs(entry[1] - rec[1])
                                    <= 1e-5 * max(1.0, rec[1])
                                    and abs(entry[2] - rec[2]) <= _SAME_MM
                                    and abs(entry[3] - rec[3]) <= _SAME_MM
                                    and abs(entry[4] - rec[4]) <= _SAME_MM):
                                found = entry
                                break
                        if found:
                            break
                    if found:
                        break
                if found:
                    break
            out.append(rec + [found[5] if found else step])
        stamp(obj, "faces", out)
    except Exception:
        try:
            stamp(obj, "faces", None)
        except Exception:
            pass


def face_steps(obj):
    """The step that made each face of *obj*, by face index, or None when the
    record is missing or no longer describes the body's shape."""
    record = stamp_of(obj, "faces")
    if not record:
        return None
    faces = obj.Shape.Faces
    if len(record) != len(faces):
        return None
    steps = []
    for face, entry in zip(faces, record):
        rec = _face_record(face)
        if (entry[0] != rec[0] or abs(entry[1] - rec[1]) > 1e-5 * max(1.0, rec[1])
                or abs(entry[2] - rec[2]) > _SAME_MM
                or abs(entry[3] - rec[3]) > _SAME_MM
                or abs(entry[4] - rec[4]) > _SAME_MM):
            return None
        steps.append(entry[5])
    return steps


def remove_body(obj_or_name):
    obj = get_body(obj_or_name) if isinstance(obj_or_name, str) else obj_or_name
    doc().removeObject(obj.Name)


def rename_body(obj_or_name, new_name):
    obj = get_body(obj_or_name) if isinstance(obj_or_name, str) else obj_or_name
    if new_name == obj.Label:
        return obj
    if find_body(new_name) is not None:
        raise KernelError(
            f"cannot name the result {new_name!r}: another body already has "
            f"that name ({body_names()})")
    obj.Label = new_name
    if obj.Label != new_name:
        raise KernelError(
            f"the result was renamed to {obj.Label!r}, not {new_name!r}")
    return obj


# ── attributes on a body (gear stamps and the like) ─────────────────────────

def stamp(obj, key, value):
    prop = "Athena_" + key
    if prop not in obj.PropertiesList:
        obj.addProperty("App::PropertyString", prop, "Athena", "")
    setattr(obj, prop, json.dumps(value))


def stamp_of(obj, key, default=None):
    try:
        return json.loads(getattr(obj, "Athena_" + key))
    except Exception:
        return default


# ── exact size ──────────────────────────────────────────────────────────────

def bbox(shape):
    """The EXACT bounding box.

    `Shape.BoundBox` is loose on curved faces: measured on FreeCAD 1.1.4, a
    120 mm vase read 149 after shelling and a filleted Ø85 mug read 91.9.
    Every size in this kernel is read through here.
    """
    try:
        return shape.optimalBoundingBox(False, False)
    except Exception:
        return shape.BoundBox


def is_planar(face):
    try:
        return isinstance(face.Surface, Part.Plane)
    except Exception:
        return False


#: A body with this many flat faces, nearly all of its faces, is FACETED: a mesh read
#: as a solid, or a topology result (one flat per triangle).
FACETED_FACES = 600


def is_faceted(shape):
    faces = shape.Faces
    if len(faces) < FACETED_FACES:
        return False
    return sum(1 for f in faces if is_planar(f)) >= 0.9 * len(faces)


def outward(face):
    """The face's outward normal at its middle, as (x, y, z)."""
    u0, u1, v0, v1 = face.ParameterRange
    n = face.normalAt((u0 + u1) / 2.0, (v0 + v1) / 2.0)
    return (n.x, n.y, n.z)


def genus(shape):
    """Holes THROUGH the solid, or None when the counts do not add up.

    Euler-Poincare: V - E + F - (L - F) = 2(S - G). Degenerate edges (a
    cone's apex) are not edges for this count; with one included a cone comes
    out at half a hole.
    """
    try:
        v = len(shape.Vertexes)
        e = len([x for x in shape.Edges if not x.Degenerated])
        f = len(shape.Faces)
        loops = sum(len(x.Wires) for x in shape.Faces)
        s = len(shape.Shells) or 1
        doubled = 2 * s - (v - e + 2 * f - loops)
        if doubled % 2 or doubled < 0:
            return None
        return doubled // 2
    except Exception:
        return None


# ── what changed ────────────────────────────────────────────────────────────

def fingerprint():
    """A cheap summary of the design, compared before and after a script."""
    out = {}
    for obj in bodies():
        try:
            s = obj.Shape
            parent = part_of(obj)
            out["body:" + obj.Label] = (
                round(s.Volume, 3), round(s.Area, 3), len(s.Faces),
                parent.Label if parent else None,
                tuple(round(c, 4) for c in obj.getGlobalPlacement().Base),
                tuple(round(c, 5) for c in obj.getGlobalPlacement().Rotation.Q),
                tuple(sorted(p for p in obj.PropertiesList
                             if p.startswith("Athena_"))),
                str(getattr(obj, "Athena_material", "")))
        except Exception:
            out["body:" + obj.Label] = None
    for part in parts():
        out["part:" + part.Label] = tuple(
            round(c, 4) for c in part.Placement.Base)
    m = meta()
    out["params"] = json.dumps(m["params"], sort_keys=True)
    out["joints"] = json.dumps(m["joints"], sort_keys=True)
    out["links"] = json.dumps(m["links"], sort_keys=True)
    out["grounded"] = json.dumps(sorted(m["grounded"]))
    return out


# ── history: taking a design back to an earlier step ────────────────────────
#
# FreeCAD's own undo keeps 20 steps and offers no way to raise that (measured:
# 40 transactions leave an UndoCount of 20). A build runs several times that
# many scripts and a revert has to reach the start of it, so the kernel keeps
# its own snapshot after every script that succeeded. A solid is shared, not
# copied, between snapshots that hold the same one, so this is cheap.

_HISTORY = {}


def snapshot(document=None):
    document = document or doc()
    return {
        "meta": document.getObject(META).Data,
        "parts": [(p.Label, p.Placement) for p in parts(document)],
        "bodies": [
            (o.Label, o.Shape.copy(),
             part_of(o).Label if part_of(o) is not None else None,
             {name: getattr(o, name) for name in o.PropertiesList
              if name.startswith("Athena_")})
            for o in bodies(document)],
    }


def restore(snap, document=None):
    """Make the document hold exactly what *snap* recorded."""
    document = document or doc()
    for obj in bodies(document) + parts(document):
        document.removeObject(obj.Name)
    made = {}
    for label, placement in snap["parts"]:
        part = document.addObject("App::Part", "Part")
        part.addProperty("App::PropertyString", KIND, "Athena", "")
        setattr(part, KIND, "part")
        part.Label = label
        part.Placement = placement
        made[label] = part
    for label, shape, parent, extra in snap["bodies"]:
        obj = document.addObject("Part::Feature", "Body")
        obj.addProperty("App::PropertyString", KIND, "Athena", "")
        setattr(obj, KIND, "body")
        obj.Label = label
        obj.Shape = shape
        for name, value in extra.items():
            obj.addProperty("App::PropertyString", name, "Athena", "")
            setattr(obj, name, value)
        if parent in made:
            made[parent].addObject(obj)
    document.getObject(META).Data = snap["meta"]
    document.recompute()


def history(document=None):
    document = document or doc()
    return _HISTORY.setdefault(document.Name, [snapshot(document)])


def remember(document=None):
    """Record the design as it stands now, after a script that succeeded."""
    history(document).append(snapshot(document))


def revert_to(marker, keep_params, document=None):
    """Go back to the latest recorded step with at most *marker* log entries
    and no parameter outside *keep_params*. Returns how many steps were
    dropped, or None when no recorded step is that early."""
    document = document or doc()
    steps = history(document)
    for index in range(len(steps) - 1, -1, -1):
        data = json.loads(steps[index]["meta"])
        if (len(data.get("timeline", [])) <= marker
                and not (set(data.get("params", {})) - set(keep_params))):
            dropped = len(steps) - 1 - index
            if dropped:
                restore(steps[index], document)
                del steps[index + 1:]
            return dropped
    return None
