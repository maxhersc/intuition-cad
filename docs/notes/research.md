# Intuition CAD design notes — research

Moved verbatim out of the root `CLAUDE.md`, which is loaded into every session. Read only the section you are touching; `CLAUDE.md` has the index.

**`research.py` is `web_facts.py` since 2026-12-22**, and everything here about the trigger (`targets`, `should_research`), relevance and source ranking (`screen`, `source_rank`), `cross_check` and `render` is history: that code had no caller left and was deleted. The fetcher, the text and PDF readers, the search and `verify` are unchanged.

Sections in this file:
- Research — the only source of numbers that describes THIS object
- A vague word was searched for, three times — 2026-10-10
- A holder is researched by what it holds, and a last look becomes an answer — 2026-10-10
- A case for a device is located by its connectors — 2026-10-10
- A device's drawing is a PDF, and research could not read one — 2026-10-10
- A world fact research could not find is estimated, not asked — 2026-10-10
- A board the knowledge already holds is not researched
- The article is read from the user's own words first
- A verified range is a tolerance, and a pocket takes its upper end — 2026-10-12
- A quote across a link on the page is still the page — 2026-10-12
- A range states its unit once — 2026-10-12
- A known board's own parts are not researched — 2026-10-12
- A quote on a page is provenance, not verification — 2026-10-24 (MAX-32)
- The lead can adopt a photo research found — 2026-10-27 (MAX-6)


## Research — the only source of numbers that describes THIS object

Every dimension in this system used to come from one of four places, and none
of them was the object itself: a number the user gave, a number their
constraint forces, the typical range for the family in `design_knowledge`, or a
derivation from a number already in hand. That builds a *standard* coffee mug
and cannot build *that* vase, or a bracket for a Raspberry Pi 5 — 85 x 56 mm,
holes 58 x 49 mm apart, numbers no design rule derives. The alternative was a
model big enough to have memorised them, which is both the expensive answer and
the stale one.

**The browser is not the feature; the check is.** An agent asked to research
dimensions answers from memory unless something stops it, and a remembered
number carrying a URL is *worse* than an admitted guess, because everything
downstream then treats it as looked up — the same failure this file already
records for the design gate, where 12 of 12 plans were approved by a reviewer
running the same weights that wrote them. So `web_facts.py` is `design_checks.py`
one stage earlier and for a different claim: the harness fetches the pages
itself, the agent must answer with a `source` and a verbatim `quote`, and
`verify()` checks the quote is in the fetched text and the number is in the
quote (units converted, so "8.5 cm" supports 85 mm). VERIFIED outranks the
family table and never outranks the user; RECALLED / MISQUOTED / UNSUPPORTED
travel on in those words, and every receiving prompt is told to treat them as
guesses. `summary.txt` records the verdict per fact, so a wrong dimension is
traceable to the sentence it came from.

A real quote cited against the wrong URL is **re-attributed, not failed** — an
agent copying a URL out of a prompt drops a query string often enough that
failing on the citation alone would reject genuine reading, and the number is
evidence either way. What must not survive is a citation nobody can follow, so
the corrected source is written back with a note.

Six things are load-bearing:

- **The trigger is deterministic and costs nothing.** `should_research` reads
- A board the knowledge already holds is not researched
  the brief for a link, a proper noun, or **an object the knowledge has no
  entry for**, with no LLM call, because asking a model "is there anything to
  research here?" spends 60-1000 s to answer "no" on most runs.
  **The third of those was missing for a long time, and it is the one that
  matters most**: the first two fire only when the user names something
  specific, so *"design a tape dispenser"* — no link, no product name, and no
  row anywhere in `design_knowledge` — reached the planner with nothing to
  reason from and got a mechanism that could not work. See **A grip is not a
  loop** below for that run. `KNOWN_OBJECTS` is the vocabulary the knowledge
  covers and its ABSENCE is the signal, so a new object costs one research
  stage rather than a plan built on invented numbers.
  Researching a brief the tables DO describe is not merely wasteful, it is
  harmful — it imports one particular product's numbers into a design that
  should not have them — which is why the third trigger is scoped to what the
  knowledge cannot describe rather than to "generic" briefs at large, and why
  `researchAgent` is told which of the two jobs it has (**THE TWO JOBS**): a
  named product wants that product's specification, an object class wants what
  such a thing normally measures.
- **The false-positive direction is the one that matters**, so every brief in
  the logged record is driven through `targets()` demanding silence — the same
  discipline `test_design_checks` applies to the design rules. Two of the rules
  that keep it quiet were **found by mutation, not by reasoning**: emptying the
  stoplist and disabling the measurement pattern both left every test passing.
  The stoplist turned out to matter for **uppercase units** (`20 MM` is shaped
  exactly like `IKEA`) and not for the case its comment claimed; the
  measurement pattern was **unreachable** and is gone, since a token starting
  with a digit already fails every name test. A third, `_capitals_mean_
  something`, exists because no stoplist of common nouns is ever finished —
  "Design A Standard Coffee Mug" is a title-cased generic brief, and the share
  of capitalised words is what separates it from a brief naming a product.
  If you touch the trigger, mutate it and watch the tests fail.
- **The stage costs ONE agent call in the normal case.** A link in the brief is
  fetched *before* the researcher's first turn, so that turn already has the
  page. Capped at `MAX_RESEARCH_STEPS` (4) — every other budget in this file
  exists because a loop that cannot stop is what kills these runs, and this one
  sits in front of every other stage, where the user waits with nothing yet on
  screen.
- **The pages never leave the stage.** ~8 KB of page text per source enters
  exactly one prompt; a few hundred characters of checked facts go downstream.
  Carrying the pages instead would undo the context-economy work this file
  spends a section on. `test_contracts` pins that `page_block` has one call
  site and that the rendered block does not contain the page.
