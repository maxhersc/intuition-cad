# Athena design notes — budgets-and-measurement

Moved verbatim out of the root `CLAUDE.md`, which is loaded into every session. Read only the section you are touching; `CLAUDE.md` has the index.

Sections in this file:
- The loop has to close, or none of the design work below runs
- The vision model was never benchmarked, and it cost half a run
- The run stops itself — every other budget in this system counts steps
- Lessons across runs — the record was read by people, and only by people
- Nothing could be compared across runs, which is why the model question never closed
- The benchmark had no held-out set, and everything had been tuned against it
- A check that can be deleted with the suite still green is not a check
- A short answer that took minutes: hedging the single-shot agents — 20261007_232546


## The loop has to close, or none of the design work below runs

**Measured across all 57 logged runs: `analysisAgent` was reached ONCE, the
materials stage never, and no run has ever written a `summary.txt`.** Of the 17
pipeline runs that reached `geometryAgent`, **17 died inside it.** The design
gate runs (it is before the build) and the build runs — and then almost
everything below this line does not.

**That was measured on `meta/llama-3.3-70b-instruct`, and the default has now
changed — on the evidence this file said it would take, which is a real run and
not the bench table.** `model_bench.py` only ever made the cause measurable; the
four runs logged after it landed measure **60–1000 s per agent call**, a 9-step
build taking 36 minutes and a 10-step build 61, every one abandoned by the user
before the inspector. What settled it was `ledger.py`, which is the only thing
here that can compare two configurations at all:

| configuration | runs | reached | completed | working time |
|---|---|---|---|---|
| `nvidia/nemotron-3-super-120b-a12b` +no_think | 2 | materials (materials–finished) | **1** | 11m (9m–13m) |
| `meta/llama-3.3-70b-instruct` no_think=off | 5 | geometry (plan–geometry) | 0 | 60m (35m–89m) |

**Do not read this as the loop being closed.** It is two runs against five, on a
free tier this file measures at a **24x** latency spread on identical work an
hour apart, and `MIN_RUNS_PER_CONFIG` is 2 — the smallest number that can mean
"again", not a number that makes a median trustworthy. One run reaching
`finished` is the first in the project's history and is one run. What it does
settle is the direction, which had been unmeasurable rather than merely
undecided. Keep adding rows: `python ledger.py`.

Everything below still stands, because it is about where the work sits rather
than about which model runs it. `check_geometry`, the envelope check
against built geometry, the contact sheet, the critique loop, `_build_outcome_block`,
the D1/D4/D5/D6 measurements on what Fusion actually made: all of it sits
downstream of the builder calling `done`, and in practice the run is abandoned
before it gets there.

**"Wall-clock time to finish" has three causes, not one, and two of them are
now fixed.** Cost per call × number of calls; the model sets a floor under the
first, and neither of the other two was the model.

**The prompt was doubling in size as the build went on.**
`_format_step_for_history` appended the **entire** Fusion state after every
step, while `CURRENT FUSION STATE` carried the live one anyway. At step 19 of
`20260728_224517` that was **13 151 of the history's 22 944 characters, 57%**,
spent on nineteen near-identical copies of a block the model was also being
shown, most of them stale. That run went from about a minute per call at step 5
to **twelve minutes at step 19**, and was abandoned there. History now carries
`llm.state_digest()` — a line of body names, volumes and counts, which is what
"what changed" actually needs — and every step's entry is roughly **half** the
size, ~25 000 characters saved over 40 steps. Steps recorded without a
digest, and the `pause` step whose `state_text` is the user's *answer* rather
than a state, still render in full.

**What that fix left behind was one 450-char script preview per step, and
`llm.format_history` now compacts those too.** Measured on the current code, a
geometry builder's prompt is **36 949 characters at step 1 and 73 171 at step
40** — the history is 49.5% of it by the cap. The agentic-retrieval literature
handles this with the same move twice over: AgenticRAG's harness watches its
token budget and, at the threshold, drops every tool message not tied to a
reference the model asked to keep; A-RAG's context tracker answers a re-read
with a notice instead of the content. Both keep what is still being cited and
drop the rest, and here the harness knows exactly which steps those are, so it
is a rule rather than a threshold: **a FAILED step keeps its script source at
any age** — that source is what `_retry_block`, `explain_fusion_error` and the
repeat detection all read, and a rebuild must not re-learn the previous
attempt's dead ends — **the last `HISTORY_FULL_STEPS` (8) keep theirs whatever
their status**, and an older step that *succeeded* keeps its thought, result,
output and digest and loses only the source. What a superseded success has to
carry is that it happened and what it left behind; the digest is that. Worth
**10 136 characters at step 40, 14% of the whole prompt** and 29% of
the history.
That window is set from what reads it, not chosen: `_retry_block` escalates at
`STUCK_AFTER_FAILURES` (3) and `_stall_reason` stops at 5, so 8 is past both.
It is also the elide-the-middle rule `TIMELINE_SHOWN` already follows, for that
one's second reason as well — the reranking literature's "lost in the middle"
result is why ListT5 refuses to bury candidates mid-list, and a 40-step history
buries the recent failures, the exact steps `_retry_block` is trying to get
acted on, under thirty stale scripts.
**The trap here is the call site, not the function.** Reverting `run_builder`
back to the inline join passed every unit check written against
`format_history` — the same miss CLAUDE.md already records for the settled-row
chip at `_settle` and for the script panel. `test_context_economy` drives the
**real** `run_builder` with `call_vision_model` mocked (not
`get_agent_decision`, which is itself under test) and asserts against the
prompt that actually goes out. All 15 mutations of these three mechanisms were
confirmed to fail it, and the three that initially did **not** are recorded in
that module.

**And the loop had no idea when to stop making calls.** 7 of the 18 logged
builds ended on 5+ consecutive failed scripts, one spending 19 steps on a
single fillet, and a rebuild then started a fresh 40-step builder regardless —
a worst case of 240 agent calls for one phase. See **Builder reliability**
below: `_stall_reason` and `MAX_PHASE_BUILDER_STEPS` bound the whole phase
rather than each attempt, and a build that has proved it cannot execute now
stops instead of buying more. (Both figures in that sentence used to be
written out and both went stale at the 2026-08-19 raise; the constants are
pinned against the code by `test_contracts` now, for the reason the section
on prompt sizes gives.)

**The two interlock, and the same run shows both.** The dead tail is what
carried `20260728_224517` out to step 19 at all; the bloat is what made step 19
cost twelve minutes. Each fix makes the other worth more, and neither makes a
50–200 s call fast — so the third cause still stands on its own.

That third one is the model, and it is measurable right now. `python
model_bench.py` times the configured models against the contract every agent
depends on:

| model | median per call |
|---|---|
| `meta/llama-3.3-70b-instruct` (the previous default) | **52–212 s**, sometimes 503 `ResourceExhausted` |
| `nvidia/nemotron-3-super-120b-a12b` | 2.7 s |
| `nvidia/llama-3.3-nemotron-super-49b-v1.5` | 2.2 s |

A run makes tens of sequential calls, so at 50–200 s each an observed cube took
**56 minutes** and still did not reach the inspector. Design quality comes from
iterating, and nothing here iterates. Fixing a rubric is worth far less than
making the loop close.

