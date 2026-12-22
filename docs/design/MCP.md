# Athena as an MCP server: everything but the UI, in one easy install

> **2026-12-09:** The MCP server is now the whole product (2026-12-08, `MCP_ONLY.md`), and the UI this note leaves out was removed.

Status (2026-11-25): **partly built.** The owner asked for it ready for a
research swarm and left the open questions to me, so I built what a swarm needs
first and deferred the rest. See `SWARM.md` for how to use it.

Built: §9 steps 1 and 2 (the research tools and `brief` / `score`), the
`session` argument so several agents can share one server (a slice of step 3),
per-worker workspaces so several servers can run at once (new, not in the
original plan: two servers used to share the kernel's settings, renders, logs
and ledger), and the launcher's `serve` / `doctor` / `install` / `swarm`
(step 12, without the in-app page, the standalone build or the `.mcpb`).

Decided without asking (the answers to §8): the research tools sit behind
`--dev`; Claude Code is the agent and the `claude -p` provider is not built;
`install` is macOS-first and writes Claude Code or Claude Desktop config
itself, printing it for any other client; the closed-source standalone build is
deferred.

Not built (the whole of §3 outside the research tools): save / open / list
designs, export, undo and history, hand edits, library and components,
research primitives, git, project rules and notes, resources and prompts. None
of these is needed to run briefs and score them; all are listed in §9.

## 0. What it is for (the owner's words, 2026-11-25)

Two uses, and the first decides the order of everything below:

1. **Research on the app.** Claude Code runs Athena end to end by itself, with
   no GUI, so it can try a brief, read what went wrong, change the app and try
   again, and so improve it.
2. **No API key to test.** The MCP needs none: the model is the client's, and
   Claude Code runs on the owner's Claude login. There is precedent in the
   repo: `baseline_run.py` already drives `claude -p` headless on the login
   (it strips `ANTHROPIC_API_KEY` from the child's environment so nothing
   bills the API by accident), and `benchmark/scorer.py`, `benchmark/sheets/`
   and `ledger.py` already score and compare runs.

So "everything but the UI" is the wrong target on its own. The target is: **a
Claude Code session can run the whole loop of using Athena and judging it.**
Using it is §3's product tools; judging it is §3's research tools, which are
new and are the first thing built.

## 1. What is wrong with today's server

`athena_mcp.py` (FRONTIER.md §6.3, MAX-46) is the one agent's toolset on stdio:
64 tools (`state`, `measure`, `part`, `accept`, `script`, `check`, `rewind`,
`done`, one typed tool per catalog action, plus `begin` and `render`). That is
the **build loop** and nothing around it. A client using it gets a kernel and a
guarded way to model, and none of the following, all of which the app has:

| App feature | Where it lives | In the MCP today |
|---|---|---|
| Save / open a design (`.athena`), several designs | `design_store.py`, bridge `save_design` / `open_design` | no: one throwaway session id per process, nothing is kept |
| Export STEP / STL / 3MF | `exports.py`, bridge `export` | no |
| Undo, edit history, accept / reject an edit | `edit_record.py`, bridge `edit_history` / `edit_decision`, lead `undo` | `rewind` only |
| Hand edits: a parameter, one slot, move, rotate (no model) | `hand_edit.py`, bridge `hand_edit` | no |
| Parts library: browse, add, previews | `parts_library.py`, `library_page.py`, `library_add.py`, bridge `library*` | `part` (lookup) only |
| Components (a part a project reuses) | `components.py`, `workspace_tools.py`, bridge `workspace` | no |
| Research: fetch a page, verify a fact by quote | `web_facts.py` | no |
| Git / GitHub: status, history, commit, branch, push, PR | `git_repo.py`, `github_api.py`, `git_bridge.py` | no |
| Project rules (`ATHENA.md`) and remembered answers | `project_rules.py` | no |
| Doc / notes in the project | `workspace_tools.py` | no |
| Athena's own agents (lead, pipeline, tree, delegate) | `pipeline.py`, `agent_tree.py`, `delegate.py` | no |
| The design rules (the gate) run on demand | `design_checks.py` | only inside `done` / `check` |

The app's other commands (`hello`, `input`, `answer`, `stop`, `pause`,
`resume`, `set`, `backend`, `component_mesh`, `library_mesh`, `library_item`
thumbnails) are the chat and its rendering, i.e. UI. Those stay out.

## 2. Principles

1. **No second copy.** Every new tool calls the function the bridge or the lead
   already calls (`design_store.save`, `exports.export`, `hand_edit.serve`,
   `git_bridge`...). A feature added to the app reaches the MCP by one line in a
   table, as the catalog actions already do. §6 adds a test that enforces it.