- **Fetched text is untrusted data**, framed as such where it appears, and the
  quote check is what bounds it: an injected instruction can at most become a
  quoted claim attributed to the page it came from. The fetcher also refuses
  loopback / link-local / RFC1918 addresses **on every redirect hop**, not just
  the URL the agent gave — an agent following a search result is not the same
  trust boundary as a person clicking a link. A DNS failure is not treated as a
  refusal when a proxy is configured, because there DNS is the proxy's job.
- **Nothing here may fail a run.** Research is an enhancement over a pipeline
  that worked without it, so `stage_research` swallows everything but a
  `PipelineCancelled`: no network, a dead link, a PDF, a page of JavaScript, a
  malformed agent answer all end with a note and a run continuing on the
  dimension tables. `test_contracts` asserts the shape of that except clause,
  because narrowing it is the natural-looking edit that breaks the contract.

**The researcher also SEES the product photo, and the rule that makes that
safe is that a picture proves provenance and never scale.** When a page names
its own image (`og:image`, schema.org `image`, the widest `srcset` candidate)
the harness fetches it, re-encodes it through Pillow — a `Content-Type` is a
claim, decoding is the proof — downscales it, and attaches it to the
researcher's call. Claims read off it are `OBSERVED`, a status that is
deliberately **not** a tier of `VERIFIED`: a quote is checked character by
character and nothing equivalent exists for an image, so inventing a weaker
check that still returned VERIFIED would dissolve the one distinction this
module exists to hold. What the harness *can* prove is that the picture was
fetched in this run, and `OBSERVED` asserts that and no more. The rule that
follows is enforced, not merely asked for: **a fact citing the photo and
carrying a `value_mm` is rejected** (`UNSUPPORTED`), because a photograph has
no scale in it and a size taken from one is a guess wearing the authority of a
fetched image. `OBSERVED` is also excluded from `unverified()` — filing it with
the guesses would tell every later stage to discount the object's actual form,
which is the whole reason the photo was fetched.

**The fetched photo then becomes `ctx.reference_image` when the user attached
none — and only when it came off a page the USER linked** (see **One run,
thirteen causes**: a page the harness searched for is a picture of what the
part goes round, not of the part). That is where it earns its keep for free: `ctx.ref_photo()` is already
wired to the planner, the design gate and the materials stage, and composited
into the reviewers' contact sheet as the `WANTED` cell — the cell that was
empty on every "copy this one" request until now. **The user's own photo is
never overwritten**, and that is not politeness: the two are different claims,
one a statement of what they want and one evidence about what the linked object
looks like. `ctx.photo_is_researched` tells the prompts which they hold, via
`_photo_origin` — four prompts asserted "the user attached the photo", which
stopped being true the moment this landed, and that is exactly the class of
false claim `test_contracts` exists to catch. Off with
`AI_CAD_RESEARCH_IMAGES=0`, and off by itself without Pillow.

One Python trap, since it cost an import-time crash: `PipelineContext.research`
shadows the `research` module **inside its own annotation**. In a class body the
assignment executes before the annotation is evaluated, so `research:
research.Research` looks the name up after it has been bound to `None`. Hence
the `from research import Research` alongside the module import.

### The trigger could notice an object and never a NUMBER

Everything above is the harness NOTICING, and it has to stay: `20260821_121808`'s
planner did not know it was missing the tape roll's dimensions — it invented a
mechanism that could not physically work — so a trigger that fired only when an
agent asked for research would have researched nothing at all on the run that
motivated the whole `_unfamiliar` mechanism. This project has measured that
shape twice more: a builder re-sent an identical `pointOnEdge(0.5)` **four
times** without doubting it, and Autodesk's own tips.md concedes a model does
not reliably ask, which is why **PULL** was added *beside* `explain_fusion_error`
rather than instead of it. A pull path only helps an agent that knows it is
unsure, and the logged failures are the opposite.

What the deterministic trigger structurally cannot produce is a **question**. It
reads the brief's head noun and sends the researcher after what such an object
generally measures, before any stage knows which figure the design will need. So
research answered one question — *what is this object* — asked before anybody
knew what they needed, and:

- **`fact.field` is a free-form string that nothing structural reads.** Outside
  `researchAgent`'s own prompt it is consumed in exactly two places, `render()`
  and the `summary.txt` writer. `design_checks.py` reads a research fact
  nowhere. So a VERIFIED `material: stoneware` and a VERIFIED
  `outer_diameter: 85 mm` weigh identically to the harness.
- **`has_reference_evidence()` counts only that SOMETHING was verified**, not
  what — it gates the `replica` fidelity softening on research having happened.
- **Provenance is checked character by character and RELEVANCE is not checked at
  all**, because until a stage could name the fact it was missing there was
  nothing to compare the returned facts against.

`FUNCTIONAL_FIT` had already noticed the hole from the other side. It tells the
planner in capitals that it does not get to invent the article's size and to
"SAY SO AND ASK FOR THEM RATHER THAN ROUNDING" — and the only thing a planner
could do was `pause`, which asks the **user** for a published standard they are
no likelier to know than the model is.

`research` is a tool on `requirementsAgent` and `designPlannerAgent`:
`{"tool": "research", "question": "..."}`, answered by `stage_requested_research`
through the same `_run_research` loop, with the same `verify()` behind it. Job C
in the researcher's prompt, and the question is told to outrank anything the
harness guessed from the brief.

Eight things are load-bearing, and all 15 mutations of them fail
`tests/test_research.py`:

- **The deterministic trigger is UNCHANGED and still primary.** This is added
  beside it. An ordinary brief still costs no agent call to be told there is
  nothing to look up, and an unfamiliar object is still researched whether or
  not anyone asks.
- **The answer reaches the asking stage through `_research_block(ctx)` and
  through nothing else.** `build_prompt` is a closure over the same context and
  every stage that can ask already renders that block, so re-calling it picks
  the new facts up. A second accumulator beside `qa` would have been a parallel
  path only two stages take, where the one that exists is read by every stage
  downstream as well.
