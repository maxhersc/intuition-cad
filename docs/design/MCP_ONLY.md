# Intuition CAD as an MCP server only

Status: **decided by the owner 2026-12-08** ("MCP-only, local for now, so it
costs users nothing"). This note is commit 0: it is written and pushed before
anything is deleted, and says, module by module, what GOES and what STAYS and
why. The removal follows in section 4's order, one small commit at a time,
each with the touched modules' tests passing. Section 7 is filled in after
the full suite is run on the result.

A hosted, remote server was discussed for later. It is **not** part of this
change: what is kept is the LOCAL stdio server `athena_mcp.py`, which runs on
the person's own machine under their own Claude login (Claude Code starts it;
no API key, no hosted service, no model call made by Intuition CAD itself).

## 1. What there was

Three front ends over one harness:

| front end | what it is | who pays for the model |
|---|---|---|
| the Mac app (`gui/`, `gui_bridge.py`) | SwiftUI, a JSON Lines bridge to Python, its own model loop (`one_agent.turn`) | the person's API key (Claude, or any OpenAI-compatible host) |
| the terminal UI (`tui.py`, `python pipeline.py`) | the same model loop in a terminal | the person's API key |
| the MCP server (`athena_mcp.py`) | the one agent's TOOLS over stdio, for Claude Code or any MCP client | the client's own model, on the person's Claude login |

The first two exist only to run a model loop the person pays for. The third
is the product from now on.

## 2. How each module was sorted

**By imports, not by guessing.** An `ast` pass over every `.py` file in the
checkout (top-level and function-level `import` / `from ... import`, and
`importlib.import_module` with a literal) gave the importers of each module.
The keep set is everything reachable from the roots the task names:
`athena_mcp.py`, `athena_mcp_cli.py`, `agent_tools.py`, `benchmark/arms.py`,
`benchmark/`, `research/`, `kernel/` and `tools/cloud_setup.sh`'s Python. That
pass, followed blindly, keeps nearly everything, because three edges carry
the whole app in with them:

- `athena_mcp.py` imports `pipeline` (it hands the module to `one_agent._Run`
  as `pl`, the re-export of `runtime`, `recipe_runs` and `research_pass`), and
  `pipeline.py` imports `face_edit`, `faces`, `board` and, inside `main`, `tui`;
- `athena_mcp.py` imports `one_agent`, which imports at top level the app's
  model loop and the pieces only that loop offers: `anthropic_client`,
  `tool_backend`, `delegate`, `agent_tree`, `reviewer`;
