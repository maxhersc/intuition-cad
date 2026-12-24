"""A whole design as one FreeCAD `Part` program: the product's `program` tool.

`run(code)` replaces the design: it removes every body, part and joint, runs
the program, and keeps what it filed. It runs inside the kernel's script
transaction (the harness calls it as `program_run(code)`), so a program that
raises (a failed `assert`, a fillet that does not fit, a typo) leaves the
previous design exactly as it was.

The program sees FreeCAD's own API (`App`, `Part`, `V`, `math`), the calls
that put a shape in the design (`add_body`, `set_body`, `body`,
`remove_body`), named frames, parts and joints from `plus.py` (`frame`,
`direction`, `make_part`, `joint(name, moving=, fixed=, ...)`), its read-only
measurements (`bbox`, `volume`, `overlap`, `clearance`, `diametral`,
`farthest`, `angle_from`, `wall`, `sweep`), and the details of `finish.py`.
It is fenced exactly like an agent's script (`sandbox.py`).

The numbers a person might change are stated in a top-level `P = {...}`; each
is recorded as a design parameter, so the state lists it and the parametric
fast path can change it (`program_recipe.py` rewrites `P`, the program runs
again). Research behind it: `benchmark/research/REPORT.md`, 2026-11-26.
"""
from __future__ import annotations

import ast
import json
import linecache
import math
import os
import types

import FreeCAD as App
import Part

from . import finish, geom, kinds, manufacture, model, opcache, parts, plus, sandbox


class ProgramError(model.KernelError):
    pass


#: Kernel calls that make a feature the design checks read by name (a fillet
#: has to read as a fillet whoever made it), as `server._CALL_KINDS` reads a
#: script's.
_KINDS = (("makeFillet", "FilletFeature"), ("round_edges", "FilletFeature"),
          ("makeChamfer", "ChamferFeature"), ("chamfer_edges", "ChamferFeature"),
          ("makeThickness", "ShellFeature"), ("revolve", "RevolveFeature"),
          ("extrude", "ExtrudeFeature"), ("makeLoft", "LoftFeature"),
          (".fuse", "JoinFeature"), (".cut", "CutFeature"), ("hole(", "CutFeature"),
          ("counterbore(", "CutFeature"))

_PLUS = ("frame", "get_frame", "direction", "make_part", "joint", "mount", "link", "bbox", "volume",
         "overlap", "clearance", "diametral", "farthest", "angle_from", "wall", "sweep",
         "strap_passes")


def namespace():
    """The names a program may use (before the fence wraps them)."""
    names = {"App": App, "Part": Part, "V": App.Vector, "math": math, "pi": math.pi,
             "add_body": model.add_body, "set_body": model.set_shape,
             "body": model.shape_of, "remove_body": model.remove_body}
    names.update({k: plus.API[k] for k in _PLUS if k in plus.API})
    names.update(finish.API)
    from . import looks
    names.update(looks.API)
    # The catalog's operations (gears, gear trains, hinges, threads, shells,
    # patterns, text, materials: everything the pipeline's builder had), each
    # acting on bodies by name, as `ops.<id>(...)` (2026-11-29).
    from . import ops
    names["ops"] = ops
    from . import topology
    names["topology"] = topology.topology
    from . import sketch
    names.update(sketch.API)
    # sections, wings and propeller blades as exact solids that keep their stations
    from . import lifting_build
    names.update(lifting_build.API)
    return names


