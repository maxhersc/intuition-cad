"""`show` on the real kernel: photos, videos and results (visual.py, photo.py, looks.py).

A picture for a person can lie in ways a number cannot: a collision drawn as if
nothing happened, a stress picture of a design that has since changed, a bend
drawn larger with nobody told. Each is pinned here on shapes with known answers:

    a painted body               drawn in its colour, and exported unchanged
    an arm that swings into a post   red in the frames where they share volume
    a stress result              shown while the design is the one analysed,
                                 refused after it changed, the factor stated
    a photo, a pose, a cut       the design is exactly as it was afterwards

SKIPS when no kernel is installed.
"""
import tempfile
from pathlib import Path

from _harness import check, report, section
from _kernel_harness import K, fresh, ok

import program_recipe as pr
from PIL import Image

TMP = Path(tempfile.mkdtemp(prefix="athena-show-kernel-"))
SMALL = [480, 320]


def build(code):
    return ok(pr.script_for(code))


def show(what, **options):
    folder = tempfile.mkdtemp(dir=TMP)
    return K.request("visual", what=what, folder=folder, timeout=240,
                     options={"size": SMALL, **options})


def error(reply):
    return "" if reply.get("visual") else str(reply.get("error"))


def share(path, test):
    """How much of a picture passes *test* on (r, g, b)."""
    picture = Image.open(path).convert("RGB")
    raw = picture.tobytes()
    pixels = list(zip(raw[0::3], raw[1::3], raw[2::3]))
    return sum(map(test, pixels)) / len(pixels)


def orange(p):
    return p[0] > 150 and p[0] > p[2] * 2 and p[1] > p[2]


def red(p):
    return p[0] > 140 and p[0] > p[1] * 2.2 and p[0] > p[2] * 2.2


section("a photo")
fresh()
DESIGN = '''
add_body("Post", Part.makeBox(20, 20, 60), colour="#3060d0")
add_body("Arm", Part.makeBox(60, 10, 10, V(40, 5, 25)), finish="matte")
paint(["Arm"], "orange")
make_part("Base", ["Post"], grounded=True)
make_part("Swing", ["Arm"])
joint("pivot", moving="Swing", fixed="Base", kind="revolute", origin=(95, 10, 30), axis="Z", range=(-90, 90))
'''
build(DESIGN)
before = K.request("get_state")["state"]
got = show("photo")
check("it is drawn", bool(got.get("visual")), got.get("error"))
photo = got["visual"]["frames"][0]
check("at the size asked", Image.open(photo).size == tuple(SMALL))
check("the painted body is in its colour", share(photo, orange) > 0.01, share(photo, orange))
check("the other in its own", share(photo, lambda p: p[2] > 90 and p[2] > p[0] * 1.5) > 0.01)
check("hidden, it is not there", share(show("photo", hide=["Arm"])["visual"]["frames"][0], orange) < 0.001)
posed = show("photo", pose={"pivot": 90})["visual"]["frames"][0]
check("a pose moves it", Image.open(posed).tobytes() != Image.open(photo).tobytes())
check("the design is as it was", K.request("get_state")["state"] == before)
for words, options in (("not a body", {"bodies": ["Nobody"]}), ("no view", {"view": "sideways"}),
                       ("`size`", {"size": [5, 5]})):
    check(f"what cannot be drawn is said: {words}", words in error(show("photo", **options)),
          error(show("photo", **options)))
check("a colour there is not is said in the program",
      "colour" in str(K.request("execute_script", script=pr.script_for(
          DESIGN.replace('"orange"', '"splodge"')), timeout=60).get("error")))

section("motion, and what runs into what")
got = show("motion", joints={"pivot": [0, 60]}, seconds=1)["visual"]
check("a video has its frames in order", len(got["frames"]) > 6 and got["order"][0] == 0, got["order"][:5])
check("clear, it says so and paints nothing red",
      "no collision" in " ".join(got["says"]) and max(share(f, red) for f in got["frames"]) < 0.002,
      got["says"])
build(DESIGN.replace("V(40, 5, 25)", "V(40, 25, 25)").replace("origin=(95, 10, 30)", "origin=(95, 30, 30)")
      .replace("60, 10, 10", "60, 10, 10").replace("Part.makeBox(20, 20, 60)", "Part.makeBox(45, 20, 60)"))
got = show("motion", joints={"pivot": [0, 60]}, seconds=1)["visual"]
says = " ".join(got["says"])
check("an arm that swings into the post is named with the pose", "COLLISION: " in says and "pivot = " in says,
      says)
reds = [share(f, red) for f in got["frames"]]
check("red in the frames where they meet and not before", reds[0] < 0.002 < 0.01 < max(reds), reds)
check("a joint that is not there is said", "no joint" in error(show("motion", joints=["knee"])))

section("round it, and apart")
got = show("turntable", seconds=0.5)["visual"]
check("the camera goes round", len({Image.open(f).tobytes() for f in got["frames"]}) == len(got["frames"]))
got = show("explode", seconds=0.5)["visual"]
check("it opens and closes again", got["order"][0] == 0 and got["order"][-1] == 0
      and max(got["order"]) == len(got["frames"]) - 1, got["order"])

section("a result")
check("with none, it says what to run", "run `simulate` `stress`" in error(show("stress")), error(show("stress")))
BAR = 'add_body("Bar", Part.makeBox(100, 10, 10))'
build(BAR)
load = dict(body="Bar", fixed=['faces(at="min x")'],
            loads=[{"faces": 'faces(at="max x")', "force_n": [0, 0, -100]}],
            E_gpa=70, poisson=0.33, yield_mpa=250, source="guess")
answer = K.request("measure", query="stress", args=load, timeout=200)
numbers = answer.get("measurement") or answer.get("result") or {}
if "NOT MEASURED" in str(numbers.get("status")):
    print("SKIP  no stress solver here:", numbers.get("reasons"))
else:
    got = show("stress", still=True)
    check("the last stress is drawn", bool(got.get("visual")), got.get("error"))
    says = " ".join(got["visual"]["says"])
    check("the peak and how much larger the bend is drawn are said",
          "von Mises" in says and "times larger" in says, says)
    picture = got["visual"]["frames"][0]
    check("yellow where it is held, violet where it is free", share(
        picture, lambda p: p[0] > 170 and p[1] > 200 and p[2] < 90) > 0.0005
          and share(picture, lambda p: p[1] < 60 < p[2]) > 0.01)
    video = show("stress", seconds=1)["visual"]
    check("as a video it bends and comes back", len(video["frames"]) >= 8 and video["order"][-1] == 0)
    build(BAR.replace("100, 10, 10", "100, 10, 12"))
    check("changed since, it is refused", "changed since" in error(show("stress", still=True)),
          error(show("stress", still=True)))
check("no heat was run, so none is shown", "`thermal`" in error(show("heat")))
check("and no motion", "`motion`" in error(show("replay")))

raise SystemExit(report(min_checks=22))
