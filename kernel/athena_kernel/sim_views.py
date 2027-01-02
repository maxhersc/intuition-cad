"""The analyses the agent has run, written where the design page can play them.

The page's Run shows them; it measures nothing and runs nothing again. What is
written is what `kept_results` holds: the stress and temperature fields on the
analysed surface, and a motion's bodies placed frame by frame."""
import base64
import importlib
import json
import os
import struct

from . import kept_results

#: Frames of a motion kept for the page.
MOTION_FRAMES = 150
#: The air analyses: each is turned into what its player draws by `view(got)` in
#: `sim_view_<kind>.py`.
AIR = ("flow", "wing", "propeller")


def _b64(fmt, values):
    values = list(values)
    return base64.b64encode(struct.pack(f"<{len(values)}{fmt}", *values)).decode("ascii")


def _field(kind, got):
    from . import visual
    skin = visual._Skin(got)
    low = 0.0 if kind == "stress" else float(skin.values.min())
    top = float(visual.np.percentile(skin.values, 99.7)) if kind == "stress" else float(skin.values.max())
    return {"low": low, "top": max(top, low + 1e-9), "peak": float(skin.values.max()),
            "positions": _b64("f", skin.at.ravel().tolist()),
            "indices": _b64("I", skin.tris.ravel().tolist()),
            "values": _b64("f", skin.values.tolist()),
            "moved": None if skin.u is None else _b64("f", skin.u.ravel().tolist())}


def _motion(got):
    from . import visual
    times, moves = got["t_s"], {}
    first, last = float(times[0]), float(times[-1])
    for k in range(MOTION_FRAMES):
        for body, m in visual.moves_at(got, first + (last - first) * k / (MOTION_FRAMES - 1)).items():
            moves.setdefault(body, []).append([round(float(v), 5) for v in m.ravel()])
    return {"seconds": last - first, "moves": moves}


def sim_views(folder, stamp):
    """Write each analysis not yet written to `folder/<kind>.json`, stamped with
    the design's text as built, so a changed design is never shown an old one."""
    written = []
    for kind in ("world", "motion", "stress", "heat") + AIR:
        got, changed = kept_results.last(kind)
        if got is None or changed or got.get("written") == stamp:
            continue
        if kind == "motion" and got.get("world"):
            continue                 # shown in its world
        if kind in AIR:
            try:      # one that cannot be drawn does not stop the others
                data = importlib.import_module(f".sim_view_{kind}", __package__).view(got)
            except Exception:
                continue
        else:
            data = (_motion(got) if kind == "motion" else _field(kind, got) if kind != "world" else
                    {"world": got["name"], "checks": got["checks"], **got["view"]})
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"{kind}.json")
        with open(path + ".part", "w", encoding="utf-8") as out:
            json.dump({"kind": kind, "stamp": stamp, "names": got["names"], **data}, out)
        os.replace(path + ".part", path)
        got["written"] = stamp
        written.append(kind)
    return {"written": written}
