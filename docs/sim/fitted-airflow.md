# Airflow on cells that follow the skin: `flow(engine="fitted")` (2026-12-24)

`flow` cuts the bodies into boxes, and a slanted or round skin becomes a staircase: a wing's lift and drag never come out of it. With `engine: "fitted"` the same call is solved on cells that follow the skin, with thin layers along it, by OpenFOAM. It is never chosen by itself.

Files: `kernel/athena_kernel/fitted.py` (the setup, the answer), `cfd_mesh.py` and `cfd_flat.py` (the mesh, in three dimensions and for a section), `cfd_case.py` (OpenFOAM's files), `cfd_engine.py` (the run, a process of its own), `cfd_fetch.py` (where the program comes from). Checked by `tests/test_cfd_engine.py` (needs no engine) and `tests/test_kernel_flow_fitted.py`; against published figures by `tools/airflow_cases.py`. Why OpenFOAM: [CFD_ENGINE.md](../design/CFD_ENGINE.md).

## The program

OpenFOAM is GPL. It is a separate program, run as one, and never in the package. Nothing is downloaded unless the person asks:

```
python3 kernel/athena_kernel/cfd_fetch.py             # what is found, or what is missing
python3 kernel/athena_kernel/cfd_fetch.py --get       # download it (Mac: 265 MB, 1.2 GB on disk)
python3 kernel/athena_kernel/cfd_fetch.py --remove
```

Pinned by SHA-256. On a Mac the disk image is taken out of the publisher's app and attached read-only while a run uses it; the app is never opened. `AI_CAD_OPENFOAM` names an installation (a folder with `etc/bashrc`, the app, its image). `AI_CAD_AIRFLOW_HOME` moves the whole folder. With none found the answer is NOT MEASURED with the size, the command and what the run would take.

## Call shapes

```python
simulate("flow", engine="fitted", minutes=30, cores=4, ...)     # the rest as for the box engine
simulate("flow", job="5462db82218280b3")                        # look, or wait on
simulate("flow", job="5462db82218280b3", stop=True)             # end it; its files are removed
```

| Input | Meaning |
|---|---|
| `minutes` | when the run is ended (default 10). It writes what it has and says NOT SETTLED; the same call with more goes on from there |
| `time_limit_s` | how long this call waits. The run goes on past it: `status: "RUNNING"`, with `job.id`, the step, residuals and forces so far |
| `cores` | default 4, or half the machine's if that is less |
| `detail` | also takes `layers`: how many, or `{count, first_mm, y_plus}` |
| `turbulence` | also `{intensity, viscosity_ratio}` of what comes in (default 0.0025 and 10 in the open, 0.05 inside) |
| `max_cells` | default 1,500,000; about 2.6 kB a cell |

Taken as the box engine takes them: `bodies`, `domain`, `fans` and `openings` on the sides, `sides`, `moving`, `pose`, `probes`, `planes`, `converge`. Refused in words: heat, `contacts`, `exchange`, `resistances`, buoyancy, a fan inside the domain.

An unanswered call and the same call later are one run: it is named by its exact inputs. A run starts from the nearest solved one of the same kind. Finished ones are kept up to `AI_CAD_AIRFLOW_KEEP_GB` (2).

## What it answers

- Each body's `force_n`, `friction_n`, `swing_n` (a wake that never stands still is averaged and its swing said), `drag_n` along the stream and `across_stream_n`; where it is pressed most and least; `flow_left_share`, the share of its skin the flow has left.
- `wall`: how far the first cells are from the skin in wall units, and whether that suits the turbulence model.
- `joints`, `moving` (torque, power to drive), `fans` on their curves, `probes`, `planes`.
- `convergence.bodies`: each body's verdict from two meshes, with `drag_good_to_n` and `drag_verdict` apart (they count what the domain's sides add), because a wing's drag is a few hundredths of the whole force and its error hides in it.
- `separated`: bodies the flow leaves. Their drag is never called better than rough, however well two meshes agree.
- The skin's pressure and friction, face by face, for other analyses: `fitted.skin(job, body)`.

NOT MEASURED, with why: a mesh that could not be made, a solver that blew up twice, a body lost between the cells, a flow or force that cannot be true.

**A shape that is the same all along** one axis, between two `symmetry` sides, is solved as one slice with layers that resolve the skin (first cell about half a wall unit): a wing's section takes a minute.

## The domain must be large for what lifts

Sides that hold the stream's direction bend it round a lifting body and add drag two meshes do not show. For a section it is close to lift x circulation / (4 pi x distance): `drag_from_the_sides_n`, warned of past 3 % of the drag. Measured on NACA 0012 at 10 degrees: from 40 to 200 chords the drag fell by 0.00091, and the formula says 0.00091.

## Measured against

Through the product's own call, `python3 tools/airflow_cases.py NAME`, on a 16 GB Apple-silicon Mac, 4 cores.