- `athena_mcp.py` imports `project_rules` and `runtime`, which import
  `mentions` (two file-reading helpers) and `board` / `faces` (the blocks the
  app's turn puts in front of the model).

Each of those edges was read at its call site. Where the MCP server never
reaches the code on the far side of it (the server never calls
`handle_input`, `main`, `one_agent.turn`, a `delegate` or `review` tool of the
app, or `runtime._board_block` with a board, since nothing over MCP sets
`sess.board` or `sess.selected_faces`), the edge is cut and the far side
GOES. Where it does (the re-export `pl`, the rules file, `rewind` and `undo`,
which go through `recipe_runs`, `shadow`, `edit_stream`), it STAYS.

Tests are not roots: a test that only tests a module that goes, goes with it;
a test that tests a kept module THROUGH a removed one (most of
`test_one_agent` drives `_Run` through the scripted model loop) is pointed at
the kept code instead (section 4, commit 5).

## 3. Every module

### GOES

| module | lines | imported by (outside tests) | why it goes |
|---|---:|---|---|
| `gui/` (127 files: Swift sources, tests, resources, `build-app.sh`, `make-dmg.sh`, `make-release.sh`, `test.sh`, `RELEASE.md`, `update.conf`, `version.conf`, `Installer/`, Sparkle in `Package.swift`) | ~40,000 | — | the Mac app |
| `gui_bridge.py` | 1,268 | nothing | the Mac app's Python side |
| `tui.py` | 2,175 | `gui_bridge` (stage names, the demo), `pipeline.main` | the terminal UI; `--demo` is its scripted turn |
| `git_bridge.py` | 531 | `gui_bridge` | the app's Git page |
| `hand_edit.py` | 265 | `gui_bridge` | the app's hand edits (parameter, slot, move, rotate) |
| `library_page.py` | 287 | `gui_bridge` | the app's Library page |
| `library_add.py` | 344 | `gui_bridge` | the app's `/part <name>` and + button (a research pass and a model call on the app's key) |
| `provider_store.py` | 536 | `gui_bridge` | Settings > Models: providers, keys |
| `keepawake.py` | 208 | `gui_bridge`, `tui` | `/awake` |
| `filepicker.py` | 329 | `gui_bridge`, `tui` | `/image` |
| `mentions.py` | 329 | `gui_bridge`, `project_rules` (`_inside`, `_read_text`) | the app's message-box pills; the two file helpers `project_rules` reads move into `project_rules` |
| `board.py` | 589 | `gui_bridge`, `pipeline.handle_input`, `runtime._board_block`, `mentions` | the app's whiteboard; nothing over MCP sets `sess.board` |
| `faces.py` | 155 | `pipeline.handle_input`, `runtime._lead_faces_block` | faces picked in the app; nothing over MCP sets `sess.selected_faces` |
| `face_edit.py` | 703 | `pipeline.handle_input`, `hand_edit` | the app's edit of picked faces (a grammar and one model call) |
| `pipeline.handle_input`, `pipeline.main` | ~100 | `gui_bridge`, `tui` | the app's and terminal's turn; `pipeline.py` itself STAYS as the re-export module (below) |
| `one_agent.turn`, `_loop`, `_context_text`, `image_note`, `ensure_provider`, `enabled` | ~200 | `pipeline.handle_input`; `image_note` by `reviewer` | the app's model loop: the MCP client is the model |
| `anthropic_client.py` | 238 | `llm`, `one_agent`, `tool_backend`, `delegate`, `agent_tree`, `reviewer` | the native SDK behind that loop; nothing kept calls a model |
| `tool_backend.py` | 277 | `one_agent`, `delegate`, `agent_tree` | one tool-use turn on any provider, for that loop |
| `delegate.py` | 653 | `one_agent` (a tool added only by `turn`), `agent_tree`, `reviewer` | condition B2: workers on the app's key |
| `agent_tree.py` | 1,284 | `one_agent` (attached in `_Run`, tools added only by `turn`) | condition T: a tree of model loops on the app's key |
| `reviewer.py` | 396 | `one_agent` (a tool added only by `turn`) | the app's reviewer (a `delegate` worker). The MCP `review` tool and `review_packet.py` STAY |
| `research_pass.py` | 1,461 | `pipeline` (re-export), callers in `library_add` and `face_edit` | the model-driven research pass behind `/part`; `web_facts.py` (the fetch / verify the MCP `search`, `fetch`, `facts` tools use) STAYS |
| `agents/researchAgent.py` | 368 | `agents/__init__`, `research_pass` | that pass's prompt |
| the model client in `llm.py` (`_get_client`, `call_text_model`, `call_anthropic_text`, the OpenAI-compatible `CLOUD` provider's call path) | — | the loop and the research pass above | nothing kept calls a model; what the ledger and the budget read (the usage counters, `MODEL`) is decided in commit 5, and anything still read STAYS |
| `tools/stage_bundle.py`, `tools/make_appcast.py`, `tools/trace_character.py`, `tools/character.png` | 586 | `gui/make-release.sh`; the character is drawn only by the app | the release build and the app's mascot |

The tests that only test these go with them (each commit names them).

### STAYS

| module | why |
|---|---|
| `athena_mcp.py`, `athena_mcp_cli.py`, `mcp_stdio.py`, `workspace.py` | the product: the server, `install` / `doctor`, the protocol, a workspace per server |
| `one_agent.py` (all but the loop above) | the server's tool specs and handlers are `one_agent.tools()` and `one_agent._Run`; `SYSTEM` is the research arms' base prompt; `begin_turn`, `start_stage`, `conclude` open and close an MCP run |
| `agent_tools.py`, `workspace_tools.py`, `components.py` | the ported tools (`search`, `fetch`, `facts`, `photo`, `catalog`, `recipe`, `undo`, `component`, ...) and the project's components |
| `pipeline.py` (the re-export, `_Reexport`) | `athena_mcp` hands it to `_Run` as `pl`; `pipeline.emit = fake` is every test's seam |
| `runtime.py`, `recipe_runs.py` | events, the metered run, sessions, replay, `rewind`, `undo`, the fast path (all reached over MCP) |
| `shadow.py`, `edit_stream.py`, `edit_record.py`, `rewind_edit.py`, `plan_diff.py`, `face_origin.py`, `revise.py`, `session.py` | `recipe_runs` (MCP `rewind`, `undo`); `athena_research`'s `edit_summary` reads the stream |
| `llm.py` (all but the model client) | the CAD bridge, state formatting, preflight, logging |
| `kernel/`, `kernel_client.py`, `kernel_pool.py`, `backend.py`, `paths.py`, `motor_settings.py` | the CAD |
| `acceptance.py`, `design_checks.py`, `guarded_script.py`, `program_recipe.py`, `study.py`, `ranges.py`, `print_settings.py`, `fusion_actions.py` | the one agent's tools |
| `project_files.py`, `assembly_files.py`, `project_contract.py`, `contract.py`, `integrate_checks.py`, `project_check.py`, `bom.py`, `electrical.py`, `project_rules.py`, `review_packet.py`, `render_args.py`, `run_output.py` | the project tools over MCP |
| `parts_library.py`, `parts/`, `web_facts.py`, `benchmark/brief_terms.py`, `agents/design_knowledge.py` | the parts library, research, `part`'s board and connector answers |
| `budget.py`, `ledger.py`, `lessons.py`, `providers.py` (what `ledger` and `llm` still read) | the run's record; `providers.py` loses what only the app used (section 6) |
| `benchmark/arms.py`, `benchmark/dev_tools.py`, `benchmark/`, `baseline_run.py`, `benchmark_launch.py`, `research/` | the research arms and the benchmark (run through `claude -p` and the MCP server) |
| `design_file.py`, `design_store.py`, `exports.py`, `projects.py` | `.athena` design files: KEPT, see "For the owner" |
| `git_repo.py`, `github_api.py` | `agent_tools.git_action`; see "For the owner" |
| `tools/cloud_setup.sh` | the Linux and cloud setup |

## 4. The order of the removal

Each commit deletes, points what is left at what stays, updates the tests
that pinned removed names, and passes the touched modules' tests and
`ruff check . --select F,E9`.

1. **The Mac app**: `gui/`, `gui_bridge.py`, and what only it imported
   (`git_bridge`, `hand_edit`, `library_page`, `library_add`,
   `provider_store`), the release tools, with their tests.
2. **The terminal UI**: `tui.py`, `pipeline.main` and `--demo`,
   `keepawake`, `filepicker`, with their tests.
3. **The app's turn**: `pipeline.handle_input`, `face_edit`, `faces`,
   `board`, `mentions` (its two file helpers moved into `project_rules`), the
   board and faces blocks in `runtime`.
4. **The app's model loop**: `one_agent.turn` and its context, `delegate`,
   `agent_tree`, `reviewer`, `tool_backend`, `anthropic_client`,
   `research_pass` and its prompt. The tests that drove `_Run` through the
   scripted loop drive it through `dispatch`, as the MCP server does.
5. **The model client** in `llm.py` and what only it used in `providers.py`
   (`tree_models`, `worker_model`); `requirements.txt` loses a package only if
   nothing left imports it. **Done as ONE commit with step 4**, as it turned
   out: the loop's tests and the client's are the same tests (every one that
   drove the loop scripted the client), so neither commit could pass alone.
   The tests that drove a turn now use `tests/_tool_driver.py`, a scripted
   loop that opens a run as the MCP server does and dispatches each tool call
   through `_Run.dispatch`.
6. **The docs**: `CLAUDE.md` (the product is the MCP server; the entry
   points; the Layout bullets of removed modules), `README.md`, the hook,
   `docs/LINUX.md`.
7. **The suite**, in full, and section 7 below.

## 5. What this loses

- Any way to use Intuition CAD without an MCP client: no window, no terminal
  REPL, no `--demo`.
- Every way of paying for a model through Intuition CAD (an API key, the
  provider list, NVIDIA, any OpenAI-compatible host). The client's model is
  the only model.
- **Export as STEP, STL or 3MF**: `exports.py` is kept, but its only callers
  were `/export` and the app's File > Export. **Done 2026-12-09 (0.3.1):** the
  MCP tool `export` calls `llm.export_part` and writes STEP, STL or 3MF under
  the project's `build/export/` (`tests/test_kernel_export.py`).
- What only the app offered: the whiteboard, picked faces and the face-edit
  grammar, hand edits, the Library and Git pages, pills, comments pinned on the
  part, the mascot, automatic updates, the condition-B2 workers, the agent
  tree (condition `T`) and the app's reviewer. Their notes (`CANVAS.md`,
  `CANVAS_BOARD.md`, `VISION_AGENT_TREE.md`, `PROVIDERS.md`, `GITHUB.md`, ...)
  are left as history; none is deleted.

