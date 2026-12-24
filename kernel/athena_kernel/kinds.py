"""How a body comes to exist: made, bought, hardware, stock or reference.

PART_KINDS.md. A body has one more fact beside its shape and material: whether
somebody designs it (`made`: printed, milled, cut) or it arrives (`bought`: a
servo, a board, a bearing; `hardware`: a standard fastener; `stock`: a standard
section cut to length; `reference`: not a thing at all, a payload or a
keep-out). Everything that depends on it reads this one fact: a printed wall is
a made body's, a bought body's mass is the maker's number, a bill of materials
has a make section and a buy section.

THE DEFAULT IS `made`: a body nobody stated reads `made`, and `kind_stated` says
it was not stated, so a design made before this existed is unchanged and a
person can see what was assumed.

THE HARNESS INFORMS, IT DOES NOT REFUSE. A bought body a program has cut into
is not turned into a made one and not refused: `shape_drift` says how far its
size is from the library part it stands for, in millimetres, and the program
goes on.

The record is a stamp on the body (`Athena_kind`), kept apart from the
`library` stamp (which says a body IS a library part, and is lost when the
shape is fused or copied): a stand-in the brief asked for carries `kind` and
`stands_for` and no library stamp. This module has no FreeCAD in it except
inside `kind_of`, so the rules can be tested on their own.
"""
from __future__ import annotations

KINDS = ("made", "bought", "hardware", "stock", "reference")
DEFAULT = "made"
STAMP = "kind"

#: The kind a library entry has unless it states `kind` itself. A servo, a
#: bearing, a board, a cell and a connector are bought as one unit with a
#: maker; a fastener and an O-ring are bought by standard and size, in
#: quantity; the structure entries are sections cut to length.
CATEGORY_KIND = {
    "fastener": "hardware", "interface": "hardware",
    "motion": "bought", "device": "bought", "board": "bought", "power": "bought",
    "connector": "bought", "structure": "stock",
}

#: The kinds whose walls, overhangs and processes are NOT the design's: a bought
#: servo's case is the maker's, a screw's head is its standard's, a reference is
#: not a thing. `wall_thickness` passes over them and names them.
NOT_MEASURED = ("bought", "hardware", "reference")

#: A bought body whose size is more than this (mm, any axis) from the library
#: part it stands for has DRIFTED: it is told so, never refused.
DRIFT_TOL_MM = 0.5

#: A stated mass says where it came from, as `structural.SOURCE_TAGS` does.
SOURCE_TAGS = ("datasheet", "brief", "measured", "calculated", "guess")


def for_category(category) -> str:
    """The kind of a library part of this category (unknown: `bought`)."""
    return CATEGORY_KIND.get(category, "bought")


def check(value) -> str:
    """*value* as a kind, or a sentence saying what the kinds are."""
    word = str(value or "").strip().lower()
    if word not in KINDS:
        raise ValueError(f"kind={value!r} is not a kind. A body is one of: "
                         f"made (you design it and it is manufactured), bought "
                         f"(one purchased unit: a servo, a board, a bearing), "
                         f"hardware (a standard fastener), stock (a standard "
                         f"section cut to length) or reference (not a thing: a "
                         f"payload, a keep-out)")
    return word


def source(raw):
    """(tag, text) of a stated number's source. A source that names no known
    tag, or none at all, is KEPT as a `guess` and says so: a number the harness
    cannot place is flagged, never dropped and never trusted."""
    text = " ".join(str(raw or "").split())
    tag = text.split(":", 1)[0].strip().lower() if text else ""
    if tag in SOURCE_TAGS:
        return tag, text
    if not text:
        return "guess", "guess: no source stated"
    return "guess", f"guess: {text} (no source tag: start with one of {', '.join(SOURCE_TAGS)})"


def reference(dims_mm, volume_mm3):
    """The library part's own size and volume, as the stamp keeps them: the
    three extents sorted (so a stand-in lying the other way round compares)."""
    return {"size_mm": sorted(round(float(d), 3) for d in dims_mm),
            "volume_mm3": round(float(volume_mm3), 3)}


def drift(ref, dims_mm, volume_mm3, name="the body", entry="the library part"):
    """How far a body's size is from the part it stands for, or None with no
    reference. `size_mm` and `reference_size_mm` are the three extents sorted
    (longest last); `delta_mm` is body minus entry on each; `drifted` is true
    when any is over `DRIFT_TOL_MM`. The volume is said for information: a
    block that stands for a servo is expected to differ there."""
    if not isinstance(ref, dict) or not ref.get("size_mm"):
        return None
    mine = sorted(round(float(d), 3) for d in dims_mm)
    theirs = [float(x) for x in ref["size_mm"]]
    delta = [round(a - b, 3) for a, b in zip(mine, theirs)]
    drifted = any(abs(d) > DRIFT_TOL_MM for d in delta)
    vol_ref = float(ref.get("volume_mm3") or 0.0)
    pct = (None if vol_ref <= 0 else round((float(volume_mm3) - vol_ref) / vol_ref * 100.0, 1))
    box = " x ".join(f"{d:g}" for d in mine)
    entry_box = " x ".join(f"{d:g}" for d in theirs)
    if drifted:
        text = (f"{name} is {box} mm (sorted extents); {entry} is {entry_box} mm; "
                f"it differs by {', '.join(f'{d:+g}' for d in delta)} mm")
    else:
        text = (f"{name} is {box} mm, within {DRIFT_TOL_MM:g} mm of {entry} "
                f"({entry_box} mm)")
    if pct is not None and abs(pct) >= 1.0:
        text += f"; its volume is {abs(pct):g}% {'above' if pct > 0 else 'below'} the part's"
    return {"size_mm": mine, "reference_size_mm": theirs, "delta_mm": delta,
            "tolerance_mm": DRIFT_TOL_MM, "drifted": drifted,
            "volume_mm3": round(float(volume_mm3), 3),
            "reference_volume_mm3": vol_ref, "volume_pct": pct, "text": text}


