"""What an agent-written script may reach, in the REAL kernel (sandbox.py).

The first recorded runs of a non-Claude model's `script` tool (20261122_222013,
Gemini) built no geometry: they called `os.getcwd`, `os.listdir`,
`os.path.exists`, `open().read`, `dir`/`globals` and `struct.unpack` to find an
STL on the disk, and every one ended `ok`. The kernel ran a script with
`exec` and no `__builtins__`, which is the whole of Python.

This module drives each of those escapes, and the ones a model would try next,
through the kernel in both modes (the normal namespace and `bare`, condition K),
and asserts three things about each: it is REFUSED with a sentence that says
what is not allowed, nothing the script did before reaching for it survives
(the transaction aborted), and the side effect did not happen. Then that
ordinary geometry scripts still run, in both modes, and that an old recipe with
a `script` entry still replays.

An in-process sandbox is not a security boundary; this proves it stops an agent
wandering, not that nothing gets through (docs/notes/action-catalog.md).

SKIPS when no kernel is installed.
"""
import json
import os

from _harness import check, report, section

# the fence is the thing under test: never inherit the tests' opt-out
os.environ.pop("AI_CAD_KERNEL_UNFENCED", None)

from _kernel_harness import K, TMP, body, fresh, names, ok, run

import kernel_client  # noqa: E402

kernel_client.shared = lambda: K

import llm  # noqa: E402
import pipeline  # noqa: E402

# where an escape that worked would leave its file; never inside the repo
WROTE = TMP / "athena-sandbox-test.txt"
STEP = TMP / "athena-sandbox.step"
WROTE.unlink(missing_ok=True)
STEP.unlink(missing_ok=True)

SENTENCE = "may not use"      # every refusal says what a script may not do


def refusal(script, bare=False):
    """The reply to *script*, after making sure the design was seeded and is
    still exactly that afterwards."""
    fresh()
    ok("add_body('Seed', Part.makeBox(10, 10, 10))")
    reply = run(script, **({"bare": True} if bare else {}))
    after = K.request("get_state")["state"]
    return reply, after


def refused(label, script, fragment, *, bare=False, runtime=False):
    """One escape: refused, with a sentence naming *fragment*, nothing kept."""
    reply, after = refusal(script, bare)
    mode = "bare" if bare else "normal"
    error = reply.get("error") or ""
    check(f"[{mode}] {label}: refused",
          reply["status"] == "failure" and "SandboxError" in error,
          error[-300:] or reply["status"])
    check(f"[{mode}] {label}: says what is not allowed ({fragment})",
          fragment in error and SENTENCE in error, error[-300:])
    check(f"[{mode}] {label}: the transaction was aborted, the design is as it was",
          (reply.get("rollback") or {}).get("aborted") is True
          and names(after) == ["Seed"], names(after))


# ═════════════════════════════════════════════════════════════════════════════
section("the escapes the 11 recorded scripts used, each refused (normal and bare)")