## 6. For the owner

Each of these is KEPT by this change, because removing it is a decision this
note cannot make from imports alone:

1. **`.athena` design files** (`design_file.py`, `design_store.py`,
   `DESIGN_FILES.md`): only the app and the terminal opened and saved them,
   but a person may have files, and over MCP a design is `parts/<name>.py`.
   Kept; `exports.py` and `projects.py` stay with them.
2. **The recipe, rewind and undo machinery** (`recipe_runs.py`, `shadow.py`,
   `edit_stream.py`, `edit_record.py`, `rewind_edit.py`, `plan_diff.py`,
   `revise.py`, `face_origin.py`): reached over MCP through `rewind` and
   `undo`, which `ENGINEERING_MCP.md` keeps "until a live run shows nobody
   needs them". Kept.
3. **The app-only tools still defined in the one agent**: `look`, `ask_user`,
   `git`, `doc`, `note`, `start_chat` (and so `git_repo.py`, `github_api.py`).
   `athena_mcp.LEFT_OUT` already keeps them off the server; a research arm may
   list them. Kept, unused by the product.
4. **Ledger conditions of removed runtimes** (`B`, `B2`, `T`): rows already
   written carry them, and `ledger.py` still reads them. Only the code that
   could write a new one goes.
5. **`paths.py`'s app-bundle branch** (`Contents/Resources/athena/`): dead
   without the release build, harmless, and listed in CLAUDE.md's
   "kept an older name" list. Kept.