| Case | Cells | Minutes | Got | Published | Error |
|---|---|---|---|---|---|
| sphere, Reynolds 100 | 5,182 | 0.5 | drag 1.113 | 1.092, Schiller and Naumann's correlation | +2.0 % |
| NACA 0012, 4 deg, Re 6 M | 31,512 | 0.6 | lift 0.443, drag 0.00861 | 0.427, 0.00823, NASA TM 4074, tripped | +3.7 %, +4.7 % |
| the same, cells half as long | 61,675 | 1.4 | 0.443, 0.00855 | | +3.8 %, +3.9 % |
| the same, a quarter | 157,181 | 2.7 | 0.444, 0.00856 | | +4.0 %, +4.1 % |
| NACA 0012, 10 deg, sides at 40 chords | 71,063 | 1.1 | 1.073, 0.01367 | 1.059, 0.01191 | +1.4 %, +15 % |
| the same, sides at 200 chords | 75,054 | 1.1 | 1.077, 0.01276 | | +1.8 %, +7.1 % |
| two blocks over a moving floor, Re 100 | 50,530 | | drag 1.829 and 0.217, lift 0.576 and 0.313 | 1.92, 0.229, 0.586, 0.326 (10.3389/fmech.2025.1727981) | -4.7, -5.3, -1.8, -4.0 % |
| shaft turning in a bore | 25,236 | | torque 4.721e-10 N m | 4.737e-10, closed form | -0.3 % |
| wing, aspect ratio 6, 4 deg, half of it, 10 mm cells on a 300 mm chord | 268,051 | 3.7 | lift 0.283 | 0.316, Helmbold's formula for a frictionless wing | -10 % |
| the same, 5 mm cells | 542,155 | 7.4 | lift 0.294 | | -7.0 % |
| Ahmed's car body, 25 degree back, few cells | 14,567 | 0.5 | drag 0.337, verdict "not to be used" | 0.298 (secondary) | +13 % |

**Thin edges.** Before the mesher looked for them, that wing lifted 29 % too little with 10 mm cells and 43 % too little with 5 mm: its 1.2 mm trailing edge was lost between the cells, and what its lift hangs on with it, while two meshes agreed to 4 %. An edge on whose two sides the skin faces opposite ways (a trailing edge, a plate's rim) now gets cells of half its thickness, down to a sixteenth of the skin's own, within `max_cells`. A body under 8 cells across is never called better than rough.

At 10 degrees NASA's own program with the same turbulence model gives 1.0778 and 0.01236, so most of what is left there is the model's and the experiment's difference, not the cells'.

The box engine on the two blocks gives a drag of 1.971 in front: the published figure lies between the two.

On Linux (4-core x86-64 runners, `.github/workflows/airflow.yml`, 2026-12-25) every case above came within 1.2 % of the Mac's figure, and more were run:

| Case | Cells | Minutes | Got | Published | Error |
|---|---|---|---|---|---|
| wing, aspect ratio 6, 4 mm cells | 718,407 | 10 | lift 0.302 | 0.316, Helmbold | -4.4 % |
| Ahmed's car body, 25 degree back | 137,155 | 3.1 | drag 0.296, verdict "rough" | 0.298 (secondary) | -0.7 % |
| the same, 35 degree back | 136,761 | 1.9 | drag 0.290, verdict "not to be used" | 0.26 to 0.28, not confirmed at its source | +4 to +12 % |

## Not verified, and known faults

- No run has been compared with a bench test of anybody's own part.
- A blunt body's drag is not to be trusted, and two of them are not to be ranked: Ahmed's 35 degree back came out 35 to 45 % high in the trial, above the 25 degree one it should be below.
- Layers do not always hold. A stack that ends much thinner than the cells beyond it is taken away by the mesher: on Ahmed's body with 20 mm cells and a first cell for 40 wall units, three layers kept nothing and twelve (what it picks with no `count`) kept 65 % of their thickness. Near sharp edges it is thinned: a block 5 to 12 cells across grew layers on 98 % of its faces and kept 49 % of their thickness. In three dimensions a stack fine enough to resolve the skin (`y_plus` under 5) mostly does not hold either: 36 % on a plain block with 8 mm cells. A section has its own mesher and does resolve it. The answer says how much was kept, `layers.thickness_share`.
- An assembly of many small parts is poorly served. The arm example (16 bodies, 126,344 cells) ran 15 minutes and had still not settled, one small horn was lost between the cells, and the large bodies' forces came out "not to be used": screws and horns get 3 to 7 cells across, and the wakes swing. Fewer `bodies`, or `detail` on the one that matters, is what helps.
- The time said before a run is for a body that settles; one with swinging wakes takes several times that, or never settles.
- A turbulent turning wheel on the ground has not been compared with anything.
- Windows has none. On Linux the pinned package is conda-forge's v2412, whose build transposes a tensor wrongly in its own memory (github.com/conda-forge/openfoam-feedstock/issues/8): the two blocks' lift came out 0.795. `cache {grad(U);}` in `cfd_case.write_relaxation` keeps it from doing so. Do not remove it.
- Transition is not modelled: the skin is turbulent from its front, or laminar all over.