2. **The client's model is the model.** The server has no API key and calls no
   model. A feature that needs one is either rebuilt as primitives the client's
   model drives (research, library add) or sits behind an explicit opt-in (§5.4).
3. **The harness holds the line for every client**, exactly as it does for the
   one agent: guarded actions, `done` refused while an acceptance item fails,
   edits recorded so they can be undone.
4. **Outward actions ask.** Push, pull request and anything that leaves the
   machine need `confirm: true` in the call and carry MCP's `destructiveHint` /
   `openWorldHint`, so a client can prompt. A first call without it returns what
   *would* be sent and does nothing.
5. **The UI is out.** Board, drawing, face picking in the viewport, pins,
   shortcuts, settings, providers, thumbnails, sidebar.

## 3. The tool surface

About 25 new tools on top of today's 64, grouped by what a person would call
the feature. Names are proposals.

**Designs** (`design_store`, the kernel's four open designs)
- `designs`: list the designs this server knows (open and on disk in the
  project), with size, part count, last change.
- `design_open {path | id}`, `design_save {path?}`, `design_new {name}`,
  `design_close`. Every other tool takes an optional `design` id; with none it
  means the current one. This replaces "one session per process".
- `undo`, `history` (the edit records: what each added, removed, changed,
  size and volume before / after), `edit_decision {id, accept|reject|revert}`.

**Export** (`exports`)
- `export {format: step|stl|3mf, path?}`: writes the file, returns its path,
  size and the body count. Refused, in words, when the kernel holds another
  design's part (the app's own refusal).

**Hand edits, no model** (`hand_edit`)
- `parameters` (list), `set_parameter`, `set_slot {entry, name, value}`,
  `move_body`, `rotate_body`. Each is recorded, undoable, diffable.

**Parts and components** (`parts_library`, `components`)
- `library {query?, category?}`: browse, sizes of one kind folded into one row,
  every number with its sources. `part` stays the exact lookup.
- `library_add_fact` / `library_save`: see §5.3.
- `components`, `component_publish {id, ...}`: publish the current part for the
  project to reuse; `place_part` already takes `component:<id>`. Dimension
  sources are checked as in the app and an unchecked one is kept, marked.

**Research** (`research`): §5.3.

**Git and GitHub** (`git_repo`, `git_bridge`, `github_api`)
- `git {op: status|history|commit|branch|switch|diff_design}`; commits are
  made as the app makes them (an accepted change commits by itself, marked
  `Athena-Auto: yes`, never pushed).
- `git_push`, `git_pull_request`: `confirm: true` required (principle 4).

**Project** (`project_rules`, `workspace_tools`)
- `project {folder}`: points the server at a project folder; reads `ATHENA.md`
  and `ATHENA-answers.md`, so the same rules bind a client agent as bind the
  app's. Lines asking to silence a check are dropped, as in the app.
- `note {path, text}`: markdown notes inside the project only, history kept.

**Checks and measurement** (already built, not yet callable alone)
- `design_checks`: run the gate on the current design and return the findings,
  so a client can see what `done` would refuse without trying it. `measure` is
  already a tool.

**Research on Athena itself** (new, built first; the tools the owner asked for)
- `run_brief {brief | name, new_design?}`: runs one of the held briefs
  (`benchmark/sheets/`, `TREE_BRIEFS.md`, `BASELINE_BRIEFS.md`) or a free
  request as one run and returns its summary, the ledger row, and where its
  log folder is. A client that is itself Claude Code is the model.
- `score {design?, sheet}`: the real `benchmark/scorer.py` on the current part:
  every item of the sheet, passed or failed with the measured number.
- `runs {n?, filter?}` and `run {id}`: the ledger (`ledger.read`, `compare`)
  and one run's log folder: `summary.txt`, the script transcript, each gate
  finding, each failed step with its error, token and wall-clock use.
- `lessons`, `script_shapes`, `edit_stream`: what `lessons.mine`,
  `guarded_script.py` and `edit_stream.py` already summarise (failures by
  signature, script shapes used three or more times that deserve a catalog
  action, accepted and rejected edits by action id).
- `test_suite {filter?}`: `tests/run_tests.py`, in the background, with the
  verdict, the per-module assertion counts and the output of any failure.
  Slow and sleep-sensitive (CLAUDE.md), so it returns a job id and `job {id}`
  reads it.
- `demo`: the scripted pipeline, no model and no CAD, so a change to the event
  stream can be checked without a run.
- `compare {a, b}`: two ledger groups side by side (`ledger.compare`), so
  "did my change help" is one call.
