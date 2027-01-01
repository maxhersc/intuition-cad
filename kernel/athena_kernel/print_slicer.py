"""`simulate("print", slicer=true)`: print time, filament and support material from a
REAL SLICER, run as a separate program on files.

`print_check.py` is geometry and cannot know these; a slicer computes them. This module
finds one that is already on the machine (nothing is downloaded or bundled), writes it
the person's stated settings, runs it on one body's STL in a temporary folder, and reads
the G-code it wrote. It is never imported into and never imports a slicer.

No FreeCAD in this file, so all of it runs and is tested on any machine
(`tests/test_print_slicer.py`); `print_check.py` makes the STL.

WHAT IS STATED AND WHAT IS THE SLICER'S. Only the settings the person stated are passed.
Every other setting (speeds, accelerations, temperatures, start G-code, the machine) is
the slicer's own default, and the answer says so, with the values of the ones that move
the figures READ BACK from the G-code. The bed is made 1000 mm so that no default bed
size stops a body. A figure that cannot be had is NOT MEASURED with the reason: no
slicer, a slicer that fails or runs out of time, no layer height, grams with no filament
density, support with `supports` not stated. No number is made up.

The slicers: PrusaSlicer (`--export-gcode`, settings as options), and BambuStudio and
OrcaSlicer (`--slice 0`, settings as three small JSON presets), told apart by what
`--help` says they are.

THE PERSON'S OWN SETTINGS FOLDER. Every slicer is given a temporary one (`--datadir`).
Some BambuStudio builds (2.5.0.66) do not know the option and stop while reading the
arguments; only then is the slicer run again without it, and the answer warns that it
was not isolated.
"""
import json
import math
import os
import re
import shutil
import signal
import struct
import subprocess
import tempfile
import time

from . import print_inputs, structural

ENV = "AI_CAD_SLICER"
#: Names looked for on PATH, then places looked in, PrusaSlicer first.
COMMANDS = ("prusa-slicer", "PrusaSlicer", "prusa-slicer-console", "orca-slicer",
            "OrcaSlicer", "bambu-studio", "BambuStudio")
_MAC = ("PrusaSlicer.app/Contents/MacOS/PrusaSlicer",
        "Original Prusa Drivers/PrusaSlicer.app/Contents/MacOS/PrusaSlicer",
        "OrcaSlicer.app/Contents/MacOS/OrcaSlicer",
        "BambuStudio.app/Contents/MacOS/BambuStudio")
APP_FOLDERS = ("/Applications", "~/Applications")
#: Where the three install themselves on Windows, under Program Files.
_WINDOWS = (("Prusa3D", "PrusaSlicer", "prusa-slicer-console.exe"),
            ("OrcaSlicer", "orca-slicer.exe"), ("Bambu Studio", "bambu-studio.exe"))

#: Seconds all bodies' slicing may take unless the call says (`slicer_time_limit_s`).
DEFAULT_SECONDS = 120.0
PROBE_SECONDS = 30.0
NO_DATADIR = "Invalid option --datadir"
BED_MM = 1000

#: What only the slicer pass reads, beside `print_inputs.SETTINGS`.
SETTINGS = ("infill_pct", "supports", "density_g_cm3", "filament_mm")
SOURCE_KEY = {"infill_pct": "infill_source", "supports": "supports_source",
              "density_g_cm3": "density_source", "filament_mm": "filament_source"}
KEYS = SETTINGS + tuple(SOURCE_KEY[s] for s in SETTINGS)

#: setting -> (PrusaSlicer's key in the G-code's config block, BambuStudio's and Orca's).
READ_BACK = {
    "layer_mm": ("layer_height", "layer_height"),
    "nozzle_mm": ("nozzle_diameter", "nozzle_diameter"),
    "line_width_mm": ("extrusion_width", "line_width"),
    "perimeters": ("perimeters", "wall_loops"),
    "infill_pct": ("fill_density", "sparse_infill_density"),
    "supports": ("support_material", "enable_support"),
    "density_g_cm3": ("filament_density", "filament_density"),
    "filament_mm": ("filament_diameter", "filament_diameter"),
}


class SlicerError(Exception):
    """Why there is no figure, in a sentence. `timed_out` marks the time limit."""

    def __init__(self, text, timed_out=False):
        super().__init__(text)
        self.timed_out = timed_out