class LibraryPart:
    """A real part from the parts library, built from its sourced numbers.

    `shape` is the solid in the part's own frame; `interfaces` maps each named
    interface (a shaft, a seat, a hole) to `origin` and `axis` in that frame;
    `at(origin, x, z)` is the solid moved so its frame's origin is at `origin`
    and its x and z axes point along `x` and `z`; `point(name, ...)` and
    `axis(name, ...)` give an interface after the same move."""

    def __init__(self, spec, made=None):
        self.id = spec.get("id")
        self.name = spec.get("name")
        self.category = spec.get("category")
        self._made = made if made is not None else {}
        self.shape = parts.build(spec)
        self._spec = spec
        self._made[id(self.shape)] = (self.shape, self.id, self.category, spec)
        self.interfaces = {i["name"]: types.SimpleNamespace(
            origin=App.Vector(*i["origin"]), axis=App.Vector(*i["axis"]),
            kind=i.get("kind"), dia=i.get("dia")) for i in spec.get("interfaces") or []}

    def _placement(self, origin, x, z):
        f = plus.Frame(f"{self.id}", tuple(origin), x, z)
        return f.placement()

    def at(self, origin=(0, 0, 0), x="+X", z="+Z"):
        moved = self.shape.copy()
        moved.Placement = self._placement(origin, x, z)
        self._made[id(moved)] = (moved, self.id, self.category, self._spec)
        return moved

    def point(self, name, origin=(0, 0, 0), x="+X", z="+Z"):
        return self._placement(origin, x, z).multVec(self._iface(name).origin)

    def axis(self, name, origin=(0, 0, 0), x="+X", z="+Z"):
        return self._placement(origin, x, z).Rotation.multVec(self._iface(name).axis)

    def _iface(self, name):
        if name not in self.interfaces:
            raise ProgramError(f"{self.id} has no interface {name!r}; it has "
                               f"{', '.join(self.interfaces) or 'none'}")
        return self.interfaces[name]

    def __repr__(self):
        return f"LibraryPart({self.id!r}, interfaces {sorted(self.interfaces)})"


def _first_use(guessed, claimed, k, part_id, length_mm, needed):
    """A part the harness GUESSED (`program_recipe._guess_specs`) is used only
    when the program's first use of its key asks for exactly the length
    guessed; otherwise the program asks for what it wants, as it did before
    any guess, so a guess never changes what is built."""
    if guessed and k in guessed and k not in claimed:
        if guessed[k] != length_mm:
            raise ProgramError(needed + json.dumps([part_id, length_mm]))
        claimed.add(k)


def _library(specs, made, guessed=None, claimed=None):
    claimed = set() if claimed is None else claimed

    def library_part(part_id, length_mm=None):
        if not isinstance(part_id, str):
            raise ProgramError(f"library_part() takes the part's id as a string, "
                               f"not {part_id!r}")
        if length_mm is not None:
            try:
                length_mm = float(length_mm)
            except (TypeError, ValueError):
                raise ProgramError(f"library_part({part_id!r}, length_mm=) is a number, "
                                   f"not {length_mm!r}") from None
        k = _key(part_id, length_mm)
        _first_use(guessed, claimed, k, part_id, length_mm, "library part needed: ")
        if k not in specs:
            # The harness resolves it and runs the program again
            # (`program_recipe.run`): the kernel holds no library.
            raise ProgramError("library part needed: "
                               + json.dumps([part_id, length_mm]))
        if specs[k].get("unresolved"):
            raise ProgramError(specs[k]["unresolved"])
        return LibraryPart(specs[k], made)
    return library_part


#: What a program's `add_body(library=)` of a part it was not given raises: the
#: harness resolves it (a part the library cannot give is KEPT and said, never
#: a refusal, unlike `library_part`) and runs the program again.
STANDIN_NEEDED = "library stand-in needed: "


def _key(part_id, length_mm=None):
    """The key the harness files a resolved library part under
    (`program_recipe.key`)."""
    return part_id if length_mm is None else f"{part_id}@{length_mm:g}"


