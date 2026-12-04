"""`render` with a view, a section, a pose and only some bodies, on the real
kernel (`kernel/athena_kernel/render.py`).

The 2026-12-04 diagnosis (`/Users/Shared/athena-bench/quality/DIAGNOSIS.md`):
every picture a model got of its design was ONE fixed iso of the outside.
Every gearbox was a closed box in its own picture (gears, shafts, bosses never
seen), the far side and the underside of every arm were never drawn, and a
machine was seen in one pose only. These shapes have answers known by hand:

    a closed box with a block inside it      the block cannot be seen from
                                             outside; a section through the
                                             middle shows it, and the faces
                                             the plane cut in the cut colour
    the same, `bodies: [Block]`              only the block is drawn
    a lid hinged on the box, pose 90 deg     a different picture from the
                                             closed lid, and the design is
                                             exactly as it was (read-only)
    a body or a joint that is not there,     refused with a sentence naming
    a pose outside the joint's limits        what there is
    `labels`                                 the names are written on it

SKIPS when no kernel is installed.
"""
import os
import tempfile
from pathlib import Path

from _harness import check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ.pop("AI_CAD_KERNEL_UNFENCED", None)

import llm  # noqa: E402
import program_recipe as pr  # noqa: E402
from PIL import Image  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-render-"))
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log",
                              home=TMP / "home", store=TMP / "store")
kernel_client.shared = lambda: KERNEL

DESIGN = '''
box = Part.makeBox(60, 40, 30).cut(Part.makeBox(54, 34, 27, V(3, 3, 3)))
box = box.fuse(Part.makeCylinder(5, 6, V(30, 40, 15), V(0, 1, 0)))   # a boss on the back
add_body("Box", box)
add_body("Block", Part.makeBox(20, 10, 10, V(20, 15, 3)))
add_body("Lid", Part.makeBox(60, 40, 3, V(0, 0, 30)))
make_part("Base", ["Box", "Block"], grounded=True)
make_part("Cover", ["Lid"])
joint("hinge", moving="Cover", fixed="Base", kind="revolute", origin=(0, 40, 30),
      axis="-X", range=(0, 120))
'''
r = llm.run_script_in_fusion(pr.script_for(DESIGN))
check("the design builds", r.get("status") == "success", (r.get("error") or "")[-600:])
before = llm.get_fusion_state()["state"]


def render(views, **options):
    paths = {v: str(TMP / f"{v}-{len(list(TMP.iterdir()))}.png") for v in views}
    reply = llm.send_request_to_fusion("render", render=paths, options=options or None,
                                       timeout=120)
    return reply, paths


def pixels(path):
    return list(Image.open(path).convert("RGB").getdata())


def cut_share(path):
    """The share of the picture in the cut colour (exact RGB is shaded, so by
    hue: red well above green and blue)."""
    px = pixels(path)
    hits = sum(1 for r, g, b in px if r > 150 and r - g > 70 and r - b > 90)
    return hits / len(px)


# ═════════════════════════════════════════════════════════════════════════════
section("Views")

reply, paths = render(["front", "back", "bottom", "iso_back_left"])
check("four named views are drawn, each its own file",
      reply.get("status") == "success" and all(Path(p).exists() for p in paths.values()),
      reply)
check("the back (with its boss) is not the front", pixels(paths["front"]) != pixels(paths["back"]))
reply, _ = render(["sideways"])
check("a view that does not exist is refused, naming the views",
      reply.get("status") != "success" and "iso_back_left" in (reply.get("error") or ""),
      reply.get("error"))

# ═════════════════════════════════════════════════════════════════════════════
section("A section shows what the outside hides")

whole, wp = render(["front"], hide=["Lid"])
cut, cp = render(["front"], section={"axis": "y"})
check("a section through the middle draws, and says where it cut and which side it kept",
      cut.get("status") == "success" and cut["drawn"]["section"] == {
          "axis": "y", "at": 23.0, "keep": "+"}, cut)   # the middle of y 0..46 (the boss)
check("the cut faces are drawn in their own colour; the uncut picture has none",
      cut_share(cp["front"]) > 0.05 and cut_share(wp["front"]) < 0.001,
      (cut_share(cp["front"]), cut_share(wp["front"])))
check("every body the plane leaves something of is drawn",
      set(cut["drawn"]["bodies"]) == {"Box", "Block", "Lid"}, cut.get("drawn"))
flat, fp = render(["top"], section={"axis": "z", "at": 8})
check("a section along z at 8 mm, seen from the top, cuts the walls and the block",
      flat.get("status") == "success" and flat["drawn"]["section"]["keep"] == "-"
      and cut_share(fp["top"]) > 0.05, flat.get("drawn"))
far, _ = render(["front"], section={"axis": "z", "at": 500, "keep": "+"})
check("a section that keeps nothing says so",
      far.get("status") != "success" and "nothing" in (far.get("error") or ""), far)

# ═════════════════════════════════════════════════════════════════════════════
section("Only some bodies; labels")

only, op = render(["iso"], bodies=["Block"])
check("`bodies` draws only those", only.get("status") == "success"
      and only["drawn"]["bodies"] == ["Block"], only.get("drawn"))
bad, _ = render(["iso"], bodies=["Gear"])
check("a body that is not there is refused, naming the bodies",
      bad.get("status") != "success" and "Block" in (bad.get("error") or ""), bad.get("error"))
plain, pp = render(["iso"], hide=["Lid"])
named, np_ = render(["iso"], hide=["Lid"], labels=True)
check("`labels` writes on the picture", pixels(pp["iso"]) != pixels(np_["iso"]))

# ═════════════════════════════════════════════════════════════════════════════
section("A pose, computed and never applied")

closed, cl = render(["front"])
opened, op2 = render(["front"], pose={"hinge": 90})
check("the lid at 90 deg is a different picture, and the pose is reported",
      opened.get("status") == "success" and pixels(cl["front"]) != pixels(op2["front"])
      and opened["drawn"]["pose"] == {"hinge": 90.0}, opened.get("drawn"))
off, _ = render(["front"], pose={"hinge": 200})
check("a pose outside the joint's limits is refused",
      off.get("status") != "success" and "limits" in (off.get("error") or ""), off.get("error"))
nojoint, _ = render(["front"], pose={"wrist": 10})
check("a joint that is not there is refused, naming the joints",
      nojoint.get("status") != "success" and "hinge" in (nojoint.get("error") or ""))
after = llm.get_fusion_state()["state"]
check("drawing changed nothing: the state is as it was", after == before)

KERNEL.stop()
raise SystemExit(report(min_checks=16))