# ── finding one ─────────────────────────────────────────────────────────────

def _runnable(path):
    return os.path.isfile(path) and os.access(path, os.X_OK)


def find(environ=None, folders=APP_FOLDERS, nt=None):
    """(the slicer's path, "") or (None, why there is none). `AI_CAD_SLICER` wins, and
    one that names nothing runnable is said rather than passed over."""
    environ = os.environ if environ is None else environ
    named = environ.get(ENV, "").strip()
    if named:
        path = os.path.expanduser(named)
        if _runnable(path):
            return path, ""
        found = shutil.which(named, path=environ.get("PATH", ""))
        if found:
            return found, ""
        return None, f"{ENV} names {named}, which is not a program that can be run"
    for name in COMMANDS:
        found = shutil.which(name, path=environ.get("PATH", ""))
        if found:
            return found, ""
    for folder in folders:
        for tail in _MAC:
            path = os.path.join(os.path.expanduser(folder), tail)
            if _runnable(path):
                return path, ""
    nt = os.name == "nt" if nt is None else nt
    for root in ("PROGRAMFILES", "PROGRAMFILES(X86)") if nt else ():
        for tail in _WINDOWS:
            path = os.path.join(environ.get(root, ""), *tail)
            if environ.get(root) and _runnable(path):
                return path, ""
    return None, (f"no slicer was found: PrusaSlicer, OrcaSlicer or BambuStudio in "
                  f"{'Program Files' if nt else 'Applications'} or on PATH, or {ENV} naming one. None is downloaded")


def _call(argv, cwd, limit_s):
    """Run *argv*, its output in a file; (return code, the output). The whole
    process group is stopped at *limit_s*."""
    own = {"start_new_session": True} if os.name == "posix" else {}
    with tempfile.TemporaryFile() as said:
        try:
            child = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=said,
                                     stderr=subprocess.STDOUT, **own)
        except OSError as exc:
            raise SlicerError(f"the slicer could not be started: {exc}") from None
        try:
            code = child.wait(timeout=limit_s)
        except subprocess.TimeoutExpired:
            try:
                if own:
                    os.killpg(child.pid, signal.SIGKILL)
                else:
                    child.kill()
            except OSError:
                pass
            child.wait()
            raise SlicerError(f"the slicer had not finished after {limit_s:.0f} s and was "
                              f"stopped", timed_out=True) from None
        said.seek(0)
        text = said.read().decode("utf-8", "replace")
    return code, text


def identify(path):
    """(dialect, "Name version") of the slicer at *path*, from what `--help` says.
    dialect is `prusa` or `bambu` (OrcaSlicer takes BambuStudio's arguments)."""
    with tempfile.TemporaryDirectory(prefix="intuition-slicer-") as folder:
        _, text = _call([path, "--help"], folder, PROBE_SECONDS)
    found = re.search(r"(PrusaSlicer|OrcaSlicer|BambuStudio)[- ]v?(\d[\w.]*)", text)
    if not found:
        raise SlicerError(f"{path} does not say it is PrusaSlicer, OrcaSlicer or BambuStudio "
                          f"when asked for `--help`, so it was not run on the part")
    name, version = found.groups()
    return ("prusa" if name == "PrusaSlicer" else "bambu"), f"{name} {version}"


# ── the settings ────────────────────────────────────────────────────────────

def _value(name, raw):
    if name == "supports":
        if isinstance(raw, bool):
            return raw
        word = str(raw).strip().lower()
        if word in ("true", "on", "yes"):
            return True
        if word in ("false", "off", "no"):
            return False
        raise ValueError(f"`supports` is true or false, not {raw!r}")
    number = structural.number(raw, name)
    if name == "infill_pct":
        if not 0.0 <= number <= 100.0:
            raise ValueError(f"`infill_pct` is a percentage, 0 to 100, not {raw!r}")
        return number
    if number <= 0:
        raise ValueError(f"`{name}` must be above 0, not {raw!r}")
    return number