6. **`providers.py`**: the parts `ledger` and `llm` still read stay; if the
   owner wants no model configuration at all in the server, that is a further
   change to the ledger's columns.
7. **The `AI_CAD_*` variables, `~/Library/Application Support/Athena/`,
   `~/.local/share/Athena/`, `.athena`, `ATHENA.md`** and every code name in
   CLAUDE.md's "kept an older name" list: unchanged.
8. **The design notes of removed features** (`CANVAS.md`, `PROVIDERS.md`,
   `SIGNIN.md`, `VISION_AGENT_TREE.md`, `GITHUB.md`, `gui/RELEASE.md`'s
   content, ...): left as history except `gui/RELEASE.md`, which goes with
   `gui/`.

9. **Code the product no longer reaches, left in place** (found while
   removing, each a decision rather than a dead import):
   - the parametric fast path (`recipe_runs.try_parametric_edit`, `revise.py`):
     its caller was `handle_input`. Over MCP a number in `P` is changed by
     editing the file and `build`, or by `rewind`;
   - the run budget's check (`runtime._check_budget`, `budget.py`): its
     callers were the model loop and the research pass. `_metered_run` still
     starts a meter and records the ending, but nothing over MCP buys a model
     call to stop before; the client meters its own;
   - `llm`'s review sheet (`build_review_sheet`, `review_image`) and its pause
     flag, which only the app's loop and the pipeline's reviewers read;
   - `DesignSession.selected_faces` and `.board`: kept so a saved session
     still loads;
   - the `note` tool's notes: `note` is in `LEFT_OUT`, so over MCP nothing
     writes them, and the context that showed them to the agent went with the
     loop.
   - **page text is no longer framed as untrusted anywhere**:
     `research.page_block` and `UNTRUSTED_FRAME` had one caller, the research
     pass. The MCP tool `fetch` returned the page bare before this change too
     (`agent_tools.fetch`); whether it should wrap it is the owner's call.

## 7. Result

