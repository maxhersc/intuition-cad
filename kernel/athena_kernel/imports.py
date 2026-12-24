"""Reading another CAD's file: a STEP from Fusion, Onshape, SolidWorks or any
other, or a mesh (STL, 3MF, OBJ), into exact BREP files a design can place.

This runs in the kernel at the HARNESS's request (`import_file`, `server.py`),
never inside a design program: the program's fence (`sandbox.py`) refuses every
file read, and `import_step(...)` in a program only receives what this wrote
(`program.py`, `_importing`), as `use(...)` receives another design's bodies.

`read(path, folder)` reads the file and writes ONE BREP per solid into
*folder*, and answers what it read:

  * `bodies`: each solid, named after the STEP's product (the name the part has
    in the CAD it came from) when the file states one, with its volume, exact
    size and face count; a solid OCCT reads as invalid is repaired with
    `Shape.fix` and kept only if the repair makes it valid (said: `repaired`);
    one inside out (negative volume) is turned the right way out (said);
  * `not_read`: what is NOT a body, in words, never an exception: an invalid
    solid the repair could not mend, a shell that is not closed or a loose face
    (a surface-only body: it has no volume, so nothing that weighs, slices or
    stresses it can be measured), and how many wires and points (sketches,
    axes) were passed over;
  * `units`: the length unit the STEP file states (`SI_UNIT(.MILLI.,.METRE.)`,
    `CONVERSION_BASED_UNIT('INCH', ...)`), read from its text. OCCT converts
    every length to millimetres on reading, so the bodies are in mm whatever
    the file says; the answer says what it said.

A MESH (STL, 3MF, OBJ) has no exact surface: each closed mesh of at most
`MESH_MAX_FACETS` triangles becomes a FACETED solid (one flat face per
triangle) and is marked `mesh`, because what can be measured on it is
limited: a cylinder is many flats, so `fit` and `coaxial` find no bore, a
fillet is no fillet, and a wall or a stress is read off the facets. A mesh that
is not closed, or larger than the cap, is not read, and says so. A mesh has no
units at all; it is read as millimetres, and the answer says so.
"""
from __future__ import annotations

import os
import re

import FreeCAD as App
import Part

from . import solid_props

STEP_EXT = (".step", ".stp")
MESH_EXT = (".stl", ".3mf", ".obj")
#: The most triangles a mesh may have to be made a faceted solid. Measured on
#: a cloud container (FreeCAD 1.1.3): 912 triangles in 0.4 s; the conversion
#: grows faster than the count, and every later check reads every facet.
MESH_MAX_FACETS = 20000
#: Volumes below this are no solid at all (mm3).
MIN_VOLUME = 1e-9

#: The objects an import makes that are not a part of the file's geometry.
_FRAME_TYPES = ("App::Origin", "App::Line", "App::Plane", "App::Point")

_UNIT_ENTITY = re.compile(rb"\(\s*([^;]*?LENGTH_UNIT\s*\(\s*\)[^;]*?)\)\s*;", re.S)
_CONVERSION = re.compile(rb"CONVERSION_BASED_UNIT\s*\(\s*'([^']*)'", re.S)
_SI = re.compile(rb"SI_UNIT\s*\(\s*([^,]*?)\s*,\s*\.METRE\.\s*\)", re.S)
_SI_PREFIX = {b"$": "", b".MILLI.": "milli", b".CENTI.": "centi", b".DECI.": "deci",
              b".MICRO.": "micro", b".KILO.": "kilo", b".NANO.": "nano"}


class ImportError_(Exception):
    """A file that cannot be read at all, in words."""


def length_unit(path):
    """The length unit(s) the STEP file states, as words ("millimetre",
    "INCH"), read from its text. [] when it states none that this can read."""
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return []
    found = []
    for m in _UNIT_ENTITY.finditer(data):
        body = m.group(1)
        conv = _CONVERSION.search(body)
        if conv:
            word = conv.group(1).decode("latin-1").strip() or "a named unit"
        else:
            si = _SI.search(body)
            if not si:
                continue
            word = _SI_PREFIX.get(si.group(1).strip(), si.group(1).decode("latin-1")) + "metre"
        if word not in found:
            found.append(word)
    return found


def _box(shape):
    try:
        box = shape.optimalBoundingBox()
    except Exception:
        box = shape.BoundBox
    return box


