"""`show`: what may be asked, and a video put together (visuals.py). No kernel.

The person asked for pictures and videos of designs and tests that look good
(2026-12-22). What could go wrong without a kernel: a request nobody can read is
drawn as something else, a file is written that no player opens, or a computer
without PyAV gets nothing at all.
"""
import builtins
import tempfile
from pathlib import Path

from _harness import check, report, section

import visuals
from PIL import Image

section("the request")
check("no kind is a photo", visuals.request({}) == ("photo", {}, ""))
kind, options, wrong = visuals.request({"kind": "Motion", "joints": ["a"], "pose": None})
check("a kind in any case, and nothing for what was not given",
      (kind, options, wrong) == ("motion", {"joints": ["a"]}, ""), (kind, options, wrong))
check("a kind there is not is said with the ones there are",
      "turntable" in visuals.request({"kind": "movie"})[2])
check("a field there is not is named", "'colour'" in visuals.request({"colour": "red"})[2])
props = set(visuals.SHOW["inputSchema"]["properties"])
check("every field the tool offers is one it takes, and the other way round",
      props - {"kind"} == set(visuals.FIELDS), props ^ set(visuals.FIELDS))
check("the kinds offered are the kinds drawn",
      visuals.SHOW["inputSchema"]["properties"]["kind"]["enum"] == list(visuals.KINDS))

section("the video")
TMP = Path(tempfile.mkdtemp(prefix="athena-show-test-"))
frames = []
for i, colour in enumerate(((220, 30, 30), (30, 200, 60), (30, 60, 220))):
    frames.append(TMP / f"{i}.png")
    Image.new("RGB", (320, 240), colour).save(frames[-1])
order = [0, 0, 1, 1, 2, 2, 1, 1]
try:
    import av
except ImportError:
    av = None
    print("SKIP  PyAV is not installed: no MP4 is tested")
if av:
    out = visuals.write_video(frames, order, 12, TMP / "a")
    with av.open(str(out)) as box:
        stream = box.streams.video[0]
        name, fmt = stream.codec_context.name, stream.codec_context.pix_fmt
        seen = [f.to_image().getpixel((160, 120)) for f in box.decode(video=0)]
    check("it is an MP4 every player opens: H.264, yuv420p",
          (out.suffix, name, fmt) == (".mp4", "h264", "yuv420p"), (out, name, fmt))
    check("every frame is there, in the order asked",
          [max(range(3), key=p.__getitem__) for p in seen] == order, seen)
    check("no half-written file is left", not list(TMP.glob("*.part")))

real = builtins.__import__


def without_av(name, *args, **kw):
    if name == "av":
        raise ImportError("no av")
    return real(name, *args, **kw)


builtins.__import__ = without_av
try:
    gif = visuals.write_video(frames, order, 12, TMP / "b")
finally:
    builtins.__import__ = real
with Image.open(gif) as picture:
    check("without PyAV it is a GIF that moves",
          gif.suffix == ".gif" and picture.is_animated and picture.info.get("loop") == 0, gif)

raise SystemExit(report(min_checks=7))