def _stamping_add(made, specs=None, guessed=None, claimed=None):
    """`add_body(name, shape, kind=, library=, length_mm=, mass_g=, mass_source=,
    process=)`.

    A body is remembered as a library part when its shape is one
    `LibraryPart.shape` or `.at()` handed out, unchanged: `held` takes a library
    fastener as held by its thread, and the body takes the entry's KIND
    (PART_KINDS.md). A shape fused, cut or copied is the program's own and is
    not stamped as the library part.

    The rest says what the body IS, and none of it is required:

      kind         made (the default), bought, hardware, stock or reference;
      library      the library part this body is, or stands in for: its kind
                   is the entry's unless `kind` says otherwise, and the body's
                   size is read against the entry's (`shape_drift`);
      length_mm    the length of a library part that has one;
      mass_g,      the maker's mass of a bought body, and where it came from
      mass_source  (`"datasheet: SG90 page"`; a mass with no source is kept
                   and flagged as a guess);
      process      how a made body is made: printed, machined, cast or molded
                   (`simulate("make")` measures what that process needs).

    A kind that is not one is a mistake and is said; a library part that is
    not in the library, or whose size cannot be read, is KEPT and said: the
    body is stamped, with no reference to drift from."""
    specs = specs or {}
    claimed = set() if claimed is None else claimed

    def add_body(name, shape, kind=None, library=None, length_mm=None,
                 mass_g=None, mass_source=None, process=None, colour=None, finish=None,
                 color=None):
        try:
            stated = None if kind is None else kinds.check(kind)
            made_by = manufacture.check_process(process, "add_body(process=)")
        except ValueError as exc:
            raise ProgramError(str(exc)) from None
        ref_id = None
        if library is not None:
            if not isinstance(library, str) or not library.strip():
                raise ProgramError("add_body(library=) is a library part's id, as a "
                                   f"string, not {library!r}")
            ref_id = library.strip()
        if length_mm is not None:
            try:
                length_mm = float(length_mm)
            except (TypeError, ValueError):
                raise ProgramError(f"add_body(length_mm=) is a number, not {length_mm!r}") from None
        spec = None
        if ref_id is not None:
            _first_use(guessed, claimed, _key(ref_id, length_mm), ref_id, length_mm,
                       STANDIN_NEEDED)
            spec = specs.get(_key(ref_id, length_mm))
            if spec is None:
                # the harness resolves it and runs again, as for `library_part`
                raise ProgramError(STANDIN_NEEDED + json.dumps([ref_id, length_mm]))
        obj = model.add_body(name, shape)
        _note_invalid(name, shape)
        if made_by is not None:
            model.stamp(obj, "process", made_by)
        if colour is not None or color is not None or finish is not None:
            from . import looks
            looks.set_look(obj, colour if colour is not None else color, finish)
        seen = made.get(id(shape))
        if seen is not None and seen[0] is shape:
            parts.stamp_library(obj, seen[3])
        if stated is None and ref_id is None and mass_g is None:
            return obj
        have = kinds.record_of(obj)
        try:
            if ref_id is not None and spec is not None and not spec.get("unresolved"):
                kinds.set_kind(
                    obj, stated or spec.get("kind") or kinds.for_category(spec.get("category")),
                    stands_for=ref_id, revision=spec.get("revision"),
                    ref=parts.reference_of(spec),
                    mass_g=mass_g if mass_g is not None else (spec.get("mass") or {}).get("g"),
                    mass_source=(mass_source if mass_g is not None
                                 else (spec.get("mass") or {}).get("source")))
            elif ref_id is not None:
                known = spec or {}          # no size to compare; the rest the entry says
                mass = known.get("mass") or {}
                kinds.set_kind(obj, stated or known.get("kind") or "bought",
                               stands_for=ref_id, revision=known.get("revision"),
                               unresolved=known.get("unresolved"),
                               mass_g=mass_g if mass_g is not None else mass.get("g"),
                               mass_source=(mass_source if mass_g is not None
                                            else mass.get("source")))
            else:
                kinds.set_kind(
                    obj, stated or have.get("kind") or kinds.DEFAULT,
                    stands_for=have.get("stands_for"), revision=have.get("revision"),
                    ref=have.get("reference"),
                    mass_g=mass_g if mass_g is not None else have.get("mass_g"),
                    mass_source=(mass_source if mass_g is not None
                                 else have.get("mass_source")))
        except ValueError as exc:
            raise ProgramError(str(exc)) from None
        return obj
    return add_body


def _note_invalid(name, shape):
    """Say, after the program, that a body went in as an invalid solid. Not a
    refusal: the body is kept as given. exp6's gearbox put two invalid shafts
    in and heard of it only from `check`, two calls later (KERNEL_FAILURES.md);
    a fillet or a boolean on such a solid can fail at any size."""
    try:
        valid = opcache.memo("is_valid", opcache.keyed((shape,)), shape.isValid)
    except Exception:
        return
    if valid:
        return
    try:
        volume = f"volume {shape.Volume:.1f} mm3"
    except Exception:
        volume = "volume unreadable"
    sandbox.NOTES.append(
        f"note: body {name!r} was added as an INVALID solid (isValid() is False, "
        f"{volume}); it is kept as given. Its faces may point the wrong way or "
        f"not close, and measurements, fillets and booleans on it can fail or "
        f"read wrong. A negative volume is a solid inside out (`.reversed()`); "
        f"`shape.fix(1e-7, 1e-7, 1e-7)` mends some.")