def _size(shape):
    box = _box(shape)
    return [round(box.XLength, 4), round(box.YLength, 4), round(box.ZLength, 4)]


def _shapes_of_step(path):
    """[(name or None, shape in the file's own coordinates)], one per leaf of
    the file's product tree. Names are the STEP's product names, read through
    FreeCAD's own importer into a scratch document that is closed after."""
    active = App.ActiveDocument
    scratch = App.newDocument("AthenaImport")
    try:
        import Import
        Import.insert(path, scratch.Name)
        out = []
        for obj in scratch.Objects:
            if obj.TypeId in _FRAME_TYPES or obj.TypeId == "App::Part":
                continue
            if not (obj.TypeId.startswith("Part::") or obj.TypeId == "App::Link"):
                continue
            try:
                shape = Part.getShape(obj, "", needSubElement=False, transform=False)
            except Exception:
                continue
            if shape.isNull():
                continue
            shape = shape.copy()
            shape.Placement = obj.getGlobalPlacement().multiply(shape.Placement)
            out.append((obj.Label, shape))
        return out
    finally:
        App.closeDocument(scratch.Name)
        if active is not None and active.Name in App.listDocuments():
            App.setActiveDocument(active.Name)


def _pieces(shape):
    """Every solid, shell, face and wire-or-point of *shape*, each once: the
    solids, then the shells not in a solid, then the faces in neither."""
    solids, shells, faces, other = [], [], [], 0
    stack = [shape]
    while stack:
        s = stack.pop()
        kind = s.ShapeType
        if kind in ("Compound", "CompSolid"):
            stack.extend(s.childShapes())
        elif kind == "Solid":
            solids.append(s)
        elif kind == "Shell":
            shells.append(s)
        elif kind == "Face":
            faces.append(s)
        else:
            other += 1
    return solids, shells, faces, other


def _solid_or_why(solid):
    """(solid, notes) made valid and the right way out, or (None, why)."""
    notes = []
    if not solid.isValid():
        mended = solid.copy()
        try:
            mended.fix(1e-7, 1e-7, 1e-7)
        except Exception:
            pass
        if not mended.isValid():
            return None, ("an INVALID solid (OCCT's check fails and Shape.fix did not "
                          "mend it), so nothing measured on it could be trusted")
        solid = mended
        notes.append("repaired: OCCT read it as invalid and Shape.fix made it valid")
    if any(not sh.isClosed() for sh in solid.Shells):
        return None, ("a solid whose shell is not closed, so it has no inside and no "
                      "volume to measure")
    if solid.Volume < 0:
        solid = solid.reversed()
        notes.append("it was inside out (a negative volume) and was turned the right "
                     "way out")
    if solid.Volume < MIN_VOLUME:
        return None, "a solid with no volume"
    return solid, notes


def _unique(name, taken):
    base = name or "body"
    out, n = base, 2
    while out in taken:
        out = f"{base}-{n}"
        n += 1
    taken.add(out)
    return out


def _mesh_solid(path):
    """The mesh at *path* as ONE faceted solid, or (None, why)."""
    import Mesh
    try:
        mesh = Mesh.Mesh(path)
    except Exception as exc:
        raise ImportError_(f"the mesh could not be read: {exc}") from None
    count = int(mesh.CountFacets)
    info = {"facets": count}
    if count == 0:
        return None, "the file holds no triangle", info
    if count > MESH_MAX_FACETS:
        return None, (f"it has {count:,} triangles, more than the {MESH_MAX_FACETS:,} "
                      f"this reads as a faceted solid (export it coarser, or export a "
                      f"STEP from the CAD it was made in)"), info
    if not mesh.isSolid():
        return None, ("the mesh is not closed (it has open edges), so it has no inside "
                      "and no volume"), info
    faces = Part.Shape()
    faces.makeShapeFromMesh(mesh.Topology, 0.05)
    try:
        solid = Part.Solid(Part.Shell(faces.Faces))
    except Exception as exc:
        return None, f"its triangles do not close into a solid ({exc})", info
    if solid.Volume < 0:
        solid = solid.reversed()
    if not solid.isValid() or solid.Volume < MIN_VOLUME:
        return None, "its triangles do not make a valid solid", info
    return solid, None, info


