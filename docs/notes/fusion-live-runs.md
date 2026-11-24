# Intuition CAD design notes — fusion-live-runs

**Fusion was removed as a CAD on 2026-11-11** (`CAD_BACKEND.md` section 11,
"Done"). Everything below is history.

Moved verbatim out of the root `CLAUDE.md`, which is loaded into every session. Read only the section you are touching; `CLAUDE.md` has the index.

Sections in this file:
- Every run starts in a clean document — it never used to, and that was the single most expensive fact about this system
- Nobody is looking at Fusion during a run: macOS throttles it, and a dialog stops it
- The catalog was finally run against real Fusion, and six actions did not work — 2026-09-03
- A run never checked the add-in it was about to build through
- `pattern_rectangular` asked Fusion for 2 bodies and got 6, and nothing noticed


## Every run starts in a clean document — it never used to, and that was the single most expensive fact about this system

**Nothing ever cleared the Fusion document between runs.** Every design since
June was built into whatever the previous one left behind, and the user
parameters prove it: 3, 3, 3, 4, 4, 4, 4, 6, 7, 8, 13, 15, 17, 21, 22, 23 — a
count that only ever went up, across 58 runs and five weeks.

It is the largest error class in the whole logged history. **74 of the 217
logged Fusion failures are `RuntimeError: 3 : param name is not valid`**, which
is what `userParameters.add()` says when the name is **already taken**. The
message names neither the parameter nor the collision, so there is nothing in
it to act on, and run `20260626_013931` met it **31 times in a row** — the
document already held `width`, `height`, `depth`, and the script was adding
`width`, `height`, `depth`.

The silent half is worse, and `20260728_224517` is the whole failure in one
run. It opened onto a previous run's mug:

- Its parameter step guarded every add with `if itemByName(...) is None`, so
  all nine were skipped and **the plan's numbers never landed** — it planned an
  80 mm body and built on the leftover `body_dia = 87`. That table is what
  every reviewer downstream reads.
- Its revolve set `b.name = 'MugBody'`, which Fusion **silently disambiguated
  to `MugBody (1)`** because the leftover already held that name. The next
  step's `itemByName('MugBody')` therefore **shelled the previous run's body**
  (586.3 → 122.2 cm³) and left the one it had just built solid.
- Its sweep then joined the two into one body, and every measured check in the
  section below — `bbox_fill`, `base_footprint_mm2`, the envelope, genus, the
  overhang — was computed over **a chimera of two runs' geometry**. All of them
  passed it.
- It then lost steps 10–14 to combining a handle that no longer existed
  separately, and was abandoned at step 19 after 89 minutes.

`pipeline.start_in_clean_document()` moves a run into a **new** document when
the open one holds anything. New, never cleared: Fusion's only way to empty a
design is to delete its timeline, and a design tool does not get to destroy
what the user had open — the old document stays open in its own tab, and
`AI_CAD_FRESH_DOCUMENT=0` turns the whole thing off for someone deliberately
building into an assembly. It runs **before** the first `state` event, because
that event is what the GUI records its revert baseline from, so the baseline
has to describe the document the run will actually build in.

Two things worth keeping in mind if you touch it. The add-in exports state from
the design handle it captured **before** the script ran, so the response to the
fresh-document script still describes the *old* document — the caller must
re-read, and does. And a script that could not create the new document is
reported to the user as a warning rather than swallowed, because a silent
failure here looks exactly like a clean sheet, which is the confusion the whole
function exists to remove.

The whole thing is Fusion-side, so `fusion_selftest.py` is where it can
actually be checked: it drives `llm.FRESH_DOCUMENT_SCRIPT` — the shipped
constant, not a copy — through both branches in two scratch documents it
closes again, and asserts the new document is the **active** one, because every
later bridge request re-casts from `app.activeProduct` and a Fusion that
created the document without bringing it forward would build straight back into
the dirty one while reporting a clean sheet. `tests/test_selftest.py` **executes**
that probe against a fake Fusion rather than miming it, which is the lesson
`HELPER_PROBE` records: canned stdout meant the shipped script never ran, and a
scoping bug in it went unnoticed.

