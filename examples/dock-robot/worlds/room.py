"""The room both worlds share, made here from arrays: change it, or load one somebody modelled with
`w.add("things/room.glb")`. Metres; the dock's wall is at the origin, facing +X."""
import mujoco
import numpy as np

STOOLS = {"stool": {"design": "parts/stool.py", "at_mm": [1500, 950, 0]},
          "stool2": {"design": "parts/stool.py", "at_mm": [2300, -1150, 0], "yaw_deg": 30}}


def block(low, high, colour, picture=None):
    """A box from corner to corner, as arrays `w.add` takes."""
    a, b = np.array(low, float), np.array(high, float)
    v, f, uv = [], [], []
    for k in range(3):
        for side in (0, 1):
            i, j = (k + 1) % 3, (k + 2) % 3
            c = np.zeros((4, 3))
            c[:, k] = b[k] if side else a[k]
            c[:, i], c[:, j] = np.array([a[i], b[i], b[i], a[i]]), np.array([a[j], a[j], b[j], b[j]])
            n = len(v)
            v.extend(c)
            uv.extend([[0, 1], [1, 1], [1, 0], [0, 0]])
            f.extend([[n, n + 1, n + 2], [n, n + 2, n + 3]] if side else [[n, n + 2, n + 1], [n, n + 3, n + 2]])
    return {"v": np.array(v), "f": np.array(f), "uv": np.array(uv, float), "colour": colour, "picture": picture}


def boards(rng, n=512):
    """A floor of boards, drawn here; a photograph is `Image.open(w.file("floor.jpg"))`."""
    y, x = np.mgrid[0:n, 0:n]
    row = y // 64
    shade = rng.uniform(0.8, 1.05, 64)[(row * 7 + (x + row * 171) // 200) % 64] + 0.03 * np.sin(x / 9 + 3 * np.sin(y / 5))
    shade[(y % 64) < 2] *= 0.6
    return np.clip(np.dstack([shade * 190, shade * 150, shade * 105]), 0, 255).astype(np.uint8)


def person():
    """Somebody, in blocks."""
    shirt, legs, skin = (0.2, 0.35, 0.6), (0.15, 0.15, 0.2), (0.75, 0.55, 0.42)
    return [block((-.12, -.2, 0), (.12, -.04, .8), legs), block((-.12, .04, 0), (.12, .2, .8), legs),
            block((-.13, -.22, .8), (.13, .22, 1.4), shirt), block((-.09, -.09, 1.45), (.09, .09, 1.7), skin)]


def furnish(w):
    floor = w.spec.geom("table")
    t = w.spec.add_texture(name="boards", type=mujoco.mjtTexture.mjTEXTURE_2D, width=512, height=512, nchannel=3)
    t.data = boards(w.rng).tobytes()
    m = w.spec.add_material(name="boards", texrepeat=[1, 1], texuniform=True)
    m.textures[int(mujoco.mjtTextureRole.mjTEXROLE_RGB)] = "boards"
    floor.material = "boards"
    paint = (0.82, 0.84, 0.8)
    w.add([block((-.35, -2, 0), (-.25, 2, 2.3), paint), block((-.35, 2, 0), (3.6, 2.1, 2.3), (.75, .78, .84)),
           block((-.35, -2.1, 0), (3.6, -2, 2.3), (.75, .78, .84)), block((3.5, -2, 0), (3.6, 2, 2.3), paint)], name="walls")
    w.add([block((-.24, 1.0, 0), (.45, 1.9, .42), (.35, .45, .4)), block((-.24, 1.0, .42), (-.05, 1.9, .8), (.35, .45, .4))],
          name="sofa")
    w.add([block((-.24, -1.6, 0), (.15, -.8, 1.5), (.45, .3, .2))], name="bookcase")
    # the light of a window and of the room, a little different in each run
    bright = w.rng.uniform(0.7, 1.15)
    w.spec.worldbody.add_light(pos=[1.5, 0, 2.2], dir=[-0.3, -0.45, -0.85], type=mujoco.mjtLightType.mjLIGHT_DIRECTIONAL,
                               diffuse=[0.5 * bright] * 3, castshadow=True)
    w.spec.visual.headlight.ambient = [0.4 * bright] * 3
    w.spec.visual.headlight.diffuse = [0.1] * 3
    w.spec.visual.quality.shadowsize = 1024                   # a small picture needs no finer shadows