- **A request that found NOTHING is recorded and rendered.** Without it the
  agent sees a research block identical to the one it saw before it asked —
  which reads exactly like never having asked — so it asks again and the budget
  goes on learning the same absence twice. It is also the only way a later stage
  can tell a number nobody looked up from one that was looked up and could not
  be found, which is a much better reason to treat a dimension as provisional.
- **`MAX_RESEARCH_REQUESTS` is 2 and REFUSES past the cap**, the rule
  `lookup_api` already follows: a cap that still answers describes nothing. Two,
  because one figure is rarely alone (a roll has a diameter, a width and a core)
  and a stage that has asked twice and still cannot plan will not be rescued by
  a third. The refusal names what to do instead, since nothing changes if the
  agent simply asks again.
- **The slot is counted BEFORE the pass runs.** Counting on success would let a
  dead network buy unlimited attempts at the one thing this budget bounds.
- **Merged, never assigned.** A narrow later answer is no grounds for discarding
  an earlier verified one, and `subject`/`summary` are filled rather than
  overwritten — a request for one bore diameter must not rename the object.
  `skipped` is deliberately not carried across: `render` prints it as the reason
  THE research stage found nothing, so a request that skipped would announce
  that the verified facts already on the record were never found.
- **Nothing here may fail a run**, and a cancel is not a research failure — the
  same two contracts `stage_research` already holds, on a path that now runs
  from inside two other stages.
- **`Targets.__bool__` includes the question, and the CALLER reads truthiness.**
  A request is the case where the three brief-derived fields are routinely all
  empty — a stage asks precisely because the brief said nothing and the tables
  said nothing — so the question is the only thing making the object non-empty.
  Those two halves are one mechanism: mutating either alone fails the suite,
  and mutating both together is an equivalent mutation, recorded in that module
  so nobody re-tests it.

Two traps, both the vacuity this file keeps recording. **Every check written
against the helpers passes with `ctx=ctx` deleted from the call site** — the
miss recorded for the settled-row chip at `_settle` and `format_history` at
`run_builder` — so every case drives the real `stage_plan` and the real
`stage_requirements`, and both call sites are separate mutations. And the
truthiness check first used the brief *"Design a tape dispenser"*, on which
`_unfamiliar` fires and makes the target truthy on its own, so it passed with
`question` dropped from `__bool__`; it takes a brief the tables DO cover, which
is the case the whole path exists for.

**What this does NOT do.** It does not make the returned facts checkable for
relevance — the request gives the answer something to be judged against, and
nothing yet performs that judgement. And no logged run has ever emitted a
request, so the pull path is a hypothesis in the same sense mandatory markers
are: cheap and additive, and not a reason to loosen the deterministic trigger
later on the grounds that the tool exists.

### The choice between `research` and `pause` was a rule only the model reads

`requirementsAgent`'s own prompt already draws the line — "RESEARCH when the
missing value is a FACT ABOUT THE WORLD ... PAUSE when a missing value changes
the SHAPE ... and you cannot infer it safely" — and `FUNCTIONAL_FIT` states the
failure mode outright: told to "SAY SO AND ASK FOR THEM RATHER THAN ROUNDING"
when an article's size is missing, the only tool a planner had was `pause`,
which puts a published standard to a user no more likely to know it than the
model is. That is prose, and this file's own standing lesson is that a rule
only a model reads is a rule nothing enforces — `20260821_121808`'s planner
never asked at all, which is the same gap from the other side.

`research.pause_is_researchable(question)` is the harness's own check on top
of the prompt, and `run_stage_with_pause` calls it on every `pause` a stage
with a `research` tool emits: a question naming a world-fact marker
("standard", "dimensions of", "published", ...) with no ask-the-user marker
("would you like", "should it", "which one", ...) is answered through
`stage_requested_research` instead of `ask_user`, exactly as if the agent had
chosen `research` itself. Three things are load-bearing:

- **Biased hard toward leaving a pause alone.** A false positive spends a slot
  of `MAX_RESEARCH_REQUESTS` on a question research cannot answer while
  leaving the user unasked; a false negative just asks the user something
  research could have answered, which is this system's behaviour up to now
  and costs nothing new. So an ask-the-user marker always wins over a
  world-fact one in the same sentence, and everything else is left as a real
  pause.
- **Gated on research budget, not just on the marker.** Once
  `MAX_RESEARCH_REQUESTS` is spent, redirecting would only ever produce a
  REFUSED outcome and never reach the user — so past the cap the identical
  question goes to them exactly as it always did, rather than the run
  spending its whole `MAX_PAUSE_ROUNDS` bouncing a question research can no
  longer touch.
- **Silent for a stage with no `research` tool.** Only `requirementsAgent` and
  `designPlannerAgent` carry one in `AGENT_TOOL_SPECS`, which is exactly the
  set of call sites that pass `ctx=ctx` to `run_stage_with_pause` — a reviewer,
  the inspector and the critic pass no `ctx` and their pauses are untouched.

`tests/test_research.py` drives the real `stage_plan` rather than the
classifier alone: a `pause` naming a world fact reaches `researchAgent` with
`ask_user` never called, the same question falls through to `ask_user` once
the budget is spent, a genuine preference ("would you like...") is never
redirected even with budget to spend, and a stage with no `ctx` asks the user
regardless of the question — the same "drive the real call site" discipline
this file records for the settled-row chip at `_settle`.