def parse(args):
    """({name: print_inputs.Setting}, [sentences]) for the keys in `KEYS`; a value with
    no source of its own takes `source`, else is a guess, as every print setting does."""
    settings, problems = {}, []
    for name in SETTINGS:
        raw = args.get(name)
        own = args.get(SOURCE_KEY[name])
        if raw is None:
            if own is not None:
                problems.append(f"`{SOURCE_KEY[name]}` is given with no `{name}`, so it "
                                f"was not used")
            continue
        try:
            value = _value(name, raw)
        except ValueError as exc:
            problems.append(f"{exc}; it was not used")
            continue
        tag, text = print_inputs.source_of(own or args.get("source"))
        settings[name] = print_inputs.Setting(value, tag, text)
    return settings, problems


def _num(value):
    return f"{value:g}"


def command(dialect, path, folder, stl, gcode_dir, values, isolate=True):
    """The argv that slices *stl* with the stated *values* ({name: value}); for
    BambuStudio and OrcaSlicer the presets are written into *folder*. Without *isolate*
    there is no `--datadir`."""
    threshold = None
    if values.get("supports") and values.get("overhang_deg") is not None:
        # both slicers count the support angle from the horizontal
        threshold = _num(round(90.0 - values["overhang_deg"]))
    data = os.path.join(folder, "datadir")
    os.makedirs(data, exist_ok=True)
    own = ["--datadir", data] if isolate else []
    if dialect == "prusa":
        argv = [path, *own, "--export-gcode",
                "--output", os.path.join(gcode_dir, "plate_1.gcode"),
                "--bed-shape", f"0x0,{BED_MM}x0,{BED_MM}x{BED_MM},0x{BED_MM}",
                "--max-print-height", str(BED_MM)]
        options = (("layer_mm", "--layer-height", ""), ("nozzle_mm", "--nozzle-diameter", ""),
                   ("line_width_mm", "--extrusion-width", ""), ("perimeters", "--perimeters", ""),
                   ("infill_pct", "--fill-density", "%"),
                   ("density_g_cm3", "--filament-density", ""),
                   ("filament_mm", "--filament-diameter", ""))
        for name, flag, unit in options:
            if values.get(name) is not None:
                argv += [flag, _num(values[name]) + unit]
        if values.get("supports") is True:
            argv += ["--support-material", "--support-material-auto"]
        elif values.get("supports") is False:
            argv += ["--no-support-material"]
        if threshold is not None:
            argv += ["--support-material-threshold", threshold]
        return argv + [stl]

    def preset(kind, **keys):
        # `from: system` and the printer named as compatible: without both,
        # BambuStudio's CLI answers "process not compatible with printer"
        body = {"type": kind, "name": f"intuition-{kind}", "from": "system",
                "version": "2.0.0.0", **keys}
        if kind != "machine":
            body["compatible_printers"] = ["intuition-machine"]
        where = os.path.join(folder, f"{kind}.json")
        with open(where, "w") as out:
            json.dump(body, out)
        return where

    machine = {"printable_area": ["0x0", f"{BED_MM}x0", f"{BED_MM}x{BED_MM}", f"0x{BED_MM}"],
               "printable_height": str(BED_MM)}
    if values.get("nozzle_mm") is not None:
        machine["nozzle_diameter"] = [_num(values["nozzle_mm"])]
    process = {}
    if values.get("layer_mm") is not None:
        process["layer_height"] = _num(values["layer_mm"])
    if values.get("line_width_mm") is not None:
        for key in ("line_width", "outer_wall_line_width", "inner_wall_line_width",
                    "sparse_infill_line_width", "internal_solid_infill_line_width",
                    "top_surface_line_width", "support_line_width"):
            process[key] = _num(values["line_width_mm"])
    if values.get("perimeters") is not None:
        process["wall_loops"] = _num(values["perimeters"])
    if values.get("infill_pct") is not None:
        process["sparse_infill_density"] = _num(values["infill_pct"]) + "%"
    if values.get("supports") is not None:
        process["enable_support"] = "1" if values["supports"] else "0"
    if threshold is not None:
        process["support_threshold_angle"] = threshold
    filament = {}
    if values.get("density_g_cm3") is not None:
        filament["filament_density"] = [_num(values["density_g_cm3"])]
    if values.get("filament_mm") is not None:
        filament["filament_diameter"] = [_num(values["filament_mm"])]
    files = [preset("machine", **machine), preset("process", **process)]
    return [path, *own, "--load-settings", ";".join(files),
            "--load-filaments", preset("filament", **filament),
            "--slice", "0", "--outputdir", gcode_dir, stl]