**And when it was finally run against a real Fusion, the assertion itself was
wrong — in the direction that reports a working add-in as broken.** The probe
checked the new document was active with `app.activeDocument is dirty`.
Against a live Fusion 2704.1.36 that read `doc.isActive` **True** and
`doc.name` matching `app.activeDocument.name`, while `app.activeDocument is
doc` stayed **False** both before and after an explicit `doc.activate()`.
Fusion's SWIG bindings hand back a fresh Python wrapper object on every
property read, so two references to the same live object compare unequal
under `is` — this is not particular to `Document`; any two Fusion objects
fetched separately are affected the same way. The false-alarm direction is
the one to remember: a check that can never pass reads exactly like a real
defect, and would have sent whoever ran this chasing a bug that was never
there.

**The first fix — compare by `.name` instead — was itself wrong, and stayed
wrong until the SAME probe was finally run all the way through against real
Fusion.** A bare `documents.add()` in isolation "confirmed" `.name` worked,
because the only two documents in that test were the freshly created one and
whatever the user already had open, which is essentially never also called
`Untitled`. The probe's own second branch — create a document, put a
leftover parameter in it, let `FRESH_DOCUMENT_SCRIPT` create a SECOND
document to escape it — puts two FRESH documents side by side, and on this
Fusion build both read back as the literal string `"Untitled"`. Fusion does
not auto-number new documents the way file-manager naming does. A `.name`
comparison between two genuinely different documents then reads "nothing
changed" even though the move worked, which is the false-alarm direction
again, from a different cause. The probe now asks `doc.isActive` — a
property Fusion computes ON the object in hand — which needs no second
reference at all and so cannot be fooled by either quirk.

**And `isActive` was the right comparison and still was not enough, because
the third failure was never a comparison bug at all.** Once branch 1 passed
reliably on `isActive`, branch 2 kept failing intermittently — the identical
script, same machine, seconds apart, sometimes reported the move and
sometimes did not. Instrumenting the *real* probe (not a hand-rolled
approximation) with one extra print at the decision point caught it directly:
`dirty.isActive` itself read correctly every time, both `True` and `False`,
and a standalone two-`documents.add()`-calls test showed both activating
instantly with no delay. So `isActive` was never lying — `documents.add()`
itself is not reliably synchronous. The same call, on the same machine,
sometimes brings the new document forward before the next line runs and
sometimes has not yet, and nothing before this pinned that down because every
earlier test happened to land on the fast path.

`FRESH_DOCUMENT_SCRIPT` no longer trusts `app.documents.add()` unconditionally.
It checks `isActive` immediately and, only if that reads `False`, retries up
to 20 times, calling `adsk.doEvents()` between attempts where that member
exists. **What is proven is narrower than the fix looks**: `isActive` reliably
reports the true state either way, and reporting honestly beats trusting
blindly regardless of the cause — that much is certain. Whether `doEvents()`
is what actually resolves a slow activation is not: no run has been caught
mid-failure with the retry watching it flip from `False` to `True`, so the
retry is the reasonable response to demonstrated non-determinism rather than
a confirmed mechanism. If it never helps in practice, the loop still spins
harmlessly and falls through to the honest report every time — which is the
same outcome as trusting the call outright would have produced, minus the
silent wrong-document build.

The failure is now REPORTED, never swallowed: `"COULD NOT ACTIVATE THE NEW
DOCUMENT"` in the script's own stdout, distinct from `"MOVED TO A NEW
DOCUMENT"`, both kept byte-for-byte for the callers already keyed on them.
`start_in_clean_document` reads the new line and tells the user their run
will build on the old document rather than reporting the clean start it does
not have — until this, that function trusted `status == "success"` alone and
had no way to hear the difference; a genuinely stuck activation would have
silently reproduced the exact `20260728_224517` failure this whole mechanism
exists to prevent, with the run reporting success the entire time. Pinned in
`tests/test_pipeline_flow.py` with a canned response carrying that exact
stdout: the returned note must name the user's leftovers and must NOT say
"Started a new Fusion document", the phrase every genuine success uses.

