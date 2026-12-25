"""
visuals.py: `show`, pictures and videos for the PERSON.

`render` is how the agent sees a design; `show` is what it gives the person. The
kernel draws the frames (`kernel/athena_kernel/visual.py`: a studio-lit camera,
each body in its colour and finish); this module says what may be asked, and puts
a video's frames into an MP4 (H.264, which every phone, browser and chat plays)
with PyAV, or into a GIF when PyAV is not installed.

Files go to `build/show/` in the project. No model, no network.
"""
from __future__ import annotations

import json
from pathlib import Path

KINDS = ("photo", "turntable", "motion", "explode", "stress", "heat", "field", "graph", "replay")
FIELDS = ("view", "bodies", "hide", "pose", "section", "explode", "joints", "path", "together",
          "collisions", "seconds", "slow", "exaggerate", "backdrop", "caption", "captions",
          "still", "size", "result", "field", "range", "at", "mode", "mesh", "flat", "window",
          "streamlines", "video", "names", "file", "events")
#: how long the kernel may take over one request
TIMEOUT_S = 420

SHOW = {
    "name": "show",
    "description": (
        "A good-looking PICTURE or VIDEO of the design or of a test result, for the PERSON: "
        "studio light, soft shadows, each body in its own colour and finish. (`render` is the "
        "plain picture for you.) Written under `build/show/` in the project as a PNG or an MP4; "
        "you get the path and a still from it. GIVE THE PERSON THE FILE: send it with your "
        "client's own way to show a file if it has one, else its path. Worth doing when a design "
        "is finished, when a test found something, and whenever they ask to see it. `kind`: "
        "`photo` (default); `turntable`, a video going once round it; `motion`, a video of its "
        "joints moving through their ranges one after another, any two bodies that run into "
        "each other turned red and named in the answer (`joints` picks some, {name: [from, to]} "
        "their ranges, `together` all at once, `path` a list of poses {joint: value} to go "
        "through, such as a gait); `explode`, a video of it coming apart; `field`, "
        "FOR YOU AS MUCH AS FOR THEM: any solved result in colours you can read a number off (stress, "
        "temperature, displacement, mode shapes; air speed, pressure and temperature on a slice, on the "
        "skin, as streamlines), from any side, cut anywhere. It is drawn from what `simulate` kept (its "
        "answer's `drawable` names it: `result`), so another view never solves again. A list of "
        "`result`s, or of instants `at`, is one sheet on one scale; `video` makes it move. `graph`: "
        "`motion`, `coupled` or a script's log over time, any `names` together. `stress` and `heat` are "
        "the last such result as a video; `replay`, the machine moving as `simulate` motion or coupled "
        "computed it (`slow`: 5 is five times slower). Of a video you get the frames that matter with "
        "their times. A result of an older design is drawn only when named, and says so. Colours are the design's: "
        "`paint([bodies], \"orange\", finish=\"matte\")` or `add_body(.., colour=, finish=)` in its "
        "program; unpainted bodies get sensible ones. Changes nothing in the design."),
    "inputSchema": {"type": "object", "properties": {
        "kind": {"type": "string", "enum": list(KINDS)},
        "view": {"description": "Where the camera stands: hero (default), front, back, left, right, "
                                "top, three_quarter_left, back_left, back_right, low, high, or "
                                "[degrees about Z (-90 is the front), degrees above the floor].",
                 "anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "number"}}]},
        "pose": {"type": "object", "description": "photo, turntable: {joint: degrees or mm}."},
        "section": {"type": "object", "description": "photo, turntable, field: cut open, {axis: x | y | z, "
                                                     "at: mm, keep: '+' | '-'}."},
        "explode": {"type": "number", "description": "photo, turntable: how far apart, 1 is usual."},
        "joints": {"description": "motion: joint names, or {name: [from, to]}. Default: all.",
                   "anyOf": [{"type": "array", "items": {"type": "string"}}, {"type": "object"}]},
        "path": {"type": "array", "items": {"type": "object"},
                 "description": "motion: poses gone through in order."},
        "together": {"type": "boolean", "description": "motion: all joints at once."},
        "collisions": {"type": "boolean", "description": "motion: test each frame (default true)."},
        "bodies": {"type": "array", "items": {"type": "string"}, "description": "Only these."},
        "hide": {"type": "array", "items": {"type": "string"},
                 "description": "Leave these out, e.g. a lid."},
        "seconds": {"type": "number", "description": "A video's length, at most 20."},
        "slow": {"type": "number", "description": "replay: times slower than real."},
        "exaggerate": {"type": "number", "description": "field, stress: how many times larger "
                                                        "the movement is drawn; 1 is true size."},
        "still": {"type": "boolean", "description": "A picture instead of the video."},
        "backdrop": {"type": "string", "enum": ["light", "dark", "white"]},
        "caption": {"type": "string", "description": "photo, turntable: words in the corner."},
        "captions": {"type": "boolean", "description": "false: no words or scale on it."},
        "result": {"description": "field, graph, replay: a `drawable` result's name, or a list of them "
                                  "(side by side on one scale; a graph's lines together). Default: this "
                                  "design's last.",
                   "anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]},
        "field": {"type": "string", "description": "field: which of its `fields`. Of a `coupled` result also "
                                                   "`<run>.<field>`: every state that run was solved in."},
        "range": {"type": "array", "items": {"type": "number"},
                  "description": "field: [lowest, highest] of the scale. Default: from the result."},
        "at": {"description": "field, replay: seconds, \"start\", \"peak\", \"end\", or a list: the "
                              "instants drawn, or those of a video you are shown."},
        "mode": {"type": "integer", "description": "field: which mode of `modal` or `buckling`, from 1."},
        "mesh": {"type": "boolean", "description": "field: draw the elements or cells too."},
        "flat": {"type": "boolean", "description": "field: a cut square on, with axes in mm. Usual for air "
                                                   "with no `view`."},
        "window": {"description": "field, flat: [[low, low], [high, high]] mm to show, or \"all\"."},
        "streamlines": {"description": "field, air: true, how many, or {count, from: [[x, y, z], ...]}."},
        "video": {"type": "boolean", "description": "field: moving, not a picture: through its time, its load, "
                                                    "a list of results, or else round it."},
        "names": {"type": "array", "items": {"type": "string"},
                  "description": "graph: which lines. A wrong one is answered with those there are."},
        "file": {"type": "string", "description": "graph: a script's log (`log_file` of `run_code`)."},
        "events": {"type": "boolean", "description": "graph: mark what happened when."},
        "size": {"type": "array", "items": {"type": "number"},
                 "description": "[width, height] in pixels."}}},
}


def request(arguments: dict | None) -> tuple[str, dict, str]:
    """(kind, the kernel's options, what is wrong with the request)."""
    args = {k: v for k, v in dict(arguments or {}).items() if v is not None}
    kind = str(args.pop("kind", None) or "photo").strip().lower()
    if kind not in KINDS:
        return kind, {}, f"`kind` is one of {', '.join(KINDS)}, not {kind!r}"
    stray = [k for k in args if k not in FIELDS]
    if stray:
        return kind, {}, f"`show` has no {stray[0]!r}; it takes {', '.join(FIELDS)}"
    return kind, args, ""


def cut_tag(section) -> str:
    """`cut-y30`: a file's name says which cut it is, so the next one does not take its place."""
    if not section:
        return ""
    if isinstance(section, str):
        section = {"axis": section}
    at = section.get("at", section.get("at_mm"))
    where = f"{at:g}" if isinstance(at, (int, float)) else ""
    return "-".join(w for w in ("cut", f"{section.get('axis', '')}{where}") if w)


def at_tag(at) -> str:
    """`t20`, for the instants asked for."""
    rows = at if isinstance(at, list) else [] if at is None else [at]
    return "t" + "-".join(f"{v:g}" if isinstance(v, (int, float)) else str(v) for v in rows[:4]) if rows else ""


def logged(path: Path) -> list:
    """[[name, value], ...] of a script's log file (`script_run.Log`)."""
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue                    # the last line of a script that was stopped
        if isinstance(row, list) and len(row) == 2 and isinstance(row[0], str):
            rows.append(row)
    return rows


def sheet(frames: list[Path], widest: int = 1400):
    """A few frames of a video as one picture, in reading order. Each says its own time."""
    from PIL import Image
    pictures = [Image.open(p).convert("RGB") for p in frames]
    across = 1 if len(pictures) == 1 else 2 if len(pictures) <= 4 else 3
    w = min(pictures[0].size[0], widest // across)
    h = round(pictures[0].size[1] * w / pictures[0].size[0])
    out = Image.new("RGB", (w * across, h * -(-len(pictures) // across)), (255, 255, 255))
    for i, p in enumerate(pictures):
        out.paste(p.resize((w, h), Image.LANCZOS), (i % across * w, i // across * h))
    return out


def write_video(frames: list[Path], order: list[int], fps: int, stem: Path) -> Path:
    """The frames, in *order*, as `<stem>.mp4`, or `<stem>.gif` without PyAV."""
    try:
        import av
    except ImportError:
        return _write_gif(frames, order, fps, stem.with_suffix(".gif"))
    from PIL import Image
    out = stem.with_suffix(".mp4")
    part = out.with_name(out.name + ".part")
    first = Image.open(frames[0])
    try:
        with av.open(str(part), "w", format="mp4", options={"movflags": "+faststart"}) as box:
            stream = box.add_stream("libx264", rate=fps,
                                    options={"crf": "17", "preset": "medium"})
            stream.width, stream.height = first.size
            stream.pix_fmt = "yuv420p"
            for i in order:
                picture = Image.open(frames[i]).convert("RGB")
                for packet in stream.encode(av.VideoFrame.from_image(picture)):
                    box.mux(packet)
            for packet in stream.encode():
                box.mux(packet)
        part.replace(out)
    finally:
        part.unlink(missing_ok=True)
    return out


def _write_gif(frames, order, fps, out: Path) -> Path:
    from PIL import Image
    small = []
    for path in frames:
        picture = Image.open(path).convert("RGB")
        picture.thumbnail((800, 800))
        small.append(picture.quantize(128, dither=Image.Dither.FLOYDSTEINBERG))
    small[order[0]].save(out, save_all=True, append_images=[small[i] for i in order[1:]],
                         duration=max(20, round(1000 / fps)), loop=0)
    return out