#: What a program's `use(...)` of a design that was not given it raises: the
#: harness (`program_recipe.run`) reads the key out of the error, builds or
#: finds that design, and runs the program again, as it does for a library part.
USE_NEEDED = "design needed: "


def _rotation(rotate, axis, angle):
    """The rotation a `use` asks for: `rotate=(rx, ry, rz)` degrees about the
    world X, then Y, then Z axes, or `axis=(x, y, z), angle=` degrees about one
    axis. Both is a mistake that is said, not guessed."""
    if rotate is not None and axis is not None:
        raise ProgramError("use(): give `rotate=(rx, ry, rz)` or `axis=` with `angle=`, not both")
    if axis is not None:
        if angle is None:
            raise ProgramError("use(): `axis=` needs `angle=` in degrees")
        vec = App.Vector(*[float(c) for c in axis])
        if vec.Length < 1e-9:
            raise ProgramError("use(): `axis` is the zero vector")
        return App.Rotation(vec, float(angle))
    if angle is not None:
        raise ProgramError("use(): `angle=` goes with `axis=`")
    if rotate is None:
        return App.Rotation()
    try:
        rx, ry, rz = [float(c) for c in rotate]
    except (TypeError, ValueError):
        raise ProgramError("use(): `rotate` is three angles (rx, ry, rz) in degrees") from None
    x = App.Rotation(App.Vector(1, 0, 0), rx)
    y = App.Rotation(App.Vector(0, 1, 0), ry)
    z = App.Rotation(App.Vector(0, 0, 1), rz)
    return z.multiply(y).multiply(x)         # X first, then Y, then Z


#: Body stamps a placed design keeps (a material is what gives a body mass; a
#: library stamp is what makes a screw held by its thread). A `placed` stamp
#: belongs to the mates of the design it was made in and is not carried.
CARRIED_STAMPS = ("material", "library", "kind", "imported", "process", "look", "lifting")


class Placed(str):
    """What `use(...)` gives back: the placed design's part name (a string, so
    `joint(moving=part, ...)` takes it), and `.mounted`, the design's own
    mounted bodies (`mount(...)`) as {body: the part each became}, so a joint a
    servo drives can be declared on the servo's part."""
    mounted: dict

    def __new__(cls, name, mounted=None):
        self = super().__new__(cls, name)
        self.mounted = dict(mounted or {})
        return self


def _mounted_parts(mounts, by_body):
    """The design's mounts that can be made when it is placed: both ends are
    bodies of it, and following `on` from a mounted body reaches one that is
    not mounted (a loop of mounts is left alone and the bodies stay in the
    placed part). {body: mount}."""
    wanted = {}
    for mt in mounts:
        if (isinstance(mt, dict) and mt.get("body") in by_body and mt.get("on") in by_body
                and mt["body"] != mt["on"] and mt["body"] not in wanted):
            wanted[mt["body"]] = mt
    ok = {}
    for body in wanted:
        seen, at = {body}, wanted[body]["on"]
        while at in wanted and at not in seen:
            seen.add(at)
            at = wanted[at]["on"]
        if at not in wanted:
            ok[body] = wanted[body]
    return ok


def exported_mounts():
    """The design's mounts for an assembly that places it: those still kept, and
    those already made as joints (a design that files its own parts, or one that
    placed another), with `on` named by a body of the part that carries it."""
    m = model.meta()
    out = list(m.get("mounts") or [])
    made = [j for j in m["joints"] if j.get("mount") and not j.get("is_suppressed")]
    mounted = {x.get("body") for x in out} | {j.get("body") for j in made}
    for j in made:
        carrier = plus.assembly.find_part(j.get("carrier") or j["part_two"])
        if carrier is None:
            continue
        inside = [o.Label for o in plus.assembly.members(carrier)
                  if not parts.is_reference(o) and o.Label != j.get("body")]
        # a body that stays with the part, else (a chain) the mounted body it is
        on = next((n for n in inside if n not in mounted), inside[0] if inside else None)
        if on is not None:
            out.append({"body": j.get("body"), "on": on, "by": j.get("by") or [],
                        "why": j.get("why") or ""})
    return out