The retry itself is proven against `_DeferredActivationDoc`, a fake scoped to
exactly the one call `FRESH_DOCUMENT_SCRIPT`'s own loop has to survive —
distinct from `_FakeFusion` above, which drives the two-branch PROBE rather
than the script's retry in isolation. Activation lands after 0 (immediate),
N, or never `adsk.doEvents()` calls; boundary cases pin the bound itself —
the 20th call still lands inside it, a 21st does not — and a Fusion missing
`doEvents` entirely degrades to the same honest report rather than crashing.
All three mutations (drop the retry and report entirely, shrink the bound,
delete `start_in_clean_document`'s new check) fail the suite.

`tests/test_selftest.py` proves both fixes rather than asserting them.
`_FakeFusion` gained two independent flags: `swig_like` (a `_SwigLikeDoc`
that is never `is` any other wrapper of the same document) and `same_name`
(every new document is literally `"Untitled"`, never auto-numbered) — and
the regression coverage drives them **together**, since both are true on the
same real machine. Two companion checks reconstruct the OLD `is`-based and
`.name`-based probes from the current source by string substitution and
confirm each genuinely fails against the fake that reproduces the quirk it
missed, so the test demonstrates why each comparison had to change rather
than merely that it did. The first version of this coverage only exercised
`swig_like`, "confirmed" the `.name` fix, and shipped — which is exactly the
gap that let the second live failure through in the first place.

**The same mistake was live in `fusion_actions.py`'s `combine` action**,
found only because this investigation prompted a search for the pattern
elsewhere: `if target is tool:` guards against combining a body with itself,
and `target`/`tool` are two separate `root.bRepBodies.itemByName(...)` calls
— even for the identical name, two SWIG wrappers, never `is` each other. The
guard read correctly and could never fire, silently permitting the exact
mistake CLAUDE.md already records costing one logged run five steps and three
different Fusion errors. Fixed by comparing the **names**, before either body
is even looked up — `if {target_body} == {tool_body}:` on the rendered
string literals, which needs no live Fusion object at all and is therefore
immune to this whole class of bug. `tests/test_actions.py` proves it the same
way: not a grep for a source pattern (which is exactly what let the original
version ship looking correct), but `exec`-ing the rendered code with no
`root`/`adsk` in scope, so a same-name call must raise before touching Fusion
and a different-name call must reach the first live reference and fail
there instead.

**The rest of the codebase has now been swept, and it is clean.** That note
used to end "has not all been individually verified — grep for ` is `
comparisons that are not `is None` before trusting one", which is a job
nobody was going to do twice. It is a check instead: `test_contracts` walks
the AST of every module, of the add-in, and of **all 29 catalog templates
rendered with the self-test's own slot values** — the templates being the
only place the real bug ever lived, and the one place a module-level AST walk
cannot see, since they are Python inside strings. The sweep finds **zero**.
One comparison is allowlisted by exact text (`expected is not bool`, a type
object, a true CPython singleton with nothing to do with Fusion); a new one
has to be added deliberately. The scanner is itself proved against `combine`'s
own bug put back, because a sweep that cannot find the defect it exists for is
the vacuity this file keeps recording.

Compare by NAME, or by a value Fusion computes ON the object in hand
(`doc.isActive`) — never by identity.


## Nobody is looking at Fusion during a run: macOS throttles it, and a dialog stops it

Seven logged runs ended on `Timed out after 90s waiting for Fusion to respond`,
including two of the three hinge runs, both with Fusion on another Space. The
earlier diagnosis was App Nap, and it was a hypothesis. This is what
measurement found. Two separate causes, one of them now proven and one still
circumstantial, plus a gap in the log that made the second unprovable.

**The add-in's own log says what the bridge could not.** It records when each
script arrives and when it ends. Across all 1527 scripts in every add-in log
on this machine, 1516 took 10 s or less, 3 took 11–20 s, 1 took 21–40 s, **none
took 41–90 s**, and 7 took 118–2950 s. That is two populations rather than one
slow tail, so the fix is not a larger timeout. `RESPONSE_TIMEOUT_SECONDS` is 90
and stays 90: the heaviest deliberate workload measured here (400 holes, then a
fillet on all 812 edges) takes 22 s round trip unthrottled, and a longer wait
only makes a stuck run die later.
**A macro is the one exception, and it is scaled rather than raised.** One
`gear_train` request for six double gears builds 12 gear levels, 7 parts, 6
joints and 5 motion links, each driven through collision checks. It took
103.9 s on 2705.1.15, and `20260924_133808`'s builder died waiting for a
script that was working. `llm.response_timeout` adds `MACRO_PIECE_SECONDS`
(8) for every `── action i/N` piece a script announces. A script with no
pieces still waits exactly 90.

**Cause 1, proven: macOS throttles a Fusion nobody is looking at.** Off-Space,
Fusion's process sits at scheduling priority **4**, macOS's background band,
while every other GUI app on the machine is at 46–61. It stays at 4 while it
computes. Same workload, same process, Fusion 2704.1.53 on Apple silicon:

| condition | in-script | round trip |
|---|---|---|
| priority 4 (off-Space) | **87.2 s**, 91.0 s | 97.0 s, 101.9 s: past the timeout |
| priority 46 | 14.1 s | 22.0 s |
| priority 4, holding an `NSProcessInfo` activity | 14.2 s | 22.1 s |

Wall time equals CPU time in every row, so the thread was never waiting: every
operation just cost six times the CPU. The add-in now holds an activity
(`NSActivityUserInitiated | NSActivityLatencyCritical`, the measured pair) for
each request, from pickup until the response is written (`begin_full_speed` /
`end_full_speed`). The shipped code, lifted from the add-in and run inside the
live Fusion, raised it from 4 to 46 within a second, `pmset -g assertions`
listed the activity only while it was held, and the workload took 13.96 s.
Three things are load-bearing:

- **Per request, never for the add-in's lifetime.** Throttling an idle Fusion
  on a laptop is correct. The activity is for work somebody is waiting on.
- **Released in a `finally`**, so a request that raises cannot leave Fusion
  pinned at full speed.
- **An enhancement, never a dependency**, the bargain `keepawake.py` makes.
  Off macOS, or wherever ctypes cannot reach the Objective-C runtime (Fusion
  bundles no PyObjC), both calls do nothing and the request runs as before.
  `defaults write com.autodesk.fusion360 NSAppSleepDisabled` was not used: it
  needs a Fusion relaunch, it changes the user's app configuration for good,
  and it was never measured. The activity needs neither.

**Throttling does NOT explain the two runs that prompted this.** Run
`20260910_204238`'s geometry was rebuilt from its 11 logged scripts and given
the fillet its step 14 described. It took **0.16 s throttled**. A 6x factor
does not turn that into the 712 s the add-in logged. Divided by six, four of
the seven historical stalls still exceed 90 s (2950, 801, 712 and 548 s). So
most of them were not slow at all: Fusion was stopped.

**Cause 2, circumstantial: a dialog nobody can see.** `ui.messageBox` is modal.
It stops Fusion's main thread until somebody clicks OK, and during a run nobody
is there. Models write it from Fusion's own sample template,
`except: ui.messageBox(traceback.format_exc())`: 63 calls in the 731 logged
scripts, in 9 runs, and **6 of the 7 runs that timed out are among them**. Run
`20260910_192750`'s fatal script was the resend of one ending in exactly that
`except`. Run `204238`'s 12-minute stall ended at 21:14:16, 13 s after the
display woke at 21:14:03, which is when somebody came back to the machine. The
add-in now replaces `adsk.core.UserInterface.messageBox` for the length of each
script, so the message goes to stdout marked
`[messageBox not shown: nobody watches Fusion during a run]`, and restores the
original in a `finally`. Replacing the class attribute covers `ui`,
`app.userInterface` and `Application.get().userInterface`; all three were
checked against the live Fusion and resolved to the replacement.
**The block itself was reproduced live on 2026-09-11**, through the add-in as
it was before this fix, with Fusion's main window off-Space. A two-line script
calling `ui.messageBox` got no response in 60 s. A `get_state` sent behind it
got none in 20 s either: a modal freezes the whole bridge, not one request.
Fusion meanwhile idled at about 2% CPU at priority 4, which is waiting, not
working. Its log showed the script's start line and nothing after it, the same
signature as the historical stalls. The dialog, titled `ai_CAD_action_runner`,
opened on the current Space. It still reached nobody, because a run is exactly
when nobody is at the screen. **Clicking it reproduced run `204238`'s log
exactly:** the queued `get_state` was handled and logged three seconds BEFORE
the stuck script's `execute_script succeeded`, the same inversion that run
logged at 21:14:12 and 21:14:16. The script's own handler dispatches the
queued request from `save_render`'s `adsk.doEvents()` once the dialog is gone.
A slow computation leaves no such inversion; a dialog that sat unclicked does.
**What is not proven:** that either specific historical stall was a
`messageBox`. Both fatal scripts were never logged. Fusion's own dialogs still
block, and nothing here can stop that.

**The script that ended the run is now on record.** Every step was logged after
its response arrived, so the one script that never got a response was the one
the run log never kept. Both stalls above had to be pieced together from
terminal scrollback and the add-in's log. `_execute` now logs the step with
`status: bridge_error` and the script before re-raising; a Stop is not a
`PipelineError` and is not recorded as one. And the timeout message no longer
sends the user to check an add-in that was running fine: it names both
readings, and says to bring Fusion forward to see which.

**Both fixes verified live after install, 2026-09-11**, through the real
request handler with no fix code in the scripts. Fusion was hidden and at
priority 4 when the request arrived. It went to 46, and `pmset` listed the
add-in's `Intuition CAD is running a request` activity for exactly the request's
lifetime, released within a second of the response. The 812-edge workload
took 13.87 s in-script, against 87–91 s throttled. A `messageBox` script
returned in 7.3 s with its text in stdout under the marker. The same request
`29efd91a` had sat behind a real dialog for 54 s under the old add-in minutes
earlier; replayed on the new add-in's startup, it came back in 7 s.

Two traps from verifying this, both worth knowing. **The installer copies a
snapshot.** Installed before the fix was written, Stop/Run loaded the old code,
and the first "verification" measured nothing. Grep the installed copy for
the change before trusting a live result. **Hiding Fusion is not the off-Space
condition when a script creates a document.** `documents.add` can bring a
hidden Fusion forward, which unthrottles it with no fix in place. The
verification builds in the active document and raises at the end so the
add-in's own rollback removes it.

`tests/test_unattended_fusion.py` covers all four, with the bridge-failure half
driven through the real `run_builder`. All 11 mutations of these mechanisms fail
it.


## The catalog was finally run against real Fusion, and six actions did not work — 2026-09-03

This file says, in eight separate places, that something "has NOT been executed
against real Fusion" and to run `python fusion_selftest.py` with Fusion open
before citing it as working. That was done, against **Fusion 2704.1.53**, and
the standing warning was right: **28 checks failed**, and six of them were
defects in shipped actions rather than in the fixtures. Five of the six could
not have been found any other way — every one is a Fusion API behaviour that no
amount of source reading reaches, and each had passed `check_script`, rendered
cleanly, and satisfied its stubs in `test_actions`.

It now stands at **192 checks passing and 3 failing**: no API key configured,
and `pattern_rectangular`'s 6-elements-for-a-2×1-request, which is this
installation's own quirk and which the action correctly refuses rather than
compensating for.

### The one that had to be cleared first, and the wrong diagnosis it got

The run opened with `arc_poly`, `round_poly`, `round_loop` and `mirror_poly`
missing from the script namespace — a third of the catalog dead — while the
add-in file on disk defined all four. All three installed copies were
byte-for-byte the checkout's (sha256 verified from inside Fusion, against the
file the running module reported as its own `__file__`), and the running module
simply did not have them: `hasattr(m, "_arc_poly")` came back **False** while
`b"_arc_poly" in open(m.__file__, "rb").read()` came back **True**. That is the
reload gotcha in `fusion_addin/CLAUDE.md`, met for the second time.