def write_stl(path, points, triangles):
    """A binary STL of *triangles* (index triples into *points*, each (x, y, z))."""
    with open(path, "wb") as out:
        out.write(b"\0" * 80 + struct.pack("<I", len(triangles)))
        for tri in triangles:
            out.write(struct.pack("<3f", 0.0, 0.0, 0.0))
            for index in tri:
                out.write(struct.pack("<3f", *points[index]))
            out.write(b"\0\0")


# ── reading the G-code ──────────────────────────────────────────────────────

_DURATION = r"((?:\d+\s*[dhms]\s*)+)"
_TIMES = (re.compile(r"total estimated time\s*[:=]\s*" + _DURATION),
          re.compile(r"estimated printing time \(normal mode\)\s*[:=]\s*" + _DURATION))
_NUMBERS = r"\s*[:=]\s*([\d.]+(?:\s*,\s*[\d.]+)*)"
_LENGTHS = (re.compile(r"total filament length \[mm\]" + _NUMBERS),
            re.compile(r"filament used \[mm\]" + _NUMBERS))
_GRAMS = (re.compile(r"total filament weight \[g\]" + _NUMBERS),
          re.compile(r"total filament used \[g\]" + _NUMBERS),
          re.compile(r"filament used \[g\]" + _NUMBERS))
_FEATURE = re.compile(r"^;\s*(?:TYPE|FEATURE)\s*:\s*(.*)$")
_CONFIG = re.compile(r"^;\s*([a-z][a-z0-9_]*)\s*=\s*(.*)$")
_WORD = re.compile(r"([XYE])\s*(-?(?:\d+\.?\d*|\.\d+))")


def seconds_of(text):
    """`1d 2h 3m 4s` as seconds."""
    scale = {"d": 86400, "h": 3600, "m": 60, "s": 1}
    return sum(int(n) * scale[u] for n, u in re.findall(r"(\d+)\s*([dhms])", text))


def _first(patterns, text):
    for pattern in patterns:
        found = pattern.search(text)
        if found:
            return found.group(1)
    return None


def read_gcode(text):
    """What a slicer's G-code says: `time_s`, `filament_mm` and `filament_g` from its own
    summary lines (None where it wrote none), `config` (its `; key = value` lines), and
    `support_mm`, the filament its moves extrude under a feature comment that names
    support (None when the G-code marks no features at all)."""
    config, comments = {}, []
    relative, last_e = False, 0.0
    features, in_support, support = 0, False, 0.0
    for line in text.splitlines():
        if not line:
            continue
        head = line[0]
        if head == ";":
            feature = _FEATURE.match(line)
            if feature:
                features += 1
                in_support = "support" in feature.group(1).lower()
                continue
            comments.append(line)
            pair = _CONFIG.match(line)
            if pair:
                config[pair.group(1)] = pair.group(2).strip()
        elif head == "M":
            code = line.split(";", 1)[0].split()
            if code and code[0] == "M83":
                relative = True
            elif code and code[0] == "M82":
                relative = False
        elif head == "G":
            code = line.split(";", 1)[0]
            word = code.split(None, 1)[0]
            if word not in ("G0", "G1", "G2", "G3", "G92"):
                continue
            axes = dict(_WORD.findall(code))
            if "E" not in axes:
                continue
            e = float(axes["E"])
            if word == "G92":
                last_e = e
                continue
            step = e if relative else e - last_e
            if not relative:
                last_e = e
            # only moves across the plate: a retraction and its return cancel
            if in_support and step > 0 and ("X" in axes or "Y" in axes):
                support += step
    words = "\n".join(comments)
    stamp = _first(_TIMES, words)
    length = _first(_LENGTHS, words)
    grams = _first(_GRAMS, words)

    def total(found):
        return None if found is None else sum(float(v) for v in found.split(","))

    return {"time_s": None if stamp is None else seconds_of(stamp),
            "filament_mm": total(length), "filament_g": total(grams), "config": config,
            "support_mm": support if features else None}


# ── the answer ──────────────────────────────────────────────────────────────

def _r(value, places=2):
    return round(float(value), places) + 0.0


def _unmeasured(why):
    return {"measured": False, "why": "NOT MEASURED: " + why}


