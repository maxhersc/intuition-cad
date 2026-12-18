"""The fast renderer draws the pictures of the reference rasteriser
(`kernel/athena_kernel/render.py`): every view, a section, a pose, labels, a
small size, a hollow body, touching bodies and an edited design are drawn by
`_draw_reference` (`AI_CAD_RENDER_REFERENCE=1`, one triangle at a time) and by
`_draw`, in two kernels, and compared pixel by pixel.

THE TOLERANCE (2026-12-18). Until then the pin was byte-for-byte. `_draw` now
solves each row of a triangle for its two ends instead of testing every pixel,
and compares depths as integers: the same plane, computed in another order. A
canvas pixel whose middle lies EXACTLY on an edge, or where two surfaces are
equally near, can then fall the other way by the last bit. On two real designs
26 of 28 pictures were still byte-for-byte the old renderer's, and in the other
two ONE canvas pixel differed (18 pixels of the finished picture once scaled
down, by at most 22 of 255). So a picture may differ in at most `MAX_PIXELS` of
its pixels, none by more than `MAX_LEVELS`.

Also: a finished picture kept for an unchanged view is the file drawn before,
and is never given for a design, colour or option that changed.

SKIPS when no kernel is installed.
"""
import io
import os
import tempfile
from pathlib import Path

from _harness import check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["AI_CAD_KERNEL_UNFENCED"] = "1"   # the last section asks `render` itself
import program_recipe as pr  # noqa: E402
from PIL import Image, ImageChops  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-render-speed-"))
CODE = '''
P = {"module": 1.5}
ops.gear_train(teeth="12, 36/12, 36", module_mm=P["module"], thickness_mm=6,
               frame_thickness_mm=4, angles_deg="0, 0", name_prefix="Gear")
'''
#: Pixels of a finished picture that may differ at all (a few canvas pixels),
#: and by how many of 255 levels.
MAX_PIXELS = 60
MAX_LEVELS = 64

SOLIDS = '''
shell = Part.makeSphere(20).cut(Part.makeSphere(15))          # a closed hollow
add_body("Hollow", shell)
add_body("Plinth", Part.makeBox(50, 50, 8, V(-25, -25, -28)))  # touches the ball
add_body("Cap", Part.makeBox(50, 50, 4, V(-25, -25, -32)))     # face to face with it
add_body("Cone", Part.makeCone(9, 0, 22, V(35, 0, -28)))
'''
CASES = {
    "views": ({v: None for v in ("iso", "front", "back", "left", "right", "top", "bottom")}, None),
    "section": ({"iso": None, "front": None}, {"section": {"axis": "z"}}),
    "pose": ({"iso": None}, {"pose": {"Gear1 axle": 30}}),
    "labels_small": ({"iso": None}, {"labels": True, "size": [400, 300]}),
    "one_body": ({"iso": None}, {"bodies": ["GearFrame"]}),
}


def start(reference):
    os.environ["AI_CAD_RENDER_REFERENCE"] = "1" if reference else "0"
    home = Path(tempfile.mkdtemp(dir=TMP))
    k = kernel_client.Kernel(autosave=home / "a.FCStd", log_path=home / "k.log",
                             home=home / "home", store=home / "store")
    k.start()
    k.request("new_document")
    reply = pr.run(CODE, lambda s: k.request("execute_script", script=s, timeout=300))
    assert reply.get("status") == "success", reply.get("error")
    return k


def same(a, b):
    """(pixels that differ, the largest difference) of two PNG files."""
    if a == b:
        return 0, 0
    one, two = (Image.open(io.BytesIO(x)).convert("RGB") for x in (a, b))
    if one.size != two.size:
        return 10 ** 9, 255
    r, g, b = ImageChops.difference(one, two).split()
    worst = ImageChops.lighter(ImageChops.lighter(r, g), b)
    return sum(worst.histogram()[1:]), worst.getextrema()[1]


