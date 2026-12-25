"""What one solver gives another, on the REAL kernel (docs/sim/links.md): the weight `stress`
puts on a solid, air's pressure on a stressed body. SKIPS when no kernel is installed."""
import os

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported
os.environ["AI_CAD_FREE_MEMORY_MB"] = "2500"

from _harness import check, report, section

from _kernel_harness import K, fresh, ok  # noqa: E402

SRC = "brief: the validation case's own number"
LEFT, RIGHT = 'faces(at="min x")', 'faces(at="max x")'
STEEL = dict(E_gpa=200, poisson=0.3, source=SRC)


def ask(query, **args):
    reply = K.request("measure", query=query, args=args, timeout=900)
    if reply["status"] != "success":
        return {"measured": None, "summary": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


def near(got, want, fraction):
    return got is not None and abs(got - want) <= fraction * abs(want)


section("a solid with one face wrapped round it weighs what it weighs")
fresh()
ok('import math\n'
   'half = [(50 * (1 - math.cos(math.pi * i / 20))) for i in range(21)]\n'
   'def t(x):\n'
   '    x = x / 100\n'
   '    return 60 * (0.2969 * x ** 0.5 - 0.1260 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1036 * x ** 4)\n'
   'pts = [App.Vector(x, 0, t(x)) for x in reversed(half)] + [App.Vector(x, 0, -t(x)) for x in half[1:-1]]\n'
   's = Part.BSplineCurve(); s.interpolate(pts, PeriodicFlag=True)\n'
   'add_body("wing", Part.Face(Part.Wire(s.toShape())).extrude(App.Vector(0, 200, 0)))')
m = ask("stress", body="wing", fixed='faces(at="min y")', gravity=True, density_g_cm3=2.7, mesh_mm=6, **STEEL)
check("the load is the weight the mesh itself carries, to 1 %",
      m["measured"] and near(-m["applied_n"][2], m["reaction_n"][2], 0.01), m["summary"])
modes = ask("modal", body="wing", fixed='faces(at="min y")', density_g_cm3=2.7, mesh_mm=8, modes=1, **STEEL)
check("and `modal` states the same mass", modes["measured"] and near(
    modes["mass_g"] * 9.80665e-3, -m["applied_n"][2], 1e-3), (modes.get("mass_g"), m["applied_n"]))

raise SystemExit(report(min_checks=2))
