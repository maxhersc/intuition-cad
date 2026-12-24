"""A project folder, two hand-made machines and a way to run code on them, for the tests of robot
code and sensors (`test_dyn_programs`, `test_dyn_sensors`). No kernel. The call goes the way a real
one does: `controller_settings.for_call`, `controller_inputs.read`, then the engine.

    PENDULUM  `test_dyn_controller`'s: 100 g, 100 mm from a pivot about +y, level at 0
    WHEEL     a disc on a free axle about +z with J = 1e-4 kg m2: under a held torque its speed
              grows by torque dt / J a step and its angle by the new speed times dt
"""
import importlib.util
import os
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
KERNEL = HERE.parent / "kernel" / "athena_kernel"


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, KERNEL / f"{file}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


E = load("athena_dyn_engine", "dyn_engine")
C = load("athena_controller_inputs", "controller_inputs")

import controller_settings  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-robot-code-")).resolve()
os.chdir(TMP)           # MuJoCo writes its log where it runs


class Inputs:
    """`motion._Inputs`, without FreeCAD."""

    def __init__(self):
        self.guessed, self.notes = [], []

    def sourced(self, raw, what, positive=False, nonneg=False, vector=False):
        source = None
        if isinstance(raw, dict):
            source, raw = raw.get("source"), raw.get("value")
        return C._number(raw, what, positive), str(source or "guess: no source given")


def write(path, text):
    path = TMP / path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def part(name, mass=0.0, com=None, inertia=None, base=False):
    return {"name": name, "bodies": [], "mass_g": mass, "com_mm": com, "inertia_g_mm2": inertia,
            "base": base, "on_table": False}


def machine(*joints, parts, bodies=None):
    return {"folder": str(TMP), "bodies": bodies or {}, "loose": [], "links": [], "parts": list(parts),
            "joints": list(joints)}


def joint(name, axis, moving="Bob", fixed="Frame", motion="revolute", at=(0, 0, 0)):
    return {"name": name, "motion": motion, "moving": moving, "fixed": fixed, "axis": axis,
            "origin_mm": list(at), "min": None, "max": None}


PENDULUM = machine(joint("Pivot", "y"), parts=[
    part("Frame", base=True), part("Bob", 100.0, [100, 0, 0], [[10, 0, 0], [0, 10, 0], [0, 0, 10]])])
J = 1e-4
WHEEL = machine(joint("Axle", "z"), parts=[
    part("Frame", base=True), part("Bob", 100.0, [0, 0, 0], [[5e4, 0, 0], [0, 5e4, 0], [0, 0, J * 1e9]])])


def run(ctl, duration=0.5, on=PENDULUM, dt=0.0005, **more):
    """The engine's answer for *ctl*, a call's `controller`."""
    ctl = controller_settings.for_call({"controller": ctl}, folder=TMP)["controller"]
    joints = {j["name"]: {"motion": j["motion"]} for j in on["joints"]}
    parts = {p["name"]: p["name"] for p in on["parts"]}
    spec, _, _ = C.read(ctl, joints, {}, Inputs(), [], False, parts)
    got = E.simulate(on, {"dt_s": dt, "duration_s": duration, "collisions": False, "controller": spec, **more})
    got["words"] = "\n".join(C.lines(spec, got["controller"]))
    got["assumed"] = "\n".join(C.assumptions(spec, got["controller"]))
    return got


def value(got, name=None, what="value"):
    joints = got["series"]["joints"]
    return joints[name or next(iter(joints))][what]


def apart(a, b):
    """The most two series differ by; infinite if they are not as long."""
    return max(map(lambda x, y: abs(x - y), a, b), default=0.0) if len(a) == len(b) else float("inf")