Measured on 2026-12-09 in a Linux cloud container (4 cores, 16 GB, the kernel
from `tools/cloud_setup.sh`: FreeCAD 1.1, gmsh, ccx, MuJoCo), the whole suite
before (a083443, the branch this started from) and after (361a182), one module
at a time exactly as `tests/run_tests.py` runs it (`-B`, the same environment,
its verdict rule). The container restarted the worker several times during the
runs, so each suite was run by a driver that records each module's verdict as
it finishes and resumes at the next one; a module cut by a restart was run
again from its start. The times are the sum of the modules' own times.

| | before | after |
|---|---|---|
| test modules | 217 | 182 |
| assertions | 14,167 | 12,077 |
| modules failed | 2 | 1 |
| time (sum of modules) | 165 min | 140 min |

- **The one failure after** is `test_kernel_stress`'s two Lamé checks (99 of
  101 pass), the Linux figure `docs/LINUX.md` already records and leaves for
  the owner; it failed the same way before. No FEM code was touched.
- **Before, `test_kernel_shadow` also failed** one timing check (a face edit on
  a 12-entry recipe took 1.506 s more with the shadow on, against 1.5 s) on a
  loaded machine. The face edit went with `face_edit`; after the removal the
  module passed (32 assertions both times).
- **35 modules went** (1,824 assertions), each the test of a removed module:
  `test_agent_tree`, `test_anthropic`, `test_appcast`, `test_board`,
  `test_bridge_exit`, `test_bundle`, `test_delegate`,
  `test_design_file_bridge`, `test_edit_bridge`, `test_face_edit`,
  `test_faces`, `test_git_bridge_queues`, `test_gui_bridge`, `test_hand_edit`,
  `test_image_attach`, `test_keepawake`, `test_kernel_agent_tree`,
  `test_kernel_delegate`, `test_kernel_face_edit`, `test_kernel_hand_edit`,
  `test_kernel_library`, `test_kernel_one_agent_openai`,
  `test_kernel_reviewer`, `test_library_page`, `test_mentions`,
  `test_one_agent_openai`, `test_provider_bridge`, `test_provider_http`,
  `test_provider_store`, `test_release_script`, `test_reviewer`,
  `test_tool_backend`, `test_transient_retry`, `test_tui_layout`,
  `test_tui_shell`. No module was added.
- **15 kept modules run fewer assertions**, each because a section's subject
  was deleted (the commit that cut it says which): `test_contracts` 571 to 486,
  `test_web_facts` 407 to 369, `test_pause` 48 to 12, `test_revise` 145 to 128,
  `test_one_agent` 116 to 103, `test_providers` 27 to 11, `test_export` 72 to
  58, `test_image_kind` 27 to 15, `test_backend` 117 to 108, `test_projects`
  37 to 29, `test_budget` 56 to 50, `test_git_repo` 64 to 58, `test_agent_tools`
  23 to 21, `test_components` 68 to 66, `test_session` 119 to 117. Every other
  kept module ran the same number of assertions as before.
- `ruff check . --select F,E9`: clean after every commit.

**Lines removed** (a083443 to 361a182): 239 files, 876 lines added and 66,090
removed. Of those, Python 102 files, +464 / -26,501 (tests 70 files, +355 /
-12,504); `gui/` 127 files, -39,250.

### Not verified

- **No live Claude Code session has driven the server since the removal.**
  The tests start the real server over stdio (`test_kernel_athena_mcp`,
  `test_kernel_project_files`, `test_kernel_mcp_concurrent`, ...) and script
  the calls; no model has called a tool through it.
- `python3 athena_mcp.py install` was not run against a real Claude Code or
  Claude Desktop configuration here; `doctor` was, and says Ready.
- The suite ran on Linux only; the Mac's run of it after the removal has not
  been made (`docs/LINUX.md` lists what differs between the two).
- The release bundle (`paths.py`'s bundle branch) cannot be built any more and
  was not exercised.
- Nothing measured whether any person or benchmark run relied on the app, the
  terminal or a provider key; the ledger's old `B`, `B2` and `T` rows were not
  re-read after the change beyond `test_ledger`.
- Page text from `fetch` reaches the client's model with no untrusted frame
  (section 6, item 9); this was so before and was not changed.
- The `export` tool (0.3.1) is tested through the real server
  (`test_kernel_export`); `exports.py`'s own `export()` is still only `test_export`'s.
