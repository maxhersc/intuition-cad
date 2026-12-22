# A design guide for the agent, in the spirit of Apple's — design note

Status: **proposal, 2026-12-04. Nothing is built and no code is touched. It
waits for the owner's answers in section 9.** Written overnight from the owner's
question (item 4 of `OVERNIGHT.md`): "Apple has developer guidelines for making
apps for Apple devices; what if we give the agent instructions with the same
idea but for CAD." It relates to `LOOKS.md` (its principles 1 to 5 are the same
rule applied to looks), `PART_KINDS.md` (the agent is told facts, not recipes),
`ENGINEERING_MCP.md` (tools, `ATHENA.md`) and `benchmark/research/REPORT.md`.

## 0. The question and the short answer

Can a guide for CAD do for the agent what the Human Interface Guidelines do for
an app developer, without becoming the narrow recipes the owner removed?

Yes, if it is a reference the agent reads when a design raises the topic,
written as reasons and measurable consequences, never "build X like this", and
never enforced. The risk is real and the repo has measured it: what the text
mentions shifts what the agent builds (section 5). So the proposal is small,
reasons only, and judged by a live A/B before any of it ships. Section 7 is a
sample, so the tone can be judged by reading before anything is decided.

## 1. What the HIG actually is

Read on 2026-12-04 from Apple's own site. The site draws its pages with
JavaScript, so a plain page fetch returned only titles; the text was read from
the JSON the pages are built from
(`https://developer.apple.com/tutorials/data/design/human-interface-guidelines/<page>.json`,
pages `designing-for-ios` and `accessibility`). Nothing is quoted from memory.

- **Organised by topic, not by object.** Foundations (accessibility, color,
  typography, layout, motion), patterns, components, and a page per platform.
  There is no "how to make a notes app".
- **Principles with reasons.** The accessibility page says an accessible
  interface is intuitive, perceivable and adaptable, and gives the reason for
  each: for example it "doesn't rely on any single method to convey information",
  so people can use sight, hearing, speech or touch. The reason lets a developer
  apply it to a case the page never mentions.
- **Facts about the platform, stated as facts.** The iOS page lists what is
  different about the device: a medium-size display, hands holding it, short
  sessions and long ones, and a viewing distance of "no more than a foot or two"
  (quoted). Advice follows from them, such as controls being easier to reach in
  the middle or bottom of the screen.
- **Conventions, so a thing feels at home.** The reason is that people already
  know them.
- **A few numbers, each with its purpose and platform.** "Ideally, give people
  the option to enlarge text by at least 200 percent (or 140 percent in watchOS
  apps)." The number is tied to a stated aim.
- **Read when relevant, and not enforced by the guide.** A developer opens the
  page for the thing at hand. App Review is a different thing from the guide;
  the guide persuades.

Why it works, as this note reads it: it gives the reader a way to find the
question (topics), a reason to care (people and the device), and leaves the
answer to the reader. Whether it works for Apple was not measured here.

## 2. Same and different for an agent

Same: the reader can build, lacks a field's habits, and gains from a reason it
can apply to the case in front of it.

Different, and these matter:

- **The agent acts on every sentence it reads.** A developer skims. The repo's
  wording A/B (`OVERNIGHT.md`): 6 of 10 runs declared a glued motor with the new
  text and 0 of 10 with the old, partly because the new text told the agent over
  MCP that glue can be declared. A guide is not neutral text.
- **There is a measuring kernel.** A human guide says "thick enough". Here the
  agent can read the number. A guide should point at measurements and not
  restate their thresholds.
- **There is no App Review, and the owner does not want one.** The harness
  informs and never refuses. The guide is the same: nothing in it is a gate.
- **A named object invites a template.** An agent handed an entry about a servo
  bracket builds that entry. So the guide cannot have entries by object.

## 3. What goes in: principle or recipe

The standing constraint: no narrow, object-specific rules or recipes to raise
output quality. "Give the servo a screwed lid" was a mistake and was removed
(`51ed3f0`). The A/B found that taking the recipe sentences out did not lower
scores (0.94 of brief items with them, 0.97 without; Sonnet 5.5, ten runs each,
neither gap statistically solid). Recipes did not earn their place.

### The test

An entry is allowed only if all of these hold. Failing one makes it a recipe;
cut it or rewrite it.

1. **It names no object.** Not servo, lid, bracket, box, arm. A process, a
   material class, a load, a kind of joint or a measurement may be named.
2. **It starts from a consequence in the world** and not from an instruction:
   what happens, then why, then what it depends on.
3. **It names what in the harness measures the consequence** (`measure
   wall_thickness`, `simulate stress`, `held`, `apart`), or says nothing does and
   that it is the agent's judgement.
