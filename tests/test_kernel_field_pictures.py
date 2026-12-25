"""`show` `field` and `graph` on the real kernel: from the solver's answer to the colour in the
picture (docs/sim/pictures.md). `test_field_pictures.py` holds the drawing against made-up fields;
here every field is one that is known by hand, solved, kept, drawn, and read back by its colour:

    a bar pulled              P / A, the same everywhere away from its ends
    a wall between two heats  a straight line from one to the other
    a channel                 the parabola of slow flow between two plates
    a flow round a body       its own probes, off centre on all three axes
    a block that warms        frame by frame against T = air + P/hA (1 - exp(-t hA / mc))
    an arm that swings        its place in each frame against the series

SKIPS when no kernel is installed. The fitted engine's part runs where OpenFOAM is found
(`AI_CAD_OPENFOAM`), else is skipped and said."""
import math
import os
import shutil
import tempfile
from pathlib import Path

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["AI_CAD_FIELDS_STRICT"] = "1"        # a field that cannot be kept fails here, and is not only missing

from _harness import check, report, section  # noqa: E402
from _kernel_harness import K, fresh, ok  # noqa: E402

import program_recipe as pr  # noqa: E402
from PIL import Image  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-field-kernel-"))
SRC = "brief: test input"
INK = (44, 49, 58)


