"""`voxel_flow.py`, the flow and heat solver, with no FreeCAD (docs/sim/cooling.md): exact
laminar channels, published turbulent and buoyant ones, and what must hold on any case.

THE TOLERANCES ARE MEASURED on 2026-12-24 (Linux, numpy 2.5.5, scipy 1.18.1), each the
smallest round figure above what the case showed. Where the published figure is itself a
fit, the check says which. SKIPS without the kernel's Python."""
import math

from _harness import check, report, section

from _tet_box import kernel_module, need_scipy

need_scipy()
import numpy as np  # noqa: E402

v = kernel_module("voxel_flow")
RHO, NU, K, CP = 1.2, 1.5e-5, 0.026, 1006


def sides(n, **kinds):
    return {(a, e): np.full([m for b, m in enumerate(n) if b != a], kinds.get(f"{'xyz'[a]}{e}", v.WALL))
            for a in range(3) for e in (0, 1)}


def inlet(n, q, temp=20.0, **more):
    j, k = (x.ravel() for x in np.meshgrid(range(n[1]), range(n[2]), indexing="ij"))
    return v.Fan(0, 1, (np.zeros(j.size, int), j, k), True, q, temp, **more)


def slit(speed, gap, length, nx, ny, walls=0, **more):
    """A wide slit along X, *walls* cells of copper either side heated by 1 W in all."""
    n = (nx, ny + 2 * walls, 2)
    d = (length / nx, gap / ny, 0.001)
    solid, heat = np.full(n, -1), np.zeros(n)
    if walls:
        solid[:, :walls] = solid[:, -walls:] = 0
        heat[solid == 0] = 1 / (solid == 0).sum()
    case = v.Case(solid, d, sides(n, x1=v.OPEN, z0=v.SLIP, z1=v.SLIP), RHO, NU * RHO, K, CP, [1e-3], heat,
                  [inlet(n, speed * gap * 0.002)], **more)
    s = v.Solver(case)
    return s, s.run()


def nusselt(s, r, i, gap, length):
    fluid = r.temp[i, 1:-1, 0]
    u = 0.5 * (s.u[0][i] + s.u[0][i + 1])[1:-1, 0]
    flux = 0.5 / (length * 0.002)
    g, _ = s._conductances()
    d = s.d
    to_wall = d[0] * d[2] / g[1][0, i, 0] - (d[1] / 2) / 1e-3
    wall = fluid[0] + flux * to_wall
    return flux / (wall - (u * fluid).sum() / u.sum()) * 2 * gap / K


section("a laminar slit: Poiseuille, and Nusselt 8.235")
s, r = slit(1.0, 0.002, 0.03, 60, 16, turbulent=False)
want = 12 * NU * RHO / 0.002 ** 2
got = (r.p[30].mean() - r.p[50].mean()) / (20 * s.d[0])
check("12 mu V / gap^2 along it, to 0.3 %", abs(got / want - 1) < 0.003, (got, want))
check("the middle runs at 1.5 times the mean, to 1.5 %", abs(s.u[0][50].max() / 1.5 - 1) < 0.015)
s, r = slit(2.0, 0.002, 0.06, 60, 16, turbulent=False)
# Shah and London's developing slit: K 0.674, f Re 24
re = 2.0 * 0.004 / NU
want = 4 * (24 + 0.674 / (4 * 0.06 / (0.004 * re))) / re * 0.06 / 0.004 * RHO * 2
check("from a room to a room, the pressure is Shah and London's developing one, to 3 %",
      abs(s.fans[0][0].rise / want - 1) < 0.03, (s.fans[0][0].rise, want))
s, r = slit(1.0, 0.002, 0.06, 60, 16, walls=1, turbulent=False)
nu = nusselt(s, r, 50, 0.002, 0.06)
check("heated evenly from both sides, Nusselt 8.235 to 1.5 %", abs(nu / 8.235 - 1) < 0.015, nu)
check("the heat put in leaves with the air", abs(r.heat["carried_w"] - 1) < 1e-6
      and abs(r.heat["out_c"] - 20 - 1 / (RHO * CP * 4e-6)) < 1e-3, r.heat)
check("no flow is lost", r.mass_error < 1e-6 and r.settled and not r.swinging, r.mass_error)

section("what the fluid does to a body, face by face")
skin, (more, held) = s.skin(0), s.films()[0]
push, rub, turn = s.forces(0)
check("the faces' forces and moment add up to the body's", np.allclose(skin["forces"].sum(0), push + rub, atol=1e-12)
      and np.allclose(skin["moment"], turn, atol=1e-14), (skin["forces"].sum(0).tolist(), (push + rub).tolist()))