4. **It does not say what to build.** It says what is true or what is traded
   against what. "Should" appears only as "if X is the aim, Y follows".
5. **Every number has a source stated in the entry**, as library entries do
   (`PARTS_LIBRARY.md`: kind, publisher, URL, retrieval date), with the source's
   own scope (a process, a material, a machine). A number with no source is not
   stated. No number from memory. This is the repo's dimension rule, unchanged.
6. **It says when it does not apply.**
7. **It does not advertise a harness feature as a way to pass a check.** That is
   the glue lesson. An entry about a feature belongs in the tool's own
   description, not in the guide.

| Text | Verdict | Why |
|---|---|---|
| "A load follows the stiffest route from where it is applied to where it is held; a thin section in that route yields first." | Principle | General, a reason, measurable by `stress` |
| "Put a rib on the underside of any shelf." | Recipe | A fix for an object, no reason |
| "A part that can go together two ways will be put together the wrong way." | Principle | Reason, no object |
| "Add chamfers to all holes." | Recipe | A rule saying what to build |
| "Layers are weaker across than along" with a cited ratio | Principle if sourced | Process fact; number needs a source |
| "Use M3 screws for a 40 mm box." | Recipe | An object and a size from nowhere |

## 4. The topics

An index only. Each is a process or a quality, not a thing; each page holds
three to eight entries of the kind in section 7. The count is a guess.

1. **The process decides what is easy** (printing, machining, sheet metal,
   casting, moulding: what each reaches and the consequence of going against it).
2. **Assembly and service** (who puts it together, in what order, with what
   reach). `apart` measures whether an order exists.
3. **Fits and tolerances** (a fit is a gap chosen on purpose; the spread comes
   from the process).
4. **Load paths and stiffness.** `stress`, `beam`, `buckle`, `statics` measure.
5. **Standard parts over custom.** The parts library and `kind` (`PART_KINDS.md`).
6. **Datums and parameters.** `P` and `rewind`.
7. **Stating what is assumed.** `source` tags already exist for numbers.
8. **What the model does not show.**

## 5. The risks, from the repo's own results

- **Narrowing.** If every entry nudges the same way, designs converge, and
  checklist scores can rise while looks and variety fall. The glue result is the
  same effect: one mention moved six of ten runs.
- **Teaching to the benchmark.** An entry written after reading a failed run is
  a recipe for that run. No entry is written from a specific brief's failure.
- **Cost.** The payload runs used 0.40 to 0.54 million tokens each. A guide
  pulled in whole is a visible part of that.
- **No effect.** The most likely outcome, given that removing recipes did not
  lower scores. It is a result, and a reason not to ship more text.
- **Wrong text.** A guide is where a false claim about the world can sit longest
  with no test failing. It is checked as prompts are (`test_contracts` style) for
  what it says the tools measure, and its numbers against their sources.

## 6. Delivery

The cap that matters: Claude Code cuts MCP server instructions at about 2,000
characters (`MCP_LIMIT` 1900; program mode is at 1,880 already). So at most one
sentence goes in the instructions, saying a guide exists and naming its topics.

### A. A tool read on demand (recommended to try first)

`guide(topic)` over MCP: read-only, model-free, no kernel, like `part`, `catalog`
and `search` (`agent_tools.py`). With no topic it lists topics, one line each.
With a topic it returns that page. Reasons: it is how HIG is used (opened for
the thing at hand); tool results are not cut at 2,000 characters; the tool log
shows whether it was read, which topic, and what the agent did next, which is
what makes the A/B possible (pushed text cannot be counted); and it costs one
tool description to arms that never call it. Down side: the agent may never call
it. That would itself be a finding.

### B. Files in the person's project

`ATHENA.md` is the person's own preferences and stays theirs
(`project_rules.py`). A `guide/` folder of markdown in the project is a second
option: Claude Code reads files well, it costs the server nothing, and the person
can add their own pages (their printer's limits, their shop's tolerances). That
is the better home for numbers about a person's machine, which come from the
person with a source. Down sides: the agent must be pointed at it (one sentence
from `init`), and a person's edit changes what the agent does, which matters for
a benchmark.

### C. The tool descriptions

Facts about a measurement (what `wall_thickness` samples and cannot see) belong
in the tool's description, which already says what it reads and what NOT
MEASURED means. An entry that is only a tool's own fact goes there, not in the
guide.

### D. Recommendation

Build A, with pages as plain markdown in the repo so B comes free (`init` may
copy them into a project only if the owner wants it). Leave C as it is.

## 7. Sample entries, in the proposed tone

