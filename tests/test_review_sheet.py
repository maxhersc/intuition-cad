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
#: Scratch renders the silhouette cases write. Removed in `cleanup()` as well
#: as in their own `finally`, because a case that dies part way through would
#: otherwise leave a stray PNG in the project root — and unlike everything in
#: ALL_PATHS these names are not gitignored, so it would show up as an untracked
#: file in somebody's next commit.
SCRATCH = [llm.REFERENCE_PATH.with_name(n) for n in
           ("empty-view.png", "gradient-view.png", "flat-view.png")]


def stub(path, label):
    img = Image.new("RGB", (1280, 720), (70, 90, 120))
    draw = ImageDraw.Draw(img)
    draw.ellipse((440, 160, 840, 560), fill=(230, 230, 235))
    draw.text((60, 60), f"fusion {label} view", fill=(255, 255, 255))
    img.save(path)


def cleanup():
    for path in ALL_PATHS + SCRATCH:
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
            # Five cells — four shaded views plus the OUTLINE — so three rows.
            check("the grid is cell size + gutter, one row per pair",
                  im.size == (1284, 1088), str(im.size))
    _labels = [label for label, _src in llm._sheet_cells(llm._fresh_views())]
    check("the four shaded views come first, in the order the inspector is told",
          _labels[:4] == ["ISO", "FRONT", "RIGHT", "TOP"], f"{_labels}")

    section("the OUTLINE cell — the one the shaded views cannot be")
    # Shading is what HIDES an outline: a grey solid on a grey sky reads as a
    # soft blob, and the judgement this project keeps failing to make — is the
    # silhouette the one the plan committed to — is a judgement about exactly
    # that. So one cell has the silhouette and nothing else in it.
    check("a sheet of readable renders carries an outline cell",
          "OUTLINE" in _labels, f"{_labels}")
    check("  ...taken from the FRONT view, which is the profile",
          _labels.index("OUTLINE") == 4, f"{_labels}")
    _outline = dict(llm._sheet_cells(llm._fresh_views()))["OUTLINE"]
    _levels = _outline.convert("L").histogram()
    check("  ...and it is black on white, not a shaded picture",
          sum(_levels[16:240]) < 0.02 * sum(_levels),
          f"{sum(_levels[16:240])} of {sum(_levels)} pixels are mid-grey — "
          f"an outline cell that is still shaded is the cell not working")
    _dark = sum(_levels[:128]) / float(sum(_levels))
    check("  ...covering the part of the frame the part actually fills",
          0.05 < _dark < 0.6, f"{_dark:.1%} dark")

    # THE GUARD, which is the D0 rule applied to a picture: an extraction that
    # did not work must produce NO cell rather than a black rectangle
    # presented to a reviewer as the part's outline.
    _empty = llm.REFERENCE_PATH.with_name("empty-view.png")
    Image.new("RGB", (1280, 720), (70, 90, 120)).save(_empty)
    try:
        check("an empty viewport yields no outline at all",
              llm._silhouette(_empty, (640, 360)) is None)
        Image.new("RGB", (1280, 720), (20, 20, 20)).save(_empty)
        check("  ...and so does a frame with no background left in it",
              llm._silhouette(_empty, (640, 360)) is None)
        # THE OTHER END OF THE BAND, and it needs its own case: both frames
        # above come out at ZERO coverage, so a guard that had lost its upper
        # bound still caught them. This one is 94% "part" — a sky border wide
        # enough to sample cleanly and everything inside it dark — which is
        # what a failed background model produces, and what would otherwise be
        # handed to a reviewer as a black rectangle labelled OUTLINE.
        _almost = Image.new("RGB", (1280, 720), (215, 222, 232))
        ImageDraw.Draw(_almost).rectangle((16, 16, 1263, 703), fill=(40, 42, 48))
        _almost.save(_empty)
        check("  ...and so does one the part supposedly fills to the edges",
              llm._silhouette(_empty, (640, 360)) is None)
        _empty.write_bytes(b"not a png")
        check("  ...and an unreadable file never raises",
              llm._silhouette(_empty, (640, 360)) is None)
    finally:
        _empty.unlink(missing_ok=True)

    # A GRADIENT SKY is Fusion's default, and a single sampled background
    # colour turns the bottom half of one into solid black. The background is
    # modelled per ROW, so both come out the same.
    _grad = llm.REFERENCE_PATH.with_name("gradient-view.png")
    _flat = llm.REFERENCE_PATH.with_name("flat-view.png")
    try:
        for _path, _grade in ((_grad, True), (_flat, False)):
            _img = Image.new("RGB", (800, 450))
            _px = _img.load()
            for _y in range(450):
                _t = _y / 449.0
                _px_row = ((int(210 - 60 * _t), int(220 - 60 * _t),
                            int(235 - 55 * _t)) if _grade else (220, 226, 235))
                for _x in range(800):
                    _px[_x, _y] = _px_row
            ImageDraw.Draw(_img).ellipse((300, 80, 500, 380), fill=(120, 130, 140))
            _img.save(_path)
        _g = llm._silhouette(_grad, (320, 180))
        _f = llm._silhouette(_flat, (320, 180))
        # NOT pixel-exact: the two renders resample slightly differently, so a
        # handful of pixels differ along the antialiased edge. The bound is set
        # by what the failure actually looks like rather than by taste —
        # measured, a SINGLE sampled background colour calls 83% of this
        # gradient frame "part", against 0.05% of the frame differing here.
        _da = list(_g.convert("L").get_flattened_data()) if _g else []
        _db = list(_f.convert("L").get_flattened_data()) if _f else []
        _diff = sum(1 for _x, _y in zip(_da, _db) if _x != _y)
        check("a gradient sky and a flat one give the same outline",
              _g is not None and _f is not None
              and _diff < 0.01 * len(_da),
              f"{_diff} of {len(_da)} pixels differ — a single sampled "
              f"background colour turns the bottom of a graduated sky into "
              f"solid part, which is 83% of the frame")
    finally:
        _grad.unlink(missing_ok=True)
        _flat.unlink(missing_ok=True)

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

    section("the reference photo becomes a WANTED cell")
    # Without this the photo reaches only the requirements stage, is compressed
    # into a text spec, and is then discarded — so on a "make me this" request
    # nothing ever compares the built part to the picture.
    now = time.time()
    for path in llm.RENDER_VIEW_PATHS.values():
        os.utime(path, (now, now))
    ref = llm.REFERENCE_PATH
    stub(ref, "reference")
    try:
        with_ref = llm.build_review_sheet(ref)
        if check("a sheet is still produced with a reference", with_ref is not None):
            with Image.open(with_ref) as im:
                ref_size = im.size
            without = llm.build_review_sheet(None)
            with Image.open(without) as im:
                plain_size = im.size
            # ON THE LABELS, not on the pixel height. "The sheet grew a row,
            # so the cell must be in it" stops being true the moment the row
            # has space — which is exactly what happened when the OUTLINE cell
            # landed — and it never said WHICH cell had been added either way.
            _with = [lbl for lbl, _s in llm._sheet_cells(llm._fresh_views(), ref)]
            _without = [lbl for lbl, _s in llm._sheet_cells(llm._fresh_views())]
            check("the reference is a cell of its own, labelled WANTED",
                  "WANTED" in _with and "WANTED" not in _without,
                  f"{_without} -> {_with}")
            check("  ...added at the end, so no other cell moves",
                  _with[:len(_without)] == _without, f"{_with}")
            check("width is unchanged, so cells stay the same size",
                  ref_size[0] == plain_size[0])
        check("a missing reference path is ignored, not fatal",
              llm.build_review_sheet(ref.with_name("nope.png")) is not None)
        check("review_image passes the reference through",
              llm.review_image(ref) == llm.REVIEW_SHEET_PATH)
    finally:
        ref.unlink(missing_ok=True)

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

raise SystemExit(report(min_checks=24))