g, k = s._conductances()
watts, wall = s._given(0, g, k)
check("at the solved wall temperatures the films carry the solved watts, all of the heat put in",
      np.allclose(more * wall - held, watts, atol=1e-12) and abs(watts.sum() - 1) < 1e-6, watts.sum())
s, r = slit(1.0, 0.002, 0.03, 90, 24, walls=1, turbulent=False)
more, held = s.films()[0]
stream = RHO * CP * 1.0 * 0.002 * 0.002
# Stephan's fit for plates at one temperature, speed and heat both developing (as reviews quote it)
x, pr = 0.03 / (0.004 * 0.004 / NU * RHO * CP * NU / K), RHO * CP * NU / K
fit = 7.55 + 0.024 * x ** -1.14 / (1 + 0.0358 * pr ** 0.17 * x ** -0.64)
want = stream * (1 - math.exp(-fit * K / 0.004 * 2 * 0.03 * 0.002 / stream))
check(f"a body one degree warmer throughout warms the stream as Nusselt {fit:.2f} does, to 1.5 %",
      abs(more.sum() / want - 1) < 0.015, (more.sum(), want))
at = np.argsort(s.skin(0)["centres"][:, 0])
check("  ...most at its front, where the air is cold", more[at[:20]].mean() > 5 * more[at[-20:]].mean() > 0,
      (more[at[:20]].mean(), more[at[-20:]].mean()))

section("a turbulent slit: Dean's friction, Gnielinski's Nusselt")
for number, friction in ((1e4, 0.12), (4e4, 0.05)):
    speed = number * NU / 0.04
    s, r = slit(speed, 0.02, 0.8, 80, 16, walls=1)
    f = (r.p[50, 1:-1].mean() - r.p[70, 1:-1].mean()) / (20 * s.d[0]) * 0.04 / (0.5 * RHO * speed ** 2)
    dean = 4 * 0.073 * (number / 2) ** -0.25
    check(f"Reynolds {number:.0f}: friction within {100 * friction:.0f} % of Dean's channel fit",
          abs(f / dean - 1) < friction, (f, dean))
    darcy = (0.79 * math.log(number) - 1.64) ** -2
    pr = NU * RHO * CP / K
    pipe = darcy / 8 * (number - 1000) * pr / (1 + 12.7 * math.sqrt(darcy / 8) * (pr ** (2 / 3) - 1))
    nu = nusselt(s, r, 60, 0.02, 0.8)
    check("  ...Nusselt within 25 % of the pipe's (above it)", 1 < nu / pipe < 1.25
          and r.turbulent_share > 0.95, (nu, pipe))
s, r = slit(1.0, 0.002, 0.03, 30, 8)
check("a slit at Reynolds 270 is left laminar", r.turbulent_share == 0)

section("a cavity heated from the side: de Vahl Davis 1983")
for number, n, want, off in ((1e4, 24, 2.243, 0.025), (1e5, 32, 4.519, 0.045)):
    alpha, side = NU / 0.71, 0.05
    grid = (n, 2, n)
    case = v.Case(np.full(grid, -1), (side / n, 0.01, side / n), sides(grid, y0=v.SLIP, y1=v.SLIP), 1.0,
                  NU, alpha * 1000, 1000, [], np.zeros(grid), room=20, turbulent=False,
                  expansion=number * NU * alpha / (9.80665 * 10 * side ** 3), fixed={(0, 0): 25, (0, 1): 15})
    r = v.Solver(case).run()
    q = (alpha * 1000 * (25 - r.temp[0]) * 0.01 * side / n / (side / n / 2)).sum()
    nu = q / (alpha * 1000 * 10 * 0.02)
    check(f"Rayleigh {number:.0e}: Nusselt {want} to {100 * off:.1f} %", r.settled
          and abs(nu / want - 1) < off, nu)

section("a plate held warm in still air: Churchill and Chu 1975, laminar")
# half of it, by symmetry; the room is open to the side, below and above
L, H, NU_AIR, K_AIR, CP_AIR, RHO_AIR = 0.1, 0.0025, 1.6e-5, 0.026, 1006.0, 1.15
across = [H / 1.5] * 14
while sum(across) < 0.09:
    across.append(min(across[-1] * 1.15, 0.008))