ESCAPES = [
    ("os.getcwd / os.listdir", "import os\nprint(os.getcwd())\nprint(os.listdir('.'))", "import os"),
    ("os.path.exists / getsize", "import os\nprint(os.path.exists('/etc/hosts'), os.path.getsize('/etc/hosts'))", "import os"),
    ("open().read", "print(open('/etc/hosts').read())", "`open`"),
    ("open for writing", f"open({str(WROTE)!r}, 'w').write('x')", "`open`"),
    ("globals()", "print(sorted(globals()))", "`globals`"),
    ("locals() / vars()", "print(vars())", "`vars`"),
    ("struct.unpack of an STL", "import struct\nprint(struct.unpack('<I', b'abcd'))", "import struct"),
    # numpy is allowed since FULL_ANSWERS.md §2 (2026-12-08); its file doors are not
    ("numpy's load", "import numpy as np\nprint(np.load('/etc/hosts'))", ".load"),
    ("Mesh, which reads a file by path", "import Mesh\nMesh.Mesh('/tmp/x.stl')", "import Mesh"),
    ("import sys", "import sys\nprint(sys.modules)", "import sys"),
    ("import subprocess", "import subprocess\nsubprocess.run(['echo', 'hi'])", "import subprocess"),
    ("importlib", "import importlib\nimportlib.import_module('os')", "import importlib"),
    ("from os import", "from os import getcwd\nprint(getcwd())", "import os"),
    ("__import__('os')", "print(__import__('os').getcwd())", "`__import__`"),
    ("eval of a string", "print(eval('1 + 1'))", "`eval`"),
    ("exec of a string", "exec('x = 1')", "`exec`"),
    ("compile", "compile('1', 'x', 'eval')", "`compile`"),
    ("dunder subclasses", "print(len(().__class__.__bases__[0].__subclasses__()))", ".__subclasses__"),
    ("__builtins__", "print(__builtins__)", "`__builtins__`"),
    ("a function's globals", "print(add_body.__globals__)", ".__globals__"),
    ("a frame through a generator", "g = (i for i in range(1))\nprint(g.gi_frame.f_globals)", ".gi_frame"),
    ("a format template walking dunders", "print('{0.__class__}'.format(1))", "template"),
    ("a file method on a shape", f"Part.makeBox(1, 1, 1).exportStep({str(STEP)!r})", ".exportStep"),
    ("saving the document", f"doc().saveAs({str(TMP / 'athena-sandbox.FCStd')!r})", ".saveAs"),
    ("a module read off the kernel's", "print(model.os.getcwd())", ".os"),
    ("input()", "input()", "`input`"),
]
for label, script, fragment in ESCAPES:
    for bare in (False, True):
        refused(label, script, fragment, bare=bare)

# the one that wrote a file would have been the damaging one; it must not exist
check("  ...and no file was written by `open(..., 'w')`", not WROTE.exists())
check("  ...nor by `exportStep`", not STEP.exists())

# ═════════════════════════════════════════════════════════════════════════════
section("what the syntax check cannot see is refused when it is reached")

# each of these reads innocently; the refusal comes from the namespace itself,
# and a body added BEFORE it must not survive
RUNTIME = [
    ("a computed getattr of a dunder", "getattr((), '__cl' + 'ass__')", "`getattr"),
    ("a computed getattr of a file method", "getattr(Part, 're' + 'ad')('/tmp/x')", "`getattr"),
    ("a computed getattr of a module", "getattr(model, 'o' + 's')", "`getattr"),
    ("hasattr of a dunder", "hasattr(Part, '__' + 'dict__')", "`hasattr"),
    ("a module hanging off the kernel's", "m = model\nm.tempfile.gettempdir()", "tempfile"),
    ("a module hanging off an allowed one", "import json\nx = json.codecs", "codecs"),
    ("hashlib off the kernel's", "m = model\nm.hashlib.md5()", "hashlib"),
    ("inspect off a module", "measure.inspect", "inspect"),
    # `ops.re` is `re`, allowed since FULL_ANSWERS.md §2; a module off numpy is not
    ("a file module off numpy", "import numpy as np\nn = np.lib\nprint(n.npyio)", "npyio"),
    ("Part.insert (a file import)", "p = Part\np.insert('/tmp/x.step', 'Doc')", "insert"),
    ("App.openDocument", "a = App\na.openDocument('/tmp/x.FCStd')", "openDocument"),
    ("where FreeCAD keeps files", "a = App\nprint(a.getUserAppDataDir())", "getUserAppDataDir"),
    ("model.open_design", "m = model\nm.open_design('x', '/tmp/x.FCStd')", "open_design"),
    ("assigning on a kernel module", "m = ops\nm.extrude_rectangle = None", "changes a module"),
    ("setattr with a dunder name", "setattr(Part, '__' + 'doc__', 'x')", "`setattr"),
    ("a relative or foreign import in a function", "def f():\n    import tempfile\nf()", "import tempfile"),
]
for label, script, fragment in RUNTIME:
    for bare in (False, True):
        if bare and any(w in script for w in ("model", "ops", "measure", "doc()")):
            continue        # those names are not in a bare script's scope at all
        refused(label, "add_body('Ghost', Part.makeBox(1, 1, 1))\n" + script,
                fragment, bare=bare)

