# Moving off Fusion 360 — design note

> **2026-12-09:** Fusion was removed on 2026-11-11 (§11, **Done**), so the kernel is the only CAD. The app this note hides the kernel inside went on 2026-12-08 (`MCP_ONLY.md`): the kernel is now started by the local MCP server.

**Status: in progress.** Sections 1 to 8 were written before FreeCAD had been
run and are from its documentation. Section 9 is the spike: what was measured
on FreeCAD 1.1.4 on 2026-10-01, and the design decisions that followed. Where
the two disagree, section 9 wins. `CLAUDE.md` records why that
matters: the first time the Fusion catalog was actually run, 6 of 29 actions
were broken.

Goal: Intuition CAD builds in an open-source CAD that we fork and control, and Fusion
360 is removed from the product.

## 1. Recommendation

**Fork FreeCAD 1.1.x.** It is the only candidate that has all five things
Intuition CAD already depends on:

| need (where Intuition CAD uses it) | FreeCAD | build123d / CadQuery | SolveSpace | Dune 3D | OpenSCAD | Blender |
|---|---|---|---|---|---|---|
| B-rep solids, not a mesh (the product statement) | yes, OpenCASCADE | yes, OpenCASCADE | own NURBS kernel | yes, OpenCASCADE | **no**, CSG to mesh | **no** |
| fillet, chamfer, shell, sweep, loft (the catalog) | yes | yes | **no fillet or chamfer** | fillet and chamfer | no | n/a |
| Python scripting inside the app (the bridge) | yes, the whole app | it *is* Python | no | no | own language | yes |
| parts, joints, limits, gear and rack couplings (`joint`, `joint_limit`, `motion_link`) | yes: Assembly workbench, 13 joint types incl. Gears and Rack and Pinion, grounded parts | no joints or solver | constraints only | no | no | no |
| a GUI the user can watch and edit in | yes | no (a viewer at most) | yes | yes | preview only | yes |
| licence | LGPL-2.1-or-later | Apache-2.0 | GPL-3 | GPL-3 | GPL-2 | GPL |

build123d/CadQuery is the serious alternative and is worth naming honestly: it
is the same kernel with a far smaller surface, pip-installable, and trivially
testable. It loses on two things this product has: it is a library, so there is
nothing to fork and no application for the user to open the part in, and it
has no assembly solver, so hinges, joint limits and gear trains (9 assembly
and 8 mechanism actions of the catalog's 37) would have to be built from
nothing.

## 2. What "fork" should mean

FreeCAD is roughly 49,000 commits of C++ and Python with Qt, Coin3D and
OpenCASCADE underneath. Ondsel was a funded company that forked it, and what
survived of that fork is the part that was merged back upstream. So:

**A thin fork.** Our own repository tracking an upstream release tag, with the
diff against upstream kept as close to zero as we can. Intuition CAD's integration
lives in an external module (a FreeCAD "Mod" directory, pure Python) that the
fork ships with, not in patches to the core.

What the fork buys even at zero diff:

- **A pinned build.** Fusion auto-updated from 2704 to 2705 mid-round and
  broke `make_component` on every run (Part-intent documents). That cannot
  happen to a build we ship.
- **One known install.** The "installed copy vs repo copy", the stale loaded
  module, and the add-in pointing at a worktree all come from Fusion owning
  the process. Intuition CAD launches the fork itself.
- **Room to patch** when a real need shows up (branding, a startup flag, a
  kernel fix), without having decided today what those are.

LGPL-2.1 lets us fork and ship it; changes to FreeCAD's own files stay LGPL.
Intuition CAD talks to it across a process boundary, as it does to Fusion. This is a
reading of the licence, not legal advice.

## 2a. Full integration: one app, no separate CAD

Asked after the first draft: can the fork be fully modified and integrated
into Intuition CAD, so there is no second application? Yes. There are three shapes,
and they differ in which program owns the window.

| | what the user sees | what we modify in FreeCAD | cost and risk |
|---|---|---|---|
| **A. Kernel inside Intuition CAD.app** | Only Intuition CAD. The SwiftUI app draws the model itself from meshes the kernel tessellates. No FreeCAD window exists. | Almost nothing: a headless build with the workbenches we use, bundled in the app. | A 3-D viewer in the Mac app (orbit, zoom, section, pick). No hand editing: the part changes only through Intuition CAD. Lowest merge debt. |
| **B. Intuition CAD becomes the fork** | One Qt application named Intuition CAD: FreeCAD's viewport and feature tree, with Intuition CAD's conversation as a docked panel. Sketching and editing by hand all work. | Branding (documented `branding.xml`: name, icon, splash, start workbench), a trimmed workbench list, our own workbench and panels in Python, then core patches as needs arise. | The SwiftUI app is replaced by a Qt/PySide front end, or kept only as a launcher. Qt look on macOS. What Ondsel did. |
| **C. FreeCAD's viewport embedded in the SwiftUI app** | The current Intuition CAD app with FreeCAD's real 3-D view inside one of its panes. | Deep: FreeCAD's GUI library, Qt and its Python loaded into Intuition CAD's own process. | Two UI toolkits and two event loops in one process. macOS has no supported way to embed another process's view, so it must be in-process. Highest risk, and every FreeCAD release can break it. Not recommended. |

The choice between A and B is one product question: **does the user ever edit
the part by hand** (draw a sketch, drag a face, pick an edge to fillet), or is
talking to Intuition CAD and changing parameters the only way a part changes? Hand
editing means B. Otherwise A keeps the app that exists and hides the CAD
completely.

Either way the work in sections 3 to 6 is the same and comes first: the
bridge, the state export and the catalog are what both shapes stand on. A and
B diverge only at step 8 (front ends).

Two limits on "fully modify":

- **Every change to FreeCAD's core C++ is a merge to carry** at each upstream
  release. Changes at the documented edges (branding, workbench selection,
  preferences, Python modules) carry almost none. The plan is to modify at
  the edges freely and the core only for a reason we can name.
- **Licence.** Intuition CAD stays closed source, which constrains how the fork is
  wired in. See 2b.

**Decided 2026-10-01: shape A.** The user never edits by hand; Intuition CAD.app is
the only interface and draws the model itself.

## 2b. Keeping Intuition CAD closed source

Intuition CAD will not be open source. FreeCAD is LGPL, and the LGPL is written for
exactly this: a closed program may use an LGPL one as long as the two stay
separable. Shape A is the easiest shape to do that in, because the fork is a
separate executable that Intuition CAD starts and talks to over files or a pipe.

What has to be true, as engineering rules:

1. **The process boundary is the licence boundary.** Intuition CAD's code (pipeline,
   agents, design checks, catalog, the Swift app) never links FreeCAD and
   never contains FreeCAD source. Nobody copies a function out of the fork
   into Intuition CAD, however small.