def _using(manifests, record):
    """`use(path, at=, rotate=, axis=, angle=, name=, grounded=)`: another
    design of the project, placed here as ONE PART.

    The harness has built (or found by its content hash) the design `path`
    names and written each of its bodies as an exact BREP file; `manifests`
    maps the path as the program spelled it to that list. Each body comes in
    named `<name>.<body>`, moved by the rotation (about the design's own
    origin) and then to `at`, and the bodies are filed as one part called
    `name`, which is returned so `joint(moving=, fixed=)` can name it. The
    design's own parts and joints are not carried: it is one rigid part here."""
    def use(path, at=(0, 0, 0), rotate=None, axis=None, angle=None, name=None,
            grounded=False):
        if not isinstance(path, str) or not path.strip():
            raise ProgramError("use() takes the design's path as a string, e.g. "
                               "use(\"parts/shoulder.py\", at=(0, 0, 40))")
        manifest = manifests.get(path)
        if manifest is None:
            raise ProgramError(USE_NEEDED + json.dumps(path))
        stem = os.path.splitext(os.path.basename(path))[0]
        name = str(name).strip() if name else stem
        if not name:
            raise ProgramError("use(): `name` is empty")
        if model.find_body(name) is not None or plus.assembly.find_part(name) is not None:
            raise ProgramError(f"use(): the name {name!r} is already taken in this "
                               f"design; give this one its own `name=`")
        try:
            where = App.Vector(*[float(c) for c in at])
        except (TypeError, ValueError):
            raise ProgramError("use(): `at` is three numbers (x, y, z) in mm") from None
        placement = App.Placement(where, _rotation(rotate, axis, angle))
        made, by_body = [], {}
        for entry in manifest["bodies"]:
            shape = Part.Shape()
            shape.read(str(entry["brep"]))
            if not shape.Solids:
                raise ProgramError(f"use({path!r}): the body {entry['name']!r} holds no solid")
            shape = shape.copy()
            shape.Placement = placement.multiply(shape.Placement)
            obj = model.add_body(f"{name}.{entry['name']}", shape)
            for key in CARRIED_STAMPS:
                if (entry.get("stamps") or {}).get(key) is not None:
                    model.stamp(obj, key, entry["stamps"][key])
            made.append(obj.Label)
            by_body[entry["name"]] = obj.Label
        if not made:
            raise ProgramError(f"use({path!r}): that design has no body to place")
        # A bought body the design mounted (`mount(servo, on=link, by=[...])`)
        # is its own part, joined rigidly to the part it is carried by.
        mounts = _mounted_parts(manifest.get("mounts") or [], by_body)
        plus.make_part(name, [lab for n, lab in by_body.items() if n not in mounts],
                       grounded=bool(grounded))
        part_of = {n: name for n in by_body if n not in mounts}
        mounted, pending = {}, dict(mounts)
        while pending:
            for n, mt in list(pending.items()):
                if mt["on"] in part_of:
                    obj = model.find_body(by_body[n])
                    held_by = [by_body[b] for b in mt.get("by") or [] if b in by_body]
                    mounted[n] = part_of[n] = plus.join_mount(
                        obj, part_of[mt["on"]], held_by, mt.get("why"))
                    del pending[n]
        record[name] = {"design": manifest.get("design", path),
                        "tree_sha": manifest.get("tree_sha", ""),
                        "at": [where.x, where.y, where.z], "bodies": made,
                        **({"mounted": mounted} if mounted else {})}
        return Placed(name, mounted)
    return use


#: What a program's `import_step(...)` of a file it was not given raises: the
#: harness (`program_recipe.run`) reads the path out of the error, reads the
#: file in the kernel outside the fence, keeps its bodies by the file's hash,
#: and runs the program again, as for `use(...)`.
IMPORT_NEEDED = "import needed: "


class Imported(list):
    """What `import_step(...)` gives back: the names of the bodies it added, in
    the file's order (a list of strings, so `body(names[0])` is the first
    solid), with `.part` (the part they were filed as, or None), `.file` and
    `.units` (the length unit the file states)."""
    part = None
    file = ""
    units: list = []