**And the self-test told the user to do the thing that would not have fixed
it.** Its INFO line read *"the installed add-in is out of date — run: python
install_action_runner_addin.py"* and its footer led with the same. Reinstalling
would have rewritten correct files and changed nothing; run from a worktree it
would also have silently repointed Fusion at that worktree, which is the hazard
the top of this file warns about. `llm.stale_addin_note` had this right and
explains at length why — *"LEADS WITH THE RELOAD, NOT THE REINSTALL"* — and the
self-test, which is the tool a person actually runs, contradicted it. Both
places now say **RUNNING** rather than "installed" and lead with Stop/Run.
`test_selftest` pins the ordering by INDEX (`out.index("Stop") <
out.index("install_action_runner_addin.py")`), not by presence: the old footer
mentioned both, so a presence check passes on either wording.

### The six

- **`face_pocket` could not cut ANY face of ANY body.** `root.sketches.add(face)`
  comes back with the face's own boundary already **auto-projected** into it —
  four `isReference` curves on a rectangular face, and `profiles.count` is
  already 1 before the pocket is drawn. Drawing the pocket inside makes **two**
  profiles (measured: 2000 mm² of surrounding face, 400 mm² of pocket), and
  `profile_of` then refuses to guess — which is exactly right, and is why the
  action raised on all six directions. The projected curves are deleted before
  anything is drawn; the sketch then closes into the one profile the action
  meant. **The third of the self-test's three faces was not what it looked like,
  and a live probe on 2026-09-10 found it.** The front and right pockets cut at
  100% and 100%; the underside recess reported 99%, which this paragraph put
  down to the corner rounding. The 99% is the rounding — but the recess was cut
  into the WRONG FACE. The action picked faces by the raw plane normal, and an
  extruded block's bottom face reports its plane's normal UP with
  `isParamReversed` set, so the only face whose raw normal read down was the
  front pocket's lower wall, which looks UP into the pocket. The recess was
  sketched on that and cut a 60 × 30 cavity sealed inside the block: 99% of the
  volume, holes 0 → 0, one body, and the real underside still at its full
  6000 mm². See **What run 2's build met: a plate with no bottom** for the fix,
  and the shell-count guard that now refuses a sealed void.
