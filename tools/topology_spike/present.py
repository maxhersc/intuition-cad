"""Bring the spike's meshes into a project through the real server (`import`,
`build`, `render`, `view`, `measure`), as a client would."""
import shutil
import sys
from pathlib import Path

REPO = Path(sys.argv[1])
PROJECT = Path(sys.argv[2])
CASES = sys.argv[3:]
sys.path.insert(0, str(REPO))
import first_run  # noqa: E402

PROGRAMS = {
    "cantilever": '''P = {"wall_mm": 6}
# Topology spike: a cantilever held on its left face, loaded down at the
# bottom of its right end. 64 x 32 x 32 cells of 2 mm, 12 % material.
import_step("imports/cantilever.stl", name="Cantilever", kind="made")
add_body("Wall", Part.makeBox(P["wall_mm"], 84, 84, V(-P["wall_mm"], -10, -10)), kind="reference")
''',
    "bridge": '''P = {}
# Topology spike: a bridge on two supports at the bottom ends, loaded down at
# the middle of its top. 96 x 24 x 32 cells of 2 mm, 10 % material.
import_step("imports/bridge.stl", name="Bridge", kind="made")
add_body("SupportL", Part.makeBox(10, 58, 4, V(-2, -5, -4)), kind="reference")
add_body("SupportR", Part.makeBox(10, 58, 4, V(184, -5, -4)), kind="reference")
''',
}

PROJECT.mkdir(parents=True, exist_ok=True)
(PROJECT / "parts").mkdir(exist_ok=True)
(PROJECT / "imports").mkdir(exist_ok=True)
for case in CASES:
    shutil.copy(Path(__file__).parent / f"{case}.stl", PROJECT / "imports" / f"{case}.stl")
    (PROJECT / "parts" / f"{case}.py").write_text(PROGRAMS[case])

client = first_run._Client(first_run.server_command(PROJECT / ".ws"), PROJECT, PROJECT / "server.log")
client.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                              "clientInfo": {"name": "topology-spike", "version": "1"}}, 120)
for case in CASES:
    for tool, args, limit in (
            ("build", {}, 600),
            ("render", {"view": ["iso", "front", "top", "right"]}, 600),
            ("view", {}, 600),
            ("measure", {"query": "wall_thickness", "args": {"body": case.capitalize()}}, 300)):
        bad, text, _ = client.call(tool, limit, design=case, **args)
        print(f"== {case} {tool} {'FAILED' if bad else 'ok'}\n{text[:1500]}\n", flush=True)
client.close()