def figures(read, settings, name):
    """One body's answer from what `read_gcode` found."""
    out = {}
    if read["time_s"]:
        out["time"] = {"measured": True, "seconds": read["time_s"]}
    else:
        out["time"] = _unmeasured(f"{name} wrote no estimated printing time in its G-code")
    length = read["filament_mm"]
    if not length:
        out["filament"] = _unmeasured(f"{name} wrote no filament length in its G-code")
    else:
        out["filament"] = {"measured": True, "length_mm": _r(length, 1)}
        if "density_g_cm3" not in settings:
            out["filament"]["weight"] = _unmeasured(
                "grams need the filament's density (`density_g_cm3`), which was not stated")
        elif not read["filament_g"]:
            out["filament"]["weight"] = _unmeasured(f"{name} wrote no filament weight")
        else:
            out["filament"]["weight"] = {"measured": True, "g": _r(read["filament_g"])}
    stated = settings.get("supports")
    if stated is None:
        out["support"] = _unmeasured("`supports` (true or false) was not stated; the slicer "
                                     "ran with its own default")
    elif not stated.value:
        out["support"] = {"measured": True, "on": False}
    elif read["support_mm"] is None:
        out["support"] = _unmeasured(f"{name}'s G-code marks no features, so support "
                                     f"material cannot be told from the part")
    else:
        try:
            diameter = float(str(read["config"].get("filament_diameter", "")).split(",")[0])
        except ValueError:
            diameter = settings["filament_mm"].value if "filament_mm" in settings else None
        out["support"] = {"measured": True, "on": True,
                          "filament_mm": _r(read["support_mm"], 1)}
        if diameter:
            volume = read["support_mm"] * math.pi * diameter ** 2 / 4.0
            out["support"]["volume_mm3"] = _r(volume, 1)
            if "density_g_cm3" in settings:
                out["support"]["g"] = _r(volume * settings["density_g_cm3"].value / 1000.0)
    return out


def settings_used(dialect, read, settings):
    """({setting: {value, from}}, [warnings]): each setting that moves the figures, as
    the slicer wrote it back, and whether it was the person's or the slicer's own."""
    used, warnings = {}, []
    for name, keys in READ_BACK.items():
        key = keys[0 if dialect == "prusa" else 1]
        wrote = read["config"].get(key)
        given = settings.get(name)
        if given is None:
            if wrote is not None:
                used[name] = {"value": wrote, "from": "the slicer's own default"}
            continue
        used[name] = {"value": given.value, "from": given.source}
        if wrote is None:
            continue
        first = wrote.split(",")[0].rstrip("%").strip()
        want = float(given.value)
        try:
            same = abs(float(first) - want) < 1e-3
        except ValueError:
            same = True
        if not same:
            warnings.append(f"`{name}` was stated as {given.value:g} and the slicer's G-code "
                            f"says {key} = {wrote}: the figures are at the slicer's value")
    return used, warnings


def _clock(seconds):
    hours, rest = divmod(int(round(seconds)), 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} h {minutes} min"
    return f"{minutes} min {secs} s" if minutes else f"{secs} s"


def _body_words(name, row):
    if not row.get("measured"):
        return f"{name}: {row['why']}"
    bits = []
    t = row["time"]
    bits.append(f"time {_clock(t['seconds'])}" if t["measured"] else "time " + t["why"])
    f = row["filament"]
    if not f["measured"]:
        bits.append("filament " + f["why"])
    else:
        w = f["weight"]
        bits.append(f"filament {f['length_mm'] / 1000.0:.2f} m, "
                    + (f"{w['g']:g} g" if w["measured"] else "weight " + w["why"]))
    s = row["support"]
    if not s["measured"]:
        bits.append("support " + s["why"])
    elif not s["on"]:
        bits.append("supports off as stated")
    else:
        text = (f"of that, support {s['volume_mm3']:g} mm3" if "volume_mm3" in s
                else f"of that, support {s['filament_mm']:g} mm of filament")
        if "g" in s:
            text += f" ({s['g']:g} g)"
        bits.append(text)
    return f"{name}: " + "; ".join(bits)


def _refused(why, settings):
    return {"measured": False, "status": "NOT MEASURED", "reasons": [why],
            "settings": {n: s.as_dict() for n, s in settings.items()},
            "summary": "Slicer: NOT MEASURED: " + why}