2. **The fork is its own public repository.** Everything in it, including our
   changes to FreeCAD's files, is LGPL and published at the exact tag each
   Intuition CAD release ships. That is the "offer the source" obligation met in the
   simplest way.
3. **The bridge module that runs inside FreeCAD is LGPL too, and stays thin.**
   It is protocol, state export, rollback and renders. Nothing proprietary
   goes in it. The action templates stay on Intuition CAD's side and are sent across
   as scripts, the way a user's macro would be.
4. **The user can swap the fork.** The bundled FreeCAD sits in the app bundle
   as a replaceable directory, not statically merged into Intuition CAD's binary, and
   Intuition CAD does not verify or lock it. This also satisfies the stricter
   LGPL-3 terms of the Qt pieces FreeCAD needs.
5. **Notices ship with the app.** A third-party notices file and an About
   entry: "built on FreeCAD", the LGPL text, FreeCAD's and each dependency's
   copyright notices, and the link to the fork's source.
6. **Intuition CAD's own licence terms must not forbid** modifying the bundled LGPL
   parts or reverse engineering to debug such modifications. LGPL-2.1
   section 6 requires that carve-out; the rest of the EULA can be as closed
   as wanted.
7. **Ship only what is needed and audit it.** Build the fork with the
   workbenches Intuition CAD uses (Part, PartDesign, Sketcher, Assembly,
   Spreadsheet). A headless build drops the GUI stack. Before the first
   release, list every library in the bundle with its licence; anything GPL
   (some FreeCAD add-ons and external solvers are) is left out.
8. **The name.** A modified build is not called FreeCAD and does not use its
   logo. In shape A the user never sees it; the credit lives in About.

Consequences for the plan: shape C (FreeCAD's GUI loaded into Intuition CAD's
process) is now ruled out on licence grounds as well as technical ones, and
"fully modify" means modifying the fork in the open while the product around
it stays closed.

Distribution outside the Mac App Store is assumed. App Store sandboxing and
the replaceability rule in point 4 do not sit together easily.

This is an engineering reading of the licences, not legal advice. Have a
lawyer read the EULA and the notices file before the first paid release.

## 3. The seam: what survives untouched

The pipeline never calls Fusion. It writes a request file and reads a response
whose `state` is a plain dict. Measured on this checkout:

| | lines | `adsk` references |
|---|---|---|
| `design_checks.py` | 6,427 | 0 |
| `revise.py`, `session.py`, `ledger.py`, `lessons.py`, `budget.py`, `web_facts.py` | 4,142 | 0 |
| `agents/design_knowledge.py` | 1,423 | 0 |
| `pipeline.py` | 6,825 | 3 |

So the design is: **hold three contracts fixed and replace what is under
them.**

1. **The bridge protocol**: `execute_script` / `get_state` / `revert`, a
   response with `status`, `stdout`, `state`, `error`, plus the ack receipt and
   the four render files.
2. **The state dict**: every key `_body_info`, `_sketch_info`, `_param_info`,
   `_component_info`, `_joint_info`, `_motion_link_info` and `_timeline_info`
   export today (`bbox_fill`, `base_footprint_mm2`, `base_span_mm`,
   `top_opening_mm2`, `through_holes`, `max_overhang_deg`, `disjoint_lumps`,
   `tangent_edges`, `fillet_radii_mm`, `open_ends`, ...). All of them are
   arithmetic over faces, edges, loops and shells, which OpenCASCADE exposes.
3. **The action catalog's public face**: the 37 ids, their slots, their planner
   notes and their outcome guards. Plans, the gate, `run_actions` batching and
   the recipe trim all key on these.

If those hold, the design gate, every measured check, the lead agent, the
fast path, the ledger, lessons, budget, research, the TUI and the Mac app's
reducer need no change.

## 4. What gets rewritten

| piece | lines today | what happens |
|---|---|---|
| `fusion_addin/` (bridge, state export, rollback, renders, helpers) | 2,560 | rewritten as a FreeCAD module. Rollback becomes a document transaction (`openTransaction` / `abortTransaction`) instead of deleting timeline entries. |
| `fusion_actions.py` templates | 8,537 (about 105 `adsk` refs in the templates; the slot engine, validation and notes stay) | every template re-written against Part / PartDesign / Sketcher / Assembly, in tiers (section 6). |
| `llm.py` preflight (`check_script`) | ~1,800 of 4,806 | the Fusion-specific checks go; the general ones (syntax, undefined names, unbounded delete loops, script normalisation) stay. |
| `fusion_api_surface.py` + probe | 1,217 | replaced by the same introspection against FreeCAD's modules, or dropped if push-errors prove enough. |
| cheatsheets: `agents/geometryAgent.py`, `instructions.py`, `materialsAgent.py` | 2,220 | rewritten. This is the part with the least to carry over. |
| `fusion_selftest.py` | 2,156 | groups and declared counts stay; the probes are rewritten. |
| installers, `FRESH_DOCUMENT_SCRIPT`, design-intent switch, App Nap activity, `messageBox` guard | — | deleted. See below. |
| Mac app onboarding and settings, `gui_bridge` `ready` event | — | the "connect Fusion" card becomes "Intuition CAD starts its CAD". |
| tests | 13 test files mock the bridge by name | the mocks keep working through the seam; `test_actions`, `test_preflight`, `test_addin_helpers`, `test_selftest`, `test_cheatsheet` need real rework. |

### What goes away, and it is a lot of `CLAUDE.md`'s history

- **The whole silent-10x family.** FreeCAD's API is in millimetres. All six
  routes `CLAUDE.md` records (`mm()` nested in `p3d()`, `createByReal`, a bare
  literal in a typed slot, `.value` into a helper, millimetres into
  `Point3D.create`, a display-only `'mm'` on a parameter) exist because Fusion
  is in centimetres. The unit helpers and their checks can be deleted.
- **The installed-copy and stale-module problems**, and
  `install_action_runner_addin.py` with them.
- **Nobody-is-watching failures**: App Nap throttling and the modal
  `messageBox`, if the kernel runs as our own child process.
- **Vendor updates under a run.**

### What gets harder, stated plainly

- **Fillet and shell robustness.** OpenCASCADE's fillet and thickness
  operations fail on geometry Fusion's kernel handles. These are already the
  two operations with the most logged trouble here. Expect `fillet_edges`
  `where=all` on a shelled body, and `shell_body` on anything curved, to need
  narrower defaults or fallbacks. This is the largest technical risk and is
  the first thing the spike measures.
- **Topological naming.** Mitigated in FreeCAD 1.0+, not solved. The catalog
  already picks faces and edges by geometry ("which way it looks", distance
  from the axis) and never by index, which is the right habit to have arrived
  with.