**And a `pause` left standing was invisible to the run log, which is exactly
where debugging this needs it most.** `run_pipeline`'s `log` closure writes a
step once an agent's turn is OVER — fine for research, a builder call, or a
resolved pause, all of which finish in seconds. A `pause` is the one turn that
can block on a HUMAN for however long that takes, and a run cancelled while
one sat open (`20260905_193239`, "Design a lemon squeezer.", `ended:
cancelled` at the plan stage) left no record of the question at all: the
researched fact that preceded it showed up in the log (0/1 verified — a
recalled, unsourced "55 mm" for a lemon's diameter), and the pause that
followed it did not, because `ask_user` blocks before `log` is ever called.
`run_stage_with_pause` now logs the pause as `{"pending": true}` the instant
before it calls `ask_user`, not after — so the exact question survives a
cancel, and the eventual resolved decision still gets its own normal log entry
on top of it. `tests/test_research.py` asserts the ORDER (the log call
precedes the block on the user) rather than only that both eventually happen,
the same trap this file records for `_clock_reason`'s one-call-earlier
warning.

### A `findings` guess was reachable with nothing ever attempted, and it always was

That lemon-squeezer run's `0/1 verified` line was not one unlucky draw.
Auditing every `researchAgent` step ever logged (`tool_counts` over every
`decision.json` in `self_correction_logs/`) found **5 research turns across
every run on record, and 0 of them ever called `fetch` or `search`.** Every
one went straight to `findings` on its first turn; the two that carried a fact
at all reported the same unsourced, unquoted "55 mm" guess.

The prompt already says the honest-guess fallback exists for a lookup that
came back empty — *"if you know something and cannot find it on a page, you
may still report it... with no source and no quote, so it is honestly marked
RECALLED"* — which is right for a search that failed and wrong for a search
that never happened. Nothing distinguished the two, so the VERIFIED/RECALLED
split this whole module exists for was never actually being exercised: the
fallback was reachable on turn one, and every real run took it.

`_run_research` now refuses a `findings` call carrying an unsourced fact
(`_unsourced_facts`, the same tolerance `research.verify` already gives a
malformed entry — not a dict, or a dict with no `source`) unless this pass has
already tried at least one `fetch` or `search`. Three things are load-bearing:

- **Refused, not failed.** The refusal is rendered into the very next prompt
  under its own heading, framed as the HARNESS speaking rather than folded
  into `_qa_block` — that heading says "FROM THE USER" and this isn't one —
  and it costs one turn out of `MAX_RESEARCH_STEPS` (4), the same budget every
  other loop in this stage already spends against.
- **Exempt on the LAST turn.** The prompt already tells the agent a `fetch` or
  `search` now would be thrown away, so refusing there would demand an
  attempt nothing downstream could use — the same one-call-earlier reasoning
  `_clock_reason`'s warning already follows. An unsourced guess on the final
  turn is accepted exactly as before.
- **A search that comes back empty still counts as an attempt.** The gate
  checks whether `fetch` or `search` was ever CALLED this pass, not whether
  either found anything — an object with genuinely nothing published about it
  should reach an honest RECALLED guess in two turns, not be bounced forever
  chasing a page that does not exist.

`tests/test_research.py` drives the real `stage_requested_research` end to
end: an unsourced guess on turn one is refused and the same object's fact
comes back genuinely VERIFIED once the agent actually fetches a page, and the
identical unsourced guess on the run's last turn is accepted rather than
refused into a dead loop.


## A vague word was searched for, three times — 2026-10-10

A wall-mounted TV-remote holder. The planner did the right thing and asked
research for the article's size: "typical TV remote control dimensions length
width height mm". The harness searched it and read the top results — the
Cambridge, Merriam-Webster and Free Dictionary definitions of *typical*, and a
YouTube channel called TypicalGamer. The researcher then sent the identical
query twice more and got the same pages, skipped, and the planner invented a
remote of 44 x 168 x 14 mm — smaller than the one the user described — so that
it would fit the holder the spec had sized.

Three harness fixes, none of them a prompt:

- `research.clean_query` drops words that change nothing about which page
  states a size and that an engine reads as the subject (`QUERY_NOISE`:
  typical, average, common, usual, normal, generic, approximate…). "standard"
  is deliberately kept — "standard SD card" names a standard. `search` sends
  every query through it.
- `research.reference_source` drops dictionary and video hosts from search
  results (`REFERENCE_HOSTS`). They are not ranked low like `WEAK_HOSTS`, they
  are removed: a dictionary defines the word and a video page has no text, so
  the quote check could never accept a dimension from either, and reading one
  spends a fetch and a turn.
- `_run_research` refuses a `search` whose cleaned words match one already run
  this pass. The same words return the same pages; the researcher is told so
  under THE HARNESS DID NOT ACCEPT YOUR LAST ANSWER and keeps the turn for
  different words, a fetch, or an answer.

`test_research` covers all three, including the real loop, and each fails with
its fix removed.

**And the engine was answering the first word.** Probing the endpoints the
same evening: both DuckDuckGo endpoints now answer this client with a bot
challenge ("Unfortunately, bots use DuckDuckGo too"), Mojeek with a JavaScript
challenge, and Bing — where every search had therefore been landing — serves a
scripted client results for the FIRST WORD of the query only, whatever the
phrasing or market parameters: "AA battery diameter length" returned American
Airlines and Alcoholics Anonymous, "standard AA battery…" a newspaper called the
Standard. That, more than the vague word, is why the remote run read
dictionaries. `WIKIPEDIA_SEARCH` — Wikipedia's own search API, keyless and
meant for programs — is now tried before Bing (`_wikipedia_hits`, through the
same `_read` guards, dropping titles that name a work such as a film or an
album). It is on target for exactly what a design is built around: "AA
battery", "SD card", "Raspberry Pi". A challenge is never worked around; a page
that lists no results is skipped.

**A question is not a query.** The after-run the same day, with the above in
place, asked "What are the diameter and length of a standard AA battery in
millimeters?" — searched verbatim, that returned Wikipedia's article on
*Diameter* and a maths explainer. `clean_query` now turns a question into
keywords with its subject first: the words after "of/for/on a|an|the" (or
"is/are a|an|the") lead, interrogatives and articles and units are dropped,
and "how big/long/wide…" becomes the measurement it asks for — "standard AA
battery diameter length", "Raspberry Pi 5 size". A query already written as
keywords is left as it was.

## A holder is researched by what it holds, and a last look becomes an answer — 2026-10-10

The same remote-holder run, earlier in it: the brief-triggered pass. Three
things went wrong before the planner ever asked, and each is general:

- **"TV" was read as a product name.** `_MODEL_TOKEN_RE` takes any run of
  capitals as a designator, so the harness's first search was "TV dimensions
  mm" — three TV screen-size charts. Acronyms that name a KIND of thing (TV,
  USB, AA, SD, LED, PLA…) are now in `_NOT_A_NAME`.
