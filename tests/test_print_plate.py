"""The print-ready layout (`kernel/athena_kernel/print_plate.py`), with no kernel:
which side a piece rests on, the spacing on the bed, and the 3MF file."""
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from _harness import check, report, section

import print_settings
import importlib

plate = importlib.import_module("athena_kernel_print.print_plate")
TMP = Path(tempfile.mkdtemp(prefix="print-plate-"))


def prism(outline, height, cut):
    """A closed prism: *outline* (counter-clockwise) up Z, its caps cut into *cut*."""
    n = len(outline)
    points = [(x, y, 0.0) for x, y in outline] + [(x, y, height) for x, y in outline]
    tris = [(a, c, b) for a, b, c in cut] + [(a + n, b + n, c + n) for a, b, c in cut]
    for i in range(n):
        j = (i + 1) % n
        tris += [(i, j, j + n), (i, j + n, i + n)]
    return points, tris


def box(w, d, h):
    return prism([(0, 0), (w, 0), (w, d), (0, d)], h, [(0, 1, 2), (0, 2, 3)])


# an L of 40 x 30, 5 thick, 20 wide, standing as drawn on its 20-wide edge faces
ELL = prism([(0, 0), (40, 0), (40, 5), (5, 5), (5, 30), (0, 30)], 20,
            [(0, 1, 2), (0, 2, 3), (0, 3, 4), (0, 4, 5)])

section("measured on the mesh")
m = plate.measure(*box(10, 20, 30), (0, 0, 1), 45)
check("a box on its end: its end on the bed, nothing to support, its height",
      abs(m["bed_mm2"] - 200) < 1e-6 and m["support_mm3"] == 0 and abs(m["height_mm"] - 30) < 1e-9, m)
check("  ...and its volume", abs(plate.volume(*box(10, 20, 30)) - 6000) < 1e-6)
m = plate.measure(*ELL, (0, 1, 0), 45)
check("the L on its long leg needs no support", m["support_mm3"] == 0
      and abs(m["bed_mm2"] - 800) < 1e-6, m)
m = plate.measure(*ELL, (0, -1, 0), 45)
check("  ...upside down, the space under the leg is 35 x 20 x 25 mm",
      abs(m["support_mm3"] - 17500) < 1e-6 and abs(m["bed_mm2"] - 100) < 1e-6, m)
wedge = prism([(0, 0), (10, 0), (20, 10), (0, 10)], 5, [(0, 1, 2), (0, 2, 3)])
check("a face at exactly the angle is not counted, one past it is",
      plate.measure(*wedge, (0, 1, 0), 45)["support_mm3"] == 0
      and plate.measure(*wedge, (0, 1, 0), 44)["support_mm3"] > 0)

section("the side chosen")
up, m = plate.choose(*box(10, 20, 30))
check("a box lies on its largest side", abs(up[0]) == 1 and abs(m["bed_mm2"] - 600) < 1e-6, (up, m))
up, m = plate.choose(*ELL)
check("the L goes on a long leg: no support, the most on the bed", m["support_mm3"] == 0
      and abs(m["bed_mm2"] - 800) < 1e-6, (up, m))
rows = plate.turning(plate.unit((1, 2, 3)))
tilted = plate.turn(rows, box(10, 20, 30)[0])
flats = [plate.turn(rows, [n])[0] for n in ((1, 0, 0), (0, 1, 0), (0, 0, 1),
                                            (-1, 0, 0), (0, -1, 0), (0, 0, -1))]
up, m = plate.choose(tilted, box(10, 20, 30)[1], flats)
check("a box drawn at a slant is put flat by its own faces",
      abs(m["bed_mm2"] - 600) < 1e-3 and abs(m["height_mm"] - 10) < 1e-6, (up, m))
for want in [a for _, a in plate.AXES] + [plate.unit((1, -2, 0.5)), plate.unit((1e-9, 0, -1))]:
    got = plate.turn(plate.turning(want), [want])[0]
    check(f"turning takes {plate.label(want)} to up", max(abs(g - w) for g, w in
                                                         zip(got, (0, 0, 1))) < 1e-8, got)
spun = plate.turn(((0.8, -0.6, 0), (0.6, 0.8, 0), (0, 0, 1)), box(30, 10, 5)[0])
_, size = plate.grounded(plate.squared(spun))
check("a piece at an angle on the bed is squared to it",
      sorted(round(c, 3) for c in size) == [5, 10, 30], size)

section("on the bed")


def apart(sizes, plates, gap):
    for put in plates:
        rects = [(x, y, x + (sizes[i][1] if t else sizes[i][0]),
                  y + (sizes[i][0] if t else sizes[i][1])) for i, x, y, t, _ in put]
        for a in range(len(rects)):
            for b in rects[a + 1:]:
                r = rects[a]
                if not (r[2] + gap <= b[0] + 1e-6 or b[2] + gap <= r[0] + 1e-6
                        or r[3] + gap <= b[1] + 1e-6 or b[3] + gap <= r[1] + 1e-6):
                    return False
    return True