**Every number above this line came from a bench or a stopwatch, because until
now a real run recorded no cost at all — and the decision is supposed to be
settled by a real run.** `llm.tokens_used()` was one integer for the whole run,
shown only in the TUI footer and never written down, so a finished run's
`summary.txt` could say it took 19 steps and 3 failures and not one second or
one token. "The planner alone is 138–700 s a call" and "the builder made forty
calls" are the same entry in that log. Every result in the sources is reported
the other way round — AgenticRAG's Tables 4 and 5 put tokens-per-query and
tool-calls-per-query *beside* the quality number, which is the only reason it
can say a 2.6× token overhead bought a 5.9× recall gain rather than just that
it was expensive. `llm.usage_scope` / `usage_by_agent` / `format_usage_table`
record calls, tokens and seconds per agent, and `_write_outcome` prints the
table into `summary.txt`. **This settles nothing on its own either** — like
`NVIDIA_NO_THINK` and `NVIDIA_REVIEW_MODEL` before it, it makes the answer
reachable and does not report it. What it removes is the reason the answer has
stayed unreachable.
**And it left one gap, which `ledger.py` closes**: a per-agent table in a
gitignored `summary.txt` records what ONE run cost, names no model anywhere,
and cannot be grouped with any other run — so "settle it with a real run" still
meant reading folders side by side. Every run now also appends one row carrying
its outcome, its cost and the configuration it used, and `python ledger.py`
prints the comparison. That still does not report an answer either; what it
removes is the last reason there was no way to reach one. See **Nothing could
be compared across runs** below.
Three things about it are load-bearing. `get_agent_decision` is the **only**
place a scope is opened, and it wraps the repair pass too, because a repair is
a second model call on the same output and filing it elsewhere would credit a
builder's malformed script to nobody. **Wall clock is measured by the scope,
not by `note_usage`**: the calls that take minutes are the ones that 504, get
retried, and return no `usage` at all, so timing the response would report the
one number that is never the slow one — a raised `PipelineError` still records
its seconds. And an unscoped call (from `llm.py`'s own single-agent loop, or
`model_bench`) is filed under `UNATTRIBUTED` rather than dropped, since a cost
table that silently omits calls understates the run, which is the failure the
whole block exists to prevent.

**Don't swap a model in on the strength of that table alone.** `model_bench.py`
proves the *mechanical* contract — a non-empty `message.content` parsing as one
JSON object with the required keys — and nothing about whether the model
reasons well about form. The two fast entries above are reasoning models; the
49B needs a `/no_think` system turn, and with thinking off its design judgement
is untested here.

**And until now the pipeline could not send that system turn at all, so the
whole route out of the bottleneck ended at a switch that did not exist.**
`message_text` told the user to "send a `/no_think` system turn",
`.env.example` said reasoning models "usually need" one, and `model_bench.py
--no-think` graded them that way — while `call_text_model` sent a single user
message and nothing anywhere could add a system role. So the one documented
path from the measured problem (52–212 s a call on the default, 2.2 s on
`nvidia/llama-3.3-nemotron-super-49b-v1.5`) to a fix was: bench the fast model,
watch it pass, configure it, and have every agent read an empty `content` while
the error message repeats advice you cannot take. `NVIDIA_NO_THINK=1` sends it. It was
off by default when it landed, so nothing changed for a model that did not need
one; it defaults **on** now, because the default model is a reasoning model and
the two are one configuration — setting either alone lands on a combination
nothing has run.
`llm.chat_messages()` is the single place that builds a message list, because
the vision path built its own — a reviewer thinking while the builders do not
is a run whose two halves behave differently for no visible reason — and
`model_bench` now imports `llm.NO_THINK_TURN` rather than spelling the string
again, since a bench measuring a different string grades a call the pipeline
never makes. **When it landed this changed no default and settled nothing about
which model is right**; it only made the answer reachable, which the sections
above say it has to be before a real run can judge. That is what then happened:
the ledger rows at the top of this section are of a configuration that needed
this switch to exist, and the default now includes it.

**The agent's standing instructions go in their own SYSTEM message, ahead of
the user turn, so they can be cached.** Every stage builds one prompt string
that opens with `_instructions(agent)` (the builder: its catalog-spliced
sheet), and that prefix was the bulk of every call — sent as part of one user
message, it differed from the next call's by everything after it, so no
OpenAI-compatible prefix cache or Ollama KV cache could reuse it.
`get_agent_decision` now wraps the call in `llm.static_prefix(...)`, and
`chat_messages` splits a prompt that opens with that prefix into `[NO_THINK
turn] + [system: instructions] + [user: the rest]` — every byte before the user
turn identical across one agent's calls. The split happens at the last moment
so no signature in between changed (tests that fake `call_vision_model` still
read the whole prompt); a prompt not opening with the prefix (the repair pass,
a bench probe) is sent exactly as before; `system=` on `chat_messages` /
`call_text_model` states it explicitly. Nothing run-specific — state, step
counts, the clock — may ever go in the prefix. `test_model_contract` drives the
real `get_agent_decision` twice with different state and requires an identical
system prefix and the state only in the user message.

**First `--design` run, 2026-07-28, `meta/llama-3.3-70b-instruct` (the
configured default for both roles):**

| brief | blocking findings | seconds |
|---|---|---|
| a standard coffee mug | **1 — D2** | 138 |
| a cube 20 mm on each side | 0 | 195 |
| a slim vase for single stems | 0 | 700 |

Two things fall out of three calls, and both matter more than the 2/3 score.

**Latency on a real agent prompt is worse than the stub says.** The table above
this one measures a tiny probe at 52–212 s; the *planner's* prompt — the whole
of `DESIGN_KNOWLEDGE` plus the example — measures **138–700 s**, and 700 s is
one call taking twelve minutes. That is the first time the loop-closing problem
has been measured on a prompt the pipeline actually sends, and it is the
strongest evidence yet that the default has to change.

**The mug brief still came back as a transcription, and `_intent_findings`
still caught it.** That D2 is against the example **as rewritten in this
branch** — so the model copies whatever example it is shown, rewriting it does
not stop that, and the string-equality check is what stops it. This is the
first *live* confirmation that the check is load-bearing rather than a guard
against a pattern that had already passed. Do not remove it on the grounds that
the example got better.

**`python model_bench.py --design` answers the half of that which is pure
text.** "Judge it from a real run" was the right instinct and it has never
happened, so the default has stayed where it is and no logged run has reached
the inspector — the condition was unmeetable in practice. But the planner is
text in, text out: `--design` runs the **real** `designPlannerAgent` prompt on
three briefs from different object families and grades each plan with
`design_checks.check_plan`, the same arithmetic the design gate uses. Zero
blocking findings per plan is the only good score, and the codes say *which*
way a model fails — a D2 means it returned the prompt's own example, a D9 that
it invented proportions. No Fusion, no build, no key beyond the one already
configured. It still says nothing about whether the builder writes working
Fusion code, and nothing about whether a plan that passes every check is one
anyone would want; for those, still run the thing. `test_model_contract` drives
the grader against a clean plan, the example, an off-proportion mug and three
kinds of junk, so the tool itself is checked without spending a call.