- **`emboss_text` refused every label it was ever given.** A `SketchText` makes
  **no profiles at all** — after `texts.add` the sketch reports `profiles=0` and
  four curves, which are the boundary box of the multi-line placement rather
  than the letters. So the template's *"one region per closed letter loop"* was
  simply wrong about this API, `sk.profiles` came back empty, and the guard
  fired with *"produced no profile to build from"* on a string that renders
  perfectly well. The `SketchText` object ITSELF is what
  `extrudeFeatures.createInput` takes. Verified both ways: engrave 19200.0 →
  19177.5 mm³, raise 19177.5 → 19192.9 mm³, one body.
- **`joint` died on its first call, every time.** `ConstructionPointInput.
  setByPoint` takes a raw `Point3D` and a **parametric** design refuses the add
  outright — `3 : Environment is not supported` — in the ROOT component as well
  as in a sub-component, and activating the occurrence first does not help. A
  **sketch point** is accepted everywhere and keeps the height it is given (a
  point placed on the part's own xY plane at z came back with exactly that world
  z), and makes the same `JointGeometry`.
- **...and then Fusion refused the joint for a second reason.** `joints.add`
  moves the FIRST geometry to meet the second and rejects the whole thing when
  that part is grounded: *"First component to move is grounded, it can not
  move."* Exactly one part of an assembly is grounded by design — that is what
  `make_component`'s `grounded` slot is for — so naming the grounded part first
  is the ORDINARY case and not a mistake to report back. The geometries are
  ordered by which part is fixed. Neither part moves either way, since both
  points are put at the same world position, so the swap costs nothing. Two
  grounded parts is a real error and says so. The group now reports 0 loose
  bodies, 2 parts, 2 bodies inside them and **1 joint** — the four counts it has
  always declared.