These read the repo's own files and logs and write nothing but the log folder a
run always writes. They are for a developer; the app's users never need them,
so they sit behind `athena-mcp serve --dev` (§7) and are off in a normal
install.

**Resources and prompts** (MCP's other two primitives, which the server does
not use at all today)
- Resources: `athena://design/<id>/state`, `/recipe`, `/mesh`,
  `athena://library/<category>/<id>`, `athena://project/rules`. A client can
  read these without spending a tool call.
- Prompts: `design_a_part` (the one agent's system prompt, now served instead
  of only baked into `instructions`), `review_this_part`.

## 4. The run model has to change

Today one server holds one open run: `begin` opens it, an accepted `done`
closes it, a disconnect closes it as "not done". That is right for a build and
wrong for "open the design, export it, commit it". Proposal:

- A **run** is only opened by a tool that changes the part (a catalog action,
  `script`, `rewind`, a hand edit). Reads and exports open none.
- The session id becomes the design id (stable across calls and restarts,
  kept in the project's `.athena` file), not `mcp-<random>`.
- Every change is saved at the end of the call, as the app saves at the end of
  every turn, so a client that disconnects loses nothing.

This is the biggest behaviour change. §7 does it first and alone.

## 5. The parts that are not simple

### 5.1 Parity cannot be left to memory
A new feature in the app will be forgotten here. §6's test lists every bridge
command and classifies it `mcp` or `ui` with a reason; an unclassified command
fails the suite. Same idea as `test_contracts` for prompts.

### 5.2 `llm.py` imports `anthropic`, `openai` and `rich` at load
The MCP needs none of them and no key, but importing `llm` pulls all three in,
so an install has to carry them. Cheapest: ship them (they are small). Cleaner:
lazy-import them in `llm.py`. Proposal: ship them for now, lazy-import later.

### 5.3 Research and "add a part" use a model today
`web_facts.py` extracts facts with a model call, then **verifies each by a quote
found in the fetched page**. `library_add` then has a model *pick* verified
facts by index; the harness writes the entry, so the model never writes a
number. For a client:
- `fetch_page {url}`: guarded fetch (the existing address checks and redirect
  guard), returns text with numbered passages.
- `verify_fact {url, claim, quote}`: VERIFIED only if the quote is in the page.
- `library_save {name, category, facts: [{value, unit, url, quote}]}`: the
  harness verifies every fact, applies the two-sources-of-two-publishers rule
  for `verified`, validates the entry, saves it in the user's own library.
This keeps the project's rule (no dimension from memory) and needs no model on
our side. It is a rewrite of the front half of `library_add`, not a pass-through.

### 5.4 Athena's own agents, without an API key
With this server Claude Code **is** the agent: it calls the same typed tools
and the harness gates it exactly as it gates the app's one agent. That is
condition B from any client and costs no API key. It is not the app's lead
agent or its ten-agent pipeline, which are prompts and loops of their own.

If research also needs the app's *own* runtime (the lead's decisions, the
stages, the reviewers) run for real, there is a second route: a provider
whose text call is `claude -p` (one-shot, no tools, which is all the
pipeline's text agents use), selected the way `AI_CAD_PROVIDER=nvidia` is. It
would run on the login with no key. Costs: each model call becomes a process
start, a run makes dozens to hundreds of them, and the subscription's usage
limit is the ceiling (an Opus sub-session already burned it once; use
Sonnet or Haiku). Vision calls and the one agent's native tool calling do not
go through it. **Not in this proposal's build order** unless you want it (Q2).

### 5.5 Face picks
The app lets the user click faces; `face_edit.py` turns that into recipe
edits. A client has no viewport, but `kernel/athena_kernel/pick.py` selectors
(by geometry, adjacency, creating operation) already stand in for a click and
every catalog tool takes them. So face edits come through the catalog, and
`face_edit` is not exposed separately. Said here so it is a decision, not a gap.

## 6. Tests

- `test_athena_mcp`: the tool list is the union of `one_agent.tools()` and the
  new table; every tool has a schema, a description and the right annotations.
- **Parity test** (new): every `gui_bridge.Bridge.handle` command is either
  mapped to an MCP tool or listed UI-only with a reason.
- One `test_kernel_athena_mcp_*` per group against the real kernel, driven by a
  stdio client: designs (save, close, reopen, same part), export (the file
  re-imports to the same volume), hand edit (undo restores the size),
  library, components, git (a temp repo), project rules (a line that asks to
  skip checks is dropped).
- Every new guard is mutation-checked, as the project does.
- `athena-mcp doctor` has its own tests with a fake kernel and a fake client
  config folder.

## 7. Install

The bar: someone with an agent installs it in one step and it works on the
first call. Today it needs a checkout, `pip install -r requirements.txt`, a
FreeCAD fork unpacked in the right folder (`kernel_client.find_kernel`), and a
hand-written MCP config entry. Four of those steps are the user's problem.

What an install has to deliver: the Athena code, a Python it runs on, the
kernel, and a config entry in the client. And one constraint from
CAD_BACKEND.md §2b: **Athena stays closed source**, with the kernel in a
separate process as the licence boundary. That rules out "publish the source
to PyPI and `uvx` it" unless you decide otherwise (Q1).

Three ways, which stack rather than compete:

1. **One launcher, `athena-mcp`**, with `install`, `doctor` and `serve`:
   - `athena-mcp install [--client claude-desktop|claude-code|cursor|codex|...]`
     writes the config entry for the client(s) it finds, after showing the diff;
     `--print` just prints the JSON.
   - `athena-mcp doctor` checks the kernel, Python, a write test, a one-body
     round trip and says what to fix in one line each.
   - `athena-mcp serve` is what the client runs (stdio).
2. **Inside `Athena.app`**: the launcher ships in the bundle next to the kernel
   that is already there, and Settings gets a "Connect an agent" page with the
   same install buttons. No Python or FreeCAD for the user to find. This is the
   easiest path for anyone who has the app.
3. **Standalone, no app**: a signed single-file build of the launcher
   (`pyinstaller` or a zipapp) plus `athena-mcp install` fetching the kernel
   into `~/Library/Application Support/Athena/kernel/` (what `find_kernel`
   already looks for). For people who only want the agent side.
4. **Claude Desktop one-click**: a `.mcpb` bundle wrapping (1) or (2).

Recommendation: build the launcher and `doctor` first (it is the same for all),
ship it in the app (2), then the standalone (3), then `.mcpb` (4).

## 8. Questions for you

1. **Dev tools in or out of the shipped server.** I propose they exist but sit
   behind `--dev`, so a normal install never exposes your logs or the test
   runner. Fine?
2. **Run the app's own runtime on the login too** (§5.4, the `claude -p`
   provider)? It lets Claude Code run the lead and the pipeline for real, at
   the price of speed and the usage limit. Or is "Claude Code is the agent"
   enough for research?
