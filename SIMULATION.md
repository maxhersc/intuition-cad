# Physics in the loop — design note

**Status: proposal, 2026-10-20. Nothing is built.** The machines half (motion sweeps, mass, statics, beam and buckling as acceptance items) is in `SIMULATION_MACHINES.md`. Written to be reviewed and
answered before any code. It follows `FRONTIER.md`: that note makes Intuition CAD's
claim "same model, better parts than a bare MCP". This one adds something a
model cannot get for itself, which is what the physics of the part says.

## 1. The claim this has to earn

> After a change to a part, Intuition CAD's result still meets the load, stiffness
> and thermal items of the brief, because the change was followed through
> with numbers. A tool that only changes the dimension does not.

Like the claim in `FRONTIER.md`, it is only worth building if a benchmark can
show it true or false. Section 7 says how.

## 2. What exists, and what does not

Read from the code on this branch:

- **A material is a density and a colour.** `kernel/athena_kernel/ops.py`
  `MATERIALS` maps a name to `(density g/cm3, colour)` and nothing else. There
  is no elastic modulus, yield or ultimate strength, thermal conductivity or
  heat capacity anywhere in the repo. State reports `material`, `mass_g` and
  `volume_cm3` per body (`state.py:body_info`), and nothing that depends on a
  load.
- **Strength is rules of thumb.** `design_knowledge.MEMBER_STRENGTH` and
  `design_checks.py` state minimum sections (3 mm structural on FDM), fillets
  at stress risers and stiffener proportions. They are floors on geometry. No
  check takes a load or a temperature.
- **The state already gives the inputs a first model needs.** Per body:
  bounding box, volume, face count, holes, base footprint, plus the recipe's
  own slots (diameters, wall thickness, counts). A tube, a plate and a box are
  recognizable from the recipe without reading the mesh.
- **The FreeCAD solvers cannot ship.** `CAD_BACKEND.md` records that the
  FreeCAD bundle contains `ccx` and `gmsh`, which are GPL, and that they must
  not ship. FreeCAD's own FEM route is therefore not a quiet default. Open
  libraries with other licences exist, and section 8 lists them.

## 3. The principle

Add physics where a closed-form answer exists and a model cannot do the
arithmetic reliably itself or would not bother. Do not add a general solver
because it sounds impressive.

| Tool | Answers | Cost | Needs |
|---|---|---|---|
| `simulate(kind="beam")` | tip deflection, stress, margin under a stated load | milliseconds | E, yield, section |
| `simulate(kind="buckle")` | Euler critical load of a slender member | milliseconds | E, section, length, end fixity |
| `simulate(kind="pressure")` | hoop stress in a thin wall under pressure | milliseconds | yield, radius, wall |
| `simulate(kind="thermal_wall")` | temperature drop across a wall, rise of a closed box for a heat input | milliseconds | k, area, thickness, h |
| `simulate(kind="fea")` | stress and displacement on any shape | seconds to minutes | solver (section 8) |
| `simulate(kind="cfd")` | flow and temperature | minutes to hours | solver, meshing |

Build the first four. Hold the last two until the first four have shown the
idea earns its keep and the licence is decided.