Drafts to read for tone. They are not facts about any process. Where an entry
would need a number it has a marked hole, `[source needed]`, as section 3 rule 5
requires. None names an object. Each says what measures it.

### 7.1 The process decides what is easy (topic: process)

> A process reaches some shapes and not others, and a shape it cannot reach is
> got by changing the process, not by drawing harder. A cutter turning on an axis
> leaves an inside corner at least as round as the cutter; a deposited layer
> needs something below it; a mould needs a way to open.
>
> What follows depends on who makes the part. If the process is not stated it is
> not known, and any finding about it is a guess. If the person's `ATHENA.md`
> names a printer, a machine or a vendor, that is the process.
>
> Measured: `wall_thickness` (a sample, which says so). Not measured today:
> reach, overhang, draft. Those are your judgement.

### 7.2 What can go together two ways will (topic: assembly)

> A part that can be placed two ways will, sooner or later, be placed the wrong
> way by whoever assembles it, and nothing tells them until it fails. Whether
> that matters depends on whether the wrong way works.
>
> Two ways to make a wrong placement impossible or harmless: make the part
> differ so one way does not fit, or make both ways work. The first costs a
> feature, the second costs symmetry. Neither is free.
>
> Measured: `apart` says whether an order of taking it apart exists; it does not
> say whether the wrong orientation fits. Place it the other way and run `held`.

### 7.3 A tolerance belongs to a process (topic: fits)

> A gap or an interference is what you design; the spread around it is what the
> process gives. A fit right for one process can bind or rattle in another, and
> one stated number for the gap hides which.
>
> The spread comes from the person's own machine or from a source, not from this
> guide: `[source needed: the spread a named process holds, with process and
> material]`. If you do not know it, say the gap is assumed, tag it `guess`, and
> let the person correct it.
>
> Measured: `fit` reports the gap and the overlap. It does not know the
> process's spread.

### 7.4 A load goes the stiffest way (topic: loads)

> A load travels along whatever is stiffest between where it is applied and where
> it is held. The weakest section on that route yields first, and it is rarely
> where the picture draws the eye: often a corner, a thin neck, or a hole near an
> edge.
>
> A peak stress at a support or a point load is where the model is unrealistic,
> not a prediction. `stress` says whether the peak sits at a constraint and gives
> a figure one depth away.
>
> If the loads are not stated, say they are assumed and what you assumed; a
> safety factor on a guessed load is a guess.
>
> Measured: `stress`, `beam`, `buckle`, `statics`. Not measured: fatigue, creep,
> impact.

### 7.5 Standard parts have a source; made parts do not (topic: standard parts)

> A standard part comes with a size someone else has checked and a supplier; a
> made one has neither. Using one means the design's number and the real number
> cannot drift apart. Making one means you own its correctness.
>
> That is a trade, not a rule: a made part can fit better, and sometimes nothing
> standard exists. What the harness needs is to know which one it is. State a
> kind on the body.
>
> Measured: `bom` lists by kind; `shape_drift` says when a stand-in no longer
> matches the library part it stands for.

### 7.6 One number, written once (topic: parameters)

> A dimension that appears in several places is several dimensions. When one
> changes and the others do not, the design is wrong in a way no check looks
> for. A number others depend on belongs in `P`, with the rest computed from it.
> The same goes for a datum: if features are all measured from each other, one
> change moves the whole chain.
>
> Measured: a `rewind` number change on `P` replays the program and shows what
> moved.

### 7.7 Say what is assumed (topic: assumptions)

> Every number in a design is known, chosen or assumed. The reader cannot tell
> which unless you say. An assumed number written as if known is the costliest
> kind of error, because it is believed.
>
> Say it where the number is used, with where it would be found out. The harness
> already tags `source` on masses, ratings and electrical numbers and names, in
> every answer, the figures that are the caller's own estimate; the same habit
> applies to a dimension the brief left out.
>
> Measured: every answer lists what leans on a guess (since 2026-12-08,
> `SOURCES_INFORM.md`, a guess is used and named rather than INCOMPLETE).

### 7.8 What the model does not show (topic: limits)

> A picture and a clean `check` describe the model, not the object. The inside,
> the process, the finish and the person using it are in neither. If the brief
> depends on one of them, the design depends on something nobody measured, and
> the honest place to say so is the answer.
>
> Measured: nothing. This is yours to state.

Read against the test: each starts from a consequence, names no object, says
what measures it or says nothing does, and carries no number of its own. Whether
this tone helps or is only longer is what section 8 tries to find out.

## 8. How it would be judged

Live, with machinery that exists, in the style of the wording A/B in
`OVERNIGHT.md`. Nothing here has been run.

**Arms** (`benchmark/experiment.py`):

