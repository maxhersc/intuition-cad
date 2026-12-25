"""The lift solvers' air as a load of `stress`, and followed as the body bends (`bending.py`,
docs/sim/links.md): a wing's force and moments are those its own query gives, a blade's thrust and
torque too, a flat strip settles below its divergence speed and grows above it, where a lifting line
and the twisting of a thin strip have that speed, and what the lift solver does not vouch for is said.

SKIPS when no kernel is installed."""
import atexit
import math
import os
import shutil
import tempfile

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["AI_CAD_RESULT_CACHE"] = tempfile.mkdtemp(prefix="bending-cache-")
atexit.register(shutil.rmtree, os.environ["AI_CAD_RESULT_CACHE"], ignore_errors=True)

from _harness import check, report, section  # noqa: E402
from _kernel_harness import K, fresh, ok  # noqa: E402

import program_recipe as pr  # noqa: E402

SRC = "brief: test input"
AIR = {"name": "test air", "density_kg_m3": 1.2, "viscosity_pa_s": 1.8e-5, "conductivity_w_mk": 0.026,
       "cp_j_kgk": 1006, "source": SRC}


def ask(query, **args):
    reply = K.request("measure", query=query, args=args, timeout=900)
    if reply["status"] != "success":
        return {"measured": False, "summary": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


def near(label, got, want, tol):
    off = abs((got if got is not None else math.nan) / want - 1)
    print(f"   {label}: {got}, against {want:.6g}, off {100 * off:.2g} %")
    check(label, off < tol, (got, want))


def stress(body, load, mesh, e=70.0, nu=0.33, fixed='faces(at="min z")', **more):
    return ask("stress", body=body, fixed=fixed, E_gpa=e, poisson=nu, source=SRC, mesh_mm=mesh,
               time_limit_s=600, loads=[load], **more)


section("a wing's own forces and moments, laid on its skin")
fresh()
ok(pr.script('wing("Main", stations=[{"y_mm": 0, "chord_mm": 60, "twist_deg": 2}, {"y_mm": 200, "chord_mm": 40, '
             '"x_le_mm": 15, "twist_deg": 0}], symmetric=False, section="naca2412", te_mm=0.6)'), timeout=300)
FLY = {"speed_m_s": 20, "alpha_deg": 4, "friction": False}
w = ask("wing", **FLY)
m = stress("Main", {"from": "wing", "ask": FLY}, 6, fixed='faces(at="min y")')
row = (m.get("fluid_load") or [{}])[0]
check("it is measured", m.get("measured") is True, m.get("summary"))
near("the lift on the body is the wing's", (row.get("force_n") or [0, 0, 0])[2], w.get("lift_n") or 1.0, 5e-3)
# `wing` gives nose up +, about the design's origin: the design's y turns the same way
near("...and its pitching moment", (row.get("moment_nmm") or [0, 0, 0])[1] * 1e-3, w["moments_nm"]["pitch"], 2e-2)
near("...and its rolling moment", abs((row.get("moment_nmm") or [0, 0, 0])[0]) * 1e-3, abs(w["moments_nm"]["roll"]), 1e-2)
high = stress("Main", {"from": "wing", "ask": {"speed_m_s": 20, "alpha_deg": 30}}, 6, fixed='faces(at="min y")')
check("a wing past its stall is said on the stress it gives",
      any("NOT HOLD" in x for x in high.get("warnings") or []) and high.get("holds") is False, high.get("summary"))

section("a flat strip held at its middle, below and above its divergence speed")
L, C, T, E, NU, RHO = 600.0, 60.0, 2.0, 70e3, 0.33, 1.2
fresh()
ok(f'add_body("strip", Part.makeBox({C}, {2 * L}, {T}, V(0, {-L}, 0)).fuse('
   f'Part.makeBox({C}, 2, 20, V(0, -1, -20))).removeSplitter())')


def solved(a, b):
    """a x = b by elimination: the harness has no numpy."""
    a = [[*row, v] for row, v in zip(a, b)]
    for i in range(len(a)):
        k = max(range(i, len(a)), key=lambda r: abs(a[r][i]))
        a[i], a[k] = a[k], a[i]
        for r in range(i + 1, len(a)):
            f = a[r][i] / a[i][i]
            a[r] = [x - f * y for x, y in zip(a[r], a[i])]
    x = [0.0] * len(a)
    for i in reversed(range(len(a))):
        x[i] = (a[i][-1] - sum(p * q for p, q in zip(a[i][i:-1], x[i:]))) / a[i][i]
    return x


def theory(n=40):
    """Divergence (m/s) of the strip: Prandtl's lifting line for the lift that a twist gives, the lift
    at the quarter chord, a quarter of the chord ahead of the middle it twists about, and GJ."""
    at = [(i + 0.5) * math.pi / (2 * n) for i in reversed(range(n))]              # root to tip
    y, mu = [L * math.cos(t) for t in at], 2 * math.pi * C / (8 * L)
    odd = range(1, 2 * n, 2)
    left = [[math.sin(k * t) * (k * mu + math.sin(t)) for k in odd] for t in at]
    edge = [0.0, *[(a + b) / 2 for a, b in zip(y, y[1:])], L]
    gj = E / 2 / (1 + NU) * C * T ** 3 / 3 * (1 - 0.63 * T / C)
    twist, grown = [v / L for v in y], 1.0
    for _ in range(30):
        a = solved(left, [mu * math.sin(t) * w for t, w in zip(at, twist)])
        turn = [8 * L / C * sum(q * math.sin(k * t) for q, k in zip(a, odd)) * C * C / 4 * (e1 - e0)
                for t, e0, e1 in zip(at, edge, edge[1:])]
        new = [sum(min(p, q) * m for q, m in zip(y, turn)) / gj for p in y]
        grown = max(new)
        twist = [v / grown for v in new]
    return (2e6 / (RHO * grown)) ** 0.5


VD = theory()
print(f"   by theory it diverges at {VD:.4g} m/s")


def strip(share, alpha=0.002):
    return stress("strip", {"from": "wing", "follow": True, "ask": {
        "speed_m_s": VD * share ** 0.5, "alpha_deg": alpha, "friction": False, "fluid": AIR}}, 6)


low = strip(0.6)
b = low.get("bending") or {}
print("  ", b.get("words"))
check("below it the bending and the air agree", b.get("agrees") is True and b.get("diverges") is False and low.get("holds") is True, low.get("summary"))
# the clamp stops the root's section warping, which the formula leaves out: about 2.5 % of the speed
near("the divergence speed read there is the lifting line's", b.get("divergence_near_m_s"), VD, 0.07)
p = b.get("passes") or [{}]
check("...more than the unbent shape's", low["max_displacement_mm"] > 1.8 * p[0]["air_bends_it_mm"], p)
high = strip(1.3)
b = high.get("bending") or {}
print("  ", b.get("words"))
check("above it that is a finding", b.get("diverges") is True and high.get("holds") is False and high.get("summary", "").startswith("DIVERGES"), high.get("summary"))
near("...with the same speed", b.get("divergence_near_m_s"), VD, 0.07)
check("...and the figures are the first pass's", math.isclose(
    high["max_displacement_mm"], b["passes"][0]["air_bends_it_mm"], rel_tol=1e-3), b["passes"])

section("a blade")
fresh()
ok(pr.script('blade("Prop", [{"r_mm": 15, "chord_mm": 20, "pitch_deg": 30}, {"r_mm": 60, "chord_mm": 22, "pitch_deg": 15}, '
             '{"r_mm": 120, "chord_mm": 10, "pitch_deg": 8}], count=2, hub_mm=12, bore_mm=6, section="naca4412", '
             'te_mm=0.4, hand="left")'), timeout=300)
SPIN = {"rpm": 5000, "speed_m_s": 0}
alone = ask("propeller", **SPIN)
m = stress("Prop", {"from": "propeller", "ask": SPIN, "follow": True}, 3, e=2.3, nu=0.35)
b = m.get("bending") or {}
print("  ", b.get("words"))
first = ((b.get("passes") or [{}])[0].get("force_n") or [[0, 0, 0]])[0]
near("its thrust is the propeller's", first[2], alone.get("thrust_n") or 1.0, 5e-3)
row = (m.get("fluid_load") or [{}])[0]
check("a left hand turns the other way", (row.get("moment_nmm") or [0, 0, 0])[2] > 0, row)
near("...by its torque, bent", abs((row.get("moment_nmm") or [0, 0, 0])[2]) * 1e-3, alone.get("torque_nm") or 1.0, 6e-2)
check("both blades bend and it settles", b.get("agrees") is True and b["passes"][-1]["turned_deg"][0] != 0, b)

section("what is not taken")
for label, load, said in (
        ("several angles", {"from": "propeller", "ask": {"rpm": [1000, 2000], "speed_m_s": 0}}, "one point"),
        ("another shape", {"from": "propeller", "ask": {"rpm": 1000, "blade": {}}}, "stressed bodies"),
        ("nothing asked", {"from": "wing"}, "ask")):
    m = stress("Prop", load, 4)
    check(label, not m.get("measured") and said in m.get("summary", ""), m.get("summary"))

raise SystemExit(report(min_checks=18))