def ask(query, **args):
    reply = K.request("measure", query=query, args=args, timeout=600)
    if reply["status"] != "success":
        return {"measured": False, "summary": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


def show(what="field", **options):
    return K.request("visual", what=what, folder=tempfile.mkdtemp(dir=TMP), timeout=240,
                     options={"size": [900, 640], **options})


def legend(picture):
    """[(rgb, share of the way up)] of the scale drawn at the right: the picture's own key."""
    w, h = picture.size
    x = next(x for x in range(w - 1, 0, -1) if sum(picture.getpixel((x, y)) == INK for y in range(0, h, 3)) > h / 8)
    ys = [y for y in range(h) if picture.getpixel((x, y)) == INK]
    top, foot = ys[0], ys[-1]
    return [(picture.getpixel((x - 5, y)), (foot - 1 - y) / (foot - top - 2)) for y in range(top + 1, foot)]


def value(picture, key, scale, x, y):
    """The number a pixel stands for, by the nearest colour of the picture's own key."""
    got = picture.getpixel((round(x), round(y)))
    share = min(key, key=lambda k: sum((a - b) ** 2 for a, b in zip(k[0], got)))[1]
    return scale[0] + share * (scale[1] - scale[0])


def flat(points, window, **options):
    """What the colours say at [(across, up), ...] mm of a flat cut whose frame is *window*."""
    reply = show(window=window, flat=True, **options)
    if not reply.get("visual"):
        raise AssertionError(reply.get("error"))
    got = reply["visual"]
    picture = Image.open(got["frames"][0]).convert("RGB")
    w, h = picture.size
    key = legend(picture)
    dark = [[sum(picture.getpixel((x, y))) < 540 for x in range(int(w * 0.87))] for y in range(h)]
    # the frame's corner is where a line that goes nearly all across meets one that goes all down
    rows = [y for y in range(h) if sum(dark[y]) > 0.6 * w]
    top, foot = rows[0], rows[-1]
    down = [x for x in range(int(w * 0.87)) if sum(dark[y][x] for y in range(top, foot + 1)) > 0.97 * (foot - top)]
    left, right = down[0], down[-1]
    if not (0.03 * w < left < 0.2 * w and 0.75 * w < right):
        raise AssertionError(f"the frame was not found: {left} to {right} of {w}, {top} to {foot} of {h}")
    (a0, b0), (a1, b1) = window
    return [value(picture, key, got["scale"], left + (a - a0) / (a1 - a0) * (right - left),
                  foot - (b - b0) / (b1 - b0) * (foot - top)) for a, b in points], got


section("a bar pulled: P / A")
fresh()
ok(pr.script_for('add_body("Bar", Part.makeBox(100, 20, 10))'))
STEEL = dict(E_gpa=200, poisson=0.3, yield_mpa=250, source=SRC)
pull = ask("stress", body="Bar", fixed=['faces(at="min x")'],
           loads=[{"faces": 'faces(at="max x")', "force_n": [4000, 0, 0]}], mesh_mm=5, **STEEL)
drawable = pull.get("drawable") or {}
check("the answer names, first, what can be drawn of it", list(pull)[0] == "drawable"
      and "von_mises" in drawable["fields"], pull.get("drawable"))
got, seen = flat([(40, 5), (60, 12), (85, 15)], [[0, 0], [100, 20]], field="stress_xx", section={"axis": "z", "at": 5},
                 range=[-40, 40])
check("20 MPa of pull along it, to 1 % of the scale", max(abs(v - 20) for v in got) < 0.8, got)
again = show(field="displacement", view="top")["visual"]
check("another view is drawn without a solve", again["seconds"] < 30 and "displacement" in " ".join(again["says"]),
      again["says"])
check("a movement drawn larger says how much", "times larger" in " ".join(again["says"]), again["says"])

section("a wall between two temperatures: a straight line")
wall = ask("thermal", body="Bar", k_w_mk=1, source=SRC, mesh_mm=5, temperatures=[
    {"faces": 'faces(at="min x")', "temp_c": 10}, {"faces": 'faces(at="max x")', "temp_c": 90}])
spots = [(5, 5), (25, 15), (50, 10), (75, 4), (95, 16)]
got, seen = flat(spots, [[0, 0], [100, 20]], field="temperature", section={"axis": "z", "at": 5})
check("each place has its own, to 1 % of the scale", max(abs(v - (10 + 0.8 * x)) for v, (x, _) in zip(got, spots)) < 0.8,
      list(zip(spots, got)))
check("and the scale is the wall's two", [round(v, 2) for v in seen["scale"]] == [10, 90], seen["scale"])

section("a block that warms, frame by frame")
fresh()
ok(pr.script_for('add_body("Block", Part.makeBox(20, 20, 20))'))
CP, AREA = 385, 2.4e-3
MC = 8e-6 * 8960 * CP
warm = ask("thermal", body="Block", k_w_mk=400, density_g_cm3=8.96, cp_j_kgk=CP, source=SRC, mesh_mm=10,
           heat=[{"body": "Block", "heat_w": 3}], convection=[{"faces": "faces()", "h_w_m2k": 20, "ambient_c": 20}],
           transient={"duration_s": 600, "step_s": 10, "start_c": 20, "limit_c": 40})
rise = 3 / (20 * AREA)


def hand(t):
    return 20 + rise * (1 - math.exp(-t * 20 * AREA / MC))


reply = show(video=True, seconds=1, fps=10, range=[20, 65])
film = reply.get("visual") or {}
check("it is drawn over its time", len(film.get("frames", [])) >= 10 and film["still"] is False, (warm["summary"], reply.get("error")))
off = []
for i in dict.fromkeys(film["order"]):
    picture = Image.open(film["frames"][i]).convert("RGB")
    t = float(film["titles"][i].split()[2])
    off.append(abs(value(picture, legend(picture), film["scale"], picture.size[0] * 0.42, picture.size[1] * 0.45) - hand(t)))
check("each frame has the temperature of the time written on it, to 2 % of the scale", max(off) < 0.8, off)
said = [film["titles"][i] for i in film["moments"]]
check("the agent is shown where the limit was passed", any("passes 40" in w for w in said), said)
graph = show("graph")["visual"]
check("the same as a graph, with no name of anything given", graph["says"][0].startswith("Block.max: 20 to "), graph["says"])

section("a channel: the parabola")
fresh()
ok(pr.script_for('add_body("Low", Part.makeBox(200, 10, 4, V(0, 0, -4)))\nadd_body("High", Part.makeBox(200, 10, 4, V(0, 0, 10)))'))
SLOW = {"name": "oil", "density_kg_m3": 900, "viscosity_pa_s": 0.1, "conductivity_w_mk": 0.13, "cp_j_kgk": 1900, "source": SRC}
MEAN = 0.05
duct = ask("flow", bodies=["Low", "High"], domain={"box": [[0, 0, -2], [200, 10, 12]]}, inlet_c=20, fluid=SLOW, source=SRC,
           fans=[{"side": "min x", "box": [[0, 0, 0], [0, 10, 10]], "flow_m3_h": MEAN * 1e-4 * 3600}],
           openings=[{"side": "max x"}],
           sides={"min y": "symmetry", "max y": "symmetry"}, cell_mm=[5, 10, 0.5], converge=False)
heights = [0.25, 1.25, 2.75, 5.25, 8.25, 9.25]
got, seen = flat([(150, z) for z in heights], [[100, 0], [200, 10]], field="speed", section={"axis": "y", "at": 5})
want = [6 * MEAN * z / 10 * (1 - z / 10) for z in heights]
check("the speed at six heights, to 2 % of the fastest", max(abs(a - b) for a, b in zip(got, want)) < 0.02 * 1.5 * MEAN,
      (list(zip(heights, got, want)), duct["summary"][:200]))

section("a flow round a body, against its own probes")
AIR = {"name": "air", "density_kg_m3": 1.2, "viscosity_pa_s": 1.8e-5, "conductivity_w_mk": 0.026, "cp_j_kgk": 1006,
       "source": SRC}
WEDGE = '''w = Part.Face(Part.makePolygon([V(0,-15,-10), V(40,-15,-10), V(0,-15,12), V(0,-15,-10)])).extrude(V(0,30,0))
add_body("Wedge", w)
add_body("Mast", Part.makeCylinder(4, 30, V(15,8,-10)))'''
SPOTS = [[-12, -8, 1], [52, 7, 6], [26, -11, 19], [14, 22, 1], [62, -12, -6]]
OPEN = dict(domain={"box": [[-80, -60, -60], [180, 60, 60]]}, inlet_c=25, fluid=AIR, converge=False, source=SRC,
            fans=[{"side": "min x", "flow_m3_h": 20 * 0.12 * 0.12 * 3600}], openings=[{"side": "max x"}],
            sides={f"{e} {a}": "symmetry" for e in ("min", "max") for a in "yz"}, probes=SPOTS)


def against_probes(m, near):
    for axis, name in enumerate("xyz"):
        a, b = (k for k in range(3) if k != axis)
        off = []
        for spot, probe in zip(SPOTS, m["probes"]):
            window = [[spot[a] - 20, spot[b] - 15], [spot[a] + 20, spot[b] + 15]]
            for field, want in ((f"velocity_{'xyz'[a]}", probe["velocity_m_s"][a]), ("pressure", probe["pressure_pa"])):
                got, seen = flat([(spot[a], spot[b])], window, field=field, section={"axis": name, "at": spot[axis]},
                                 result=m["drawable"]["result"])
                off.append(abs(got[0] - want) / (seen["scale"][1] - seen["scale"][0]))
        check(f"cut across {name}: speed and pressure at five places off its middle, to {near:.0%} of the scale",
              max(off) < near, [round(v, 4) for v in off])


fresh()
ok(pr.script_for(WEDGE))
m = ask("flow", cell_mm=5, time_limit_s=100, **OPEN)
check("the box engine's flow is kept", bool(m.get("drawable")), m["summary"][:300])
against_probes(m, 0.015)
stream = show(streamlines=True)["visual"]
check("its paths are drawn", "speed" in stream["says"][0], stream["says"])
if m.get("settled") is False:
    check("what never settled is stamped so", "NOT SETTLED" in " ".join(stream["says"]), stream["says"])

section("the same with cells that follow the skin")
home = tempfile.mkdtemp(prefix="athena-field-foam-", dir="/tmp")
m = {"measured": False, "summary": "no OpenFOAM named"}
if os.environ.get("AI_CAD_OPENFOAM"):
    m = ask("flow", engine="fitted", time_limit_s=300, cores=2, minutes=8, max_iterations=300,
            detail=[{"body": "Wedge", "cell_mm": 2.5}, {"body": "Mast", "cell_mm": 2}], **OPEN)
    while m.get("status") == "RUNNING":
        m = ask("flow", job=m["job"]["id"], time_limit_s=60)
if not m.get("drawable"):
    print("SKIP  the fitted engine:", m["summary"][:200])
else:
    against_probes(m, 0.015)
    skin = show(field="pressure", view="left", result=m["drawable"]["result"])["visual"]
    check("the wind presses hardest on the face it meets", any("Pa at [" in w for w in skin["says"])
          and abs(float(skin["says"][0].split(" Pa at [")[1].split(",")[0])) < 1, skin["says"])

section("an arm that swings: where it is in each frame")
fresh()
ok(pr.script_for('''
add_body('Base', Part.makeBox(20, 20, 10, V(-10, -10, -20)))
add_body('Arm', Part.makeBox(100, 10, 10, V(0, -5, 0)), colour='#d02020')
make_part('BasePart', ['Base'], grounded=True)
make_part('ArmPart', ['Arm'])
joint('Turn', moving='ArmPart', fixed='BasePart', kind='revolute', origin=(0, 0, 0), axis='Z', range=(-180, 180))
'''))
ok("ops.set_material('steel')")
swing = ask("motion", duration_s=0.15, base="fixed", drive={"Turn": {"torque": 0.05, "source": SRC}})
if not swing.get("drawable"):
    print("SKIP  motion:", swing["summary"][:200])
else:
    film = show("replay", view="top", fps=20, slow=5)["visual"]
    says = show("graph", names=["Turn"])["visual"]["says"][0]
    print("     ", swing["summary"][:300], says)
    last = float(says.split(" to ")[1].split(" ")[0])


    def way(path):
        """The angle of the red arm in a picture from above, by its red pixels' long axis."""
        picture = Image.open(path).convert("RGB")
        dots = [(x, y) for y in range(0, picture.size[1], 2) for x in range(0, picture.size[0], 2)
                if (p := picture.getpixel((x, y)))[0] > 90 and p[0] > 2 * p[1] and p[0] > 2 * p[2]]
        mx, my = (sum(d[i] for d in dots) / len(dots) for i in (0, 1))
        xx, yy, xy = (sum((d[i] - (mx, my)[i]) * (d[j] - (mx, my)[j]) for d in dots) for i, j in ((0, 0), (1, 1), (0, 1)))
        return math.degrees(0.5 * math.atan2(-2 * xy, xx - yy))
    n = len(film["order"])
    end = way(film["frames"][film["order"][-1]])
    half = way(film["frames"][film["order"][n // 2]])
    t = (n // 2) / (n - 1)
    check("at the end it stands at the angle of the series, turned the right way", abs((end - last + 90) % 180 - 90) < 2,
          (end, last))
    check("half way it is where a steady torque has it: the square of the time", abs(
        (half - last * t * t + 90) % 180 - 90) < 2.5, (half, last * t * t))

section("a result of a design that has changed")
ok(pr.script_for('add_body("Bar", Part.makeBox(100, 20, 10))'))
reply = show(result=drawable["result"], field="von_mises")
check("the same bar again is the same design", "NOT THE DESIGN" not in " ".join((reply.get("visual") or {"says": ["?"]})["says"]),
      reply.get("error") or reply["visual"]["says"])
ok(pr.script_for('add_body("Bar", Part.makeBox(100, 20, 12))'))
reply = show(result=drawable["result"], field="von_mises")
check("changed, it is drawn when it is named, and stamped", "NOT THE DESIGN AS IT IS NOW" in " ".join(
    (reply.get("visual") or {"says": []})["says"]), reply.get("error"))
reply = show()
check("not named, it is not taken for this one's", not reply.get("visual") and "run" in str(reply.get("error")),
      str(reply.get("error"))[-300:])

shutil.rmtree(TMP, ignore_errors=True)
shutil.rmtree(home, ignore_errors=True)
raise SystemExit(report(min_checks=20))