def _importing(manifests):
    """`import_step(path, name=, kind=, at=, rotate=, axis=, angle=, part=)`: the
    bodies of a file another CAD wrote (a STEP, or an STL, 3MF or OBJ mesh) in
    the project, added to this design.

    The harness has read the file (`imports.read`, in the kernel but outside
    this program's fence) and kept each solid as an exact BREP by the file's
    hash; `manifests` maps the path as the program spelled it to that list.
    A file of one solid comes in as the body `name` (default: the file's
    stem); a file of several as `<name>.<product>`, each solid named after the
    part it is in the CAD it came from when the STEP states one. Each is
    turned about the file's own origin (X then Y then Z, as `use`) and then
    moved to `at`. `kind` is what every body IS (made, bought, hardware, stock
    or reference; none stated reads `made`); `mass_g` and `mass_source` the
    maker's mass of a file of one solid. `part=` files them all as one
    part of that name (so `held` tests them against each other); none leaves
    them as bodies of their own."""
    def import_step(path, name=None, kind=None, at=(0, 0, 0), rotate=None, axis=None,
                    angle=None, part=None, mass_g=None, mass_source=None):
        if not isinstance(path, str) or not path.strip():
            raise ProgramError("import_step() takes the file's path in the project as a "
                               "string, e.g. import_step(\"imports/motor.step\")")
        manifest = manifests.get(path)
        if manifest is None:
            raise ProgramError(IMPORT_NEEDED + json.dumps(path))
        try:
            stated = None if kind is None else kinds.check(kind)
        except ValueError as exc:
            raise ProgramError(str(exc)) from None
        entries = manifest.get("bodies") or []
        if mass_g is not None and len(entries) != 1:
            raise ProgramError(f"import_step({path!r}, mass_g=): the file holds "
                               f"{len(entries)} solids; a mass is stated for one body "
                               f"(import it, then state each body's mass with `masses` "
                               f"in `simulate mass`)")
        if not entries:
            raise ProgramError(f"import_step({path!r}): the file holds no solid this could "
                               f"read: " + "; ".join(
                                   f"{n.get('name')}: {n.get('why')}"
                                   for n in manifest.get("not_read") or []))
        stem = os.path.splitext(os.path.basename(path))[0]
        base = str(name).strip() if name else stem
        if not base:
            raise ProgramError("import_step(): `name` is empty")
        try:
            where = App.Vector(*[float(c) for c in at])
        except (TypeError, ValueError):
            raise ProgramError("import_step(): `at` is three numbers (x, y, z) in mm") from None
        placement = App.Placement(where, _rotation(rotate, axis, angle))
        out = Imported()
        for entry in entries:
            label = base if len(entries) == 1 else f"{base}.{entry['name']}"
            if model.find_body(label) is not None:
                raise ProgramError(f"import_step(): the name {label!r} is already taken in "
                                   f"this design; give this file its own `name=`")
            shape = Part.Shape()
            shape.read(str(entry["brep"]))
            shape = shape.copy()
            shape.Placement = placement.multiply(shape.Placement)
            obj = model.add_body(label, shape)
            model.stamp(obj, "imported", {
                "file": manifest.get("file", path), "sha256": manifest.get("sha256", ""),
                "solid": entry["name"], "product": entry.get("product"),
                **({"mesh": True} if entry.get("mesh") else {})})
            if stated is not None or mass_g is not None:
                try:
                    kinds.set_kind(obj, stated or kinds.DEFAULT, mass_g=mass_g,
                                   mass_source=mass_source)
                except ValueError as exc:
                    raise ProgramError(str(exc)) from None
            out.append(obj.Label)
        if part is not None:
            part = str(part).strip()
            if not part:
                raise ProgramError("import_step(): `part` is empty")
            plus.make_part(part, list(out))
            out.part = part
        out.file = manifest.get("file", path)
        out.units = list(manifest.get("units") or [])
        return out
    return import_step