- `plain`: today's text.
- `guide-tool`: `plain` plus the `guide` tool, its topics listed in the
  description.
- `guide-pushed`: `plain` plus each topic's page in the prompt, to learn whether
  on-demand matters. Not shippable (the cap), research only.

**Briefs and scale.** `robot-arm-4`, `arm-payload`, `jewellery-box`, `hinged-box`,
`gearbox`, `iphone16-case`, `shelf-bracket-load` (`benchmark/sheets/`), so
machines, enclosures and a loaded part are all present. At least 10 runs an arm
per chosen brief; the wording A/B showed 10 does not settle a gap of this size
(Fisher p about 0.4), so no verdict is promised from fewer. Sonnet 5.5 only.
Run folders under `/Users/Shared/athena-bench`, lid open, `caffeinate`.

**Measures.**

1. The independent scorer: brief items passed, full brief passed, `held`, `apart`.
2. The looks judge (`benchmark/looks.py`). **It is not calibrated** (6 of about
   20 ratings), so its score is reported as uncalibrated and only the paired
   difference on the same brief is read.
3. Behaviour from the logs: whether `guide` was called, which topics, when;
   tokens and minutes a run; `check` calls; how many designs declare something an
   arm's text mentions.
4. **Variety**, the narrowing risk's own number. Cheap: distinct body counts,
   boxes and library parts across ten runs of one brief. The one that counts: the
   owner looks at the renders side by side, blind to the arm.

**What counts as "helps"**, decided now so the result cannot choose its meaning.
All of:

- Brief items, full-brief passes, `held` and `apart` do not fall.
- At least one of: a scorer measure the guide is about (a wall, fit or stress
  item) rises by a gap clearly past the run-to-run spread; or the owner,
  looking blind at pairs, prefers the guide arm's parts more often than not.
- Variety does not fall.
- Tokens and minutes are not up by more than the owner says they will pay. The
  owner states that number first; this note does not.

"No difference" is a result: the guide then stays an optional folder a person may
add, not a shipped tool. A fall in variety or in `held` with the guide read is
a stop.

**Order.** (1) the owner answers section 9; (2) one topic, assumptions (7.7),
since it is the least object-like and the harness already has the machinery for
it, as a `guide` page, `guide-tool` against `plain`, 10 runs on two briefs, and
read the logs for whether it is called at all; (3) only then more topics.

## 9. Open questions for the owner

1. Read-on-demand tool (A), editable files in the project (B), or both?
2. Does the guide ever say "should"? The sample avoids it. A guide with none
   may be too weak to move anything; one with it is the recipe you removed.
   Where is the line?
3. Who writes the entries, and from what? Every number needs a source. Either
   only a person's own pages carry numbers and the shipped guide has none, or
   each number is researched (`search`, `fetch`, `research.verify`) and stored
   with URL and date.
4. Which process is the default? `LOOKS.md` asks the same. If the users print,
   the process page is about printing; if not, it is weaker.
5. Is a glued or stand-in part an acceptable design (`OVERNIGHT.md`, item 2)?
   If the answer is "no, say so in the brief", the assembly page needs nothing.
6. How many tokens may a run spend reading the guide?
7. If the A/B shows no difference and the looks judge cannot be calibrated, what
   evidence would you accept? The proposal is your own look at paired renders; it
   costs your time.
8. Public or private? HIG is public. A written guide states how Intuition CAD
   thinks about design, and the closed-source decision (`CAD_BACKEND.md`) did not
   consider text.

## 10. Not verified

- No agent has read any page of this guide. Whether an agent calls a `guide`
  tool unprompted is unknown.
- Section 1 rests on two HIG pages read on 2026-12-04, not a survey; the "why
  it works" is this note's reading, not Apple's statement.
- No source for any manufacturing number was gathered and none is stated. No web
  source on design for manufacture was fetched, so nothing here rests on one.
- The test in section 3 has been applied only to the sample.
- The A/B's size, the variety count and the cost threshold are proposals.

## Sources

- Apple, Human Interface Guidelines, "Designing for iOS",
  `https://developer.apple.com/design/human-interface-guidelines/designing-for-ios`,
  read 2026-12-04 via its `.json` under
  `https://developer.apple.com/tutorials/data/design/human-interface-guidelines/`.
- Apple, Human Interface Guidelines, "Accessibility",
  `https://developer.apple.com/design/human-interface-guidelines/accessibility`,
  read 2026-12-04, same route.
- In the repo: `OVERNIGHT.md`, `benchmark/research/REPORT.md`, `PART_KINDS.md`,
  `LOOKS.md`, `ENGINEERING_MCP.md`, `OUTPUT_QUALITY.md`.
