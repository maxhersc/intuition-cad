# Made parts and bought parts — design note

Status: **steps 1-5 built (the kind on a body; the checks read it; its own part and `mount`; the bill of materials by kind; the agent is told); step 6, the
live run, is not done and is not part of this work.** (Proposal 2026-12-01;
answered the same day, below.) It changes what the harness knows about
a body, so it touches `state`, `check`, `bom`, `held`, `measure`, `integrate`
and the electrical record. It builds on `PARTS_LIBRARY.md` (the library) and
`ENGINEERING_MCP.md` (projects, assemblies, `bom`, `electrical.json`).

**Answered 2026-12-01.** The owner said "do everything", and section 9 is
answered with the note's own recommendations: (1) five kinds, `hardware`
separate from `bought`; `made`, `bought` and `hardware` are built fully, `stock`
and `reference` only as a stamp and a listing in `state` and `bom` (no
`stock(...)` or `reference(...)` program call). (2) A bought or hardware body
is its own part, joined to its carrier by a `mount` that is a rigid joint plus
what holds it, and the joint of a servo is declared between the servo and the
link on its horn. (3) A modified bought body is informed with numbers
(`shape_drift`), never refused: the project rule is that the harness informs.
(4) No kind stated means `made`, existing designs are unchanged, and `bom`
lists every body with no stated kind as "assumed made". (5) The scorer's wall
rule is a separate piece of work and is not touched here.

## 0. The question

The owner, after the step 9 run: "There needs to be parts that are made and
parts that aren't made. The agent can design things like the motors as things
that aren't made, and the arm as things that are. There might need to be more
categories for things like screws. Figure that out, because this design made a
motor the same piece as another part."

## 1. What happened in the arm

The step 9 arm (`/Users/Shared/athena-bench/step9/`, `ENGINEERING_MCP.md`
step 9) has four SG90 servos. The brief said to model each as a stand-in block.
The agent did, and the harness then treated each one as a printed part:

- **It is the same piece as the link.** `parts/upper_arm.py` calls
  `add_body("Servo3", ...)` beside `UpperArm`, `Lid3` and `LidF3`, so the
  servo is one body in the part `UpperArm`. `state`, `bom` and `integrate` list
  `UpperArm.Servo3` as a fourth piece of the link, with nothing to tell a thing
  to print from a thing to buy.
- **It is a printed material.** `ops.set_material("abs", ["Servo3"])` was the
  agent's only way to give it a mass, so the bill of materials counts 8.53 g of
  ABS from the kernel's density table ("cites no datasheet") and, in a second
  section, 9 g of "servo" from `electrical.json`, which says it is not added
  because it would count the servo twice.
- **It was measured as if someone printed it.** The agent cut a 2 mm hole in
  the stand-in's 5 mm output shaft (a real servo has one, for the horn screw).
  The scorer's wall rule read the 1.5 mm left as a printed wall under the 2 mm
  minimum and failed the design. That is the one failed item of 11. The
  agent's own `check` said pass, because its requirement said "excluding
  servos". The harness had no way to know the same.
- **It was not the library's servo.** `towerpro-sg90` is in the library, with
  its shaft, seat and mounting holes as interfaces. The agent built a block
  because the brief asked for one. Nothing told it, or the harness, that the
  block stands for that part.

The machinery for one of these exists, but only for screws: a body built from
a `fastener` entry carries a `library` stamp (`parts.stamp_library`), `held`
takes it as held by its thread, and `wall_thickness` skips it
(`skipped_library`). A hand-built body has no stamp, so it gets none of that.
And a stamp says "library", not "not made", so a library `motion` or `device`
part still gets a density-table mass and a wall check if it is stamped later.

## 2. Principle

**A body has one more fact: how it comes to exist.** It is stated, not
guessed, and everything that depends on it reads that one fact:

- who decides its shape (the agent, or a supplier);
- what is checked about it (a printed wall, or a fit against its seat);
- where its mass comes from (a density times a volume, or the maker's number);
- what it is in the bill of materials (a thing to make, or a thing to buy,
  and how many).

As in `ENGINEERING_MCP.md`, the harness informs and never refuses: a program
that modifies a bought body is told how far its shape is from the part it says
it is, with numbers, and goes on.

## 3. The kinds

Five. The first four are things; the fifth is not.

| kind | what it is | examples | who decides the shape |
|---|---|---|---|
| `made` | designed here, then manufactured: printed, milled, cut, cast | the base, a link, a lid, a bracket | the agent, all of it |
| `bought` | one purchased unit with a maker and a part number | a servo, a motor, a board, a battery, a bearing, a connector, a sensor | the supplier; the agent designs around it |
| `hardware` | a standard fastener or fitting, bought by standard and size, in quantity | screws, nuts, washers, heat-set inserts, dowels, circlips | the standard; the agent chooses a size and a length |
| `stock` | a standard section cut to length | an 8 mm rod, a 20 x 20 tube, a 2020 extrusion, a sheet | the supplier fixes the section, the agent the length (and cuts, holes and ends) |
| `reference` | not a thing: a payload mass, a keep-out, a hand, the table | a 100 g payload, a clearance volume | nobody; it is stated so others can check against it |

`hardware` is separate from `bought` because it behaves differently: it is
identified by a standard, not a maker; there are dozens of it; it is how the
design is joined, so `held` and `apart` already treat it specially; and its
bill of materials line is "12 x ISO 4762 M2 x 6", not twelve lines. `stock`
is separate because it is half made: its section is fixed and its length is
the design's, so it is checked for what the agent can change (length, end cuts)
and not for what it can't (section).

`reference` already half exists: `place_part`'s `role="reference"` is "not
exported". It is generalised, not added.

What is left out on purpose: **cable, hose, adhesive, paint, filament.** These
are not solids in this kernel. Cable is the electrical record's harness; the
others are notes. Nothing here adds them.

## 4. What each kind changes

| | `made` | `bought` | `hardware` | `stock` | `reference` |
|---|---|---|---|---|---|
| geometry changeable by a program | yes | **informed** (`shape_drift`, below) | no (the solid is the entry's) | length and cuts only | free |
| mass from | material density x volume | the maker's number, with its source; missing if none, never a density guess | the entry's number or density with its source | the section's per-length number with its source, else a stated material | stated, with a source |
| wall, bed, process checks | yes | **no** (named as skipped) | no | on the cuts only | no |
| `held` / `apart` | a slid body is a way out | held by what mounts it (below); a bought body that is held only by "sits in a pocket" is flagged like a made one | by its thread (as now) | like made | not tested |
| `bom` line | "make": count, material, volume, mass | "buy": count, maker, library id and revision, mass and its source | "buy": aggregated by standard, size and length | "buy and cut": section, length | listed apart, not a line to buy or make |
| `integrate` | envelope and interfaces | its interfaces are the library entry's (seat, shaft, holes); it is the one that is fitted TO | as bought | as made | the keep-out it states |
| electrical | none | `electrical.json` `component.part` points at this body | none | none | none |

Two things follow directly. **The servo's mass is counted once**, from one
place, so the "NOT added to the mechanical total, because it would count twice"
line in `bom` goes away. And **the failed wall item cannot happen**: a bought
body is not measured for a printed wall, and the answer says which bodies it
skipped and why.

## 5. How a body says what it is

Default, so no design changes: **a body with no stated kind is `made`.**

Otherwise, in a program:

- `library_part("towerpro-sg90").at(...)`: already stamped for a fastener; the
  stamp now covers every library category, and carries `kind` from the entry
  (`fastener` becomes `hardware`; `motion`, `device`, `board`, `power`,
  `connector` become `bought`; an entry may say otherwise). This is the
  preferred way: the geometry, interfaces and numbers all come from the entry.
- `add_body(name, shape, kind="bought", library="towerpro-sg90")` for a
  stand-in the brief asks for or the entry has no solid for. The harness reads
  the stand-in against the entry (its box, its volume, its interface positions)
  and reports **`shape_drift`**: its size against the entry's, axis by axis, in
  millimetres ("Servo3 is 23 x 12.2 x 29; the entry is X x Y x Z; it differs by
  dx, dy, dz"; the numbers are the entry's own, read when it runs, none is
  written here). It does not refuse. With no
  `library`, a `bought` body is a bought part the library doesn't know, said
  plainly in `bom` ("no library entry: a stand-in, no maker's number").
- `kind="stock"` with `stock("rod", d=8, length=120)` and `kind="reference"`
  with `reference("payload", mass_g=100, at=...)`, the same shapes as the
  library calls.

A hand-built body that is stamped `library` but then fused, cut or copied
loses the stamp today, which is right for a screw. For a `bought` body it
keeps its kind and gains `shape_drift`: changing a servo is a thing a person
should be told about, not a thing that turns it into a made part.

## 6. Its own piece, and what it is attached to

The owner's complaint is that the motor was the same piece as another part.
So a `bought` or `hardware` body is **its own part** in `state`, the `bom` and
`integrate`, with its own name and its own line. It does not live in the part
`UpperArm`.

A bought thing is carried by a made one, so a rigid record joins them:
`mount(servo3, on=upper_arm, by=[lidscrew3_1, lidscrew3_2])`. It is a
`rigid` joint (the kernel already has `MOTIONS = (... "rigid" ...)`) that also
says what holds it. `held` reads it: a servo with `mount` screws is held, a
servo that only sits in a pocket is a finding, as a made body would be. The
pose chain moves the servo with its carrier exactly as it moves a body filed in
the part today, so no kinematics change.

**A servo spans a joint.** Its case is held by one link and its horn turns the
next. The library entry already has the interfaces for it (`seat` on the
case, `shaft` on the output). So the joint is declared between the servo and
the link on its horn, `joint(moving=forearm, fixed=servo3, axis=...)`, and the
servo is mounted on the link that carries it. This is how it is built in real
life, and it makes the joint's axis the servo's own `shaft` interface instead
of a number the agent typed twice.

## 7. Order

Small steps, each with tests and a "not verified" list, as in
`ENGINEERING_MCP.md`:

1. **The kind on a body.** A stamp `kind` (default `made`), in `state`, the
   `library` stamp extended to every category with the kind from the entry.
   No behaviour changes yet; every existing design reads `made`.
2. **The checks read it.** `wall_thickness` and the manufacture checks skip
   non-`made` bodies and name them; `mass` takes a bought body's number from
   its source, or reports it missing; `shape_drift` for a stand-in or a
   modified body.
3. **Its own part, and `mount`.** A `bought` or `hardware` body is a part;
   `mount` and the servo-spanning joint; `held` reads the mount.
4. **The bill of materials.** "Make" and "buy" as two sections with counts;
   the double-counted electrical mass line goes; `electrical.json`
   components point at the body.
5. **The agent is told.** The MCP descriptions and the program prompt say
   which kind a thing is and how to state it; the library prompt says "a servo
   is bought: use `library_part`".
6. **A live run** of the step 9 arm again, with the wall item and the servo
   as the things to look at, and the same independent scorer.

`stock` and `reference` come after step 6 if the owner wants them; they are
described here so the first four kinds don't have to be renamed.

## 8. Risks

- **The stamp can be forgotten.** An agent that builds a stand-in and never
  says `kind` gets `made`, and the old failure returns for that body. Step 5 is
  why: the descriptions say so, and `bom` names every body with no kind as
  "assumed made" so a person can see what was not stated. Not enforced.
- **A kind can be stated wrongly**, to dodge a check. The harness informs, it
  doesn't police: `shape_drift` and the library comparison are what keep a
  `bought` body honest, and a made body labelled bought is visible as a bought
  line with no maker.
- **The library has few solids.** A part without a solid can only be a
  stand-in, so `shape_drift` is only as good as the entry's numbers. It reports
  what it can compare and says what it couldn't.
- **`mount` is a new record** in every assembly with a bought part. If it is
  not stated, `held` falls back to what it does today, and says that the
  servo has no mount.
- **The benchmark scorer has its own wall rule**, which does not know about
  kinds. A sheet item that says "nothing thinner than 2 mm" would still fail a
  stand-in with a hole. The scorer gets the same fact only if a sheet states
  it; that is a separate decision (question 5).

## 9. Questions for the owner

1. **Five kinds** (`made`, `bought`, `hardware`, `stock`, `reference`): right
   set? In particular, is `hardware` separate from `bought`, and do you want
   `stock` now or later?
2. **A bought body its own part** (section 6), with the servo joined to its
   carrier by `mount` and the joint declared on the servo: yes? The cost is
   one more record per bought thing in an assembly.
3. **A modified bought body**: informed with numbers (`shape_drift`), as
   written, or should cutting into one be reported more loudly (a finding in
   `check`) because a real servo can't be cut?
4. **No kind stated means `made`**: keep that default, or have `bom` mark
   every unstated body "unclassified" until the agent states it?
5. **The scorer's wall rule** for stand-ins: should a sheet be able to say
   "bought bodies are exempt", so a benchmark can score a design the way the
   harness now judges it?

## 10. Built, 2026-12-01 (steps 1-5), and the choices made

Where the note was silent or the code made it wrong, the smallest sensible choice
was made and is written here. Nothing in this section has been run by a live agent.

- **Library categories.** `fastener` and `interface` (o-rings) are `hardware`;
  `motion`, `device`, `board`, `power` and `connector` are `bought`; `structure`
  is `stock`. An entry may state `kind` (validated). The 410 / 73 / 15 split of
  today's library is hardware / bought / stock. The library's own constant is
  `PART_KINDS` (`KINDS` was already the source kinds).
- **`stock` and `reference`** are a stamp and a listing (state, `bom`, held by
  nothing) only: there is no `stock(...)` or `reference(...)` program call, and a
  `reference` body has no mass unless stated and is in no total.
- **`shape_drift`** compares the three SORTED extents (so a stand-in lying the other
  way round compares) and the volume; it is a non-blocking finding of `check` and a
  gap in `bom`, tolerance 0.5 mm. It is computed from the library part's own
  solid read when the program runs.
- **A bought mass** is the maker's number: `add_body(mass_g=, mass_source=)`, else the
  library entry's `mass_typ` / `mass_max` with its pages, else MISSING; never the
  density table. A stated mass with no source tag is kept as a `guess`. The SG90
  entry states none, so a servo from the library has no mass until one is stated.
- **`mount` on a body.** In a design file (loose bodies) `on` is a body: the mount is
  kept with the design and made by `use(...)`, which names the servo's part
  `<name>.<body>` and returns it in `.mounted`. Where parts exist, `on` is a part.
- **A printed-wall rule** skips `bought`, `hardware` and `reference` (and any
  library-stamped body, as before) and names them; a body named on purpose is still
  measured. No other process check reads the kind, because none exists.
- **Not done:** the scorer's wall rule (question 5), step 6, any live run, a
  `stock(...)` / `reference(...)` call, and a check that the carrier of a mount is
  the link the servo's case sits in.