def mass_of(kind, record, material, volume_mm3):
    """The mass of a body of *kind*, and where it came from.

    Returns `(grams | None, tag | None, source | None, why_missing | None,
    ignored_material | None)`.

    * a mass stated for the body (`record["mass_g"]`, with its source) wins:
      the maker's number, the person's, or the library entry's;
    * a `bought`, `hardware` or `reference` body NEVER takes a mass from the
      kernel's density table: that is a guess dressed as a number (a servo
      printed in ABS weighs 8.5 g in the table and 9 g on its label). A
      library part's own stated density, which its entry cites, is allowed;
    * a `made` or `stock` body (and one with no kind) weighs its material's
      density times its volume, as before.
    """
    record = record if isinstance(record, dict) else {}
    material = material if isinstance(material, dict) else {}
    if record.get("mass_g") is not None:
        return (float(record["mass_g"]), record.get("mass_tag") or "guess",
                record.get("mass_source") or "stated", None, None)
    density = material.get("density_g_cm3")
    if kind in ("bought", "hardware", "reference"):
        if density and material.get("key") == "library" and material.get("source"):
            return (float(volume_mm3) / 1000.0 * float(density), "datasheet",
                    material.get("source"), None, None)
        what = {"bought": "a bought part", "hardware": "hardware",
                "reference": "a reference"}[kind]
        why = (f"{what} has no mass of its own here: its mass is the maker's "
               f"number, not a density times this body's volume. State it with "
               f"a source (`add_body(name, shape, kind=\"{kind}\", mass_g=, "
               f"mass_source=\"datasheet: ...\")`) or in `masses`")
        ignored = material.get("name") if density else None
        return None, None, None, why, ignored
    if density:
        grams = float(volume_mm3) / 1000.0 * float(density)
        if material.get("source"):
            return grams, "datasheet", material["source"], None, None
        return grams, None, None, None, None
    return None, None, None, "it has no material", None


def kind_of(obj):
    """`(kind, stated)` of a body: its kind stamp, else the kind of the library
    part it was built from, else `made` (and not stated)."""
    from . import model
    record = model.stamp_of(obj, STAMP)
    if isinstance(record, dict) and record.get("kind") in KINDS:
        return record["kind"], True
    lib = model.stamp_of(obj, "library")
    if isinstance(lib, dict):
        word = lib.get("kind")
        if word in KINDS:
            return word, True
        if lib.get("category"):
            return for_category(lib["category"]), True
    return DEFAULT, False


def record_of(obj):
    """The kind stamp of a body, or `{}`."""
    from . import model
    record = model.stamp_of(obj, STAMP)
    return record if isinstance(record, dict) else {}


def carry(original, copy, mass=True):
    """A copy of a body is what the original is: its kind stamp and material go
    with it. *mass* False where the copy is not the whole thing again (a scaled
    copy, a piece of a split): a mass stated for the original is not its mass."""
    from . import model
    record = model.stamp_of(original, STAMP)
    if isinstance(record, dict):
        if not mass:
            record = {**record, "mass_g": None, "mass_tag": None, "mass_source": None}
        model.stamp(copy, STAMP, record)
    material = model.stamp_of(original, "material")
    if material is not None:
        model.stamp(copy, "material", material)
    # a whole copy of a wing or a blade keeps the stations it was built from: whoever reads them
    # checks that they lie on the solid (a mirrored one is sliced). A control surface's copy is
    # not a second control of the wing it was cut from.
    lifting = model.stamp_of(original, "lifting") if mass else None
    if isinstance(lifting, dict) and lifting.get("kind") in ("wing", "blade"):
        model.stamp(copy, "lifting", lifting)


def set_kind(obj, kind, stands_for=None, revision=None, ref=None, unresolved=None,
             mass_g=None, mass_source=None):
    """Stamp *obj* with its kind. `stands_for` is the library id the body is or
    represents; `ref` the library part's own size and volume (`reference`);
    `unresolved` why that could not be read; `mass_g` and `mass_source` the
    mass stated for it."""
    from . import model
    record = {"kind": check(kind), "stands_for": stands_for, "revision": revision,
              "reference": ref, "unresolved": unresolved,
              "mass_g": None, "mass_tag": None, "mass_source": None}
    if mass_g is not None:
        grams = float(mass_g)
        if not grams > 0 or grams != grams or grams == float("inf"):
            raise ValueError(f"mass_g is a number of grams above 0, not {mass_g!r}")
        record["mass_g"] = grams
        record["mass_tag"], record["mass_source"] = source(mass_source)
    model.stamp(obj, STAMP, record)
    return record