n = (len(across), 2, 112)
up = (np.arange(112) + 0.5) * H
solid = np.full(n, -1)
solid[0][:, (up > 0.06) & (up < 0.16)] = 0
for warmer in (10.0, 40.0):
    film = 1 / (293 + warmer / 2)
    s = v.Solver(v.Case(solid, (np.array(across), H, H), sides(n, x0=v.SLIP, x1=v.OPEN, y0=v.SLIP, y1=v.SLIP, z0=v.OPEN,
                                                               z1=v.OPEN),
                        RHO_AIR, NU_AIR * RHO_AIR, K_AIR, CP_AIR, [200.0], np.zeros(n), expansion=film, turbulent=False,
                        kept={0: 20 + warmer}))
    r = s.run()
    flat = (s._conductances()[0][0][0] * (s.temp[0] - s.temp[1]))[solid[0] == 0].sum()
    got = flat / (L * 2 * H) / warmer * L / K_AIR
    prandtl = NU_AIR * RHO_AIR * CP_AIR / K_AIR
    rayleigh = 9.80665 * film * warmer * L ** 3 / NU_AIR ** 2 * prandtl
    want = 0.68 + 0.670 * rayleigh ** 0.25 / (1 + (0.492 / prandtl) ** (9 / 16)) ** (4 / 9)
    check(f"{warmer:g} K warmer, Rayleigh {rayleigh:.3g}: Nusselt to 6 %", r.settled and abs(got / want - 1) < 0.06, (got, want))
    check("  ...what holds it there is what the air carries off", abs(r.heat["made_w"] / r.heat["carried_w"] - 1) < 1e-3, r.heat)
g, fixed = s.exchange()
check("...and `exchange` gives that heat at the temperature it was solved at",
      abs((g[0, 0] * 40 + fixed[0]) / s.wall_heat(0)[0] - 1) < 1e-3, (g, fixed))

section("a fan on its curve, inside and at the side")
curve = lambda rise: float(np.clip((5 - rise) / 5, 0, 1)) * 8e-6    # noqa: E731
n = (30, 8, 2)
flows = []
for inner in (False, True):
    fan = inlet(n, 4e-6, curve=curve)
    kinds = dict(x1=v.OPEN, z0=v.SLIP, z1=v.SLIP)
    if inner:
        fan.boundary, fan.faces = False, (np.full(16, 15), *fan.faces[1:])
        kinds["x0"] = v.OPEN
    s = v.Solver(v.Case(np.full(n, -1), (0.001, 0.00025, 0.001), sides(n, **kinds), RHO, NU * RHO, K, CP,
                        [], np.zeros(n), [fan], turbulent=False))
    s.run()
    flows.append((fan.flow, fan.rise))
    check(f"{'inside' if inner else 'at the side'}: the flow is the curve's at the rise it finds",
          abs(fan.flow / curve(fan.rise) - 1) < 0.02 and 0 < fan.rise < 5, flows[-1])
# halfway along it also draws the air in from the room (one head of its speed) and flattens
# its profile again (up to 0.67 of one, the slit's own entrance figure)
(side_q, side_p), (in_q, in_p) = flows
head = 0.5 * RHO * (in_q / 4e-6) ** 2
extra = (in_p - side_p * in_q / side_q) / head
check("halfway along costs the head of drawing the air in, and no more than a new entrance", 1 < extra < 1.7,
      extra)

section("a disc that pushes: momentum theory, and the turn it gives")
R, CT, V0, TORQUE = 0.1, 0.5, 10.0, 0.02
n = (40, 22, 22)
wide = [np.full(40, 0.02), *[np.concatenate([[0.12, 0.08, 0.04], np.full(16, 0.02), [0.04, 0.08, 0.12]])] * 2]
low = np.array([0.3, wide[1].sum() / 2, wide[1].sum() / 2])             # the disc's middle
push = CT * 0.5 * RHO * V0 ** 2 * math.pi * R ** 2
rings = [((k + 0.5) * R / 20, a) for k in range(20) for a in 2 * np.pi * (np.arange(64) + 0.5) / 64]
way = np.array([[0.0, math.cos(a), math.sin(a)] for _, a in rings])
r_ = np.array([r for r, _ in rings])
share = r_ / r_.sum()
ahead = np.cross([-1.0, 0, 0], way)                      # it turns about -x, the way it pushes itself
spots = low + r_[:, None] * way
force = push * share[:, None] * [1.0, 0, 0] + (TORQUE * share / (share @ r_))[:, None] * ahead
opened = sides(n, x1=v.OPEN, y0=v.SLIP, y1=v.SLIP, z0=v.SLIP, z1=v.SLIP)
s = v.Solver(v.Case(np.full(n, -1), tuple(wide), opened, RHO, NU * RHO, K, CP, [], np.zeros(n),
                    [inlet(n, V0 * wide[1].sum() ** 2)], turbulent=False, pushes=[(spots, force)]))