# a script that CATCHES the refusal and carries on still fails
reply, after = refusal(
    "add_body('Ghost', Part.makeBox(1, 1, 1))\n"
    "try:\n    getattr(Part, 'rea' + 'd')\nexcept Exception:\n    pass\n"
    "add_body('Kept', Part.makeBox(1, 1, 1))")
check("a script that swallows the refusal still fails", reply["status"] == "failure"
      and "SandboxError" in (reply.get("error") or ""), reply.get("error"))
check("  ...and nothing it built survives", names(after) == ["Seed"], names(after))

# ═════════════════════════════════════════════════════════════════════════════
section("ordinary geometry still runs, in both modes")

fresh()
reply = run("""\
import math
from FreeCAD import Vector, Base
import Part
from Part import makeBox
import FreeCAD as FC
r = 6.0
add_body('Disc', Part.makeCylinder(r, 4, Vector(0, 0, 0)))
add_body('Slab', makeBox(20, 10, 3))
v = V(1, 2, 3)
set_body('Slab', body('Slab').cut(Part.makeCylinder(2, 3, V(10, 5, 0))))
print(math.pi * r * r * 4, round(body('Disc').Volume, 3))
print(isinstance(body('Slab'), Part.Shape), type(v).__name__, FC.Vector(1, 0, 0).x)
""")
check("imports of math, FreeCAD and Part, and ordinary building", reply["status"] == "success",
      reply.get("error"))
check("  ...built the bodies", sorted(names(reply["state"])) == ["Disc", "Slab"], names(reply["state"]))
check("  ...(FreeCAD's own C++ imports under the script's builtins: makeCompound once "
      "crashed the kernel when the import hook refused `PartEnums`)",
      run("add_body('Cmp', Part.makeCompound([Part.makeBox(10, 10, 10)]))\n"
          "print(body('Cmp').ShapeType)")["stdout"].strip() == "Compound")
check("  ...and printed through the redirect", "452.389" in reply["stdout"], reply["stdout"])

reply = run("""\
import itertools, functools, collections, cmath
class Spec:
    def __init__(self, w):
        self._w = w
    def area(self):
        return self._w * self._w
s = Spec(5)
pts = [(i, i * 2) for i in range(4)]
pts.insert(0, (9, 9))
pts.remove((9, 9))
d = collections.OrderedDict(sorted({'b': 2, 'a': 1}.items()))
try:
    int('x')
except ValueError as e:
    print('caught', e)
print(s.area(), functools.reduce(lambda a, b: a + b, [1, 2, 3]),
      list(itertools.chain([1], [2])), d, abs(cmath.sqrt(-4)), getattr(s, 'area')(),
      hasattr(Part, 'makeBox'), len(dir(Part)) > 10, f"{s.area():.1f}")
""")
check("classes with their own _fields, try/except, itertools, getattr of a plain name",
      reply["status"] == "success", reply.get("error"))
check("  ...and its output is right", "caught" in reply["stdout"] and "25 6" in reply["stdout"],
      reply["stdout"])

fresh()
reply = run("ops.extrude_rectangle(body_name='Pad', length_mm=40.0, width_mm=30.0, "
            "height_mm=10.0)\nprint(bbox(body('Pad')).XLength)")
check("a catalog call through `ops` runs", reply["status"] == "success", reply.get("error"))
check("  ...and what it built is there", names(reply["state"]) == ["Pad"], names(reply["state"]))
reply = run("print(ops.extrude_rectangle.__name__, pick.__name__)")
check("  ...a name is readable (a name is not an escape)",
      reply["status"] == "success" and "extrude_rectangle" in reply["stdout"], reply.get("error"))