- **The holder was searched, not what it holds.** `_object_phrase` stops at
  "for", so the only class it could name was "wall-mounted holder". A holder,
  case, stand or rack is sized by its article, and a search for the holder
  finds holders. `Targets.article` (`_article_phrase`) reads "for a Y", "that
  holds/keeps/stores/fits Y" after the object phrase — skipping counts, ending
  at a participle ("six AA batteries STANDING upright") — and the pre-search
  now looks for the article before the unfamiliar class (a named product still
  comes first). The researcher's task block says what it is built around. It
  never triggers research on its own: "a mug for coffee" is a mug the tables
  describe. The same regex fix stops "make an sd card holder" being read as
  "n sd card holder".
- **The last turn was spent looking, and everything read was lost.** The
  researcher read eight pages over its four turns, two of them answering "how
  long is a remote control", and sent another search on its last turn despite
  THIS IS YOUR LAST TURN. When the last turn is a `fetch`/`search` and a
  readable page is in hand, that look is not run and the researcher gets ONE
  answer-only turn (`grace`); a look on that turn ends research as before. A
  research call is seconds; a design built round a guessed article costs the
  run. With nothing readable there is no extra turn, since there is nothing to
  quote.

`test_research` drives all three through the real stage; each fails with its
fix removed.


## A case for a device is located by its connectors — 2026-10-10

Every Pi 5 case on record researched the board's outline and guessed its port
openings. The best live run of the day — `[enclosure]` with screws, the frame
right, the cavity sized for a 17 mm board — cut "two long slots, front and
rear" for a board whose USB and Ethernet stack sits on a short end. Nothing in
the research asked where the connectors were; the outline was the only thing
anyone looked up.

`Targets.device` (`_device`) names the device a case, mount, housing, bracket
or dock is built round, when the brief names one — a token with a digit, or a
known device family (Raspberry, Arduino, ESP32, ...). A named device now
triggers research by itself (a lowercase "make a case for a raspberry pi 5"
triggered nothing before: no capitalised name, and "case" is a known object),
the harness runs a second pre-search for the device's connector layout, and the
researcher is asked which EDGE each connector is on — one fact per connector,
its value naming the edge in words, its quote saying so — with millimetres only
where a page states them in words. `_search` now falls back to shops only when
the pass has read nothing readable, so that second search does not pull in
marketplace pages beside the ones already read.
## A device's drawing is a PDF, and research could not read one — 2026-10-10

Every Pi 5 case on record was designed without the board's connector layout.
The figures a case needs — mounting holes 58 x 49 mm at 3.5 in, the USB-C and
both micro-HDMI centres along one long edge at 11.2 / 25.8 / 39.2, the USB and
Ethernet stacks along the short edge at 47 / 29.1 / 10.2 — are on ONE page, the
maker's mechanical drawing, which is a PDF. `fetch` refused every PDF ("not a
text page") and `_search` skipped `.pdf` results, so research read marketplace
pages that give only the outside size, and the plans cut one slot on one face
for a board whose connectors are on two.

