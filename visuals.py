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

from pathlib import Path

KINDS = ("photo", "turntable", "motion", "explode", "stress", "heat", "replay")
FIELDS = ("view", "bodies", "hide", "pose", "section", "explode", "joints", "path", "together",
          "collisions", "seconds", "slow", "exaggerate", "backdrop", "caption", "captions",
          "still", "size")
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
        "through, such as a gait); `explode`, a video of it coming apart; `stress` and `heat`, "
        "the last `simulate` stress or thermal result in colours on the part, bending as it was "
        "computed to (drawn larger, and the picture says how much); `replay`, the machine moving "
        "as the last `simulate` motion computed it (`slow`: 5 is five times slower). A result is "
        "refused once the design has changed since. Colours are the design's: "
        "`paint([bodies], \"orange\", finish=\"matte\")` or `add_body(.., colour=, finish=)` in its "
        "program; unpainted bodies get sensible ones. Changes nothing in the design."),
    "inputSchema": {"type": "object", "properties": {
        "kind": {"type": "string", "enum": list(KINDS)},
        "view": {"description": "Where the camera stands: hero (default), front, back, left, right, "
                                "top, three_quarter_left, back_left, back_right, low, high, or "
                                "[degrees about Z (-90 is the front), degrees above the floor].",
                 "anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "number"}}]},
        "pose": {"type": "object", "description": "photo, turntable: {joint: degrees or mm}."},
        "section": {"type": "object", "description": "photo, turntable: cut open, {axis: x | y | z, "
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
        "exaggerate": {"type": "number", "description": "stress: how many times larger the "
                                                        "movement is drawn; 1 is true size."},
        "still": {"type": "boolean", "description": "A picture instead of the video."},
        "backdrop": {"type": "string", "enum": ["light", "dark", "white"]},
        "caption": {"type": "string", "description": "photo, turntable: words in the corner."},
        "captions": {"type": "boolean", "description": "false: no words or scale on it."},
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