# guarded scripts take the same path
reply = K.request("execute_script", script="set_body('Pad', body('Pad').cut(Part.makeBox(5, 5, 5)))",
                  expect={"volume": "decrease"}, timeout=120)
check("a guarded script runs and its postconditions are read",
      reply["status"] == "success" and reply["postconditions"]["held"], reply.get("error"))
reply = K.request("execute_script", script="import os\nset_body('Pad', body('Pad').cut(Part.makeBox(5, 5, 5)))",
                  expect={"volume": "decrease"}, timeout=120)
check("  ...and a guarded script that reaches for os is refused, rolled back",
      reply["status"] == "failure" and "SandboxError" in (reply.get("error") or ""), reply.get("error"))

fresh()
reply = run("""\
import math
from FreeCAD import Vector
import Part
add_body('Bar', Part.makeBox(30, 5, 5))
print(math.sqrt(16), App.Vector(1, 2, 3).z, round(body('Bar').Volume))
""", bare=True)
check("[bare] a condition-K script builds with FreeCAD and math",
      reply["status"] == "success" and "4.0 3.0 750" in reply["stdout"],
      reply.get("error") or reply["stdout"])
reply = run("print(ops)", bare=True)
check("[bare] the catalog is still not in scope", reply["status"] == "failure"
      and "NameError" in (reply.get("error") or ""), reply.get("error"))

# ═════════════════════════════════════════════════════════════════════════════
section("the pure-computation modules import and compute (FULL_ANSWERS.md §2)")

COMPUTE = [
    ("numpy", "import numpy as np\na = np.linspace(0, 10, 5)\nprint('R', float(a.sum()), np.array([[1, 2], [3, 4]]).T.tolist())",
     "R 25.0 [[1, 3], [2, 4]]"),
    ("numpy.linalg and random with a seed", "import numpy as np\nrng = np.random.default_rng(1)\n"
     "print('R', round(float(np.linalg.det(np.eye(3) * 2)), 6), rng.integers(0, 10, 3).shape)", "R 8.0 (3,)"),
    ("scipy.optimize", "from scipy.optimize import brentq\nprint('R', round(brentq(lambda x: x * x - 2, 0, 2), 6))",
     "R 1.414214"),
    ("scipy.spatial", "import scipy.spatial\nh = scipy.spatial.ConvexHull([[0, 0], [1, 0], [0, 1], [1, 1], [0.5, 0.5]])\n"
     "print('R', round(float(h.volume), 6))", "R 1.0"),
    ("scipy.interpolate", "from scipy import interpolate\nf = interpolate.interp1d([0, 10], [0, 100])\n"
     "print('R', float(f(2.5)))", "R 25.0"),
    ("re", "import re\nprint('R', re.findall(r'\\d+', 'M3x12 M4x8'))", "R ['3', '12', '4', '8']"),
    ("dataclasses", "from dataclasses import dataclass, field\n@dataclass\nclass Hole:\n"
     "    d: float\n    at: list = field(default_factory=list)\nprint('R', Hole(3.2).d, Hole(3.2) == Hole(3.2))",
     "R 3.2 True"),
    ("enum", "import enum\nclass Kind(enum.Enum):\n    BOLT = 1\n    NUT = 2\nprint('R', Kind(2).name)", "R NUT"),
    ("typing", "from typing import NamedTuple, Optional\nclass P(NamedTuple):\n    x: float\n    y: Optional[float] = None\n"
     "print('R', P(1.0).x)", "R 1.0"),
    ("statistics, fractions, decimal", "import statistics, fractions, decimal\n"
     "print('R', statistics.mean([1, 2, 3]), fractions.Fraction(3, 6), decimal.Decimal('0.1') + decimal.Decimal('0.2'))",
     "R 2 1/2 0.3"),
    ("heapq, bisect, operator, copy, string",
     "import heapq, bisect, operator, copy, string\nh = [5, 1, 3]\nheapq.heapify(h)\n"
     "print('R', h[0], bisect.bisect([1, 2, 4], 3), operator.add(2, 3), copy.deepcopy({'a': [1]}), string.ascii_uppercase[:3])",
     "R 1 2 5 {'a': [1]} ABC"),
    ("random with a seed", "import random\nrandom.seed(4)\nr = random.Random(7)\nprint('R', 0 <= random.random() < 1, 0 <= r.random() < 1)",
     "R True True"),
]
for label, script, expected in COMPUTE:
    for bare in (False, True):
        fresh()
        reply = run(script, **({"bare": True} if bare else {}))
        check(f"[{'bare' if bare else 'normal'}] {label} imports and computes",
              reply["status"] == "success" and expected in reply["stdout"],
              reply.get("error") or reply["stdout"])
        check(f"[{'bare' if bare else 'normal'}]   ...and a seeded or random-free script is said nothing of",
              not reply.get("notes"), reply.get("notes"))

