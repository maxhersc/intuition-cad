"""llm.build_review_sheet / review_image — the four-view contact sheet.

Skips cleanly when Pillow is absent, which is the same condition under which
the feature itself degrades to the single ISO render.
"""

import os
import time

from _harness import check, report, section

import llm

try:
    from PIL import Image, ImageDraw
except ImportError:
    print("SKIP  Pillow not installed — review sheet degrades to the ISO render")
    print("      (install with: pip install -r requirements.txt)")
    raise SystemExit(0)

ALL_PATHS = [llm.RENDER_PATH, *llm.RENDER_VIEW_PATHS.values(), llm.REVIEW_SHEET_PATH]
PREEXISTING = {p: p.read_bytes() for p in ALL_PATHS if p.exists()}


def stub(path, label):
    img = Image.new("RGB", (1280, 720), (70, 90, 120))
    draw = ImageDraw.Draw(img)
    draw.ellipse((440, 160, 840, 560), fill=(230, 230, 235))
    draw.text((60, 60), f"fusion {label} view", fill=(255, 255, 255))
    img.save(path)


def cleanup():
    for path in ALL_PATHS:
        path.unlink(missing_ok=True)
    for path, data in PREEXISTING.items():
        path.write_bytes(data)


try:
    section("all four views present")
    stub(llm.RENDER_PATH, "iso")
    for name, path in llm.RENDER_VIEW_PATHS.items():
        stub(path, name.lower())
    sheet = llm.build_review_sheet()
    if check("a sheet is produced", sheet is not None):
        with Image.open(sheet) as im:
            check("2x2 grid at cell size + gutter", im.size == (1284, 724), str(im.size))

    section("stale ortho views are ignored")
    old = time.time() - 10_000
    for path in llm.RENDER_VIEW_PATHS.values():
        os.utime(path, (old, old))
    llm.REVIEW_SHEET_PATH.unlink(missing_ok=True)
    check("leftovers from an earlier run are not stitched in",
          llm.build_review_sheet() is None)
    check("review_image falls back to the ISO render",
          llm.review_image() == llm.RENDER_PATH)

    section("a partial set still works")
    now = time.time()
    os.utime(llm.RENDER_VIEW_PATHS["FRONT"], (now, now))
    check("ISO + one ortho view still makes a sheet",
          llm.build_review_sheet() == llm.REVIEW_SHEET_PATH)

    section("no renders at all")
    for path in ALL_PATHS:
        path.unlink(missing_ok=True)
    check("build_review_sheet returns None", llm.build_review_sheet() is None)
    check("review_image returns None", llm.review_image() is None)

    section("an unreadable render never raises")
    llm.RENDER_PATH.write_bytes(b"not a png")
    for path in llm.RENDER_VIEW_PATHS.values():
        path.write_bytes(b"not a png")
    check("corrupt files degrade to the ISO path, no exception",
          llm.review_image() == llm.RENDER_PATH)
finally:
    cleanup()

raise SystemExit(report(min_checks=8))