put, turn, lost = s.pushed_by(0)
check("the cells get the whole push, and its whole turn about the axis",
      abs(put[0] / push - 1) < 1e-9 and abs(put[1:]).max() < 1e-9 * push and abs(-turn[0] / TORQUE - 1) < 1e-6
      and lost < 1e-9, (put, turn, lost))
r = s.run()
u = s.speed_at(np.array([low + [0.35, 0, 0], *[low + [0.35, 0.05 * math.cos(a), 0.05 * math.sin(a)]
                                              for a in 2 * np.pi * np.arange(16) / 16]]))
through = float(s.speed_at(spots)[:, 0] @ share)
want = V0 * (1 + math.sqrt(1 + CT)) / 2
check("half of what it speeds the stream up by is there at the disc", r.settled and abs(through / want - 1) < 0.02,
      (through, want))
check("...and all of it behind, by momentum theory", abs(u[:, 0].mean() / (V0 * math.sqrt(1 + CT)) - 1) < 0.01, u[:, 0].mean())
# each ring's fluid keeps its turning as the wake draws in: r1^2 u1 = r2^2 u2
a = 2 * np.pi * np.arange(16) / 16
swirl = -(u[1:, 2] * np.cos(a) - u[1:, 1] * np.sin(a)).mean()
even = TORQUE / (2 / 3 * math.pi * R ** 3) / (RHO * want) * math.sqrt(V0 * math.sqrt(1 + CT) / want)
check("...turning the way the blades do, with the torque they had", abs(swirl / even - 1) < 0.06, (swirl, even))

section("a box that loses nothing")
n = (20, 12, 8)
solid, heat = np.full(n, -1), np.zeros(n)
solid[8:12, 4:8, :4] = 0
heat[solid == 0] = 5 / 64
s = v.Solver(v.Case(solid, (0.005,) * 3, sides(n, x1=v.OPEN), RHO, NU * RHO, K, CP, [200.0], heat,
                    [inlet(n, 2e-3)]))
r = s.run()
q, area, wall = s.wall_heat(0)
check("5 W made is 5 W to the air and 5 W out", abs(r.heat["carried_w"] - 5) < 0.01 and abs(q - 5) < 0.05,
      (r.heat, q))
check("the wetted area is the block's four sides and top", abs(area - (4 * 20 * 20 + 400) * 1e-6) < 1e-9)
metal = s.films()[0][0]
s.case.k = [0.2]
s.temp = s.heat_steady()
foam = s.films()[0][0]
check("what the air takes a degree, face by face, is the air's alone: foam and metal alike",
      np.abs(foam / metal - 1).max() < 1e-3, np.abs(foam / metal - 1).max())
joined = v.Case(solid.copy(), (0.005,) * 3, sides(n, x1=v.OPEN), RHO, NU * RHO, K, CP, [200.0, 200.0], heat,
                [inlet(n, 2e-3)])
joined.solid[8:12, 4:8, 2:4] = 1
joined.heat = np.where(joined.solid == 0, 5 / 32, 0.0)
hot = v.Solver(joined).run().temp[8:12, 4:8, 1].mean()
joined.joints = {(0, 1): 1e-3}
apart = v.Solver(joined).run().temp[8:12, 4:8, 1].mean()
check("a joint that resists leaves the lower block hotter", apart > hot + 1, (hot, apart))
for broken, words in ((dict(sides=sides(n)), "no other opening"),
                      (dict(fans=[], expansion=3e-3, sides=sides(n)), "nothing takes the heat away")):
    args = dict(solid=solid, size=(0.005,) * 3, sides=sides(n, x1=v.OPEN), density=RHO, viscosity=NU * RHO,
                k_fluid=K, cp=CP, k=[200.0], heat=heat, fans=[inlet(n, 2e-3)])
    try:
        v.Solver(v.Case(**{**args, **broken})).run()
        said = ""
    except v.Broken as exc:
        said = str(exc)
    check(f"  a box with {words}: said", words in said, said)
raise SystemExit(report(min_checks=35))
