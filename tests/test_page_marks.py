"""What a person marks on the design page, as the agent reads it (`page_marks.py`).

No kernel: the selectors come from a stand-in. The rules it keeps: a mark is
given once as new and said to be old after; a design edited since is said so;
a comment stays, a drawing is replaced by nothing when the page drops it.
"""
import base64
import tempfile
from pathlib import Path

from _harness import check, report, section  # noqa: E402

import page_marks  # noqa: E402
import project_files  # noqa: E402

PROJECT = Path(tempfile.mkdtemp(prefix="athena-marks-"))
(PROJECT / "parts").mkdir()
D = "parts/plate.py"
CODE = "add_body('Plate', Part.makeBox(1, 1, 1))\n"
(PROJECT / D).write_text(CODE)
SHA = project_files.sha(CODE)
PNG = "data:image/png;base64," + base64.b64encode(b"\x89PNG....").decode()


def select(picks):
    return [{"ok": True, "selector": f"faces(nth{p['index']})"} for p in picks]


def face(index, **info):
    return {"kind": "face", "body": "Plate", "index": index, "at": [1, 2, 3],
            "info": {"kind": "plane", "normal": [0, 0, 1], "area_mm2": 40, **info}}


section("nothing yet")
text, image = page_marks.read(PROJECT)
check("a person who marked nothing is said to have", "nothing" in text and image is None, text)

section("picked, pinned and drawn")
saved = page_marks.save(PROJECT, D, {
    "picks": [face(2), {"kind": "edge", "body": "Plate", "index": 4, "at": [0, 0, 0],
                        "info": {"kind": "circle", "radius_mm": 4, "length_mm": 25.13}}],
    "comments": [{"id": "a", "text": " make this\ndeeper ", "at": [5, 6, 7], "body": "Plate"},
                 {"id": "b", "text": "", "at": [0, 0, 0]},
                 {"id": "c", "text": "no place", "at": [float("nan"), 0, 0]}],
    "drawing": {"image": PNG, "over": [face(2)], "inside": [face(2), face(3, kind="cylinder", radius_mm=5,
                                                               concave=True)]},
    "joints": {"hinge": 30, "still": 0}}, SHA, select)
check("saved", saved["ok"] and saved["stamp"], saved)
text, image = page_marks.read(PROJECT)
check("a face in words, with its selector",
      'flat face facing the top (+Z), 40 mm²' in text and 'faces(nth2) on body "Plate"' in text, text)
check("an edge in words", "circular edge Ø8 mm" in text, text)
check("the comment, once, on one line; the empty and placeless ones are not kept",
      '1. "make this deeper" on Plate at x 5, y 6, z 7' in text and "2. \"" not in text, text)
check("inside the loop leaves out what the strokes pass over",
      text.split("Inside the loop they drew:")[1].count("faces(") == 1 and "hole Ø10 mm" in text, text)
check("the joints that were moved", "hinge 30" in text and "still" not in text, text)
check("the picture comes with it", image is not None and image.read_bytes().startswith(b"\x89PNG"))
check("the page is told they were read", page_marks.read_stamp(PROJECT, D) == saved["stamp"])
check("a page opened again draws the pin as sent", page_marks.kept(PROJECT, D)["comments"][0]["sent"])
check("read again, they are said to be old", "read this before" in page_marks.read(PROJECT, D)[0])

section("changed under them, and cleared")
(PROJECT / D).write_text(CODE + "# more\n")
check("a design edited since is said", "HAS CHANGED" in page_marks.read(PROJECT, D)[0])
page_marks.save(PROJECT, D, {"picks": [], "comments": []}, SHA, select)
text, image = page_marks.read(PROJECT, D)
check("cleared is nothing, with no picture", "nothing" in text and image is None, text)

raise SystemExit(report(min_checks=13))