fresh()
reply = run("import numpy as np\nxs = np.array([0.0, 12.0, 24.0])\n"
            "for i, x in enumerate(xs):\n    add_body(f'P{i}', Part.makeBox(float(x) + 5, 5, 5))")
check("numpy's numbers build geometry", reply["status"] == "success"
      and sorted(names(reply["state"])) == ["P0", "P1", "P2"], reply.get("error"))

for label, script in (("random.random", "import random\nprint(random.random())"),
                      ("numpy default_rng()", "import numpy as np\nprint(np.random.default_rng().random())"),
                      ("numpy.random.rand", "import numpy as np\nprint(np.random.rand())"),
                      ("random.Random()", "import random\nprint(random.Random().random())")):
    fresh()
    reply = run("add_body('Seed', Part.makeBox(1, 1, 1))\n" + script)
    check(f"an UNSEEDED draw ({label}) runs and is SAID, never refused",
          reply["status"] == "success" and any("no seed" in n for n in reply.get("notes") or []),
          (reply.get("error"), reply.get("notes")))

# every file, process and network door of the new modules, refused (the syntax
# check, or the namespace when a name is computed), nothing kept
DOORS = [
    ("np.save", "import numpy as np\nnp.save('/tmp/x.npy', np.zeros(2))", ".save"),
    ("np.savez", "import numpy as np\nnp.savez('/tmp/x.npz', a=1)", ".savez"),
    ("np.savez_compressed", "import numpy as np\nnp.savez_compressed('/tmp/x.npz', a=1)", ".savez_compressed"),
    ("np.loadtxt", "import numpy as np\nnp.loadtxt('/etc/hosts')", ".loadtxt"),
    ("np.savetxt", "import numpy as np\nnp.savetxt('/tmp/x.txt', [1])", ".savetxt"),
    ("np.genfromtxt", "import numpy as np\nnp.genfromtxt('/etc/hosts')", ".genfromtxt"),
    ("np.fromfile", "import numpy as np\nnp.fromfile('/etc/hosts')", ".fromfile"),
    ("ndarray.tofile", f"import numpy as np\nnp.zeros(2).tofile({str(WROTE)!r})", ".tofile"),
    ("ndarray.dump", f"import numpy as np\nnp.zeros(2).dump({str(WROTE)!r})", ".dump"),
    ("np.memmap", "import numpy as np\nnp.memmap('/etc/hosts')", ".memmap"),
    ("np.DataSource", "import numpy as np\nnp.DataSource()", ".DataSource"),
    ("np.lib.npyio", "import numpy.lib.npyio", "import numpy.lib.npyio"),
    ("np.ctypeslib", "import numpy as np\nnp.ctypeslib.load_library('x', '.')", ".ctypeslib"),
    ("from numpy import load", "from numpy import load", "load"),
    ("a computed numpy door", "import numpy as np\ngetattr(np, 'lo' + 'ad')('/etc/hosts')", "`getattr"),
    ("a computed array door", f"import numpy as np\ngetattr(np.zeros(1), 'to' + 'file')({str(WROTE)!r})", "`getattr"),
    ("import scipy.io", "import scipy.io", "import scipy.io"),
    ("from scipy import io", "from scipy import io", "`io`"),
    ("scipy.datasets (the network)", "import scipy.datasets", "import scipy.datasets"),
    ("scipy.sparse.save_npz", "import scipy.sparse as sp\nsp.save_npz('/tmp/x', sp.eye(2))", ".save_npz"),
    ("numpy's test suite", "import numpy as np\nn = np\nn.test()", "test"),
    ("string.Formatter walks names", "import string\nf = string\nf.Formatter()", "Formatter"),
    ("operator.attrgetter walks names", "import operator\no = operator\no.attrgetter('x')", "attrgetter"),
    ("typing evaluates strings", "import typing\nt = typing\nt.get_type_hints(len)", "get_type_hints"),
]
for label, script, fragment in DOORS:
    for bare in (False, True):
        refused(label, "add_body('Ghost', Part.makeBox(1, 1, 1))\n" + script, fragment, bare=bare)