sizes = [(w, d, 10) for w in (20, 35, 60) for d in (15, 50, 90)] * 3
got = plate.arrange(sizes, (180, 180, 180))
check("every piece is placed once", sorted(i for p in got for i, *_ in p) == list(range(27)))
check("  ...none closer than the gap", apart(sizes, got, plate.GAP_MM))
check("  ...on more than one bed, all inside the edge", len(got) > 1 and all(
    x >= 5 - 1e-6 and y >= 5 - 1e-6
    and x + (sizes[i][1] if t else sizes[i][0]) <= 175 + 1e-6
    and y + (sizes[i][0] if t else sizes[i][1]) <= 175 + 1e-6 and fits
    for p in got for i, x, y, t, fits in p), got)
check("with no bed stated, one plate, apart", len(plate.arrange(sizes)) == 1
      and apart(sizes, plate.arrange(sizes), plate.GAP_MM))
got = plate.arrange([(300, 20, 5), (20, 20, 5)], (180, 180, None))
check("a piece longer than the bed is kept, on a plate of its own, and said not to fit",
      len(got) == 2 and [f for p in got for i, *_, f in p if i == 0] == [False]
      and [f for p in got for i, *_, f in p if i == 1] == [True], got)
check("a piece taller than the bed's height does not fit",
      plate.arrange([(20, 20, 200)], (180, 180, 180))[0][0][4] is False)
check("a long piece is turned to fit a narrow bed",
      plate.arrange([(150, 20, 5)], (60, 200, None))[0][0][3:] == (True, True))
for bad in ([180], "180", [0, 5], [True, 5]):
    try:
        plate.bed_of(bad)
        check(f"a bed of {bad!r} is refused in words", False)
    except ValueError as exc:
        check(f"a bed of {bad!r} is refused in words", "bed_mm" in str(exc))

section("the file")
pieces = [{"names": ["Leg <a>"], "points": ELL[0], "triangles": ELL[1], "flats": [], "closed": True},
          {"names": ["Lid", "Pin"], "points": box(10, 20, 30)[0], "triangles": box(10, 20, 30)[1],
           "flats": [], "closed": True}]
out = plate.lay_out(pieces, lambda n: str(TMP / f"p{n}.3mf"), (180, 180, 180), {1: (0, 0, 1)})
with zipfile.ZipFile(out["plates"][0]["path"]) as z:
    names, model = set(z.namelist()), ET.fromstring(z.read("3D/3dmodel.model"))
ns = {"m": "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"}
check("a 3MF's three parts", names == {"[Content_Types].xml", "_rels/.rels", "3D/3dmodel.model"})
check("  ...in millimetres, one named object a piece", model.get("unit") == "millimeter"
      and sorted(o.get("name") for o in model.findall(".//m:object", ns)) == ["Leg <a>", "Lid + Pin"])
low, vols = [], []
for o in model.findall(".//m:object", ns):
    pts = [tuple(float(v.get(a)) for a in "xyz") for v in o.findall(".//m:vertex", ns)]
    tris = [tuple(int(t.get(a)) for a in ("v1", "v2", "v3")) for t in o.findall(".//m:triangle", ns)]
    low.append(min(p[2] for p in pts))
    signed = sum((pts[a][0] * (pts[b][1] * pts[c][2] - pts[b][2] * pts[c][1])
                  - pts[a][1] * (pts[b][0] * pts[c][2] - pts[b][2] * pts[c][0])
                  + pts[a][2] * (pts[b][0] * pts[c][1] - pts[b][1] * pts[c][0])) / 6
                 for a, b, c in tris)
    vols.append(round(signed, 1))
check("  ...on the bed, whole, and not mirrored or inside out", low == [0, 0]
      and sorted(vols) == [6000, 6500], (low, vols))
rows = {p["bodies"][0]: p for p in out["plates"][0]["pieces"]}
check("the side asked for is kept and said", rows["Lid"]["up"] == "+z"
      and not rows["Lid"]["chosen"] and rows["Leg <a>"]["chosen"], rows)

section("the printer's bed in project.toml, and the slicer")
_, notes = print_settings.merge({}, {"bed_mm": [256, 256], "layer_mm": 0.2})
check("`bed_mm` in [print] is no stray print setting", notes == [], notes)
found = print_settings.slicer.find
print_settings.slicer.find = lambda: (None, "no slicer was found")
said = print_settings.open_in_slicer([TMP / "p1.3mf"])
check("with no slicer it says so, and what opens the file", "Not opened" in said and "any slicer" in said)
import os
if os.name != "nt":            # the stand-in is a shell script
    fake = TMP / "fake-slicer"
    fake.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{TMP}/args.tmp"; mv "{TMP}/args.tmp" "{TMP}/args"\n')
    fake.chmod(0o755)
    print_settings.slicer.find = lambda: (str(fake), "")
    said = print_settings.open_in_slicer([TMP / "p1.3mf"])
    import time
    for _ in range(50):
        if (TMP / "args").exists():
            break
        time.sleep(0.1)
    check("with one, it is started on the file", "Opening in fake-slicer" in said
          and (TMP / "args").read_text().strip() == str(TMP / "p1.3mf"), said)
print_settings.slicer.find = found

raise SystemExit(report(min_checks=34))