- `pdf_text`: standard library only. Each FlateDecode stream is inflated under
  `PDF_STREAM_MAX` / `PDF_TOTAL_MAX` and its text operators are read. On a
  drawing the dimension labels come out in drawing order ("29 3.5 11.2 25.8
  39.2 6"), which is exactly what `verify` needs: a fact about 11.2 quotes the
  line and VERIFIES. A line is kept only if it is dimension labels or mostly
  words (`_pdf_line_readable`), because a subset font with its own encoding
  decodes as PRINTABLE symbol soup — the Pi 5 product brief reads `!"#$ %&` —
  and a document with no words and fewer than eight numbers is refused as
  unreadable rather than shown to a model.
- `fetch` reads `application/pdf`, and an octet-stream whose bytes really are
  `%PDF`; `_search` no longer skips PDF results.
- NOT rendered as a picture, on measurement. A prototype rendered the
  drawing's first page (macOS `sips`) and attached it, which moves the
  researcher's call to `NVIDIA_VISION_MODEL`. Live on 2026-10-10 the configured
  12B vision model read the Pi 5 drawing into 25 facts that all VERIFIED —
  every number really was in the text — with invented meanings
  ("l9_outer_diameter 13.3"): worse than nothing, because VERIFIED outranks
  the tables. The 120B text model, given the same PDF's text alone, labelled
  what it reported correctly (board 85 x 56, verified against the official
  drawing) and its two invented quotes were refused. Asked directly, it
  verified the mounting-hole facts too. Revisit with a stronger vision model.
- `cited_pdfs`: a fetched Wikipedia article lists the PDFs it cites, ranked by
  the pass's focus words. The maker's site often refuses this client
  (raspberrypi.com answers 403) while its document server does not, and an
  article about a device cites that server.

**A quote of bare numbers is a reading, not a verification.** With the above
in place, a live run reported "height = 10.2 mm" as VERIFIED off the Pi 5
drawing — the number really is in its text, so the quote check passed — but
10.2 is where the Ethernet jack sits, and the board with its connectors stands
about 17 tall. The case was specified 11 mm deep. `verify` now grades a fact
whose quote has no words as UNSUPPORTED ("shows the figure is on the page but
not what it measures"); it travels on as the reading it is, below the tables.
So a drawing's text informs, and a datasheet's labelled lines ("Diameter:
14.5 mm") verify. The researcher's drawing section says the same and tells it
to leave out a number whose meaning it would be guessing.

**A word claim needs its words in the quote, too.** The same hole was open
for facts that are not numbers. 20261011_051812 came back with
"usb_ethernet_edge = one short edge" and "gpio_header_edge = the short edge
opposite the HDMI and power ports" both VERIFIED, quoting "6 49" off the
drawing. Those two numbers say nothing about any edge, and the second claim
is false: a Pi 5's header runs along a long edge. A word fact (no `value_mm`,
no profile) is now UNSUPPORTED unless its quote carries at least one of the
fact's content words (`_quote_says`; "edge" and "side" alone do not count,
since every layout claim has one, and "left-hand" says "left"). This matters
more than it looks, because a plan placing a port by a VERIFIED edge is
trusting it over everything else it knows.

**A request starts with the documents the run already read.** Each research
pass used to start with no pages, so the live Pi 5 run read the official
drawing in its first pass and the planner's later request for the connector
positions — on that same page — searched again, found forum posts, and paused
to ask the user. A requested pass now carries in up to `RESEARCH_CARRIED_DOCS`
PDFs earlier passes read (documents only, not ordinary pages; nothing is
fetched again, and merging back does not list them twice).

`researchAgent` has a section on a device's mechanical drawing: how to get it
(fetch a known URL directly — a wrong guess just fails —, the article's cited
PDFs, or search), and to quote each number from the text, reporting only the
numbers whose meaning it can state, one fact per hole pattern and per connector
with the edge in the field name. `test_research` builds a real compressed PDF,
checks the quote verifies, the octet-stream and bomb cases, the soup filter,
the cited list, and that the loop reads a PDF result without attaching a
picture.
## A world fact research could not find is estimated, not asked — 2026-10-10

`run_stage_with_pause` redirects a `pause` that asks for a world fact to
research, on the premise that the user is no more likely to know a published
figure than the model is. But once `MAX_RESEARCH_REQUESTS` was spent, it sent
the very same question to the user "exactly as it always did" — the premise
abandoned at the point it matters most. Two unattended Pi 5 runs on 2026-10-10
sat on "the positions (distance from board edges) of each connector" after
research had verified the board and its holes but not the connectors.

Past the budget, a question `pause_is_researchable` classes as a world fact is
answered by the harness with `ESTIMATE_INSTEAD`: proceed on the best estimate
(research block, then tables, then recall), make the design TOLERANT of it —
openings and clearances a few millimetres generous, one larger opening over
several tight ones where a position is uncertain — and record the estimate in
`assumptions` or a parameter description. The user sees a note naming what was
estimated. Asked a second time (`ctx.estimated`), the question does go to the
user: the stage has twice said it cannot proceed. A question about what the
user wants is never caught (`pause_is_researchable` refuses preference
markers). `test_research` pins the estimate, the generous wording, and the
second-ask fallback.

The classifier also missed single measurements: "What is the thickness
(height) of the Raspberry Pi 5 board?" went to the user on a live run, because
no marker said "thickness". `_WORLD_FACT_MARKERS` now includes "thickness of",
"height of", "length of", "width of", "depth of" and "how thick / tall / long
is / wide / deep / high". A question about what the user wants ("How long
should the case be?", "What height do you want?") is still theirs.

Nor did it know WHERE things are. 20261011_055920 asked the user to "describe the
layout of the Raspberry Pi 5 board: which edges host the USB-C power
connector, the two micro-HDMI ports, ...", which is the content of a published
drawing, and no marker matched. "layout of", "which edge", "which side of
the", "position of the", "positions of", "pinout", "connector layout", "port
layout", "located on", "located at", "coordinates of" and "mounting holes
on/of", "location(s) of" and "short or long edge" now do. The list kept
losing to the next wording, so a second rule sits beside it:
`pause_is_researchable(question, subject)` also treats a question as a fact
when it names the real object this run researched (`ctx.research.subject`,
via `_research_subject`), unless it carries an ask-the-user marker, offers a
choice (" or "), or is about the PART rather than the object
(`_ABOUT_THE_PART`: "intended", "enclosure", "case", "lid" and the like). The
first version missed that last case. 20261011_093121 sent "the intended
external height of the Raspberry Pi 5 enclosure" to research, a design
decision no page states (the same run went on to ask for "the X and Y coordinates of the
four mounting holes on the Raspberry Pi 5 board"). "Where is the" is left out on
purpose, since it is as often about the user's own desk. "Which side should
the hinge be on?" is still the user's question, because "should the" is an
ask-the-user marker.

## A board the knowledge already holds is not researched

A named product is a research subject, and "Raspberry Pi 5" is always one.
20261011_161108 spent over half an hour in research on the board's size and
connector layout, on pages that answered 403 or quoted bare numbers. All of it
is in `design_knowledge.BOARDS` (footprint, holes, connector edges), and the
board's height follows from the connector table. `targets` now drops a subject
`design_knowledge.board_named` recognises. A link the user gives is still
read, and a product the table does not know is still researched. Tests that
used the Pi 5 as their stand-in for any named product now use a Jetson Nano.

**A request about such a board is answered from the tables too.** The first
run after this (20261011_211124) still researched the Pi twice. The lead
rewrote the brief with "Raspberry Pi 5" in capitals, and a merge had left the
filter above unreachable; the test that should have caught that used the
user's lower-case words, which never make a subject, and now uses the lead's.
Then the planner, told by the gate that the Ethernet stands "13.5 above its
1.6 board", asked research for the board's thickness: a search, two
unreadable PDFs, nothing verified. `stage_requested_research` now asks
`design_knowledge.board_answer` first. A question naming a board in `BOARDS`
and asking for something the tables hold (size, thickness, holes, ports and
their edges, connector heights) is answered from them, before any of the
run's research budget is spent. Anything else about that board, such as a
cooler, still goes to research. The Pi row now says its USB-A ports are two
stacked pairs (16 mm above the board), which is what every model B since the
B+ has.

## The article is read from the user's own words first

20261012's SD card holder run searched "each card dimensions mm" and its first
research pass reported ISO 7810 ID-1 credit cards (85.6 x 53.98 mm). The lead
had rewritten "make an sd card holder for 4 full-size sd cards" as "...
compartments to hold each card securely", and `_article_phrase` read the first
article phrase after the object, which was "each card". The brief quotes the
user's own words under the rewrite, and those name the article exactly.
`targets` now reads the article from them first, and "each" and "every" are
counting words. A later direct request found the right 32 x 24 x 2.1 mm, so
the run recovered, but the first pass was a search for the wrong object, and
its "verified" facts were about that object.

## A verified range is a tolerance, and a pocket takes its upper end — 2026-10-12

20261012_093056 verified an AA cell twice over: "14.2 mm diameter, 50 mm"
from a size chart, and "13.7–14.5 mm, 49.5–50.5 mm" from Wikipedia. Both
facts are true. The spec took the typical 14.2 mm and added 0.2 mm, and the
build cut six 14.4 mm pockets. A 14.5 mm cell, which is inside the standard,
does not go into them, and FDM prints a hole undersize besides. Nothing said
which of the two facts a pocket answers to.

`research.render` now follows the VERIFIED list with "RANGES ARE TOLERANCES"
and a line for each verified range. A pocket, slot or sleeve that must take
any real one is sized from the upper end; a peg that must fit into one is
sized from the lower end. `requirementsAgent`'s `article` field says each
size is the largest a real one comes in. The line is added only when a
verified fact states a range, so every other block is unchanged.
`test_research` renders the AA facts and checks for both upper ends, and
checks that the vase block stays silent. Without the call, the range check
fails.

## A quote across a link on the page is still the page — 2026-10-12

The rerun after the range fix (20261012_102504) quoted Wikipedia's AA sentence
word for word. The quote was graded MISQUOTED, so the range never reached the
spec. The page text the harness fetches is markdown, and the sentence reads
"the button [terminal](https://en.wikipedia.org/wiki/Battery_terminal)—and
13.7–14.5 mm … in diameter.[9]". The researcher quoted what a reader sees,
"[terminal]—and". `_normalise` kept the link target, so the quote could never
be found in the page.

`_normalise` now reduces `[text](url)` to `text`, drops reference marks such
as `[9]`, and removes leftover brackets. It does this to both the page and the
quote, so the words and the numbers still have to match. Across the 368 facts
in the logs this session, 77 were graded MISQUOTED. Most of those are invented
sentences the verifier is right to refuse, and 3 cross a bracket. The case
fixed here is the one that mattered: a range a pocket is sized from.
`test_research` verifies the quote with the link and with no brackets, and
still refuses it with a changed number. On the old code, both verifying
checks fail. Against the live page, the exact quote from the run now
verifies.

## A range states its unit once — 2026-10-12

20261012_105938 (five USB drives) quoted "Length: 1.5 to 3 inches" from a page
that says exactly that, for a length of 38.1 mm. It came back UNSUPPORTED:
"the quote does not contain 38.1 mm". `_numbers_mm` reads the unit after each
number, and in a range the unit is written once, after the second. So the 1.5
was read as 1.5 mm or 15 mm only. The shortest drive is the figure a pocket's
depth has to let stand proud, and it was the one thrown away.

`_numbers_mm` also reads each range's first number in the unit written after
its second (`_RANGE_UNIT_RE`). I replayed every logged fact, in both log sets,
through the old and new `_quote_supports`. Exactly two change, both these USB
ranges (38.1 mm and 10.16 mm), and both are true. `test_research` verifies the
quote and still refuses a 45 mm the range does not state. On the old code, the
first check fails.

## A known board's own parts are not researched — 2026-10-12

#259 stopped research on a board `design_knowledge.BOARDS` already holds. A Pi 4
case run (20261012_114328) researched anyway: the lead's rewrite listed "USB,
Ethernet, HDMI, audio/jack, power, GPIO", `_subjects` read "GPIO" as a
product, and the run searched "GPIO dimensions mm". It read a Pi 3 page and an
Arduino page and spent 30 s doing it.

When the brief names a board the table holds, any subject made only of that
board's own parts is now dropped (`_BOARD_PART`: GPIO, USB, HDMI, Ethernet,
RJ45, audio, power, header and so on, including runs such as "Ethernet
GPIO"). A board the table does not hold, such as a Jetson Nano, is still
researched. Replayed over all 142 logged briefs, the change is exactly 21
Raspberry Pi case briefs that each researched "GPIO" or "Ethernet GPIO". Among
them is the verified Pi 5 run (20261012_032709). Every other brief's targets
are unchanged. `test_research` covers the Pi 4 brief, a run of parts, and the
Jetson silence. On the old code, the first two checks fail.


## A quote on a page is provenance, not verification — 2026-10-24 (MAX-32)

`20261013_212729` (iPhone 16 case) read "List of Xbox 360 accessories",
"Computer mouse" and "Dell Inspiron laptops" and marked four button positions
VERIFIED, all at 0.45 mm. Reproduced from that run's `context.json` before
changing anything, the facts are narrower than the headline:

- The three irrelevant pages were **fetched, never quoted**. A Wikipedia
  search for "iPhone 16 case cutout dimensions button camera position mm
  accessory design guidelines" matches the words "accessory", "button" and
  "position", and the harness read the top results. Every VERIFIED fact cited
  Apple's own dimensional drawing. So the pages cost turns and sat in the
  result as "read", and the false status came from somewhere else.
- The four 0.45s are one drawing, one label each (`SIDE BUTTON 0.45`,
  `ACTION BUTTON 0.45`, `(+) VOLUME BUTTON 0.45`, `(-) VOLUME BUTTON 0.45`).
  The quote was on the page, the number was in the quote, the quote named the
  button: every check `verify` had passed. 0.45 is a label's figure (how far a
  button stands proud, most likely), read as four positions. Nothing asked
  whether anyone else said so, and nothing noticed one number under four
  features.

So `verify` still answers its own question, whether the quote is on a page the
harness read, and the three failures above are answered by a second step,
`cross_check`, run where an answer is final (`_run_research`'s `_checked`). It
runs on every fact together, so a fact held back for its gaps can still be
confirmed by a later one. `verify` and its 38 callers in the tests are
unchanged; the pipeline is the one production caller of both.

**Relevance (`screen`).** A page is judged as it is fetched, against the NAMED
things the pass is about (`topic_names`: subjects, device and the earlier
research's subject, never a class of object such as "tape dispenser", which a
page may call "tape holders"; a pass about a class screens nothing). "device":
the title, URL or a heading names the whole name or its tail ("Apple iPhone
16" matches "iphone 16", never a bare number); or the body does twice.
"family": the title or a heading names the product line ("iphone"), or the
body does three times. Anything else is dropped: it loses its text, images and
cited PDFs and gets an `error` of `not used — <reason>`, and `Source.dropped`
keeps the reason apart from a page that could not be fetched. `render`
prints "Pages set aside as not about the subject and not used"; `summary.txt`
prints `DROPPED:`. A user's link and the maker's drawing for the named device
are never second-guessed. A page that is only "family" (an iPhone SE page for
an iPhone 16) is kept, but cannot corroborate anything. Dropping a good page
costs more than reading a bad one, so the judgement is generous in what it
keeps.

**Ranking (`source_rank`).** 0 a manufacturer's drawing or datasheet (the maker
host, plus a PDF or a drawing/datasheet/spec path) or the page the user linked;
1 the manufacturer's own page; 2 a reference site (Wikipedia, standards bodies,
spec databases, `.edu`, `.gov`); 3 anything else; 4 a marketplace. The maker is
the host carrying one of the name's own words ("raspberry" in raspberrypi.com),
or `_MAKER_OF` for names that do not carry their maker (nobody types "Apple"
before "iPhone 16"). Each fact records `best_source`, `tier` and `agreed_by`.

**Status (`cross_check`).** VERIFIED means rank 0 states it, or two
independent sites agree. Independent means a different site (`_site`: two
Wikipedia language editions are one source), each about this device and not
only its line. The second source is another fact of the same measure, or a
page the harness itself finds stating the number beside a word of the field
(`_page_states`, "wide" counts for width). Agreement is within the larger of
`AGREE_ABS_MM` (0.2) and `AGREE_REL` (1 %). One other source is `UNVERIFIED`;
independent sources that disagree are `CONFLICTING`, both numbers in the note.
`unverified()` is still "anything not VERIFIED or OBSERVED", so every existing
consumer treats the new statuses as guesses without a change.

**Plausibility.** A number outside 0.01–5000 mm is `REJECTED`; so is a position
beyond the object's own largest overall size (from its own overall-size facts)
and a feature larger than the whole. And the same position under three or more
DIFFERENT features (`REPEAT_SUSPECT`; four mounting holes are one feature, so a
repeated inset is not suspect) is demoted to `UNVERIFIED` with "suspect" in
the note, even off the maker's drawing. That last rule is what catches 0.45 × 4,
since the drawing alone would otherwise stand.

**What the agents are shown.** Each VERIFIED line says who stated it and who
confirmed it; `_RANK` now says what VERIFIED means; CONFLICTING has its own
heading and says do not pick silently; REJECTED and UNVERIFIED sit under the
guess heading with the reason ("only one source states it, … and no second
independent page confirms it"). `_request_outcome` says what a pass produced
without the word VERIFIED when nothing earned it.

**Tests.** `tests/test_research.py`, last section. The sections above it test the
loop's plumbing (turns, budgets, refusals, merging) with one-page fixtures
that name no subject, so `screen` and `cross_check` are switched off for them
and back on for the last section, which also replays the 20261013 run through
the real stage with only the network and the model scripted.

All 25 mutations of the above (a rule disabled, a threshold inverted, the
wiring in `_run_research` removed) fail `tests/test_research.py`; one survived
the first pass, two FACTS from one site counting as two sources, and has a
check now.

**Known gaps.** A later pass's facts do not promote an earlier pass's
UNVERIFIED ones (`_merge_research` appends). A user's link verifies alone, as the
user's own statement of the object; a link to a shop page is therefore trusted
for what it says. Two pages quoting each other (Wikipedia citing a maker) count as
two sources if they are different sites. `_MAKER_OF` is five lines, and a
maker outside it and outside the name is rank 3.


## The lead can adopt a photo research found — 2026-10-27 (MAX-6)

`use_photo {url}` is a cheap lead tool: `research.fetch_reference_photo` reads
the image, `pipeline._lead_use_photo` makes it the session's reference photo.
A research lookup that fetched a photo names its address in the result the lead
reads (`_lead_photo_offer`), which is how the lead knows one exists.

* **The guards are `_read`'s** (`_validate`, the redirect guard, the
  content-type list), not a second copy; `test_research` pins that
  `_validate(url)` is called once. The size cap is `REFERENCE_MAX_BYTES`
  (5 MB, below `MAX_IMAGE_BYTES`, because a model names this URL and every
  stage then sees the picture).
* **Pillow is NOT required here**, unlike `fetch_image`. With it the bytes are
  decoded and re-encoded as a PNG at most `IMAGE_MAX_EDGE` wide; without it the
  magic bytes (png, jpeg, gif, webp) are the proof and the file is kept as it
  is, with the extension of what it is.
* **A refusal writes nothing.** The image goes to a `.part` file and replaces
  the old one only when whole, so a failed adoption cannot damage the photo the
  user attached. The lead gets `REFUSED: <one line>`.
* **It is saved where `/image` saves** (`llm.REFERENCE_PATH`), which means it
  REPLACES the photo `/image` attached; the result says so. The source is
  written beside it as `reference_photo.png.source` and shown in the transcript
  as a `note` event.
* **It is flagged `photo_is_researched`**, not presented as the user's: the
  prompts then call it a picture of the object, evidence and not a preference
  (`_photo_origin`). That is the one departure from "as if the user had added
  it", and it is deliberate: a found photo can be the wrong object. A run keeps
  the flag when it is handed the session's own photo (`_context_from_session`,
  `run_pipeline`), and a `start_design` in the same turn is handed it too (a
  new design used to forget the session's photo).
* **Not verified:** no live model run has chosen a photo or used it.