- **`unfile_component` left TWO of every body.** Removing the now-empty
  occurrence deletes the **timeline feature** that filed the bodies, so the
  originals come back beside the copies just moved out: root went `['Panel']` →
  `['Panel', 'Panel']`. Every guard in the template had already passed, because
  all of them run BEFORE the part is removed — the shape this file keeps
  recording, a step reporting success having built the wrong thing. The bodies
  that arrive are marked first (read off the root, never assumed from `names`,
  since Fusion disambiguates a name that is already taken), and after the part
  is removed the marker says which is which: where the original came back the
  marked copy is surplus, where it did not the marked copy takes the name. A
  reconciliation that cannot finish is reported rather than shrugged off.
- **`groove` on a tapered surface gave Fusion's message, not its own.** A ring
  stated at a diameter the body does not have at that height turns air from end
  to end, and Fusion rejects the cut outright — *"No target body found to cut or
  intersect!"*, naming neither the ring nor the height nor the diameter. The
  volume guard at the bottom of that template, written for this exact case,
  never ran. Fusion's refusal is caught and answered in the action's own terms.

### The seventh was the fixture, and it is the reason the sixth was found

The self-test's own tapered-shoulder group stated `surface_dia_bottom_mm 55.2`
and `surface_dia_top_mm 50.4` for a ring centred at z=55, 6 tall. The silhouette
runs r=30 at z=40 to r=18 at z=70, so the ring's edges at 52 and 58 sit at Ø50.4
and Ø45.6 — the fixture's numbers are the diameters one whole ring-width lower.
The cutter therefore stood entirely clear of the material. Corrected, the groove
builds (188872.6 → 187557.8 mm³). Worth knowing because the fixture was wrong in
the direction that looks like a working action: had it been wrong the other way
the ring would have cut, and nothing would have been learned.