Every result returns **its assumptions in plain words and the numbers it used**
("cantilever, tip load 100 N, steel E = 200 GPa, 10 x 10 mm section, 100 mm
long: deflection 0.20 mm"), so that the model cannot present a result built on
a guessed load as if it were a fact. That is the failure the iPhone run showed
for research (four positions marked VERIFIED from unrelated pages); the same
rule applies here.

## 4. Materials need properties first

This blocks everything else and is small. Extend `MATERIALS` with:

- elastic modulus, yield strength, thermal conductivity (and a flag for
  anisotropic processes);
- one source line per value.

FDM parts are weaker across layers than along them, so for printed materials
the table needs a layer-direction knockdown, applied where the part's print
orientation is known and flagged as an assumption where it is not. Getting
this wrong is the most likely way a correct formula gives a wrong answer.
The values are not in the repo; they must be taken from datasheets and
checked, not recalled.

## 5. How a change follows through

The example from the discussion: the tube is made wider. Textbook numbers for
a steel tube, 20 mm outside and 16 mm inside (wall 2 mm), second moment
I = pi (D^4 - d^4) / 64:

- Original: I = 4637 mm^4.
- **Widen to 24 mm, keep the 2 mm wall:** I = 8432 mm^4, 1.82 times as stiff.
  Nothing broke, but the part is heavier than it needs to be.
- **Widen to 24 mm and hold the original stiffness:** the wall can fall to
  0.96 mm, and the section's area, hence mass, to 0.62 of the original.
- **That thinner wall may violate a manufacturing floor** (0.8 mm will print,
  3 mm is the structural floor in `MEMBER_STRENGTH`; whether a tube wall falls
  under that rule has to be checked). So the tool does not just return the
  textbook answer. It returns the answer, then `check` returns the finding
  that the wall is under the process floor, and the agent picks a wall that
  satisfies both.

That sequence, a physics result followed by a geometry check, is the part
that is Intuition CAD's and not any single formula's. It also shows the two ways a
change propagates, which the design needs both of:

1. **Explicit relations** where the dependency is known: the recipe stores
   that a wall is derived from a stiffness target, so a new diameter re-solves
   the wall with no model call.
2. **Verification-driven repair** for everything else: the acceptance list
   from `FRONTIER.md` carries the physics items, `check` runs `simulate` after
   a change and reports what no longer holds, and the agent fixes it.

`REWIND.md` item 2 documents what happens without (2): a `rewind` that changes
the box size leaves derived openings stale and "only the geometry checks can
notice". Physics items in the acceptance list extend that net to loads and
temperatures.

## 6. Where it plugs in

- `fusion_actions.py` is not touched. `simulate` is a tool beside `state` and
  `check` in the Phase 2 toolset of `FRONTIER.md`, backed by a new module with
  no model and no CAD in it, in the way `design_checks.py` is: arithmetic over
  a state dict and a stated load case.
- `design_checks.py` gains a finding kind for "a stated physical item no
  longer holds" so the existing gate, ledger and UI carry it. It stays
  silent when the brief states no load or heat input. A false alarm on a part
  with no load is the failure that matters most, as for every other check.
- The brief supplies the load case. If it states none, the agent asks
  (`ask_user`) or states its assumption and marks the result unverified. It
  never invents a load and reports a margin.

## 7. How it is tested

- **Against textbook cases, in the suite.** Every formula is tested with the
  worked example it comes from (cantilever on a 10 x 10 mm steel bar, 100 mm
  long, 100 N: 0.20 mm; hollow tube second moment; Euler load; thin-wall hoop
  stress). Each test is broken on purpose to confirm it fails.
- **Against false alarms.** The test file drives families the formulas should
  stay silent on (parts with no load stated, a section thick enough by a wide
  margin) as the false-positive half of `test_design_checks` does.
- **In the benchmark.** `FRONTIER.md` section 4 gets physical acceptance items
  ("deflection under 0.5 mm at 50 N", "box temperature rise under 20 K at
  4 W") and **change briefs**: each brief followed by two or three changes
  whose knock-on items are scored. Scored by the separate scorer, which must
  not reuse `simulate`'s own code, or the tool grades itself.

## 8. Open-source options

Licences as declared on each package's PyPI page on 2026-10-20. That is
metadata, not a legal review, and **dependencies of these packages have not
been checked.** One is suspected (the mesher `sectionproperties` depends on
may carry its own restrictive licence) and unverified.

| Package | Declared licence | Use here |
|---|---|---|
| `fluids`, `ht` | MIT | convection, vent flow and pipe-flow correlations |
| `thermo`, `CoolProp` | MIT | properties of air and water |
| `sectionproperties` | MIT | second moment and torsion of arbitrary sections |
| `PyNiteFEA` | MIT | beam, frame and plate analysis |
| `scikit-fem`, `sfepy` | BSD | linear 3D finite elements in Python |
| `meshio`, `pyvista` | MIT | mesh conversion and results |
| `ngsolve`, `netgen-mesher` | LGPL-2.1 | mesher and solver; whether a closed-source app may bundle it depends on how it is linked |
| `gmsh`, `anastruct`, `pygalmesh`, `pygmsh` | GPL | avoid, or run as a separate program |
| CalculiX, OpenFOAM | GPL | avoid, or run as a separate program the user installs |

What follows from it:

- **Closed-form tier.** Beam, buckling and hoop-stress formulas are a few
  lines each: write them and test them against textbook cases. Use `fluids`,
  `ht` and `sectionproperties` where the formulas are long (convection
  coefficients, vent flow, unusual sections), since a mistake is likelier
  there.
- **FEA.** `scikit-fem` or `sfepy` solve linear 3D problems with no GPL code.
  The gap is meshing a CAD shape into tetrahedra: `gmsh` is the usual tool
  and is GPL, `netgen` is LGPL, and what FreeCAD's own meshing would give is
  not checked.
- **CFD.** No permissively licensed CFD library was found. `fluids` and `ht`
  give engineering estimates (is this vent large enough for 4 W) without a
  flow simulation. Real CFD stays out of scope unless OpenFOAM is run as a
  separate program the user installs.
- **Dependencies.** `test_contracts` requires every `requirements.txt` line
  to be classified as required or optional. Heavy numeric packages are
  optional, like Pillow, and the code degrades cleanly without them.
- **Validation is still ours.** A library's output is tested against textbook
  cases and the separate scorer, or the tool grades itself.

## 9. Decisions needed

1. **FEA route.** Use `scikit-fem` or `sfepy` for the solver, then decide the
   mesher: separate-process `gmsh`, bundled `netgen` (LGPL, needs a legal
   reading as `CAD_BACKEND.md` section 2b does), or FreeCAD's own. Nothing in
   sections 3 to 7 needs this; only the `fea` and `cfd` rows do.
2. **Whose numbers.** Who checks the material table against datasheets? An
   unchecked table is worse than none.
3. **Which families first.** The recipe tells a tube, a bracket and a case
   apart. Brackets and tubes have the cleanest closed forms; enclosures
   (vent area against a heat input) are the family with the most existing
   cases (Pi 4, Pi 5).
4. **Tier.** I propose the closed-form tools in `medium` (they cost
   milliseconds), and FEA or CFD in `high` only if they are ever built.

## 10. What would show this is wrong

- Change briefs score the same with and without `simulate`: the model already
  keeps the knock-on items right, and the tool adds nothing.
- Results are right only for the textbook shapes and the part is rarely that
  shape: the closed forms are too narrow, and the value is only FEA.
- Material values or load assumptions drive more wrong answers than the
  formulas fix: section 4 is the risk, not the arithmetic.

## 11. Order and size

| Step | Depends on | Size |
|---|---|---|
| 1 Material properties and sources | decision 2 | small, needs a person |
| 2 `simulate` module and textbook tests | 1 | small |
| 3 Finding kind in `design_checks`, silent without a load | 2 | small |
| 4 Physical items and change briefs in the benchmark | `FRONTIER.md` phase 0 | medium |
| 5 Tool wiring in the Phase 2 toolset | `FRONTIER.md` phase 2 | small |
| 6 FEA on `scikit-fem` or `sfepy`, then CFD estimates | decision 1, results of 4 | large, undecided |

Each code step: its own commit, suite green, guards broken on purpose, a
live run on the kernel before commit, and a "not verified" list.

## 12. Not verified

- Every formula and number above is textbook arithmetic, computed here, not
  tested in the repo.
- Material properties: none stated here, none in the repo.
- Whether FreeCAD's FEM or the CfdOF add-on runs in the headless kernel:
  not tried.
- Whether `MEMBER_STRENGTH`'s 3 mm applies to a tube wall: not checked.
- Licences in section 8: read from PyPI metadata only. Not checked: the
  packages' dependencies, Palabos and FluidX3D (nothing found), and whether
  any of these install and run on Python 3.14 here.
- Whether `scikit-fem` reproduces the 0.20 mm cantilever: not tried.