**And the tool was capping its own candidates, which is why its verdicts read
worse than the models are.** `probe_design` passed `max_tokens=2000` and the
contract probe `max_tokens=400`, while `llm.py` sets **no cap at all** — so both
measured the bench's budget rather than the model. Run 2026-07-29 on
`nvidia/nemotron-3-super-120b-a12b`: the cube brief finished in 7.9 s and graded
clean, while the mug and the vase came back **"not JSON (JSONDecodeError)"**.
Neither was malformed. That model reasons in **prose inside `content`** before
emitting the object, so the two longer briefs stopped at
`finish_reason='length'` after exactly 2000 completion tokens, mid-word
(`"...handle_depth"`), and the parser was handed half an answer. Uncapped, all
three briefs return `finish_reason='stop'` and parse — the mug at **4451**
completion tokens, so 2000 was never going to be enough. The one tool whose
whole purpose is to settle the model decision was therefore **condemning the
fastest candidate on a limit the pipeline does not impose** — and "the bench
says it fails the contract" is
exactly the evidence that would keep the default where it is. Both verdicts now
read `finish_reason` and report `TRUNCATED` separately from a parse failure,
because those two demand opposite responses: one is a budget, the other is a
model. The distinction is tested in both directions — unparseable output from a
model that ran to `finish_reason='stop'` is still a real failure and must not be
excused as truncation.

**Do not read this table's `sec` column as a property of the model.** The same
three briefs on the same model, two runs an hour apart, measured 17.3 / 7.9 /
10.6 s and then 105.2 / 39.4 / 261.7 s — a **24x** spread on the vase with
nothing changed but the queue. That is the free tier behaving as the top of this
file already warns it does, and it means the bench can prove the *contract*
(does the model answer in one parseable JSON object) but cannot rank candidates
by speed from a single run. Any latency claim taken from it needs repeats, and
the failure mode to avoid is the one above in miniature: reading one bad draw as
a fact about the model.

The trap that motivated the tool: a reasoning model returns `content=None` and
puts its answer in `reasoning_content`, so **every agent reads an empty
response** and the run dies looking like an outage. `llm.message_text()` now
names that cause instead of saying "empty response", and
`tests/test_model_contract.py` pins the bench to the *pipeline's own* parser —
it was briefly stricter, and failed a usable 2.2 s model over a "Here is the
JSON:" preamble that `_loads_lenient` strips without complaint.


## The vision model was never benchmarked, and it cost half a run

Every model fix in this file is about `NVIDIA_MODEL` and `NVIDIA_CODE_MODEL`.
`NVIDIA_VISION_MODEL` was never touched, and `model_bench.py` never probed it —
a grep for `vision` in that file returned **nothing**. So the one model default
with no measurement behind it was also the one nobody could measure.

**Run `20260813_233134` is what made that concrete.** It is the furthest any
logged run has reached — past the build, through `analysisAgent` and
`critiqueAgent`, both of which this file elsewhere records as reached once in
58 runs — and its per-agent table says where the time went:

| agent | calls | seconds | s/call |
|---|---|---|---|
| geometryAgent | 40 | 2032 | 50.8 |
| **analysisAgent** | **1** | **1646.8** | **1646.8** |
| **critiqueAgent** | **1** | **1553.3** | **1553.3** |
| designReviewAgent | 3 | 526.6 | 175.5 |
| designPlannerAgent | 3 | 443.7 | 147.9 |

**27 and 26 minutes for ONE call each**, and both emitted `Vision model
unavailable — reviewing from state only`. That is not a slow model, it is the
signature of a call exhausting the client's whole retry budget before giving
up: `llm.py` then built the client with `max_retries=4, timeout=300.0`, so five
attempts × five minutes is **25 minutes of ceiling** on one failing vision
call, after which `call_vision_model` degrades to the fast text path and the
run continues as though nothing happened. Nearly half that run's 117-minute
wall clock — against a 90-minute budget it then blew — was spent on two calls
that were never going to succeed.

The degradation is correct and stays: a dead vision model must not kill a run.
What was missing is that **the cost of degrading is invisible** — the note says
"unavailable", not "this cost you 27 minutes", and nothing in the bench could
have told you beforehand.

`python model_bench.py --vision` closes that. Four things about it:

- **It attaches an image**, because a text-only probe measures the fast path
  and would report a stalling model as healthy — the exact failure it exists
  to catch. Same content-parts shape `call_vision_model` sends.
- **It prefers a REAL render** already on disk (the four-view review sheet
  first, then the ISO render) over a synthesized one, because a vision model's
  latency scales with payload size and a 5 KB stand-in flatters every
  candidate. When it must synthesize, it **says so in the same line as the
  timing**, so the number is not over-trusted.
- **One sample, never `--samples`.** A failing vision call is 25 minutes;
  repeating it turns characterising one bad candidate into most of an hour.
  That is the cost the flag exists to stop the user paying.
- **The same JSON contract as the text probe.** A review's output goes through
  `parse_agent_output` exactly like a builder's, so a vision model that
  answers in prose fails a run and must fail here.

### It has now been run, and the default changed

**2026-08-14, `python model_bench.py --vision --candidates`, a real 473 KB
four-view review sheet attached, one sample each:**

| model | ok | seconds |
|---|---|---|
| `nvidia/nemotron-nano-12b-v2-vl` | yes | **3.8** |
| `nvidia/llama-3.1-nemotron-nano-vl-8b-v1` | yes | 4.6 |
| `meta/llama-3.2-11b-vision-instruct` | yes | 5.4 |
| `google/gemma-4-31b-it` | NO | 1512.3 (timeout) |
| **`meta/llama-3.2-90b-vision-instruct`** (the old default) | **NO** | **1513.3 (timeout)** |
| `microsoft/phi-3-vision-128k-instruct` | NO | 0.5 (404) |
| `google/gemma-3-12b-it` | NO | 0.5 (404) |
| `nvidia/cosmos-reason2-8b` | NO | 2.0 (404) |