### What is now proven, and what still is not

**Proven live**, and every one of these was carrying a "has not been executed"
note before: all three loop helpers close into exactly one profile from exactly
the curve count they promise, and `ArcLoop`'s area reads **1995.0 mm²** against
the 1500 its four corners enclose — the assertion that separates an arc from its
own chord, which every count-based check passes either way. `extrude_outline`,
`revolve_outline` (straight, stepped, curved and per-corner-rounded),
`extrude_ellipse`, `face_pocket`, `emboss_text`, `pattern_circular`,
`flute_band` on a taper, `groove` on a slope, the assembly group and the
unfile-and-edit group all build and leave the body, part and joint counts they
declare.

**Still not proven.** `pattern_rectangular` is unchanged and still returns 6
elements for a 2×1 request; the action refuses it and names `copyToComponent`
plus a `moveFeatures` translation as the way round, and this file's standing
refusal to compensate for it stands. The **state export** was NOT re-measured:
the running module predates it, so `open_ends`, `curves`, `profile_areas_mm2`,
`tangent_edges`, `base_span_mm`, `disjoint_lumps` and `is_rolled_back` still
have no reading off a real `get_state` — **stop and re-run the add-in in Fusion
and run the self-test again before citing any of those.** And the six fixes are
proven for the geometry each self-test group builds; they are not a claim about
every shape those actions can be asked for.

Every one of the six fixes was mutation-checked: put back the way it was, each
turns its test module red.


## A run never checked the add-in it was about to build through

`ensure_fusion_ready()` checks that `fusion_response.json` EXISTS — that the
add-in ran at some point. It says nothing about whether the copy Fusion is
holding is the one this checkout expects, and Fusion keeps a loaded module in
memory until the add-in is stopped and re-run, so a correct file on disk
changes nothing by itself.

Everything needed to answer this already existed and nothing called it.
`HELPER_PROBE` has lived in `fusion_selftest.py` since that file was written,
but no RUN invokes it; `missing_injected_helper` is purely reactive, firing
only after a script has already failed. So a stale bridge was discovered one
wasted build step at a time, at a measured 60-1000 s each.

**The record carries 18 `NameError: poly / profile_of` failures across 6
runs**, and that is the cheap half of the cost. The expensive half is silent: a
stale bridge also omits `bbox_fill` and `base_footprint_mm2` from the state it
exports, which makes **D4 and D6 inert** — 7/9 MEASURED quietly becomes 5/9
while the run goes on reporting the coverage it no longer has. This file
already called it one root cause that looks like three bugs; what was missing
is that nothing looked.

`check_addin_current()` runs the probe once, before anything is built. Four
things are load-bearing, and all 7 mutations fail `tests/test_pipeline_flow.py`:

- **It RAISES rather than warning**, which is not this file's usual bargain. A
  missing file picker costs a dialog and a missing `caffeinate` costs a sleep
  timer, so both degrade; a stale bridge costs the whole run. Warning would put
  the notice on screen and then spend the next 36-61 minutes anyway, because
  the user cannot repair the add-in without stopping the run they just started
  — and the repair is ten seconds of Stop/Run.