def compare(name, a, b):
    """Every picture of *b* is the reference's *a*, within the tolerance."""
    apart = {v: same(a[v], b[v]) for v in a if a[v] and b.get(v)}
    print("  ", name, {v: d for v, d in apart.items() if d != (0, 0)} or "identical")
    check(f"{name}: every picture is the reference's, within {MAX_PIXELS} pixels",
          len(apart) == len(a) and all(n <= MAX_PIXELS and d <= MAX_LEVELS
                                       for n, d in apart.values()), str(apart))


def draw(k, tag, views, options):
    paths = {v: str(TMP / f"{tag}-{v}.png") for v in views}
    reply = k.request("render", render=paths, timeout=300, **({"options": options} if options else {}))
    return reply, {v: Path(p).read_bytes() if Path(p).exists() else None for v, p in paths.items()}


ref, new = start(True), start(False)
section("reference and batched rasteriser")
for name, (views, options) in CASES.items():
    r1, a = draw(ref, f"ref-{name}", views, options)
    r2, b = draw(new, f"new-{name}", views, options)
    check(f"{name}: drew {len(views)} picture(s)", all(v is not None for v in a.values())
          and all(v is not None for v in b.values()), r2.get("error"))
    compare(name, a, b)
    if name == "views":
        _, again = draw(new, "new-views-again", views, options)
        check("a second picture of an unchanged design is the same file", again == b)
        shown = b

section("a kept picture is never given for another design")
ISO = {"iso": None}


def both(name, script):
    """Change the design in both kernels and compare its picture; the new one."""
    for k in (ref, new):
        reply = k.request("execute_script", script=script, timeout=300)
        check(f"{name}: the design changes", reply.get("status") == "success", reply.get("error"))
    _, a = draw(ref, "ref-edit", ISO, None)
    _, b = draw(new, "new-edit", ISO, None)
    compare(name, a, b)
    return b["iso"]


seen = [shown["iso"]]
seen.append(both("another material", "ops.set_material('brass', 'GearFrame')"))
seen.append(both("a body moved", "s = model.shape_of('GearFrame')\n"
                 "s.translate(App.Vector(0, 0, -9))\nmodel.set_shape('GearFrame', s)"))
seen.append(both("another design", pr.script_for(SOLIDS)))
check("each change is another picture", len(set(seen)) == len(seen))
views = {v: None for v in ("iso", "iso_below", "front", "top")}
for name, options in {"solids": None, "solids cut": {"section": {"axis": "x"}},
                      "solids cut between bodies": {"section": {"axis": "z", "at": -28}}}.items():
    _, a = draw(ref, "ref-solids", views, options)
    _, b = draw(new, "new-solids", views, options)
    compare(name, a, b)

section("what may be left out")
reply = new.request("execute_script", timeout=300, script='''
from athena_kernel import mesh, render
import FreeCAD as App
import Part
def closed(shape):
    return render._arrays(mesh.shape_mesh(shape, 0.1))[5]
box = Part.makeBox(10, 10, 10)
print(closed(box), closed(box.cut(Part.makeCylinder(2, 10, App.Vector(5, 5, 0)))),
      closed(Part.makeSphere(20).cut(Part.makeSphere(15))),
      closed(Part.makeCompound(box.Faces[:5])))
v, n, t, lines = mesh.shape_mesh(box, 0.1)
print(render._arrays((v, n, [(a, c, b) for a, b, c in t], lines))[5],
      render._arrays((v, n, [(t[0][0], t[0][2], t[0][1])] + t[1:], lines))[5])
''')
out = (reply.get("stdout") or "").split()
check("a box and a box with a hole are proved closed", out[:2] == ["True", "True"], out or reply.get("error"))
check("a hollow, an open shell, a solid inside out and one turned triangle are not",
      out[2:] == ["False"] * 4, out)
for k in (ref, new):
    k.stop() if hasattr(k, "stop") else None
raise SystemExit(report(min_checks=26))