def _why_failed(code, text, gcode_dir):
    try:
        with open(os.path.join(gcode_dir, "result.json")) as found:
            said = json.load(found).get("error_string")
    except (OSError, ValueError, AttributeError):
        said = None
    if not said:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        said = " / ".join(lines[-3:])[-400:] or "it printed nothing"
    return f"the slicer exited with code {code} and wrote no G-code: {said}"


def run(bodies, settings, problems=(), limit_s=DEFAULT_SECONDS):
    """The slicer pass over *bodies*: {name: a function that writes that body's STL to
    the path it is given}. *settings* is {name: print_inputs.Setting}, the geometric
    check's and this module's together. Never raises for a slicer's sake."""
    if "layer_mm" not in settings:
        return _refused("no layer height (`layer_mm`) was stated, and time and filament at "
                        "a slicer's default layer would not be this print's", settings)
    path, why = find()
    if path is None:
        return _refused(why, settings)
    try:
        dialect, name = identify(path)
    except SlicerError as exc:
        out = _refused(str(exc), settings)
        if exc.timed_out:
            out["cut_short"] = True
        return out
    values = {k: s.value for k, s in settings.items()}
    deadline = time.monotonic() + limit_s
    rows, warnings, used, cut = {}, list(problems), {}, False
    isolate = True
    for body, write in bodies.items():
        left = deadline - time.monotonic()
        if left <= 0:
            cut = True
            rows[body] = _unmeasured(f"not reached inside the {limit_s:g} s slicer time limit; "
                                     f"name the body or raise `slicer_time_limit_s` ")
            continue
        with tempfile.TemporaryDirectory(prefix="intuition-slicer-") as folder:
            stl = os.path.join(folder, "body.stl")
            gcode_dir = os.path.join(folder, "out")
            os.makedirs(gcode_dir)
            try:
                write(stl)
            except Exception as exc:  # noqa: BLE001 - said, per body
                rows[body] = _unmeasured(f"its STL could not be written: {exc}")
                continue
            def slice_it():
                return _call(command(dialect, path, folder, stl, gcode_dir, values, isolate),
                             folder, max(0.0, deadline - time.monotonic()))

            try:
                code, text = slice_it()
                if isolate and code != 0 and NO_DATADIR in text:
                    isolate = False
                    warnings.append(
                        f"{name} does not accept `--datadir`, so it was run without a "
                        f"temporary settings folder and may have read or written your own "
                        f"slicer settings")
                    code, text = slice_it()
            except SlicerError as exc:
                cut = cut or exc.timed_out
                rows[body] = _unmeasured(str(exc))
                continue
            gcode = os.path.join(gcode_dir, "plate_1.gcode")
            if code != 0 or not os.path.isfile(gcode):
                rows[body] = _unmeasured(_why_failed(code, text, gcode_dir))
                continue
            with open(gcode, encoding="utf-8", errors="replace") as found:
                read = read_gcode(found.read())
        rows[body] = dict(measured=True, **figures(read, settings, name))
        if not used:
            used, said = settings_used(dialect, read, settings)
            warnings += said
    measured = [b for b, r in rows.items() if r.get("measured")]
    out = {"measured": bool(measured), "status": "MEASURED" if measured else "NOT MEASURED",
           "slicer": name, "program": path, "bodies": rows, "settings_used": used,
           "warnings": warnings}
    if cut:
        out["cut_short"] = True
    lines = [f"Slicer: {name}, each body sliced alone as it stands (+Z up)"]
    lines += [_body_words(b, r) for b, r in rows.items()]
    if used:
        yours = [f"{n} {_said(u['value'])}" for n, u in used.items()
                 if u["from"] != "the slicer's own default"]
        theirs = [f"{n} {_said(u['value'])}" for n, u in used.items()
                  if u["from"] == "the slicer's own default"]
        text = "Settings stated: " + (", ".join(yours) or "none")
        if theirs:
            text += ". The slicer's own defaults: " + ", ".join(theirs)
        lines.append(text)
    if measured:
        lines.append("Speeds, accelerations, temperatures, start G-code and the machine are "
                     "the slicer's own defaults, not this person's printer, and the time "
                     "depends on them")
    lines += warnings
    out["summary"] = ". ".join(lines)
    return out


def _said(value):
    if isinstance(value, bool):
        return "on" if value else "off"
    return f"{value:g}" if isinstance(value, (int, float)) else str(value)