def _params(code):
    """`P`'s literal numbers, as the harness reads them (program_recipe.params)."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return {}
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "P"
                and isinstance(node.value, ast.Dict)):
            out = {}
            for k, v in zip(node.value.keys, node.value.values):
                try:
                    value = ast.literal_eval(v)
                except Exception:
                    continue
                if (isinstance(k, ast.Constant) and isinstance(k.value, str)
                        and isinstance(value, (int, float)) and not isinstance(value, bool)):
                    out[k.value] = float(value)
            return out
    return {}


def run(code, parts=None, uses=None, imports=None, guessed=None, airfoils=None):
    """Replace the design with what *code* builds. Raises (rolling the
    transaction back) on any error, a refusal by the fence, or no body.
    *parts* holds the library parts the program names, resolved by the harness
    (`program_recipe.resolve_parts`): the kernel holds no library. *uses* maps
    each design a `use(...)` names to the BREP files of its bodies, resolved by
    the harness the same way (`program_recipe.resolve_uses`): the kernel that
    holds an assembly never holds the parts it places. *imports* maps each file
    an `import_step(...)` names to the BREP files the harness read it into
    (`program_recipe.resolve_imports`): the program itself reads no file.
    *guessed* names the parts in *parts* the harness guessed, each with the
    exact length guessed (`_first_use`). *airfoils* maps each section `{"file": path}` a
    wing or blade names to the text of that .dat file, read by the harness
    (`lifting_build.AIRFOIL_NEEDED`)."""
    code = str(code or "")
    if not code.strip():
        raise ProgramError("the program is empty")
    fenced = os.environ.get("AI_CAD_KERNEL_UNFENCED") != "1"
    if fenced:
        problems = sandbox.check(code)
        if problems:
            raise sandbox.SandboxError(sandbox.refusal(problems))
    geom._clear()
    m = plus._meta()
    m[plus._KEY]["frames"] = {}
    m["params"] = {}
    m["uses"] = {}
    m["mounts"] = []
    model.set_meta(m)
    names = namespace()
    from . import lifting_build
    lifting_build.FILES = {str(k): str(v) for k, v in (airfoils or {}).items()}
    made = {}
    placed = {}
    names["use"] = _using(dict(uses or {}), placed)
    names["import_step"] = _importing(dict(imports or {}))
    guessed, claimed = dict(guessed or {}), set()
    names["library_part"] = _library(dict(parts or {}), made, guessed, claimed)
    names["add_body"] = _stamping_add(made, dict(parts or {}), guessed, claimed)
    if fenced:
        names = sandbox.sandboxed(names)
    else:
        names["__builtins__"] = geom.safe_builtins()
    # so a traceback can show the line of the program that raised
    linecache.cache["<design program>"] = (len(code), None, code.splitlines(True), "<design program>")
    exec(compile(code, "<design program>", "exec"), names)
    if fenced and sandbox.REFUSED:
        raise sandbox.SandboxError(sandbox.REFUSED[0] + " " + sandbox.ALLOWED_SAY)
    if not model.bodies():
        raise ProgramError("the program put no body in the design: call "
                           "add_body(name, shape) for each body")
    # A `mount` declared before its carrier was filed is made now; one that
    # still cannot be is kept for `use(...)` and said.
    for mt, why in plus.resolve_mounts():
        print(f"mount: {mt['body']!r} on {mt['on']!r} is not made here ({why}): it is kept "
              f"with the design for an assembly's `use(...)`; there is no joint and "
              f"`held` does not test it")
    if placed:
        m = model.meta()
        m["uses"] = placed
        model.set_meta(m)
    stated = _params(code)
    if stated:
        m = model.meta()
        for name, value in stated.items():
            m["params"][name] = {"value_mm": value, "expression": f"{value:g} mm",
                                 "unit": "mm", "comment": "stated in the program's P"}
        model.set_meta(m)
    kinds = []
    for needle, kind in _KINDS:
        if needle in code and kind not in kinds:
            kinds.append(kind)
            model.log(kind, base=kind.replace("Feature", ""), by="program")
    parts = [p.Label for p in model.parts()]
    model.log("ProgramFeature", base="Program", bodies=model.body_names(), parts=parts)
    print(f"program built {len(model.bodies())} bod{'y' if len(model.bodies()) == 1 else 'ies'}, "
          f"{len(parts)} part(s), {len(model.meta().get('joints') or [])} joint(s)"
          + (f"; P: {', '.join(f'{k}={v:g}' for k, v in stated.items())}" if stated else ""))