- **`[]` and `None` are different answers and must not be conflated.** `[]` is
  asked-and-fine; `None` is "no recognisable answer came back", which is what
  an older add-in printing nothing looks like. Reading `None` as `[]` lets
  exactly the configuration this exists to catch report a clean bill, and
  reading it as "stale" would stop a run on a guess. Only a POSITIVE report of
  missing names stops anything.
- **It is before `start_in_clean_document`**, because a bridge that cannot
  build is not worth creating a document for — and inside `run_pipeline`'s
  `try`, so a run that dies here still writes its `summary.txt`.
- **A bridge fault is swallowed and a CANCEL is not.** A dead bridge is left to
  `refresh_state` a moment later, which says something more useful about it
  than this function could; a stop request is not a bridge fault, the same
  distinction `stage_research` draws.

One pre-existing assertion had to change and the change is worth knowing.
`test_pipeline_flow` pinned the fresh-document move as `SCRIPTS[0]` under the
label *"before any AGENT script"* — true only while the harness sent nothing of
its own. It now asserts what it always meant: among the scripts that are not
the harness's own probe, the document move is first. Weakening it to "somewhere
before" would have lost the guarantee; the probe ordering is pinned separately.

The trap worth recording: the bridge-fault case was first asserted as *"the
message is not the stale one"*, which an ESCAPING `PipelineError` also
satisfies — so the mutation that lets it escape went undetected. It asserts the
run completes.

`AI_CAD_CHECK_ADDIN=0` turns it off.


## `pattern_rectangular` asked Fusion for 2 bodies and got 6, and nothing noticed

`fusion_selftest.py`'s first-ever live run (see the neck-orientation section
above) surfaced a second defect, in a different part of the catalog: the
group chaining `extrude_rectangle → chamfer → fillet → hole → cut_pocket →
counterbore → pattern_rectangular` left **6 bodies where the test expected
2**. Every action had individually printed `ACTION OK`, so this was the
"every action reported success, so something built the wrong thing quietly"
shape CLAUDE.md already names for the shell bug — found in a different
action this time.

Bisected live against real Fusion (2704.1.36) rather than by reading the
template: every step up to and including `counterbore` held the body count
at exactly 1, and `pattern_rectangular` alone took it from 1 to 6 on a
`count_x=2, count_y=1` request. Reproduced at `count_x=3` (9) and `count_x=4`
(12) — a consistent **3x**, and confirmed with **zero project code
involved**: a rectangle built from raw `sketchLines.addByTwoPoints` calls (no
`poly()`), patterned with a bare `RectangularPatternFeatures.createInput()`
call (no `val_mm()`, no `itemByName()`), still produced 6 elements for
`quantityOne=2`. Every property read back off the
`RectangularPatternFeatureInput` before `.add()` — `inputEntities.count`,
`quantityOne`, `quantityTwo`, `patternDistanceType`, `isSymmetricInDirection*`
— was exactly what was asked for. Varying the entity type (`BRepBody` vs the
`ExtrudeFeature` itself), the direction reference (a construction axis vs a
real body edge), and `patternComputeOption` (`Adjust`/`Identical`/`Optimized`,
all three tried) changed nothing: 6 every time. This is Fusion's own pattern
computation on this installation, not anything a script controls.

**The fix is not a fudge factor.** Given a clean, exact 3x, the tempting
"fix" is requesting `ceil(desired / 3)` and letting Fusion's own tripling
land on the right number. That would be the same mistake this file has
already recorded costing a run twice over — a compensation tuned to what ONE
machine's Fusion happens to do, which would silently build the WRONG count
on any installation where this quirk does not hold, converting an observable
failure into a plausible-looking wrong success. The template instead checks
the EXACT expected count (`before + count_x * count_y - 1`), not merely
`after > before` — that weaker check reads 6 as success, since 6 is not
`<= 1` — and raises naming the mismatch, with the actual fallback: copy the
body by hand with `copyToComponent()` and a `moveFeatures` translation
instead of `rectangularPatternFeatures`. `tests/test_actions.py` pins the
tighter check by source, and it was confirmed to pass on the weaker
`after <= before` guard alone before this landed — proving the older guard
would have read this exact live failure as a clean success.

