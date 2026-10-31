# Vision 1: a tree of agents for big designs

Status: **vision, nothing here is built.** Written 2026-10-31. It says where the
owner wants large designs to go and proposes how to get there. It is not a
decision record, and the open questions at the end are still open.

## The goal

A big request, such as "design a drone", should be broken down into smaller
tasks better than it is today. The owner wants a **tree of agents**: several
leads, one per section of the design, running in parallel and communicating with
each other. Each lead can create sub-agents, which also run in parallel and
communicate.

## What exists today

- **`one_agent.py`** (condition B): one agent with Athena's tools.
- **`delegate.py`** (condition B2): that agent hands bounded jobs to Haiku-class
  workers. It is **one level deep**. Workers cannot talk to each other, cannot
  make sub-agents, and have no `done`, `ask_user`, `rewind`, `script` or `accept`.
  A worker returns a recipe fragment, and the lead's part changes only if the
  lead applies it. There are at most 12 tasks per run.
- **`kernel_pool.py`**: up to `AI_CAD_KERNEL_POOL` kernels (default 3), and
  `fork(design)`, a separate copy of a design.
- **Recipes, `shadow.py`, acceptance lists, `fit` and `place_part`**: a way to
  replay work, try it on a copy, state what must hold, and measure whether parts
  fit.
- **`PARTS_LIBRARY.md` interfaces**: named seats and axes on fasteners only.

**No live run of B2 has been made, and nothing shows that it beats one agent.**
Everything below is unmeasured.

## The main idea: leads share a contract

Parallelism is the easy part. The hard part is that the sections have to fit
together. If the frame lead and the battery lead only exchange free-form
messages, they will drift apart and spend a lot of tokens doing it.

Mechanical engineers solve this with top-down design: every part is built against
one master skeleton. The tree should work the same way, with a **contract** that
every lead reads and builds against. The contract is data the harness can check,
and it holds:

- **Envelopes:** the space each section may occupy.
- **Interfaces:** bolt patterns, seats, axes and positions shared between
  sections, each with one owner.
- **Budgets:** mass, power, cost, and the tokens and time each section may spend.
- **Acceptance items:** what the whole design and each section must satisfy.

Messages still exist, but they are for questions and change requests. A decision
that matters ends up in the contract, so it doesn't stay buried in a conversation.

## How a run would go

1. **The root lead writes the contract**, and decides the sections and which
   interfaces join them.
2. **Section leads start in parallel**, each with its own fork, its slice of the
   contract and its share of the budget.
3. **A lead that is still too big splits again**, using the same rules. A section
   small enough for one agent is simply built.
4. **A lead that needs a different interface requests a change.** The owner of
   that interface decides. Every section that depends on it is told and rechecked.
5. **The harness integrates the sections.** It assembles them and measures
   interference and budgets. A lead saying that its part fits does not count.
6. **Failures go back to the sections involved**, with the measured numbers.

## Rules that keep it from getting out of hand

- **Split only at a real interface.** A section that has no clean boundary with
  its neighbour stays in one agent.
- **Identical sections are one job.** Four drone arms are one arm built once and
  placed four times, not four agents.
- **Depth and budget are capped.** A child's budget comes out of its parent's, so
  the total for a run cannot grow as the tree does.
- **Small requests never see the tree.** A bracket stays one agent.
- **Only the owner changes an interface.** Everyone else requests a change.

## What is missing

| Need | Today | Gap |
|---|---|---|
| Sub-agents that make sub-agents | `delegate` is one level | Recursion, with depth and budget caps |
| Agents talking to each other | Workers report only to the lead | Message routing and a record of who said what |
| Contract | Nothing | A format, an owner per interface, and change requests |
| Sections with real geometry | Recipe fragments | A section as its own design, plus assembling sections |
| Interfaces on anything but fasteners | `place_part` mates on fasteners | Interfaces and mates between designed sections |
| Many kernels | Default of 3 | Memory per kernel is unmeasured, and 3 or more in parallel is untested |
| Seeing the tree | Nothing | A view of who is doing what, and a way to stop or steer one branch |

## Risks

- **Cost.** A tree costs more than one agent. It has to earn that with better
  parts, or with parts one agent cannot finish at all.
- **Unproven base.** The baseline (MAX-38) has not run, and B2 has not been
  measured against B. FRONTIER.md §6.6 already says B2 ships only if it matches
  B's pass rate at lower cost and wall clock. The tree should have to clear a bar
  like that too.
- **No benchmark for it.** All five baseline briefs are single parts or small
  assemblies. Measuring a tree needs at least one large brief, such as a drone,
  with its own acceptance sheet.
- **Coordination can become the work.** If leads spend more on messages than on
  building, the design of the tree is wrong.

## How to find out cheaply

1. **Write the large brief and its acceptance sheet** before anything else, so the
   tree is judged by the same independent scorer as everything else.
2. **Try two leads by hand, without building an orchestrator.** Run a small drone
   (centre plate and one arm) with Claude Code on the owner's login, driving
   `athena_mcp.py`, with a hand-written contract file. Record what the leads
   actually needed to tell each other. That record decides the message and
   contract formats. Not checked yet: whether several `athena_mcp.py` servers can
   run side by side, since each one is single-threaded.
3. **Only then build the smallest harness:** contract, two levels and integration.
4. **Compare it** with one agent and with B2 on the large brief.

## Open questions

1. Does the user talk only to the root lead, or also to a section lead directly?
2. Which model does each level use? A strong model at every lead may be too costly.
3. How does the user see the contract? Could they edit it directly?
4. When an interface change is rejected, what does the requesting lead do?
5. How does this fit with removing the pipeline? `FRONTIER.md` §7 plans to delete
   the stages if B wins. The tree would be a new structure, built from one-agent
   leads, and not the old stages in a new form.
