# `simulate("bolts")`: does a bolted joint slip, open or overload its bolts

Closed form, read-only. The arithmetic is `kernel/athena_kernel/bolts.py` (no
FreeCAD); `mechanics.bolts` reads library screws and materials from the design.
It exists because `stress` treats touching bodies as bonded: this is the honest
question to ask of a bolted joint instead.

## Call

    simulate("bolts", {
      # the bolts, exactly one of:
      "screws": ["Screw0", ...],      # library screw bodies
      "positions": [[x, y, z], ...],  # where each crosses the joint face
      "count": 4,
      "axis": [0, 0, 1],              # the way the LOADED part moves to open the joint
      "interface_at": [0, 0, 0],      # a point on the face that would slip
      "preload_n": 2000,              # per bolt; or "torque_nm" + "nut_factor" (+ "d_mm")
      "mu": 0.3, "interfaces": 1,
      "force_n": [0, 0, -500], "at": [120, 0, 0],
      "moment_nmm": [0, 0, 0],        # optional; about any point
      "proof_n": 9000,                # or "proof_mpa"/"yield_mpa" + "stress_area_mm2"
      "C": 0.2,                       # optional: the bolt's share of an external tension
      "clamped": ["Top"],             # optional: bodies to judge for creep
      "source": "brief: ..."          # or preload_source, mu_source, force_source, ...
    })

mm, N, N*mm (a tightening torque is N*m), in the design's frame as built (no
`pose`). Any number may be `{"range": [low, high]}`.

## The model

About the bolt group's centroid C in the face, with F_n = F . axis, F_s the
rest of F and M = moment + (at - C) x F:

    shear        V_i = F_s / N + (M . n / J) (n x r_i),   J = sum |r_i|^2
    tension      T_i = F_n / N + g . r_i,   (sum r r^T) g = n x M_in_plane
    preload      P = T / (K d), when from a torque
    clamp left   P - (1 - C) T_i
    bolt load    max(P + C T_i, T_i)
    margins      slip mu n clamp / |V_i|; separation P / ((1 - C) T_i);
                 overload (proof load) / (bolt load)

A margin is capacity / demand. `checks.<slip|separation|bolt_load>` holds
`status` (`holds`, `fails`, `depends on C`, `NOT MEASURED` with `needs`),
`margin` (the worst bound), `margin_high` (the best; null is unlimited) and
`bolt`. Without `C` every figure is given between C = 0 and C = 1: a check
`fails` only if it fails at both.

## Read off a screw

A body with a library `fastener` stamp that has a shank and no bore: the axis
and position (under the head) from its cylinders, `d_mm` from the shank (the
solid was built from the entry's `thread_dia`). The entries hold a diameter and
a pitch and NO stress area or proof strength, so those are never filled in.
The joint is taken to open toward the screw heads (said in the answer; `axis`
overrides). `interface_at` is needed whenever a force lies along the face,
because the head seats are not the face. A countersunk or set screw (one
cylinder) needs `axis`; a washer or nut is not a screw.

## Validated (`tests/test_bolts.py`, `tests/test_kernel_bolts.py`)

Each against arithmetic written in the test; they agree to the rounding of the
answer (4 decimals, relative error under 1e-4). This checks the formulas as
implemented, not the model against a real joint.

| case | expected |
|---|---|
| 4 bolts (+-30, +-20), 1000 N at x = 100: outer / inner shear; slip margin | 911.99 / 504.79 N; 1.0965 |
| bracket, 500 N at 120 mm, bolts (y +-30, z +-40): tension; separation; slip | +-375 N; 5.333; 3.9 to 4.8 |
| 10 N*m, K 0.2, d 8 | 6250 N |
| one bolt, P 5000, T 2000, C 0.25, 600 MPa x 20.1 mm2 | 5500 N; 3.333; 2.193 |
| separation governing over slip | 1.111 against 3.0 |
| twist 1000 N*mm on the rectangle | 6.934 N |
| the same joint turned and moved | unchanged to 2e-4 |
| four M3 library screws against stated positions | identical |

## Not modelled, not verified

- Prying, embedding and preload loss (a clamped plastic is said to creep; no
  factor is assumed), fatigue, thread stripping, bearing on the plates, bolt
  bending, hole clearance.
- The overturning moment is taken about the bolts' centroid by the bolts
  alone. A real stiff joint pivots nearer the edge of the contact, which
  usually asks less of the bolts, and prying can ask more.
- One bolt under a twist, or an overturning moment the pattern cannot carry
  (one bolt, bolts in a line), is NOT MEASURED: the contact faces carry it and
  they are not modelled.
- Screws of different sizes share the load equally per stiffness.
- No acceptance kind. No comparison with a test rig, a published worked
  example or another tool. No live agent run has used it. ASME and
  countersunk screws are not exercised in the kernel test.