- **A PartDesign Body is one contiguous solid.** Intuition CAD's plans build loose
  bodies and `combine` them. Either each Intuition CAD body is its own PartDesign
  Body with Part-level booleans between them, or the templates work at the
  Part shape level and wrap results as features. That choice decides whether
  the user gets an editable feature tree, and it needs the spike.
- **No timeline.** `timeline_len` drives the `+N −M` counter and the
  no-progress stall guard. The replacement is the document's object count, and
  the rolled-back flag has no equivalent.
- **Motion links.** `motion_link` maps to the Assembly "Gears" and "Rack and
  Pinion" joints, which state a ratio by two radii rather than by two angles.
  The drive check, the sign conventions for `hinge`, and "the first part is
  the one that turns" were all measured on Fusion and must be re-measured.
- **Model familiarity.** The builder's `run_script` path leans on what the
  model already knows of the API. That needs measuring for FreeCAD the way
  `model_bench.py` measures the contract today.

## 5. How Intuition CAD runs it: the CAD is hidden

Confirmed 2026-10-01: the user sees the part and never the CAD. There is no
FreeCAD window, no second dock icon and nothing extra to install.

- **The kernel is a helper inside Intuition CAD.app.** The fork is built headless
  (`FreeCADCmd`, no GUI code at all) and lives in the app bundle. Intuition CAD
  starts it when a design opens and stops it on quit. It is the same JSON
  bridge as today with a pipe in place of the watched files.
- **Intuition CAD draws the part.** After each step the kernel tessellates every
  body and sends triangles, edge polylines, per-part transforms and colours.
  The Mac app renders them in its own view (SceneKit or RealityKit), so the
  look is ours: shading, edge lines, section cuts, exploded views, and joints
  animated by asking the kernel to solve a pose and sending the transforms.
- **The review renders come from the same renderer.** The reviewers' contact
  sheet (iso, front, right, top, outline) is drawn offscreen from that mesh
  by a small bundled command-line renderer, which `pipeline.py` and the TUI
  call too. This removes the open question of whether FreeCAD can render
  without a window: it never has to. The outline cell becomes a direct
  black-on-white render instead of background subtraction on a screenshot.
- **Tests use the same kernel.** Headless is the only mode, so the catalog is
  executable in the test suite and in CI, which is the thing `CLAUDE.md` says
  in eight places cannot be done with Fusion.
- **Export is how a part leaves Intuition CAD**: STEP, STL and 3MF from the kernel,
  and the native document for anyone who wants to open it elsewhere.

"Hidden" is about the interface. It cannot mean undisclosed: the licence
requires the credit and the source link (section 2b, points 2 and 5). An
Acknowledgements screen in About is enough.

FreeCAD bundles its own Python, almost certainly not 3.14. The kernel staying
a separate process means Intuition CAD's interpreter and FreeCAD's never have to
match.

New work this adds, beyond the bridge and catalog: the mesh export in the
bridge, the 3-D view in the Mac app, and the offscreen renderer.

## 6. Order of work

Per the working agreement: this note first, then small commits, tests green
after each, deletions last.

0. **Spike, before any commit.** Install upstream FreeCAD 1.1.4 and run, by
   hand, the dozen operations in section 8. Report the results here. If fillet
   and shell are as weak as feared, that changes the plan before code exists.
1. **Extract the bridge seam** out of `llm.py` (send, wait, state, render,
   ack) behind one module, with Fusion as the only backend. Behaviour
   preserving; proven by the existing suite alone.
2. **The FreeCAD bridge module**: protocol, transaction rollback, and the full
   state export, with a headless test that builds a cylinder and a cone and
   asserts the same numbers the Fusion self-test asserts (2827.43 mm², 0.0).
3. **Tier 1 actions, the mug path**: `user_parameters`, `revolve_profile`,
   `extrude_rectangle`, `shell_body`, `sweep_handle`, `fillet_edges`,
   `chamfer_edges`, `hole`, `cut_pocket`, `combine`, `delete_bodies`,
   `clear_void`. Each lands with its self-test group running headless.
4. **Tier 2**: the outline and silhouette family, patterns, `groove`,
   `flute_band`, `face_pocket`, `emboss_text`, `loft`, `rod`, the three
   surface actions.
5. **Tier 3, assemblies**: `make_component`, `unfile_component`, `joint`,
   `joint_limit`, `pin_socket`, `hinge`.
6. **Tier 4, mechanisms**: `spur_gear`, `stack_gear`, `motion_link`,
   `gear_train`, `assemble_gears`.
7. **Preflight and cheatsheets** for the new API; the unit checks deleted.
8. **Display**: mesh export from the bridge, the offscreen renderer for the
   review sheet, then the 3-D view in the Mac app. Intuition CAD starts and stops
   the kernel; the Fusion onboarding card goes.
9. **The fork itself**: repository, pinned tag, build, and bundling.
10. **Delete Fusion**: add-in, installers, API surface, legacy protocol, after
    listing every reference. Then rename the `fusion_*` files.

A live run on the mug brief after step 3 and on the hinged box after step 5.

## 7. Decisions needed

1. **FreeCAD as the base?** Or do you have another in mind.
2. **Thin fork with an external module** (recommended), or a deep fork that
   patches and rebrands the application?
3. ~~Does the user see the CAD window?~~ **Decided: no.** Shape A, a headless
   kernel with a 3-D viewer built into the Mac app (section 2a).
4. **Cut over or run both?** Keep Fusion working behind the seam until
   FreeCAD passes the self-test (recommended), or remove it first.