def read(path, folder):
    """Read *path* (STEP or mesh) and write one BREP per body into *folder*.
    Raises `ImportError_` only for a file that cannot be opened or read at
    all; anything inside it that is not a body is in `not_read`."""
    path = str(path)
    ext = os.path.splitext(path)[1].lower()
    if not os.path.isfile(path):
        raise ImportError_(f"there is no file at {path}")
    os.makedirs(folder, exist_ok=True)
    bodies, not_read, notes = [], [], []
    taken = set()
    stem = os.path.splitext(os.path.basename(path))[0]

    def keep(solid, name, product, extra):
        index = len(bodies)
        brep = os.path.join(folder, f"{index:03d}.brep")
        solid.exportBrep(brep)
        size = solid_props.of(solid)
        if size["off"] is not None:
            extra = {**extra, "notes": [*extra.get("notes", []), solid_props.note(size["off"])]}
        bodies.append({"name": _unique(name, taken), "product": product, "brep": brep,
                       "volume_mm3": round(size["volume"], 4), "size_mm": _size(solid),
                       "faces": len(solid.Faces), **extra})

    if ext in STEP_EXT:
        units = length_unit(path)
        try:
            leaves = _shapes_of_step(path)
        except Exception as exc:
            leaves = None
            notes.append(f"the product tree could not be read ({exc}); the shapes were "
                         f"read without their names")
        if not leaves:
            try:
                whole = Part.read(path)
            except Exception as exc:
                raise ImportError_(
                    f"the STEP file could not be read: {str(exc).strip() or type(exc).__name__}"
                ) from None
            leaves = [(None, whole)] if not whole.isNull() else []
        if not leaves:
            raise ImportError_("the STEP file holds no shape")
        wires = 0
        for product, shape in leaves:
            solids, shells, faces, other = _pieces(shape)
            wires += other
            label = product or stem
            for i, solid in enumerate(solids):
                name = label if len(solids) == 1 else f"{label}.{i + 1}"
                good, why = _solid_or_why(solid)
                if good is None:
                    not_read.append({"name": name, "what": "solid", "why": why})
                    continue
                keep(good, name, product, {"notes": why} if why else {})
            for i, shell in enumerate(shells):
                name = label if len(shells) == 1 and not solids else f"{label}.shell{i + 1}"
                if shell.isClosed():
                    try:
                        good, why = _solid_or_why(Part.Solid(shell))
                    except Exception as exc:
                        good, why = None, f"a closed shell that would not make a solid ({exc})"
                    if good is not None:
                        keep(good, name, product,
                             {"notes": ["a closed shell (no solid in the file), read as "
                                        "the solid it encloses"] + list(why or [])})
                        continue
                    not_read.append({"name": name, "what": "shell", "why": why})
                    continue
                area = sum(f.Area for f in shell.Faces)
                not_read.append({"name": name, "what": "surface",
                                 "why": (f"SURFACE ONLY: an open shell of {len(shell.Faces)} "
                                         f"face(s), {area:.1f} mm2, with no inside, so it has "
                                         f"no volume, mass, wall or stress to measure")})
            if faces:
                area = sum(f.Area for f in faces)
                not_read.append({"name": label, "what": "surface",
                                 "why": (f"SURFACE ONLY: {len(faces)} loose face(s), "
                                         f"{area:.1f} mm2, in no shell or solid")})
        if wires:
            notes.append(f"{wires} wire(s), edge(s) or point(s) (sketches, axes) were "
                         f"passed over: they are no body")
        if not units:
            notes.append("the file states no length unit this could read; OCCT read it "
                         "in its default, millimetres")
        return {"format": "step", "units": units, "units_read_as": "millimetre",
                "bodies": bodies, "not_read": not_read, "notes": notes}

    if ext in MESH_EXT:
        solid, why, info = _mesh_solid(path)
        if solid is None:
            not_read.append({"name": stem, "what": "mesh", "why": why})
        else:
            keep(solid, stem, None, {"mesh": True, "facets": info["facets"]})
        notes.append("a mesh states no unit: it was read as millimetres")
        return {"format": "mesh", "units": [], "units_read_as": "millimetre",
                "bodies": bodies, "not_read": not_read, "notes": notes, **info}

    raise ImportError_(f"{os.path.basename(path)} is not a file this reads: a STEP "
                       f"({', '.join(STEP_EXT)}) or a mesh ({', '.join(MESH_EXT)})")
