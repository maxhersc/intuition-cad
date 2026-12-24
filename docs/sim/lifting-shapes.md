# Sections, lifting surfaces and blades

Files: `kernel/athena_kernel/airfoil_shape.py` (sections, arithmetic only), `lifting_build.py`
(solids, in a design program), `lifting_shape.py` (stations back off a body). Checked by
`tests/test_airfoil_shape.py` and `tests/test_kernel_lifting_shape.py`.

`wing` is any lifting surface (wing, fin, sail, rudder, hydrofoil, vane) and `blade` any rotor
(propeller for air or water, fan, turbine). Both take plain stations; `span_mm`, `root_mm`,
`tip_mm`, `sweep_deg` and the rest only write two stations for `wing`.

## Call shapes

```python
wing("Wing", span_mm=1000, root_mm=200, tip_mm=120, sweep_deg=10, twist_deg=-2, te_mm=0.8)
wing("Foil", [{"y_mm": 0, "chord_mm": 90, "section": "naca2412"},
              {"y_mm": 300, "chord_mm": 50, "x_le_mm": 25, "z_mm": 10, "twist_deg": -2}], smooth=True,
     shell_mm=1.2, ribs={"count": 4, "mm": 1.5}, spars=[{"at": 0.3, "d_mm": 8, "to_mm": 200}],
     controls=[{"name": "flap", "y_from": 100, "y_to": 200, "hinge": 0.75, "gap_mm": 0.5,
                "range": (-20, 20), "straight": True}])
blade("Prop", [{"r_mm": 8, "chord_mm": 9, "pitch_mm": 45}, {"r_mm": 50, "chord_mm": 5, "pitch_deg": 9}],
      count=3, hub_mm=7, bore_mm=5, te_mm=0.4, hand="right", mode="propeller")
face = airfoil("naca2412", 100, te_mm=1)
```

- x is downstream, y along the right-hand side, z up; a rotor turns about z with its thrust along +z.
  `hub_mm` is a radius (as every `r_mm` is), `bore_mm` a diameter: a 14 mm hub with a 5 mm hole is
  `hub_mm=7, bore_mm=5`. The build and `state` say the rotor's and the hub's size ACROSS, and the
  state's `lifting` record names them `hub_radius_mm`, `tip_radius_mm`, `bore_diameter_mm`.
  `span_mm` is tip to tip when `symmetric`.
- An agent gets these arguments from `catalog({"ids": ["wing", "blade", "airfoil"]})`.
- `{"file": "sections/mine.dat"}` is a path in the project. The harness reads it (the program cannot),
  its hash is in the design's record, and a changed file makes the design stale.
- A section is `"naca2412"`, `"naca0012-64"`, `"naca23012"`, `"naca16-012"`, `"circle"`, `{"file"}`,
  `{"dat"}`, `{"points"}`, `{"cst"}` or `{"section": ...}` with `thickness`, `te_thickness` or `flap`.
  The 6-series has no closed equation: give a file.
- A control surface is a part of its own. A joint turns about x, y or z, so a hinge line that is
  aslant gets no joint unless `"straight": True`.
- A wall under what the process makes is said and built as stated.

## The record

Each body keeps its stations (the `lifting` stamp) through save, reload, replay, `use(...)` and a whole
copy (`ops.transform(..., copy_as=)`; a mirrored one is sliced). The
record holds the solid's true stations, which between two stated ones are not always evenly spaced:
a straight-ruled wing with 2 deg of washout has 0.75 deg half way, not 1. `lifting_shape.stations`
uses the record only when it still lies on the solid; else it slices, and says so.

## Measured

| What | Against | Largest difference |
|---|---|---|
| NACA 0012, 2412, 23012 | NACA Report 824 (1945) tables, printed to 2 places | 0.0005, 0.018, 0.030 % of chord |
| seven modified 4-digit thickness forms | NACA Report 492 (1934) Table I | 0.011 % of chord |
| CST fit of 2412, order 5 / 8 | the section | 0.048 / 0.040 % of chord |
| CST fit of 23012, order 8 | the section | 0.13 % of chord |
| 1 m wing, built | exact sections at root, tip and half way | 0.002 mm |
| 100 mm propeller, built | exact section at 20 mm radius | 0.0001 mm |
| 1 m wing of NACA 0012, sliced | its record | chord 0.004 mm, twist 0.04 deg |
| 1 m hollow wing of NACA 23012, sliced | its record | chord 0.13 mm, twist 0.26 deg, outline 0.02 mm |
| 100 mm propellers, sliced | their record | chord 0.02 mm, pitch 0.18 to 0.24 deg, outline 0.08 mm |

A sliced cambered section takes the point farthest from its tail as the nose, which is not quite the
equations' nose: that is most of the twist difference, and the outline in space is the same.

## Volume and mass of another CAD's wing

The CAD kernel (OCC, as FreeCAD 1.1 has it) integrates a face with a fixed number of points. On one
free-form face that wraps right round a body, as another program may write a wing, that is too few: a
500 mm extrusion of NACA 0012, one valid closed solid, reads 13 % light, before and after a STEP file,
against its section's area times its span; the same solid cut in two at the nose is within 0.4 %.
`solid_props.py` finds such faces (their normals look both ways), measures the solid from fine
triangles as well (0.1 to 0.2 % light, about a second), and where the two differ by over 0.5 % uses the
triangles: in `state`, `mass`, the
inertia `motion` uses, and an import, which says so. Bodies `wing` and `blade` build have two faces
round the section and do not have the fault. Checks that compare volumes before and after an
operation still use the kernel's own.

## Not verified, and limits

- Nothing was printed, cut or measured on a bench. No imported file from another CAD program was sliced,
  only this kernel's own STEP.
- The shell is laid off in each section's plane, so near a swept leading edge it can be thinner (the
  build says by how much). Control surfaces are solid even where the wing is hollow.
- A smooth hollow wing is slow: 7 to 13 s for 1 m, against about 3 s ruled and under 1 s solid.
- Winglets and cut-outs slice aslant or short, with a warning. A single blade with no round hub needs
  its `centre`.