5. **Keep free-form `run_script`?** The alternative is catalog-only on the new
   backend, with `unknown_action` as the only escape. It would remove the
   cheatsheet (most of the builder's prompt) and most of preflight, and the
   record in `CLAUDE.md` shows hand-written script is where builds fail.
6. **Distribution.** Bundle the fork inside Intuition CAD.app, or install it
   separately. A FreeCAD bundle is several hundred megabytes.
7. **The fork's home.** A new repository under your account; I will not
   create it or push to it without being asked.

## 8. Not verified

Nothing here was executed. The spike in step 0 must answer, on FreeCAD 1.1.4
on this Mac:

- shell a revolved, tapered vessel open at the top; shell a box
- fillet: bottom loop, outer vertical edges, and all edges of a shelled box
- sweep a round section along a three-point arc and fuse it to a tapered body
- loft two circles; boolean cut and fuse between separate bodies
- text on a face; circular and rectangular pattern counts
- a parameter table (VarSet or spreadsheet) driving a feature, then edited
  and recomputed, for `revise.py`
- transaction abort after a failed script restores the document exactly
- every state field computed for a cylinder, a cone, a block bored through,
  and a shelled mug, compared with the numbers Fusion gave
- Assembly from Python: two parts, a revolute joint, a limit, drive it, and
  read the moved bounding box; which part turns and which sign opens
- a Gears joint between two revolute joints, driven, ratio read back
- tessellation: mesh and edge export for a mug and an assembly, its size and
  time, and whether a headless build with no GUI libraries is possible
- which Python the bundle ships, and how long a cold headless start takes
- building the fork from source on Apple silicon, and the bundle's size

## 9. Spike results — FreeCAD 1.1.4, headless, Apple silicon, 2026-10-01

Upstream 1.1.4 (official arm64 build, checksum verified) unpacked to
`~/Library/Application Support/Athena/kernel/FreeCAD-1.1.4/` and driven through
`freecadcmd` with no window. Every row below was executed.

| probe | result |
|---|---|
| start | first ever 9.5 s, afterwards **1.1 s**. Python **3.11.14**. numpy, Pillow, scipy are in the bundle. |
| request loop | a JSON-lines loop on stdin/stdout inside `freecadcmd` works, with fd 1 duplicated first so nothing FreeCAD prints can reach the protocol. |
| revolve, loft | tapered frustum, arc silhouette, spline silhouette all build. A two-circle loft weighs exactly the frustum formula (65973.4). |
| shell | tapered mug (wall 3.5), box, arc vase and spline vase all shell to one valid solid. |
| shell, impossible | a 2 mm wall in a 2 mm plate returns the **unchanged solid and no error**. |
| fillet | box bottom loop, box all edges, shelled box outer verticals, mug rim, mug all edges: all build. |
| fillet, order | outer verticals **then** base loop, or both in one call: builds. Base loop **then** verticals: fails (`BRep_API: command not done`). |
| fillet, too big | R2 on both sides of a 3 mm wall is **refused** (Fusion consumed the part to 3.3 mm). R25 on a 43 mm box returns an **invalid shape and no error**. |
| sweep and fuse | Ø11 bar on a three-point arc, fused to the shelled tapered mug: one solid, genus 1. |
| booleans | cut, fuse, 128-hole perforation in one cut (6.7 s). Two solids that only share a face **do fuse**, unlike Fusion. |
| bounding box | `Shape.BoundBox` is **loose on curved faces** (a 120 mm vase read 149). `optimalBoundingBox(False, False)` is exact. |
| state fields | cylinder: base 2827.43 mm², fill 0.7854, 0 holes. Cone on its apex: base 0. Bored block: 1 hole. Mug with handle: 1 hole. Mug with a recessed foot: base 1608 mm² at span 72. All equal to the Fusion numbers in `CLAUDE.md`. |
| rollback | `abortTransaction` restores an added object and a changed shape exactly. `undo` reverts a committed step. |
| parameters | a VarSet property drives a feature through an expression, and editing it recomputes. Custom JSON attributes on a body work. |
| assembly | a revolute joint stated at a world point and axis is enforced: a part moved off the axis snaps back on solve. |
| assembly, limits | an angle limit is **not** enforced by a solve. A part posed past it stays there. |
| assembly, gears | a Gears joint did **not** carry rotation: driving one gear left the other at 0. |
| mesh | a mug tessellates at 0.1 mm in 8 ms: 1,634 vertices, 3,264 triangles. |
| export | STEP, STL, 3MF and the native file all write. |
| bundle | 2.5 GB unpacked. It contains `ccx` and `gmsh`, which are GPL: they must not ship. |

### What this changes

The largest risk in section 4 did not materialise on Intuition CAD's ordinary parts:
shell and fillet work on the mug, the vase and the hinged-box shapes. The
kernel is **more honest** than Fusion on the collapse case and **less honest**
on two others, so three outcome guards are mandatory on this backend: a shell
must reduce volume, a fillet or chamfer must return a valid solid inside the
original bounding box, and every size is read from the exact bounding box.

### Decisions taken from the spike

1. **Direct modelling, not a feature tree.** Each Intuition CAD body is one named
   solid in the document; an operation replaces its shape. No recompute chain,
   no topological-naming exposure, no one-solid-per-Body rule. Nobody edits by
   hand (shape A), so a feature tree has no reader. The kernel keeps its own
   operation log, which is what `timeline` reports.
2. **The catalog operations are functions, not script templates.** They live
   in `kernel/athena_kernel/ops.py` in this repository, are loaded into the
   kernel process, and an action renders to one call. Each has its outcome
   guards in real code and is tested against the real kernel in the suite.
3. **Intuition CAD owns the kinematics.** Joints, limits and couplings are records in
   the document; a pose is computed by rotating or sliding the moving part
   about its stated axis, a coupling by its ratio, a limit by clamping, and a
   collision by a boolean. A positive angle turns the moving part
   right-handed about the stated axis: a definition, not a measurement, so the
   "which part is named first" ambiguity in `CLAUDE.md` cannot occur.
   FreeCAD's solver is not on the critical path.
4. **Review renders are drawn in the kernel process** from the mesh with a
   small numpy rasteriser, until the Mac app's renderer exists.
5. **Parametric edits need an Athena-owned replay.** With direct modelling a
   parameter drives nothing by itself. The route is for slots to accept
   parameter expressions and for the kernel to replay its log with new values.
   Not built yet; `revise.py` reports that the parameter moved nothing.
6. **Cut over behind a switch.** `AI_CAD_BACKEND=kernel` selects the new
   backend; Fusion stays the default until the kernel passes its own tests and
   a live run.

### Licence note on decision 2

`ops.py` and the bridge are Intuition CAD's own code. They import FreeCAD's modules
at run time inside the kernel process and contain no FreeCAD source. That is
"a work that uses the library" under the LGPL, the same position as a
proprietary FreeCAD add-on, so they can stay closed. This revises point 3 of
section 2b, which proposed making the bridge LGPL: that is still the
conservative option, and it is the one thing here to put to a lawyer.

## 10. Status — 2026-10-02

Sections 1 to 9 are the plan and the spike. This is what exists.

### Built

`AI_CAD_BACKEND=kernel` runs the whole pipeline on a headless FreeCAD 1.1.4
that Intuition CAD starts itself. Fusion is still the default and is untouched.

| step of section 6 | state |
|---|---|
| 0 spike | done (section 9) |
| 1 the seam | done differently: `backend.py` is the switch and `llm.py` routes each bridge function. Nothing was extracted into a new module |
| 2 the bridge and the state | done: `kernel_client.py`, `kernel/athena_kernel/server.py`, `model.py`, `state.py` |
| 3 to 6 the catalog | done: all 42 actions (41 now: `sweep_handle` was removed, MAX-26) run on the kernel (`enclosure` was removed in OBJECT_TOOLS.md step 3: 40; `revolve_profile`, `revolve_curved_profile` and `clear_void` in step 4: 37 now) |
| 7 preflight and prompts | partly: a kernel preflight, and kernel sheets for the geometry builder, the materials builder and the materials planner. The planner, the gate and the reviewers read the same text as on Fusion |
| 8 display | mostly: the kernel tessellates and draws the four review views; the bridge sends the mesh after every change; the Mac app draws it in the conversation, has a CAD picker in Settings, and its onboarding no longer asks for Fusion when Intuition CAD's own CAD is chosen. The app has not been looked at on a screen |
| 9 the fork | not started |
| 10 delete Fusion | not started |

Where each group of operations lives, and how it is tested. Every operation
is executed against the real kernel on every run of the suite, and every
guard was mutation-checked: broken on purpose, and required to turn a test
red.

| operations | module | tests | mutations |
|---|---|---|---|
| parameters, body makers, shell, fillet, chamfer, hole, pocket, void, combine, delete, handle | `ops.py` | `test_kernel` | checked per commit |
| curved and stepped revolves, outlines, polygon, ellipse, loft, rod, face pocket, counterbore, slot, groove, patterns | `ops.py` | `test_kernel` | checked per commit |
| parts, joints, limits, pin and socket, hinge | `assembly.py` | `test_kernel` | checked per commit |
| flutes, perforations, ribs, angled cut, text | `surface.py` | `test_kernel` | 51 of 51 caught; after the MAX-47 rewrite (features read the body's real surface) and the faults its live runs found, 32 more: 27 caught first time, and the 5 that were not each got a test (or had the code removed) and were then caught |
| gears, double gears, motion links, trains | `gears.py` | `test_kernel_gears` | 61: 59 caught, 2 change nothing observable |
| selectors (`pick.py`, `made_by` in `model.py`), the general `sweep` (MAX-26) | `pick.py`, `ops.py` | `test_kernel_select`, `test_kernel_sweep` | 28 mutations in `ops.py`, `pick.py`, `model.py` and `fusion_actions.py`: 21 caught first time; 3 more after a test was added (a replaced shape with the same face count, a bar lying on a face) or the pattern was fixed (the join's piece count); 4 change nothing observable (the record's length, guarded by the per-face comparison; a taken name, which `add_body` refuses too; the corners-first selector guard, whose re-pick finds nothing to redo; the volume check alone, which does fire through the two pipe-setting mutations) |
| the core operations (MAX-26, second slice): `extrude_profile`, `revolve_section`, `loft_sections`, `drill`, `mirror`, `transform`, `split`, `pattern_along`, `offset_body`, `thicken`, `draft`, `text_on_face` | `core.py`, `ops.py` | `test_kernel_core` | 130 guards broken on purpose in three groups. Profiles (47): 37 caught first time, 2 more after a test (a profile of three collinear points, an operation that is none of new, join, cut), 8 change nothing observable (the kernel's own `isClosed`, the new body's volume against area x length, `add_body`'s own name check, the centroid on the axis, the loft's volume and length checks). drill, mirror, transform, split, pattern_along (52): 40 caught after the compound-condition mutations were redone and a 65-holes test added, 12 change nothing observable (a hole's coplanar exit, the genus checks, which the common-volume check pre-empts, the volume and centre of a mirror image or a moved body, the sum of a split's halves, `add_body`'s name check). offset, thicken, draft, text (31): 20 caught, 11 change nothing observable (a valid solid, the right volume sign, a draft's face count, a font that exists). |
| distance, clearance, interference, wall thickness, section (read-only; MAX-43) | `measure.py` | `test_kernel_measure`, `test_backend` | 38 on `measure.py` and the server: 34 caught first time, the 3 that were not (the walk downhill, the unit normal, a sheet's refusal) each got a test and were caught; 1 changes nothing observable (the wall ray's choice of the first crossing, guarded twice over). 6 more on `llm.measure`: 5 caught, the sixth (its timeout) after the constant was made different from the default |

### Measured

**Live run 1, `20261001_223224`: a coffee mug.** Completed and reached
`finished`: 33 model calls, 574,512 tokens, 41 minutes, no Fusion running.
The first build stalled on `clear_void` (the void was started inside the
floor); given the fix as guidance, the rebuild batched four actions in one
call and the inspector passed it. It is the ledger's first row with
`cad=kernel`. It found two gaps, both fixed: the materials planner was told
to pick from Fusion's library, and a script that wrapped three fillets in
`try/except` recorded two failures as a success.

**Live run 2, `20261002_071405`: a hinged box.** The first assembly on the
kernel. The build ran `[hinge]` through the pipeline and it was correct:
three holes through the base, two through the lid, a free pin, the parts
filed and a revolute joint stated, which the plan had left out. Then the
builder CUT THE HINGE OFF. The plan's envelope was the box alone, the
knuckles stand 1.7 mm above it, and the harness's over-envelope instruction
told the builder something was too big. It trimmed both bodies back to the
lid's top. The inspector passed the result. That is a harness fault on
either backend, found here because the hinge got far enough to be damaged.
Three fixes: the over-envelope instruction names a planned hinge's knuckles
as an innocent overshoot; the kernel's `hinge` says where its knuckles reach
and not to trim them; and the hinge's planner note tells the planner to state
the envelope with the knuckles in. No measured check for "a hinge was built
and then removed" exists yet.

That run left no `summary.txt` and no ledger row. It was stopped at step 50
by a two-hour limit on the session that was driving it, while its materials
review looped: the inspector read the loose hinge pin's zero footprint (a pin
lies on its side) as the box having no base, and the critic kept asking for
one. The state the kernel exported was right: the box's base was 4578.56 mm².

**Live run 3, `20261002_095255`: the hinged box again, on those fixes.** The
hinge survived. The plan's envelope included the knuckles (80 x 70 x 52), its
order was right (fillets, hinge, file, joint with the lid first, limit), and
the build ran all thirteen steps as catalog actions in 13.5 minutes: three
holes through the base, two through the lid, a free pin, both parts filed,
a revolute joint bounded 0 to 110 degrees on the side that opens at positive
angles. Nothing was trimmed.

The inspector then failed it on four issues, and every one was a misreading:
that the base had no flat face (it measured 4796.57 mm²; the zero belonged to
the pin and to the lid), and that the fillets had failed (two R2 fillets were
in the timeline; the failures were extra ones the builder tried afterwards).
The critic asked for a rebuild, and the rebuild began by unfiling both parts
and deleting all three bodies with `delete_bodies`, which took no measurable
time. That is the teardown that hung Fusion at 170% CPU for five minutes in
`20260916_205543`. The run was still rebuilding when it was interrupted two
hours in, and it left no summary: a Ctrl-C went past every arm that records
how a run ended. That is fixed. An interrupted run is now recorded as
cancelled, with the stage it was in.

Two things the reviewers are told were fixed because of it. The state text
no longer says "NO FLAT BASE, cannot stand" about a body outside the grounded
part: a pin lies on its side and a lid's lowest point is a knuckle. And a
measurement that came back empty is no longer reported as an out-of-date
Fusion add-in: after a hinge a box has no flat top to measure an opening in,
and that is a different thing from a bridge too old to send the field.

Run 2 found three smaller things, all fixed: the builder passed a
parameter's NAME where a slot takes a number; a script had no way to read a
parameter (`param('wall')` now does); and an API lookup for a bare action
name answered that the name does not exist.

**Speed.** A kernel request costs what the operation costs: tens of
milliseconds for a mug step, about 4 seconds for a three-gear train, 5 to 17
seconds for a train with double gears. The state export was 6 seconds per
request on a design holding gears until the tangent-edge count was made
linear; it is now under 2. A cold start is about a second.

### Changed from the plan

- **Sketches.** With direct modelling nothing is sketched, so
  `state["sketches"]` is always empty and the two checks that read sketches
  are silent on the kernel. `_consumed_gear_findings` is replaced by a
  refusal in `combine` itself: a gear is never joined into something that is
  not a gear.
- **Patterns and surface features** are made by copying a solid with an exact
  rotation. There is no pattern feature whose count has to be checked.
- **A gear train is a function**, not a macro of a dozen rendered pieces. It
  is still one request in one transaction, so it builds whole or not at all.
- **Filing is not a one-way door.** A body in a part is still found by name.
  The planner and the gate have not been told, so they still order plans the
  Fusion way. That costs nothing but a replan on a plan that would have run.
- **The kernel has its own settings folder** (`FREECAD_USER_HOME`), so it
  neither reads nor writes a FreeCAD the user has installed.
- **Several designs open at once (MAX-62, 2026-10-24).** The kernel held one
  document, so after a switch in the Mac app's sidebar the part in it was the
  last one built and `sync_session` read that as `FOREIGN`. A request now
  names its design (`design`, the front end's session id). The kernel keeps
  the four most recently used open, one FreeCAD document each with its own
  undo history, saves the least recently used into `~/Library/Application
  Support/Athena/open-designs/<pid>/` and closes it when a fifth is named,
  and reopens it, history included, the next time it is named. A request that
  names none acts on the active document, as before. `llm.use_design` is how
  the pipeline names it (`handle_input`, `sync_session`, every metered run);
  the bridge, the mesh and an export name it too. Crash recovery follows: the
  kernel autosaves each design to its own file and the client reopens up to
  four after a restart. Tests: `test_kernel_designs`.
- **A design is a file (MAX-63, 2026-10-27).** `design_file.py` and
  `design_store.py` save a design as `<name>.athena`, one plain JSON file
  holding its recipe, plan and spec, and open it by replaying the recipe into
  the kernel (`DESIGN_FILES.md`). The kernel itself did not change. Tests:
  `test_design_file` (no kernel), `test_kernel_design_file`,
  `test_design_file_bridge`.
- **Text** is drawn in the DejaVu Sans that FreeCAD ships. The fork should
  carry its own font file; `kernel/fonts/` is looked in first.

### Kernel pool (MAX-30, `kernel_pool.py`)

`FRONTIER.md` §6.6 needs more than one kernel: independent work (variants of a
feature, a proposal built on a copy while the user keeps editing) cannot queue
behind `kernel_client.shared()`'s lock. `kernel_pool.KernelPool` is that, and
nothing else:

- **Members.** Up to `AI_CAD_KERNEL_POOL` (default 3) `Kernel` processes,
  started on the first `fork` that needs one. Each has its own folder under the
  pool's root: `FREECAD_USER_HOME`, autosave path, store, log, and a set of
  render paths (`member.render_paths()`, passed as `render=` so pictures never
  land in another kernel's files). `release(member)` closes its forked designs
  and hands it out again, same process; `shutdown()` (also at exit) stops every
  member and removes the folder. A full pool raises `PoolFull`, or waits when
  `fork(..., wait=seconds)`.
- **Fork.** `pool.fork(design)` has the source (`kernel_client.shared()` unless
  the pool was given one) `save_document` the design into the member's folder
  and the member `open_document` it under the same design id. The recipe's
  operation log travels in the file, so the checks read the fork as they read
  the original. The copy is also the member's crash-recovery file until its
  first script succeeds. A fork of a design the source does not hold is
  refused (it would otherwise create an empty one in the source). Naming a
  design activates it in the source, so the source's previously active design is
  re-touched afterwards; its least-recently-used order is otherwise as it was.
- **Used by** `delegate.py` (B2, `FRONTIER.md` §6.6), which forks the lead's
  design per build/diagnose worker and releases it when the worker ends,
  whether it reported, failed or timed out.
- **Also used by** `shadow.py` (MAX-52): a one-member pool whose copy the no-model
  recipe edits are built and checked on before the real part is touched. A fork
  has no undo history (it does not travel in the saved file), so a change in the
  middle of a recipe is rebuilt from a fresh document of the copy. Design and
  measurements: CURSOR.md, "Shadow workspace on the kernel".
- **Default path.** Unchanged: the one addition to `kernel_client.py` is
  `active()` / `using()`, a per-thread override that `llm` reads (with none set
  it is `shared()`), the pool is never created by it, and a process that never
  calls `fork` starts nothing.
- **Measured** (`tests/test_kernel_pool.py`, this Mac, 10 cores, 2026-10-28):
  two forks built different things in parallel threads and ended different,
  the original untouched; a fork killed by `os._exit` came back in a new
  process holding its last good step (or, if it had built nothing, the copy)
  with the original and the other fork unaffected; shutdown left none of the
  five pids alive (`ps`). Two 100-hole plates (about 1 s of boolean work each):
  2.05 to 2.11 s in series on one kernel, 1.09 to 1.18 s in parallel on two,
  1.8x on average over three rounds. A fork took 0.7 s with a process to start
  and 0.01 s into one already running.

### Not verified

- **Any machine but this Mac.** One Apple-silicon laptop, FreeCAD 1.1.4 from
  the upstream release. Windows, Intel and Linux are untested.
- **Design quality.** Two live runs. Whether parts built on the kernel are
  as good as Fusion's has not been compared on the same brief.
- **A hinged box that a run finishes.** Run 3's build completed with the
  hinge intact, and no run has yet carried one through inspection to
  `finished`. The reviewer wording changed after run 3 and has not been
  through a live run.
- **The hinge driven.** The kernel's tests swing a hinge and measure it; the
  live run's hinge was built and bounded and nobody drove it.
- **Gears in a live run.** The gear operations are tested against the real
  kernel and through the real builder loop with a scripted model. No live
  model has asked for one on the kernel.
- **Long trains.** The longest train measured has four shafts. The wait for
  a train is scaled by the gear levels it names (8 seconds for each of three
  pieces per level, on top of 90), which is an estimate from those
  measurements and has not been tried on a long one.
- **Booleans between gears that overlap deeply.** With a guard deliberately
  removed, so that a gear was built inside its frame or through another gear,
  a test module that takes two minutes took from 13 to 45 (with other work
  running beside it). The guards refuse those placements before the boolean
  is asked for; nothing bounds one that gets through.
- **Live runs on this laptop.** With the lid closed the Mac sleeps in cycles
  whatever is asked of it, so a 35-second test took seven minutes and a model
  call stalled for forty. Runs 2 and 3 were both cut off that way. Do the
  next ones with the lid open.
- **Fillets on hard geometry.** The spike and the tests cover boxes, mugs
  and shelled vessels. OpenCASCADE's fillet is weaker than Fusion's and the
  failures are refused, not worked round.
- **Parametric edits.** `revise.py`'s fast path sets a parameter and expects
  the part to follow. On the kernel a parameter drives nothing, so the fast
  path reports that nothing moved and the full pipeline runs. The replay in
  decision 5 is not built.
- **The pool under load.** One timing on one 10-core laptop, two workers.
  Memory per member (each is a full FreeCAD) and three or more in parallel
  are not measured; nothing in the app or pipeline uses the pool yet, and
  `delegate.py` (FRONTIER.md §6.6) is the only user of the pool: two members
  are tested, no run with a live model has used it, and B2 waits for the
  baseline.
  A fork copies a design as saved, so a design the source is part-way through
  changing is copied at its last finished script, never mid-script.
- **Sessions.** The kernel can save and open a design file, and the session
  code does not use that yet: a new process starts from an empty design.
- **The Mac app on a screen.** The app compiles, its reducer is tested, and
  its 3-D view was drawn off-screen by a test from a real kernel mesh and
  looked at as a picture. Nobody has launched it and turned the part with a
  mouse, or seen the new Settings tab and onboarding card: the laptop's lid
  was closed for the whole session. Fusion is still the app's default; the
  kernel is chosen from the switcher in the window's top right corner, from
  Design > Build In or in Settings > CAD, and in the terminal with
  `/cad athena`. The switcher was also drawn off-screen and looked at; it has
  not been seen in the real title bar or opened by a person.
- **A demo design in the app draws no part.** The scripted demo sends no
  mesh, so on the kernel it still shows only its stage cards.
- **The licence position.** Section 2b and the note on decision 2 are an
  engineer's reading, not a lawyer's. The bundle as downloaded contains GPL
  programs (`ccx`, `gmsh`) that must not ship.
- **Nothing has been pushed.** The work is local commits on
  `claude/open-source-cad-fork-abec82`. No fork repository exists.

### Next, in order

1. With the lid open: a hinged-box run through to `finished`, and one
   gear-train run.
2. Tell the planner, the gate and the reviewers what is different on the
   kernel: filing order, sketches, what a finishing pass can reach.
3. Launch the Mac app on the kernel and look at it: the part view, the CAD
   tab, the onboarding. Then make the kernel the app's default.
4. Parameter replay, so "make it 20 mm taller" is an edit again.
5. The fork: repository, a headless build without the GUI and without the
   GPL programs, and bundling inside Intuition CAD.app.
6. Make the kernel the default. Then delete the Fusion add-in, installers,
   API surface and self-test, and rename the `fusion_*` files. Superseded by
   section 11, which orders it.

## 11. Removing Fusion — decided 2026-10-23

Fusion goes as a backend. It stays only as a file format a user can take a
part to: the kernel already exports STEP, STL and 3MF (`handle_export` in
`kernel/athena_kernel/server.py`).

### Why now

The decision is the ledger's, not a preference. In the main checkout's
`self_correction_logs/runs.jsonl`, for October 2026 (the kernel's first
row is 2026-10-01, the first Fusion row naming its CAD is 2026-10-07; one
October row names no CAD, a cancelled run, and is not counted):

| | Runs over 5 minutes (designs) | Completed of those | Last run |
|---|---|---|---|
| Kernel | 15 | 7 | 2026-10-21 |
| Fusion | 3 | 2 | 2026-10-15 |

Fusion's other 48 rows are short: edits and tests. The work has moved; the
default in `backend.py` ("the default until the kernel has passed a live
run") has not.

And every next step in `FRONTIER.md` is kernel-only or would have to be
written twice:

- the editor (§6.10): snapshots, forks, a kernel pool, the part drawn from
  the kernel's mesh;
- the core API (§6.7): every operation would need a Fusion template too;
- the product (section 2b here): closed source, no Autodesk dependency,
  nothing to install;
- the add-in's own hazards, which cost real time: a stale installed copy, an
  install pointed at a worktree, two bridges racing on one request file.

### The order

Each step is its own commit or PR, suite green per commit.

1. **Look at the app on the kernel, then make it the default.** Section 10's
   "Not verified" says nobody has yet launched the Mac app on the kernel and
   turned a part with a mouse. Do that, with the lid open. Then:
   - `backend.name()` returns `kernel` unless `AI_CAD_BACKEND=fusion` is set;
   - the Mac app's default CAD, its Settings tab and its onboarding follow;
   - `test_backend`'s section "The default is Fusion, and only the word
     `kernel` changes it" is rewritten for the new default, and broken on
     purpose to see it fail.

   Section 10's own "Next, in order" is dated 2026-10-02. Re-check items 1
   to 4 there before this step; any still open that a user would meet on the
   default path comes first.
2. **Freeze Fusion.** Nothing new gets a Fusion template: not the core API,
   the editor, the parts library or any new action. A Fusion bug is fixed
   only if it blocks the measurement in step 3. `CLAUDE.md` states the
   freeze, so a session does not extend the add-in by habit.

   **Done 2026-10-27 (MAX-57).** `Action.kernel_only` marks an action that
   exists only as a kernel operation: Fusion's `ids()`, `get()` and
   `available()` leave it out and `render` refuses it with a message saying
   Fusion is frozen. `tests/test_fusion_freeze.py` holds the set of 37 actions
   that have a Fusion template and fails by name when a new id gains one
   (shown failing on a catalog entry added on purpose, with the refusal
   removed, and with the Fusion listing unfiltered). A kernel-only action must
   have no template or expansion and be in `KERNEL_PORTED`. `CLAUDE.md` states
   the freeze under **The Fusion bridge**. Not enforced: the add-in, `llm.py`
   and the Mac app, which a test cannot tell from a fix.
3. **Measure the fillet gap.** OpenCASCADE's fillet is weaker than Fusion's,
   and on the kernel a failure is refused, not worked round (section 10,
   "Fillets on hard geometry"). It is the one quality loss this removal is
   known to risk, so it is measured before anything is deleted:
   - `FRONTIER.md`'s conditions K (bare kernel) and A (bare Fusion MCP) on the
     same briefs, scored by the same scorer: the gap between them is the CAD
     system's (§4.3 there);
   - every fillet and chamfer request in the benchmark's recipes, replayed on
     both CADs: how many the kernel refuses that Fusion made, and at what
     radius.

   If the gap decides parts, fix the kernel first (a smaller radius
   proposed with the refusal, fillet order, edge-by-edge fallback), then
   re-measure. Fusion is not deleted while K trails A because of fillets.
4. **Settle the single-agent loop.** `llm.py`'s `/design` loop and its prompt
   in `instructions.py` are written against the Fusion API. Either retire
   them, or port them to the kernel as `FRONTIER.md`'s condition B agent.
   They must not survive the deletion by accident, half working.
5. **Delete, as the last commit, after listing every reference** (a search
   for `fusion`, `adsk`, `add-in` and `is_kernel` across the repo, pasted
   into the commit message). What goes:
   - `fusion_addin/` (the current add-in and the legacy `ai_CAD`),
     `install_action_runner_addin.py`, `fusion_selftest.py`,
     `fusion_api_surface.py`, `fusion_api_probe.py`, and the legacy
     `command_variables.py` and `test_fusion_watch.py`;
   - the Fusion half of `fusion_actions.py` (the templates and
     `render`'s Fusion branch). What remains is the shared catalog, renamed
     (for example `catalog.py`), with every import updated;
   - in `llm.py`: the request and response files, `send_request_to_fusion`,
     the Fusion state reader, `FUSION_SCRIPT_GLOBALS` and the Fusion branch of
     `check_script`; each `backend.is_kernel()` branch (7 in `llm.py`, 8 in
     `pipeline.py`, 3 in `fusion_actions.py`, 1 each in `gui_bridge.py` and
     `tui.py`, as of this writing) collapses to its kernel side;
   - `backend.py`: still reads `AI_CAD_BACKEND`, and answers `fusion` with a
     plain refusal saying Fusion was removed and when;
   - tests: `test_addin_helpers`, `test_selftest`, `test_unattended_fusion`,
     the Fusion half of `test_cheatsheet` and of `test_backend`, and the
     Fusion cases in any module that switches backends (`test_materials`). Every assertion floor is re-set from what still runs,
     never lowered to pass;
   - the Mac app: the CAD picker, the Settings CAD tab and the onboarding
     card that asks for Fusion (`ContentView.swift`, `SettingsView.swift`,
     `OnboardingView.swift`, `Model.swift`, `ConversationView.swift`);
   - docs: `CLAUDE.md`'s sections on the Fusion bridge and the add-in,
     `fusion_addin/CLAUDE.md`, the README's install steps, `.gitignore`'s
     Fusion runtime files. `docs/notes/fusion-live-runs.md` stays as
     history, with a line at its top saying Fusion was removed.

   What stays: the `AI_CAD_*` variable names (renaming them silently ignores
   existing `.env` files, `CLAUDE.md`), and every ledger row with
   `cad=fusion`, which is history.
6. **Tell users.** The installed add-in keeps running in Fusion, watching a
   request file nothing writes any more. Harmless, but it should go: Fusion's
   Add-Ins panel lists it as **Athena Action Runner**; stop it and remove it
   there.

### Done — 2026-11-11

The owner asked to switch it all over to the native CAD, with no Fusion. That
decision is theirs and it overrides step 3's gate: **the fillet gap was not
measured first**, and the removal did not wait for K against A. Steps 1, 2, 4,
5 and 6 are done:

- `backend.name()` is always `kernel`. `AI_CAD_BACKEND=fusion`, `/cad fusion`
  and the app's `backend` command get `backend.FUSION_GONE`, which says to
  export STEP to take a part into Fusion.
- Deleted: `fusion_addin/` (both add-ins), `install_action_runner_addin.py`,
  `install_fusion_addin.py`, `fusion_selftest.py`, `fusion_api_surface.py`,
  `fusion_api_probe.py`, `command_variables.py`, `test_fusion_watch.py`,
  `instructions.py`; every action's Fusion template and the gear macros'
  Fusion expansions; in `llm.py` the request/response files, the add-in
  checks, the Fusion script preflight (about 1,600 lines) and the
  single-agent `/design` loop (step 4: retired, the one agent is its
  successor); every `is_kernel()` branch collapsed to its kernel side.
- Tests deleted: `test_addin_helpers`, `test_selftest`, `test_unattended_fusion`,
  `test_installer`, `test_api_surface`, `test_bridge_ack`, `test_fusion_freeze`,
  `test_preflight` (the Fusion preflight), `test_cheatsheet`, `test_actions`
  (the Fusion templates; the kernel operations are driven by the
  `test_kernel*` modules). The Fusion cases in the rest were removed or turned
  into kernel cases, and each floor re-set to what still runs.
- The Mac app: the Fusion banners, the Settings add-in section and the install
  command are gone; the key it asks for is Anthropic's.
- Kept: the bridge functions' names (`send_request_to_fusion` and the rest,
  the protocol), `FUSION_SCRIPT_GLOBALS` (so the kernel preflight can say a
  name is Fusion's), the `AI_CAD_*` names, every ledger row with `cad=fusion`,
  and `docs/notes/fusion-live-runs.md` as history. The brand mark moved from
  the add-in to `docs/brand/mark.svg`.
- Two facts were read off the Fusion templates and are now stated:
  `fusion_actions._SCOPES` and `design_checks._ASSEMBLY_BUILDS_MATERIAL`.
- A bug the removal exposed: `pipeline._finishing_failure` read Fusion's
  `filletFeatures` in a failing script, so on the kernel a stuck fillet never
  got the finishing advice. It now reads `ops.fillet_edges` / `ops.chamfer_edges`.

Not verified: a live run on the kernel after the removal; the fillet gap.

### What is lost, and what covers it

| Lost | Covered by |
|---|---|
| Fusion's stronger fillets on hard geometry | Step 3: measured first, fixed on the kernel if it decides parts |
| A mature kernel for geometry the spike did not cover | The suite and the benchmark on the kernel; K against A shows it |
| Users who live in Fusion | STEP export today; STEP import later, as its own decision |
| Fusion's sketches and feature tree | Nothing, by design: the kernel models directly, and the recipe is the history (section 10, "Changed from the plan") |

### Not verified

- The ledger counts above were read on 2026-10-23 from one checkout's
  `runs.jsonl`. Rows from August and September name no CAD (they were
  Fusion runs) and are not counted.
- Section 10's "Next, in order" items 1 to 4 were not re-checked for this
  section.
- The reference counts in step 5 are from a search on 2026-10-23 and will
  move; the deletion commit makes its own list.
- Nothing in this section has been built.