3. **Closed source and the install.** The standalone (§7, 3) means distributing
   a built artifact, not source. For your own research use none of that
   matters (you run it from the checkout). OK to defer all of §7 except the
   launcher and `doctor`?
4. **Research and library add without a model** (§5.3): the client's model
   finds the facts, our harness verifies them. Right trade?
5. **Outward actions** (§2.4): `confirm: true` on push and pull request. Others?
6. **The run model change** (§4) alters what `done` means for a client. Fine
   to do it second, right after the research tools?

## 9. Build order (when approved)

Small commits, the suite green after each. Research tools first, because they
are what the owner will use the day they land:

1. Research tools, read-only: `runs`, `run`, `lessons`, `script_shapes`,
   `edit_stream`, `compare`, `demo`, `test_suite` / `job`, behind `--dev`.
2. `run_brief` and `score`: the held briefs through the real harness and the
   real scorer, so one Claude Code session can run a brief, read the score and
   the log, change the code and run it again. This is condition B from
   `claude -p`, and the first live run any of this has had.
3. Run model: design id as session, save at end of every call, lazy runs.
4. Parity test, with every current bridge command classified.
5. Designs and export.
6. Undo, history, edit decisions, hand edits.
7. Parts library, components, `design_checks`.
8. Research primitives and `library_save`.
9. Git and GitHub with `confirm`.
10. Project rules and notes.
11. Resources and prompts.
12. Launcher: `serve`, `serve --dev`, `doctor`, `install`.
13. In-app "Connect an agent" page; standalone build; `.mcpb`.
14. README and FRONTIER.md §6.3 brought up to date.

## 10. Not verified, and will not be until built

- That any real MCP client, with any real model, can complete a design through
  the server (the current one has never had a live run either). Step 2 of §9
  is the first chance to find out, and it may show the tool descriptions need
  rewriting for a client that is not the app's own prompt.
- That `claude -p` accepts this server's stdio config the way it accepts
  `baseline_run.py`'s HTTP one (`--mcp-config`, `--strict-mcp-config`); the
  baseline's `type: http` spelling is itself unconfirmed.
- That the lazy-run model keeps every guard the `begin` / `done` pairing gives.
- Any of the install paths; none exists yet. The Windows and Linux kernels are
  untested.