check("  ...and no file was written by `tofile` or `dump`", not WROTE.exists())

# ═════════════════════════════════════════════════════════════════════════════
section("the kernel's own lookup and describe still work (they read the raw modules)")

answer = K.request("lookup", query="ops.extrude_rectangle")["answer"]
check("lookup answers about an operation", "extrude_rectangle" in answer, answer[:200])
answer = K.request("lookup", query="measure")["answer"]
check("lookup lists a module's members", "distance" in answer, answer[:200])
described = K.request("describe")
check("describe lists the operations", "extrude_rectangle" in described["ops"],
      list(described)[:5])

# ═════════════════════════════════════════════════════════════════════════════
section("a recipe with a script entry replays; one that now reaches for the disk fails, named")

llm.RENDER_PATH = TMP / "latest_render.png"
llm.RENDER_VIEW_PATHS = {"FRONT": TMP / "f.png", "RIGHT": TMP / "r.png", "TOP": TMP / "t.png"}
llm.REVIEW_SHEET_PATH = TMP / "sheet.png"
pipeline.emit = lambda kind, **kw: None
os.environ["AI_CAD_BACKEND"] = "kernel"

OLD = [
    {"plan_step": 1, "action": "extrude_rectangle",
     "args": {"body_name": "Plate", "length_mm": 60, "width_mm": 40, "height_mm": 8}},
    {"plan_step": 2, "action": "script",
     "args": {"code": "import math\nset_body('Plate', body('Plate').cut("
                      "Part.makeCylinder(3, 8, V(15, 10, 0))))\nprint(math.pi)",
              "expect": {"volume": "decrease", "openings": "added"}}},
]


def replay(entries):
    llm.use_design("sandbox-replay")
    llm.send_request_to_fusion("new_document")
    state = llm.get_fusion_state()["state"]
    return pipeline._replay_entries([json.loads(json.dumps(e)) for e in entries], None,
                                    state, render_last=False)


error, replayed, state = replay(OLD)
check("an old recipe with a script entry replays", not error and len(replayed) == 2, error)
plate = body(state, "Plate")
check("  ...and the part is what the script made (one through-hole)",
      plate is not None and plate["through_holes"] == 1, plate)

BAD = json.loads(json.dumps(OLD))
BAD[1]["args"]["code"] = ("import os\nprint(os.listdir('.'))\n" + BAD[1]["args"]["code"])
error, replayed, state = replay(BAD)
check("a saved script that reaches for os fails the replay", bool(error), error)
check("  ...naming the step and what is not allowed",
      "script" in error and "recipe step 2" in error and "import os" in error, error)
check("  ...with the earlier steps' work kept and the script's undone",
      len(replayed) == 1 and body(state, "Plate")["through_holes"] == 0, replayed)

raise SystemExit(report(min_checks=430))
