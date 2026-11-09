"""The Library page's 3-D previews, built by the real kernel (`part_mesh`).

SKIPs when no kernel is installed. What is load-bearing:

  * EVERY ENTRY WITH A SOLID HAS A PREVIEW: the library's own numbers, built
    by the same `parts.build` that `place_part` uses, tessellated into the
    file the app draws.
  * A PREVIEW TOUCHES NO DESIGN. It is built in no document, so a design open
    in the kernel is the same before and after a page of previews, and the
    design a run is working on is never activated, changed or saved by one.
  * A SOLID THAT CANNOT BE BUILT IS A FAILURE WITH A REASON, never a picture
    of something else.
"""

import json
import tempfile
from pathlib import Path

from _harness import check, report, section

import _kernel_harness as kh
import library_page as lp
import parts_library as pl

K = kh.K
LIB = pl.load()
SOLIDS = sorted(e for e, v in LIB.entries.items() if v.get("body") and v.get("status") != "proposed")
OUT = Path(tempfile.mkdtemp(prefix="athena-library-meshes-"))

section("a design is open while previews are built")
kh.fresh()
kh.ok("ops.extrude_rectangle(body_name='Plate', length_mm=40.0, width_mm=30.0, height_mm=5.0)")
before = K.request("get_state")["state"]


def objects():
    """Every object in the open document, Athena's or not: a body is not the
    only thing a leak would leave there."""
    reply = kh.run("import FreeCAD\nprint(sorted(o.Name for o in FreeCAD.ActiveDocument.Objects))")
    return (reply.get("stdout") or "").strip()


objects_before = objects()
check("the design has its plate", any(b["name"] == "Plate" for b in before.get("bodies", [])),
      before.get("bodies"))

section("every entry with a solid has a preview")
failed = []
for eid in SOLIDS:
    spec = lp.preview_spec(LIB, eid)
    reply = K.request("part_mesh", spec=spec, path=str(OUT / f"{eid}.json"), timeout=60)
    if reply["status"] != "success" or not (OUT / f"{eid}.json").exists():
        failed.append((eid, reply.get("error")))
check(f"all {len(SOLIDS)} solids are built", not failed and len(SOLIDS) > 200, failed[:5])

screw = json.loads((OUT / "iso-4762-m3.json").read_text())
body = screw["bodies"][0]
check("a preview is one body named after the part",
      len(screw["bodies"]) == 1 and body["name"] == LIB.entries["iso-4762-m3"]["name"], body["name"])
check("with triangles, a normal per vertex and its faces",
      body["triangles"] and len(body["normals"]) == len(body["vertices"]) and body["faces"],
      (len(body["vertices"]), len(body["normals"]), len(body["faces"])))
zs = body["vertices"][2::3]
spec = lp.preview_spec(LIB, "iso-4762-m3")
check("the screw is as long as the preview says, below its head (z 0)",
      abs(min(zs) + spec["length_mm"]) < 0.05, (min(zs), spec["length_mm"]))
nut = json.loads((OUT / "iso-4032-m3.json").read_text())["bodies"][0]
xs = nut["vertices"][0::3]
af = LIB.entries["iso-4032-m3"]["params"]
across = next((p["value"] for n, p in af.items() if "across_flats" in n or n == "s"), None)
check("a nut is as wide as its entry says, across corners at least its across-flats",
      across is None or max(xs) - min(xs) >= across - 0.01, (max(xs) - min(xs), across))

section("no design was touched")
after = K.request("get_state")["state"]
check("the open design's bodies are the same",
      [(b["name"], round(b.get("volume_mm3") or b.get("volume_cm3") or 0, 3)) for b in after.get("bodies", [])]
      == [(b["name"], round(b.get("volume_mm3") or b.get("volume_cm3") or 0, 3)) for b in before.get("bodies", [])],
      (after.get("bodies"), before.get("bodies")))
check("the document holds the same objects, Athena's or not", objects() == objects_before,
      (objects(), objects_before))
check("its timeline did not grow", len(after.get("timeline", [])) == len(before.get("timeline", [])),
      (len(after.get("timeline", [])), len(before.get("timeline", []))))

section("a solid that cannot be built is a failure with a reason")
broken = dict(spec, steps=[dict(spec["steps"][0], dia=-1.0)])
reply = K.request("part_mesh", spec=broken, path=str(OUT / "broken.json"), timeout=60)
check("refused", reply["status"] == "failure" and reply.get("error"), reply.get("error"))
check("and no file is written", not (OUT / "broken.json").exists())
reply = K.request("part_mesh", spec={}, timeout=60)
check("an empty spec is refused with the builder's own sentence",
      reply["status"] == "failure" and "no solid" in (reply.get("error") or ""), reply.get("error"))

if kh.SLOW:
    print("slow requests:", kh.SLOW)
raise SystemExit(report(min_checks=10))