**1513.3 s is the same failure `20260813_233134` paid 1646.8 and 1553.3 s for,
reproduced on demand.** That settles the diagnosis above: it is not the free
tier's 24x queue spread, it is that model exhausting `max_retries=4,
timeout=300.0` and never answering. `gemma-4-31b-it` doing the identical thing
is the confirmation — a queue event does not pick the same two models twice.

The default is now `nvidia/nemotron-nano-12b-v2-vl`, in `llm.py`, `.env.example`
and the README. **A 400x change in the cost of a review**, and the first time
this project has changed a model default on a measurement of the role that
model actually performs.

Three things to keep in mind before reading too much into it. This measures the
**mechanical** contract — a non-empty `content` parsing as one JSON object with
the required keys — and says nothing about whether a 12B model *reviews a
render well*; that is the same caveat this file already attaches to the text
bench, and it matters more here, because the whole point of the vision path is
judgement about form. There are two working alternates a few hundred
milliseconds behind it, which is the useful part of the table: somewhere to go
without re-running anything. And **three of the eight returned 404** — listed
in the catalogue, not enabled for this account — which is the failure mode this
file already records twice, arriving again, and the reason the rule below still
stands unchanged.

`VISION_CANDIDATES` is no longer a list of guesses: every name in it was read
back out of `client.models.list()` on a real account, which is the condition
the first version of the list said it was waiting for. Being LISTED is still
not being usable — the three 404s were all listed — so `_listed()` reporting
`NOT LISTED` remains the tolerance and the probe remains what decides.
**Nothing here picks a winner for anyone else**; this project has been burned
twice by swapping in a catalogue name without a way to verify it (a retired
model, an account-not-enabled model), and the rule stands: run the bench on the
account that will use it.


## The run stops itself — every other budget in this system counts steps

**`MAX_PHASE_BUILDER_STEPS` is 90, the builder loop caps at 60, and
`MAX_DESIGN_REVISIONS`, `MAX_REVIEW_ITERATIONS`, `MAX_ACTION_BOUNCES` and
`MAX_RESEARCH_STEPS` all count rounds. Not one of them counts a second**, and
the section above this one is entirely about seconds being what ends these
runs. `llm.format_usage_table` even sorts its rows by them and says why in its
own docstring — *"the record is full of builds abandoned by the user, not
builds that ran out of tokens"* — and then nothing anywhere reads a number back
and decides to stop.

The consequence is worse than a long run. `_write_outcome` fires on
`PipelineCancelled`, on an exception and on success, and **a terminal closed in
frustration is none of the three** — so the runs this file most wants to learn
from are precisely the ones that left no `summary.txt` at all. The most
expensive runs in the record are the ones with no record.

`budget.py` is prime-agent's autonomous limits (`maxTurns`, `maxTokens`,
`timeoutMs`) with its epistemics attached: *reaching a limit does not imply
task success*. That is the distinction `_stall_reason` already draws between
`"cap"` and `"stalled"`, and it is why a spent budget is a **third** outcome
word rather than either of those — `summary.txt` says `ended: budget (...)` and
states outright that the run was stopped, not judged.

Five things are load-bearing, and every one of them fails
`tests/test_budget.py` when reverted (all 15 mutations were confirmed):

- **The check is BEFORE the call, never after.** This is the whole design. A
  call here is a measured 60–1000 s and the planner's own prompt has been
  measured at 138–700, so a ceiling tested after the call returns overshoots by
  up to twelve minutes — spent on the slowest call of the run, which is exactly
  the stretch the user gives up in. It lives in `get_agent_decision` because
  that is the one funnel every agent call in `pipeline.py` passes through, and
  it already opens `llm.usage_scope`, so the meter and the ceiling read the
  same numbers.
- **Time blocked on the user is not spent.** `Spend.paused()` wraps
  `ask_user`, the only place a run waits on a person. A user taking four
  minutes over a clarifying question is engaged, not absent, and charging them
  for thinking would stop a live run mid-answer — the false-positive direction
  this codebase treats as the failure that matters most.
- **Only the ceiling with evidence behind it is on by default.** Wall clock
  defaults to 90 minutes because the record measures 36, 61 and 89, all
  abandoned; **tokens and calls default to unbounded**, because no logged run
  has ever ended for want of either. This is the same objection CLAUDE.md
  already records against `STALL_NO_PROGRESS_SCRIPTS` — a threshold nobody has
  measured stops good runs on a hypothesis. Both are implemented and enforced
  the moment anyone sets them.
- **`BudgetExhausted` subclasses `PipelineCancelled`**, so the two handlers
  that re-raise rather than degrade — *"a stop request is not a vision
  failure"*, *"a stop request is not a research failure"* — treat it correctly
  without being touched. As a plain `Exception`, `stage_research` would
  **swallow it** and the run would carry on spending. `run_pipeline` catches
  the subclass first so the log can still tell the clock from the user.
- **The meter is disarmed in a `finally`.** A leftover clock meters the next
  chat message, and at a 90-minute default an idle session eventually refuses
  to answer at all. Closing that also moved `run_pipeline`'s setup inside the
  `try`, which fixes the last case that wrote no `summary.txt`: a run dying in
  `refresh_state()` or `start_in_clean_document`.

`AI_CAD_MAX_RUN_SECONDS=0` removes the ceiling; `AI_CAD_MAX_RUN_TOKENS` and
`AI_CAD_MAX_RUN_CALLS` add the other two.

### Two pairs of model calls now overlap, because they never needed each other

A run used to make every model call one after another, and two of those pairs
do not depend on each other. Both now run at the same time.

- **Research beside requirements.** This happens only when the brief's ONLY
  trigger is an object the knowledge has no entry for. A link, a named product
  or a direct question still researches first and in line: those facts are
  what the spec is written from, and a linked page can supply the reference
  photo requirements is shown. `_join_research` takes the result before the
  plan, so the plan and every later stage see the verified facts. Requirements
  does not see them, and did not need to, since it fills sizes from the family
  tables either way.
- **Materials planning beside the geometry review.** `build_and_review` asks
  for the materials plan on a worker as soon as a geometry build ends. The
  prompt is composed on the main thread from a fresh state read, so the worker
  never touches the bridge. `stage_materials_planning` uses the answer only
  when the prompt it would send is byte-identical. A rebuild changes the state,
  so a stale answer is discarded and asked again. That costs one extra call,
  and only on a run that rebuilt.

What makes it safe:

- The usage scope and the static prefix are thread-local in `llm`, and the
  usage table is locked, so each worker call is metered to its own agent.
- The budget check still runs before every call. A worker's events and log
  entries are buffered and replayed on the main thread when its result is
  taken.
- `ask_user` is serialised by a lock and flushes the worker's buffered events
  first.
- `_Background.result()` re-raises what the worker raised, so a
  `PipelineCancelled` or `BudgetExhausted` stops the run exactly as it would in
  line. While it waits it still polls `/stop`.
- A run that ends with a worker unused abandons it, so nothing it buffered is
  shown.

`test_pipeline_flow` drives the real `_run_stages` and `build_and_review`
with fakes that each block on an Event the other sets. Reverting either half
of the parallelism fails the overlap check. Swallowing the stop in the
prefetch fails the propagation check.

### And the two kinds of budget still did not know about each other

Everything above counts SECONDS and everything in **Builder reliability** counts
STEPS, and nothing reconciled the two. Put the constants side by side and they
do not fit:

| | |
|---|---|
| geometry | `MAX_PHASE_BUILDER_STEPS` 90 steps |
| + up to `MAX_ACTION_BOUNCES` replans, each a fresh phase | 90 steps each |
| + materials | 90 steps |
| against | `DEFAULT_RUN_SECONDS` 5400 s |

At the geometryAgent rate the record measures — 40 calls in 2032 s in
`20260813_233134`, **50.8 s a call** — the geometry phase ALONE commits
90 × 50.8 = **4572 s, 85% of the entire run budget**, leaving about fourteen
minutes for research, requirements, planning, the design gate, both reviewers
and the whole materials phase. A single-pass run commits 180 builder steps
against a clock that affords roughly 100.

**`run_actions` changes that arithmetic more than any threshold could, and it
is the third answer this section did not have.** The paragraph below says the
fix is not another raise and that what is wrong is the ORDER of spending; a
budget spent per SCRIPT while the clock is spent per CALL admits a third
move — the same work for fewer calls. Same 90-step cap, same 50.8 s a call:

| actions per call | calls | minutes | share of the run budget |
|---|---|---|---|
| 1 (before) | 90 | 76 | **85%** |
| 2 | 45 | 38 | 42% |
| 3 | 30 | 25 | 28% |
| 5 (`MAX_ACTIONS_PER_TURN`) | 18 | 15 | **17%** |

Read it with the same caution the section below sets. **It buys nothing for a
prose plan**, whose steps are `run_script` and go one at a time exactly as
before, so the 85% row is still what an unmarked plan commits — and every plan
in the logged record before `20260813_233134` was unmarked. What it does is
make the reserve, the step cap and the clock stop contradicting each other for
a plan that IS marked, which is the same condition the recipe trim waits on and
the same one mandatory markers wait on. Nothing here has been measured on a
real run; the table is the two constants and the record's own pace, and a run
that fails four actions out of five in a batch spends five steps and one call
like any other.

So the wall clock always fires first, and — this is the part that matters — it
fires **inside `run_builder`**. `_check_budget` raises `BudgetExhausted` before
the next agent call wherever the run happens to be, and where it happens to be
is the builder, because the builder is where the calls are. The run dies
mid-build with a part sitting in Fusion that **nothing has judged**:
`stage_analysis` and `stage_critique` are downstream of the builder returning,
so a builder that never returns is a run that never reviews. That is this
file's own opening fact — *"analysisAgent was reached ONCE and the materials
stage never"* — seen from the budget's end rather than from the model's.

**The fix is not another raise.** Raising the clock spends more of the user's
evening on the same shape of run; raising the step cap is what was already
tried in 2026-08-19, and this arithmetic is why that raise bought less than it
looked like. What is wrong is the ORDER of spending: the builder is allowed to
spend the reviewers' minutes, and the reviewers are the only participants that
judge whether the design is any good.

`REVIEW_RESERVE_CALLS` is the reserve, and six things are load-bearing:

- **Counted in CALLS, converted with the run's OWN observed
  seconds-per-call**, never stored as seconds. Not a refinement — the only form
  that can work here. This file measures the free tier at a **24x** latency
  spread on identical work an hour apart, so a reserve fixed in seconds is
  wrong by that factor in one direction or the other: too small to cover a
  review on a slow evening, most of the build budget on a fast one. A run that
  reads its own pace is right on both.
- **The pace is the average across every agent, deliberately.** The reviewers
  have usually not run at the moment it is needed — the first build precedes
  the first review by construction — so their own rate is the one number
  reliably missing. The average is dominated by builder calls, which are the
  slowest in a run now that the vision default measures 3.8 s, so it errs
  LARGE. That is the correct direction: over-reserving costs a few builder
  steps on a part the review loop can still ask to be rebuilt, under-reserving
  costs the whole review.
- **Two, and one of them is not what it looks like.** `build_and_review` runs
  `stage_analysis` first and unconditionally, so ONE call is what gets the part
  judged; the loop then breaks before `stage_critique`, because a critique
  steers a rebuild and there is no clock to rebuild in. The second call is
  headroom for the two things that must not be cut off after the verdict is in
  — putting it to the user, and writing it down. A reserve of one would pay for
  the review and then die rendering it, which is the run-with-no-record this
  whole section exists to stop.
- **`"clock"` is a fourth `BuildOutcome` word, not a kind of stall.** This
  build was working; reading it as going in circles tells the user their design
  is impossible when it merely ran late, and reading it as a cap says the plan
  was too long. Its own event kind and its own TUI row for the same reason —
  `build_stalled` renders as *"stopped — going in circles"*, which is precisely
  what this build was not doing.
- **The warning fires one call EARLIER than the stop**, and that is what makes
  it exist at all. `_clock_reason` is tested before the prompt is composed, so
  a warning sharing its exact condition would only ever be built on steps that
  never happen — the vacuity this file keeps recording, and here it would have
  been total rather than partial. `_idle_block`'s `- 1` is the same device.
  What it asks for is a LANDING rather than a different approach: finish what
  is in hand or call `done` naming what is unbuilt, since the summary is what
  reaches the reviewer.
- **Three ways of not knowing, and all three mean "hold nothing back".** An
  unbounded wall clock, no budget armed, no measured pace. Reading any of them
  as "no time left" would stop every build on its first step, which is the
  false-positive direction this module is most careful about.

The trap, the same one this file records for the settled-row chip at `_settle`
and `format_history` at `run_builder`: **every unit check against
`_clock_reason` passes with the call site deleted from `run_builder`.** The
last section of `tests/test_budget.py` drives the real builder loop and asserts
on how the build ENDED. Six mutations were confirmed to fail it.


## Lessons across runs — the record was read by people, and only by people

**Nothing in this system has ever survived a run.** Every improvement made off
`self_correction_logs/` was made by a person reading it: `explain_fusion_error`'s
three cases, `_FUSION_PROPERTIES`, `_double_conversions`,
`_list_for_object_collection`, the never-true bottom-face guard, the
`createByReal` sink check. That works, and it runs at the speed of someone
having time to read. Meanwhile **74 of 217 logged Fusion failures are the same
error**, and run N+1 begins knowing exactly as little as run N did — the fifth
build to reach for `face.normal` reaches for it as confidently as the first.
`_retry_block` catches the within-run repeat; nothing catches the across-run one.

`lessons.py` is prime-agent's **continual harness** — durable state that
outlives one session, refined in small evidence-backed steps — with its
mechanism replaced, and the replacement is the point. prime-agent's `/refine`
asks a model to read the trajectory and propose the edits, gated by a second
model. This codebase has watched that arrangement fail three times in the same
shape: the design gate approving 12 of 12 plans on the model that wrote them, a
researcher answering from memory and citing a URL for it, 9 of 12
`design_intent` blocks transcribed from the example. **A model asked "what did
we learn?" will answer whether or not anything was learned**, and a false
lesson is a confident instruction to every future build with no review stage
downstream.

So it is `research.py`'s discipline one tier up: **there the harness fetches
the page and checks the quote against it; here the harness does the reading and
there is no claim to check, because no model is asked.** A lesson is a count
over what the harness itself recorded — Fusion's own error strings and
`check_script`'s own objections — and the evidence is the run ids, carried into
the block.

Six things are load-bearing, and all 22 mutations of them fail
`tests/test_lessons.py`:

- **The bar is two DISTINCT runs, counted per run and never per step.** One
  logged run met `param name is not valid` 31 times and another sent an
  identical `pointOnEdge(0.5)` four times; a step count would promote a single
  bad afternoon into a standing instruction.
- **The signature under-merges on purpose.** Digits collapse (so `3 :` and
  `7 : param name is not valid` are one lesson) and absolute paths are dropped
  (they name a machine), but quoted identifiers are **kept** — `has no
  attribute 'deleteMe'` and `has no attribute 'ShadedWithEdgesVisualStyle'` are
  different mistakes with different answers. Over-merging teaches the wrong
  fix; under-merging just fails to reach the bar.
- **The status test is a WHITELIST**, not a list of statuses to skip. An
  exclusion list mines every status nobody thought to exclude, so a status
  added later starts being read as a failure by a module nobody edited.
- **It teaches what the harness already knows, earlier.** The content is
  `explain_fusion_error` — the same push-knowledge `_retry_block` delivers
  today, except today it arrives *after* the mistake has cost a step.
  CLAUDE.md's argument for push over pull is that the answer is already on disk
  when the error arrives; it is also on disk before it, and two prior runs is
  the reason to believe this build will hit it.
- **Bounded hard, in entries and in characters.** 4 lessons, 1800 characters.
  This sits next to a prompt whose growth is one of the two measured causes of
  runs failing to finish, and a block that grew with the log directory would
  spend that win back. Scoped per agent, the rule `_build_outcome_block`
  already follows.
- **An enhancement, never a dependency.** `self_correction_logs/` is
  gitignored, so **a fresh checkout has no logs and that is the ordinary case**.
  A missing directory, a corrupt `response.json`, an older log layout: each
  ends as a lesson not learned and a prompt unchanged.

Two traps worth knowing, both found by mutation rather than by reasoning. The
first version of the "successful steps teach nothing" section used success
steps with **no error field**, so it passed with the status check deleted
outright — it was asserting that a step with no error yields no lesson, which
is a different and much weaker claim. And the ordering check gave every lesson
the **same count**, which makes `sorted(key=-count)` a no-op that any order
satisfies; it passed with the sort reversed. Both are the vacuity this file
keeps recording, and neither was visible without breaking the code on purpose.

`AI_CAD_LESSONS=0` turns it off.


## Nothing could be compared across runs, which is why the model question never closed

**`_write_outcome` records how ONE run ended. Nothing recorded how RUNS end**,
and its own docstring says why that was right as far as it went: *"Nothing
reads this but a person; it is deliberately plain text for that reason."* So
the record of 58 runs is 58 folders of prose that no tool can group, sort or
difference — and the section above on the loop closing is a list of numbers
counted out of them **by hand**.

That is the whole reason the oldest open decision in this file has stayed open.
This file says the model default has to be settled **by a real run** and not by
`model_bench`; `usage_scope` and `format_usage_table` then made a real run
record what it cost. Both are true and they still do not meet: comparing two
configurations means opening two `summary.txt` files and holding them in your
head, and no run records which models it was even using. **Nothing here has
ever been able to answer "did that change help?"** — not for want of a
measurement, but for want of anywhere the measurements could meet.

`ledger.py` is Meta-Harness's `evolution_summary.jsonl` (Lee et al., 2026) with
its mechanism replaced, the same swap `lessons.py` makes on prime-agent's
`/refine`: **the harness does the reading and no model is asked anything.** One
JSONL row per run — `reached`, `ended`, steps/scripts/failures, seconds,
tokens, calls, and the models and switches THAT run used — appended from inside
`_write_outcome`, which is already the funnel every exit passes through.
`python ledger.py` groups the rows by configuration and prints the comparison.
See `META_HARNESS.md` for the full mapping, **including why the outer search
loop that paper is named after is deliberately NOT built here**: its own
onboarding screens out a domain with no measurable success metric, and by that
test this system does not qualify until runs start finishing.

Six things are load-bearing, and all 24 mutations of them fail
`tests/test_ledger.py`:

- **The configuration is stamped at RECORD time, never at read time.** A reader
  filling a blank config from `llm.MODEL` would relabel every historical row
  with today's setting, and the table would then report that the change made no
  difference — the one conclusion it is structurally incapable of reaching.
  Every unit check written against `ledger.row()` passes with that mutation in,
  because rows built that way already carry the current config; the check that
  catches it writes a row naming a *different* model.
- **A configuration with one run is printed and never ranked.**
  `MIN_RUNS_PER_CONFIG` is 2, `lessons.MIN_RUNS`' number and reasoning — the
  smallest number that can mean "again" — and the evidence is already in this
  file: the same three briefs on the same model, two runs an hour apart,
  measured a **24x** spread with nothing changed but the queue. A table that
  ranks two configurations on one run each ranks the queue. The spread travels
  with the median for the same reason, and an equal-sized test fixture passes
  with the floor deleted, so the fixture is deliberately lopsided.
- **The score is how far the run got**, an ordinal over `STAGES`, because
  nothing completes and a pass/fail column would read 0/58 forever and could
  not tell an improvement from a regression. The median is **`median_low`**: a
  stage index is an ordinal, so the average of two stages is not a stage, and
  an even run count printed `?` in the reached column. Found by rendering the
  table, not by reasoning about it — the lesson the GD&T logo and the settled
  row chip both taught.
- **`ended` is carried verbatim and never collapsed to success/failure**, since
  `budget.py` is explicit that a spent budget is a third outcome word: reaching
  a limit is not a verdict. Folding it into "failed" files every stopped run as
  a bad design.
- **A label names what differs BETWEEN rows, not what a config contains.**
  `describe()` states a configuration completely and is right for one row and
  wrong for a table: `NVIDIA_VISION_MODEL` differs from the base model on every
  configuration *by construction*, so describing each row in full printed the
  same 38-character constant on every line, and `code=`/`review=` then repeated
  the model twice more — the columns the table exists for were pushed off the
  edge. Also found by rendering it. A field the display cannot render still
  splits the group, because `config_key` is the whole dict.
- **Best-effort, and an enhancement rather than a dependency.** A missing file,
  a corrupt line or a row from an older schema each cost one row. **JSONL for
  exactly that reason**: a half-written append costs its own line where a
  truncated array costs every row ever recorded. It is written *after*
  `summary.txt` so a failure in one cannot take the other, and an unwritable
  ledger must not raise out of a run that was already ending badly — both are
  tested.

The trap worth knowing: **every unit check in that module passes with the
`ledger.record(...)` call deleted from `_write_outcome`** — the same miss this
file records for the settled-row chip at `_settle` and `format_history` at
`run_builder`. The last section of `test_ledger.py` drives the real
`_write_outcome` down all four exit paths and asserts on the file it leaves
behind, including that build attempts are summed across *every* attempt rather
than read off the latest.

**The row also carries ADOPTION now, and nothing could answer that before.**
Both savings this system has — the recipe/topic trim and `run_actions` —
arrive only with marked plans, and this file asks for "a second marked run" in
several places while having no column to read one from. Four integers:
`marked` and `plan_steps` are the planner's half (how much of the plan named
an action), `actions` and `batches` the builder's (catalog actions executed,
and turns that ran more than one). `python ledger.py --rows` prints them; a
prose run reads `0/8  0  0` and a marked one `9/9  17  4`.

Three things about it are load-bearing:

- **They are OUTCOME, never configuration**, and `config_key` is the whole
  config dict — so one of them filed there would put a marked run and a prose
  run of the SAME models in different groups, halve the evidence on both sides
  and defeat the comparison. That mutation was MISSED by a fixture that set
  the fields on a finished `Row`, because the config is stamped inside
  `row()`; the check builds both rows through the real constructor now.
- **They are absent from the grouped table on purpose.** That table compares
  configurations, and how much of a plan carried markers is a property of the
  run rather than of the models it used — a column there would average two
  different questions together.
- **A batch counts as ONE turn, counted on its first element.** Every element
  of a batch carries the same `batch_size`, so counting `> 1` counts scripts
  instead of turns and reports a three-action batch as three. That mutation
  fails the suite, as does dropping the counting from `_record_outcome` and
  dropping the wiring from `_write_outcome`.

The planner's half is read off the plan the run ENDED with, which is a stated
limit rather than an oversight: a run that replanned records the last plan's
markers, not each attempt's. A per-plan column is not something a table across
runs could group, and the question these exist to answer — is the planner
marking at all — is answered either way.

`AI_CAD_LEDGER=0` turns it off.

### The numbers this file states about itself are pinned now

Two of them were wrong. This section opened by giving the phase cap as 60 and
the builder loop as 40 while the code held **90** and **60** — both
stale since the 2026-08-19 raise, which this file records **elsewhere in the
same breath**. So one section argued its arithmetic from 60 steps and another
tabulated 90, and which figure a reader took depended on where they opened it.
The prompt sizes were pinned after going stale the same way; the constants
were pinned by nothing.

`test_contracts` derives the list rather than holding one: every ALL-CAPS name
this file writes in backticks that resolves to a NUMBER on one of the eight
modules is checked against every figure stated for it — **21 claims across 16
constants** today. A constant added later is covered the day it is first
mentioned here, which is the property the hand-written lists in this suite
kept failing to have.

**A LEADING UNDERSCORE IS STILL A CONSTANT**, and for a long time it was not
scanned: the pattern required the name to start with `A-Z`, so every private
constant this file quotes a figure for was silently unpinned — the staleness
this section exists to stop, hiding in the scanner rather than in the prose.
Widening it found no drift, which is the good outcome and not a reason it was
safe to leave: the figures in these two sentences were themselves stale by
seven claims and four constants when it was widened, and nothing had noticed.

Only two claim shapes are matched, `` `NAME` is 5 `` and `` `NAME` (5) ``, and
that narrowness is deliberate: this file is full of derived arithmetic
(*"90 × 50.8 = 4572"*), and a scan for any number near a name would report a
correct calculation as a stale constant. Both directions are mutations that
fail — the original drift put back, and the code moving while the prose does
not.

Historical figures are left alone and should be. *"ran the full 40-step cap"*
describes a run that happened under a 40-step cap and is still true; what was
wrong was the present tense. The check cannot tell those apart — it caught
this section's own QUOTATION of the stale sentence, which is why the wrong
figures are described here rather than quoted with the name in backticks.
Read that as the tolerance it is: a claim written in the pinned shape is
asserted to be current, so a historical one has to be written some other way.


## The benchmark had no held-out set, and everything had been tuned against it

`model_bench.py --design` is the one scored benchmark in this repo, and
**everything about it has been tuned against its three briefs**. This file
records that the mug brief came back as a verbatim transcription of
`EXAMPLE_PLAN`, that the example was then rewritten, and that `_intent_findings`
exists because of what those briefs returned. That is legitimate work on a
search set, and it is also exactly how a search set stops measuring anything: a
clean score on it now says the tuning landed, which is a different claim from
the planner having improved.

Meta-Harness's answer is validation-only search plus one explicit finalisation,
and its own suite asserts the discipline mechanically rather than trusting it.
`--design --final` is that, **additively** — the three existing briefs stay the
search set and an ordinary `--design` run is unchanged, while `--final` also
grades three held-out briefs nothing has been tuned against. They are chosen
from `FAMILIES` entries the search set does not reach, so they exercise
different check paths: a pen cup (a vessel with a wall range and no handle), a
coaster (stands without being a vessel at all) and an enclosure (the one family
whose interior height the table deliberately does not pin).

Two traps, both the vacuity this file keeps recording. Asserting on
`DESIGN_BRIEFS` passes with the held-out set wired into the default path, so
the check drives the real `run_design_bench` with `probe_design` replaced and
asserts on the briefs that actually reached it. And asserting that
`probe_design`'s parameter defaults to `None` says nothing about what `None`
resolves to — it passed with the default rewritten to `DESIGN_BRIEFS +
HELD_OUT_BRIEFS`, because the fake reimplemented the resolution. The real
`probe_design` is now driven against a client that refuses every call, purely
to see which briefs it walks.


## A check that can be deleted with the suite still green is not a check

CLAUDE.md records the same discovery on nearly every page: something written,
reviewed and shipped whose test passed **with the mechanism deleted**. The
settled-row chip at `_settle`. `format_history` at `run_builder`.
`_drop_settled` and `_gate_history_block` at `stage_design_gate`. The
stiffener exception in `_member_findings`, silent because those names carry no
member noun. `ledger.record` in `_write_outcome`. The abdication branch in
`_signature_findings`. Every one was found by breaking the code on purpose,
and **every one was found by hand, one at a time, by whoever happened to
think of it.**

`tests/vacuity_sweep.py` is that, mechanically. It makes each check in turn
return nothing at all, runs the test modules, and reports the ones where
nothing goes red. It is **not** part of `run_tests.py` and the name keeps it
out of that glob: it runs the suite once per check, which is minutes rather
than seconds, and it is a tool for the moment you ADD a check rather than a
regression gate.

    python tests/vacuity_sweep.py              # design_checks' findings
    python tests/vacuity_sweep.py --blocks     # pipeline's prompt blocks
    python tests/vacuity_sweep.py --preflight  # check_script's objections
    python tests/vacuity_sweep.py --predicates # bool rules, BOTH directions
    python tests/vacuity_sweep.py --all

**IT REWRITES SOURCE FILES, SO NOTHING ELSE MAY RUN WHILE IT DOES.** That is
not a caution, it is a measured failure: a full suite run started alongside a
sweep reported `test_budget` and `test_lessons` red on one pass and
`test_preflight` on the next, with the tree clean and every one of them green
on its own. A **different** module each time, which is exactly why it reads as
flakiness rather than as a race — and the other direction is worse, because a
suite that goes GREEN against a mutated file says a check is fine at the
moment the sweep has switched it off. `.vacuity-sweep-running` is an exclusive
lock: a second sweep refuses, `run_tests.py` refuses with **exit 2** (the
machine is busy, not the code is wrong — the D0 split it already makes for a
missing dependency), and the release is in a `finally` for the reason the byte
restore is.

The trap, and it was live: the first version of that check asserted the lock
name, the exclusive create and the exit code **by reading the source**, and
every one passed with `_take_lock()`'s CALL SITE disabled — the miss this file
records for the settled-row chip at `_settle`. Both programs are run for real
now, with the lock held, and have to refuse. The suite run it spawns asks for
`installer` rather than `contracts` deliberately: if the gate ever stopped
firing, asking for its own module would have it re-enter itself without end,
and the cheapest module in the suite makes that failure a passing 21-assertion
run instead.

Four things are load-bearing:

- **It rewrites a source file, so the restore is in a `finally` and then
  VERIFIED.** A sweep that dies half way and leaves `design_checks.py`
  neutered is far worse than the vacuity it went looking for; if the bytes do
  not come back it says so in capitals and exits 2.
- **The neutral value has to match what the function returns**, or the sweep
  measures a `TypeError` rather than the absence of a finding — every module
  would go red and every check would look covered. `*_findings` returns `[]`;
  `_*_block` returns `""`, whose empty case is already supported ("silent when
  there is nothing to say").
- **A mutation that breaks the IMPORT is reported separately, never as
  caught.** That failure makes every module go red, which reads exactly like a
  well-covered check.
- **`-B`**, because two edits of the same length within one second leave
  CPython serving the first one's `.pyc` — the trap this file already records
  for mutation-testing `design_checks`.
- **A boolean rule is swept BOTH WAYS, because one value proves half of it.** A
  predicate neutered to `False` that nothing notices might still be well
  covered in the other direction, and this codebase has broken these both ways
  — `_shares_a_word` was too narrow (`fluted` and `flutes` are the same word
  and neither is a prefix of the other), the `_SIGNATURE_STOP` list too short.
  So the neutral value may be a tuple, and for a `-> bool` it has to be.

### What the first run found

**`design_checks.py`: all 32 findings caught.** 31 by `test_design_checks`,
and `_action_findings` by `test_actions` — which is why the sweep runs every
module rather than the obvious one.

**`pipeline.py`: 18 of 20 prompt blocks caught, and the two misses were real.**

- **`_critique_block` — the review loop's whole payload.** `critiqueAgent`'s
  proposals reaching the builder they are written FOR was never asserted, so
  the entire analyse → critique → rebuild loop could have been decorative and
  the suite would not have said so. This file already spends a section on
  `_approved_plan_block`, because the critic was writing instructions blind to
  the plan; nothing checked that its instructions arrived either.
- **`_qa_block` — the user's own answers.** A clarifying question is the one
  thing this system asks a person for, and an answer reaching no later prompt
  is worse than not asking: the run proceeds as though they had said nothing,
  having made them stop and type.

Both are now driven through their real call sites — the critique through a
real `run_builder` rebuild (and a first build asserted NOT to carry the "FIX
EXACTLY THESE" heading, which a presence check alone would let through), the
Q&A through a real `run_stage_with_pause` round that pauses, is answered, and
must carry both the question and the answer into the next prompt.

**`llm.py`: 10 of 11 `check_script` objections caught, and the miss had NEVER
BEEN EXECUTED.** `_literal_in_typed_slot` — the check for a bare number in a
slot the API itself calls a radius, which is the silent 10x error this file
calls the most expensive bug in the system, arriving by a route
`_double_conversions` and `_raw_dimension_values` do not cover — needs a typed
API table to decide anything at all. Its section tore down the synthetic table
the section above it builds, on the line before it started, and then skipped
itself whenever the GENERATED `fusion_api_surface.json` was absent. That file
is gitignored and made per machine, so it is absent on every fresh clone and
in CI: the positive cases never ran, and had they run, the "says nothing"
cases would have passed vacuously against a checker that cannot speak at all.
The fixture already carried both slots the cases need — a `radius: float` and
a `distance: ValueInput` — so it is simply kept until the section is done, and
the skip is gone, because a branch no test can fail on is worse than no
branch. The module's assertion floor moved 161 → 169 on a machine with no
table; the old 161 is exactly what let eight checks disappear without anything
noticing.

The third and fourth targets are selected by SIGNATURE rather than by a list
of names — private and returning `list[str]`, private and returning `bool` —
so a check added later is swept the day it lands, which is the only version of
this that stays true.

**The `bool` sweep came back clean, and it is worth recording as a result**:
all five rules in `design_checks` — `_shares_a_word`, `_meant_to_stand`,
`_negated`, `_applied`, `_hollowed` — are noticed in BOTH directions.

**It listed `_dims_pinned` when it was written, and that entry is the sweep's
own limitation caught in the act.** Selecting by signature is what makes a rule
added later swept the day it lands — and it is also what makes a rule that
CHANGES its signature leave without a word. `_dims_pinned` returns the REASON
the size is the user's call rather than a bare `bool` (see **The spec is not
the user** above), so it is no longer `-> bool` and no longer swept; `_negated`
arrived in the same change and took its place in the count, which is what made
the swap invisible. Nothing was actually lost — that function's five branches
are driven explicitly in `test_design_checks`, and `test_design_gate` drives
the call site — but the sweep cannot say so, and a sweep whose membership can
change silently must not be read as a census. Check the printed list, not the
number. So are the
same-shaped rules in `research.py` (`_name_like`,
`_capitals_mean_something`, `_quote_supports`) and `revise.py` (`_literal`),
driven the same way. Sixteen mutations, sixteen caught.


## A short answer that took minutes: hedging the single-shot agents — 20261007_232546

"make an sd card holder" finished in 1,267 s of working time, and the two
`designReviewAgent` calls were 565 s of it (283 s each, 45%) for a verdict of a
few hundred tokens. The per-agent table the run prints has the rest:

    designReviewAgent      2 calls   565 s   283 s/call
    materialsAgent        14 calls   264 s    19 s/call   (see builder-reliability.md)
    designPlannerAgent     3 calls   197 s    66 s/call
    analysisAgent          3 calls    42 s    14 s/call
    geometryAgent          5 calls    25 s     5 s/call

**It was not the prompt and not `design_checks.py`.** The arithmetic
(`check_plan`, `check_geometry`) takes 0.2-1.3 ms and returned no findings in
either review. The reviewer reads about 18,000 tokens (8k instructions, 7.5k
action catalog), and replayed against the same model while the run was still
going it answered in **5.2 s**. Twelve more replays, one every 20 s, were
3.2-9.6 s. So the 176 s and 390 s were a request waiting, not a model working,
and shrinking the prompt would have bought almost nothing.

**Why not a shorter timeout.** The client waits 300 s per attempt
(`AI_CAD_MODEL_TIMEOUT`), so a dead request costs five minutes before the
retry even starts. But `llm.py` records planner calls at 138-700 s, and the
reviewer's own p90 across every logged run is 276 s: a flat 90 s cutoff would
kill the slow call that was going to succeed together with the dead one.

**What was built: `llm.call_hedged`.** After `HEDGE_AFTER_SECONDS[agent]` of
silence (45 s for the reviewer, the analysis and the critique; 30 s for the
material choice) an identical second request is sent, and whichever SUCCEEDS
first is returned. Nothing is cut off. Rules that are tested:

- Only agents whose answer is short are hedged. A builder or the planner writes
  for minutes legitimately, and a hedge there is double the cost for nothing.
- A request that FAILS before the threshold raises at once; the retry layer
  (`call_with_gateway_retry`) decides what a failure is worth. After a hedge,
  one request failing does not end the call while the other runs, and both
  failing raises the first request's error.
- The local provider is never hedged: a second request to one Ollama process is
  double the load, not an escape from a queue.
- The loser cannot be cancelled (a thread cannot be killed), so its result is
  discarded and its tokens are not in the cost table. The worker pool went from
  4 to 8 slots so a few abandoned requests do not starve the next real call.
- The user is told: "NVIDIA has not answered designReviewAgent in 45 s — asking
  again, and taking whichever answers first". `AI_CAD_HEDGE_AFTER` sets one
  threshold for all of them, or `off`.

**Not verified.** No stall could be reproduced when this was written (the 13
replays above were all healthy), so it is not known whether a second request
escapes a stall or lands behind the same queue. If the gateway's delay is
global rather than per-request, the hedge adds load and saves nothing. The
test is the next run's reviewer times: a run with a `has not answered` notice
should show the call finishing near the threshold plus a healthy call, not at
300 s. Remove the hedge if it does not.
