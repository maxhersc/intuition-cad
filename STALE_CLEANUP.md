# Stale text after the three merges — what was found and what changes

Design note, 2026-12-09. Branch `claude/clever-goodall-tdmz11`, cut from
`claude/output-quality-research-b92973` at 2219360 (after the full-answers,
source-gates and MCP-only branches were merged).

**The rule of this change:** text that says something is TRUE NOW that is not
is corrected; history stays history. Nothing any tool measures or answers
changes. A name kept on purpose (CLAUDE.md's first section: the `AI_CAD_*`
variables, the `Athena` support folders, `.athena`, `ATHENA.md`,
`com.athena.app`, `kernel/athena_kernel`, `athena_mcp.py`, `Athena-Auto`, the
bridge's `*_fusion` function names, `FUSION_SCRIPT_GLOBALS`, the MCP server's
registered name `athena`) is left alone. `docs/notes/*.md`,
`research/REPORT.md` and `benchmark/` run records are not touched.

**How it was found:** grep over every non-test `.py`, every top-level `*.md`,
`docs/`, `.env.example`, `requirements.txt` and the session hooks for the three
families below, each hit read in place; the MCP server's whole surface
(`athena_mcp.instructions()` and every `mcp_tools()` description and schema,
dumped and searched); and an AST pass listing every top-level name in the
non-test modules with no reference anywhere else (not even a test).

## What was found

### 1. Fusion 360 (removed 2026-11-11)

The MCP surface (instructions, every description) names Fusion nowhere: clean.

Person-facing text that is wrong now:

- `backend.py:43` `FUSION_GONE` tells a person to "export it as STEP (/export
  step, or File > Export in the app)": both are gone (no export tool over MCP,
  `MCP_ONLY.md` §5). **Change** to what is true: no export tool yet, a
  benchmark run folder's `part.step`. The module docstring (`backend.py:1-15`:
  "`choose()` is the one place both front ends ask") **changes** too.
- `CLAUDE.md:113` and the Layout line `CLAUDE.md:246` say `AI_CAD_BACKEND=fusion`
  is "read only to answer it" / "answered with a refusal". Nothing in the
  product answers it: `athena_mcp.py:164` sets `AI_CAD_BACKEND=kernel` itself,
  and `backend.choose` / `fusion_requested` have no caller outside
  `test_backend`. **Change** the sentences; README's `AI_CAD_BACKEND` row
  (`README.md:281`) likewise.
- `llm.py:1-20`: the module docstring still describes `python llm.py` as
  "the agentic Fusion design loop" with `run_script` "execute Fusion API
  Python code". **Change** to what `llm.py` is (the shared infrastructure).
- `llm.py:22` (`RESPONSE_TIMEOUT_SECONDS` "max wait for Fusion"), `:135`
  (`CODE_MODEL` "for the agents that write Fusion API Python"), `:462`
  ("Fusion IPC helpers"), `:609`, `:621` (`get_fusion_state` /
  `run_script_in_fusion` docstrings "Ask Fusion", "Execute in Fusion"),
  `:636`, `:652`, `:702` ("raises on Fusion"), `:1087`. **Change** to say the
  kernel; the function names stay (the protocol).
- `exports.py:135` ("on Fusion, where there is no export"), `shadow.py:35`,
  `:91`, `design_store.py:17-18`, `:97`, `runtime.py:356` ("Pull the current
  Fusion design state"), `runtime.py:654` (`start_in_clean_document`: "Move the
  run into an empty Fusion document"), `session.py:466` (a reason a person can
  read: "the Fusion state could not be read"), `projects.py:14` ("the last
  picture Fusion produced"), `one_agent.py:78` ("a Fusion traceback is long"),
  `acceptance.py:276`, `kernel/athena_kernel/render.py`, `server.py`. Each is a
  present-tense claim about a CAD that is not there. **Change** the ones that
  describe current behaviour; **leave** the ones that say where a rule came
  from ("ported unchanged from the Fusion action", "the shape the Fusion export
  used", `fusion_actions.py`'s history, `revise.py`'s and `lessons.py`'s
  measured Fusion failure counts), which are history and true.
- `README.md:329-331` (Troubleshooting, a leftover Fusion add-in): true and
  useful. **Leave.**
- `.env.example:322-335`: "Intuition CAD is moving off Fusion 360 ... Which CAD
  a run builds in: `fusion` (the default ...)", `AI_CAD_BACKEND=fusion` as the
  example; `:62`, `:72`, `:113-140` (Fusion documents, Fusion recompute).
  **Rewrite** (below, family 3).
- `baseline_run.py`: condition A, a benchmark against Autodesk's own Fusion
  MCP. Fusion is its subject, not a stale claim. **Leave.**
- **Code reachable only on Fusion:** none found that is still reachable. The
  "on Fusion" branches were deleted on 2026-11-11; what is left are docstrings
  saying a function raises "on Fusion" (above) and `backend.choose` /
  `choices` / `fusion_requested` / `is_kernel` (dead since the front ends went:
  only `test_backend` calls them). They are **left**, because removing them
  means removing `test_backend` sections and lowering its floor, which this
  task may not do; listed for the owner below.

### 2. Old naming (`ai_CAD`, `Nurbs`, `Athena`)

- `athena_mcp.py:2240`, `:2242`: every kernel or pipeline error a client sees
  starts "Athena cannot continue: ...". **Change** to "Intuition CAD cannot
  continue". No test pins the words.
- `recipe_runs.py:357` `replay_recipe(..., label="Athena")`: an internal label
  written into the run log. **Change** the default to `Intuition CAD`? It is a
  log label only; **change**, since it is text a person reads in `summary.txt`.
- `AGENTS.md` (75 KB): a copy of an OLD `CLAUDE.md` (from 2026-12-04) with
  "Claude" replaced by "Codex" throughout, so it says "LLM agents (Codex) plan
  it", "The models run on Codex, through the native `anthropic` SDK",
  "`ANTHROPIC_API_KEY` is required", "`gui/build-app.sh` — The app ... Primary
  UX", "`python pipeline.py [--demo]`", the two runtimes, the pipeline as "the
  primary system". `FULL_ANSWERS.md:147` already noted it was left. **Replace**
  it with the current `CLAUDE.md` (it is the same instructions file for Codex
  agents), under one line saying it mirrors `CLAUDE.md`.
- `.codex/hooks/session-start.sh`: the old hook (installs `anthropic`,
  `openai`, `prompt_toolkit`; scaffolds `.env` with `ANTHROPIC_API_KEY`; tells
  you to run `pipeline.py --demo`). **Replace** with the current
  `.claude/hooks/session-start.sh`. `.codex/hooks.json` points at an absolute
  path in a Mac worktree of another branch; that is the owner's machine
  configuration and is **left** (named below).
- `.gitignore 2`: a byte-identical Finder duplicate of `.gitignore`. **Delete.**
- The kept names (support folders, `.athena`, `ATHENA.md`, `athena` as the MCP
  server's registered name in `install`, `com.athena.app`): **leave**.

### 3. The old vision (pipeline, app, terminal, model loop, small-model guards)

**`.env.example`** (the file a person copies) is the worst: it opens with
"fill in your Anthropic key ... Every agent runs on Claude: the model is picked
by AI_CAD_EFFORT" and `ANTHROPIC_API_KEY=sk-ant-your-key-here` (`:1-5`); NVIDIA
"puts the ten-agent pipeline back" (`:10`); the planner, gate, builder,
reviewers and Fusion render (`:17-110`); the fast path "where the full pipeline
takes 36-61 minutes" (`:124-141`); research "runs the researchAgent ... reaches
the planner, the design gate and the materials stage" (`:143-190`); the budget
"stops itself before buying the next agent call" (`:193-216`); lessons "into
the builder's prompt" (`:228-247`); "Unset is pipeline" for the condition
(`:272-277`); the Mac app's context ring (`:315-318`); "`AI_CAD_AGENT` unset
(or `pipeline`) is the ten-agent pipeline" (`:339-344`); the one agent's
`review` tool spending tokens (`:385-389`); "The Project page's git"
(`:410`). **Rewrite** it for the MCP server: no key; each variable still read
says what it does NOW (most of the model ones only name the configuration the
ledger row records). `test_contracts` requires every variable the code reads to
be in it and every `AI_CAD_*` one to be in README's table, so every variable
stays, described truthfully.

**`README.md` configuration table** (`:236-288`): `AI_CAD_EFFORT` "picks
Haiku / Sonnet / Opus ... Fixed for the run", `AI_CAD_VISION_MODEL` "The model
that judges a render", `AI_CAD_MODEL_RETRIES` "The model client's own
retries", `AI_CAD_GATEWAY_RETRY_WAITS`, `AI_CAD_MODEL_TIMEOUT` (`:238-245`)
describe a client that is gone; `AI_CAD_DESIGN_REVIEW` (`:255`) describes a
`critique` the model loop made; `AI_CAD_FRESH_DOCUMENT` (`:268`), `AI_CAD_RESEARCH`
(`:269`, "whether research runs at all": the research pass is gone),
`AI_CAD_RESEARCH_IMAGES` (`:272`), `AI_CAD_GIT` (`:287`, "the Git page"),
`AI_CAD_CONDITION` default `B` (it is recorded as `B-mcp`/`B` by the server).
`RESULT_CHARS` (`:294`, "Characters of a tool's answer kept") — since
FULL_ANSWERS.md §1 a handler answers whole and `RESULT_CHARS` is only the
limit for a caller that has one. **Change** each description; no row is
removed (the test compares the two sets).

**`CLAUDE.md`** (sentences that claim the present):

- `:58` `AI_CAD_AGENT=pipeline` "is answered with a sentence" — nothing over
  MCP reads `AI_CAD_AGENT` except the ledger's condition; **change**.
- `:193` "(the front end's session id, `llm.use_design`)" — the MCP server's
  design slot; **change**.
- `:228` "`test_kernel_one_agent` (the real `one_agent.turn` ...)" — `turn`
  was removed; the module drives `_Run` through `tests/_tool_driver.py`.
  **Change.**
- `:250` "Not built: ... a code view in the app"; `:251` "ends `not done` in
  `summary.txt`, the ledger ... and the UI" and "The pipeline declares no list
  and is unchanged"; `:252` the stray ",." ; `:254` "the release bundle's
  `shapely` has not been run ... the Mac app has not been seen with it"; `:257`
  "the app's holding paragraph"; `:258` "Not verified: ... the Mac app";
  `:259` "`start_chat` (the app's only)" and "the one agent's context now
  carries what the lead's did" (the context went with the loop); `:260` "the
  app's agent keeps them" and "`done` and the app are unchanged"; `:271`
  "Fusion is skipped"; `:277` "refused on Fusion"; `:283` design files "the
  save at the end of every turn ... `/save`, `/open`, and the bridge's ..."
  (nothing over MCP opens or saves one); `:284` "The bridge's `edit_decision`
  ... and `gui/Sources/AthenaApp/EditDiff.swift`"; `:307` "Deps in
  `requirements.txt`: `anthropic`, `openai`, ..." (both went). **Change** each
  to what is true, keeping the dated history in place.
- **Leave:** the naming history, the "kept an older name" list, the incident
  accounts under Conventions (the `run_builder` / `tui._on_script` story is
  dated history of why the check exists).

**`agents/CLAUDE.md`**: says `researchAgent.py` stays "because live code reads
it", run by `library_add.py` for `/part` and the Library page. Both went on
2026-12-08 (`MCP_ONLY.md`); only `design_knowledge.py` is left, and
`agents/__init__.py`'s `AGENTS` registry is empty or gone. **Rewrite** to match
the folder.

**`requirements.txt`**: Pillow's comment says "Without it, reviewers fall back
to the single ISO render". The reviewers went; Pillow is read by `research.py`
(the product photo), `llm.py` (the review sheet, unreached) and the kernel's
render. **Change** the comment.

**Code: person-facing strings**

- `providers.py:251` `PIPELINE_REMOVED`: "Unset AI_CAD_AGENT, or set it to one
  or tree." `tree` went. **Change** to "Unset AI_CAD_AGENT."
- `providers.py:436` `key_hint`: "Add it in Settings > Models." (an
  OpenAI-compatible provider; Settings went with the app). **Change.**
- `llm.py:263`, `providers.py:388` key hints "see .env.example": the example no
  longer asks for a key. These hints are reached only by the model client that
  went; **change** the wording to say no key is needed by the server.
- `agent_tools.py:349`, `:388` (`git` tool, left off MCP but defined): "the
  same functions as the app's Git page", "REFUSED: ... the Git page publishes
  it." **Change** to name what publishes a project (`git_repo` /
  `github_api`), not a page that is gone.
- `athena_mcp.py:20`, `:199` "(they stay in the app)", `:711` "which the app
  keeps", `:1015` "A front end that named one", `:1114` "as the app's
  `one_agent.turn` did": **change** the present-tense ones.

**Code: docstrings and comments** that describe the app, the terminal, the
pipeline's stages or the model loop as current: `one_agent.py:797`, `:808`,
`:931`, `:1505` ("the app's loop" as a caller with a limit),
`agent_tools.py:27`, `:54`, `:167`, `workspace_tools.py:9-25`, `:110`,
`:234`, `:258` (the lead, `gui_bridge.py`'s worker), `project_rules.py:10`
("given to the lead and the one agent"), `review_packet.py:15`, `:38`,
`components.py:36`, `:79`, `:403` ("the shelf, `@`"), `acceptance.py:1359`,
`ranges.py:181`, `program_recipe.py:275`, `athena_research.py:3-15` ("a view
of the app"), `workspace.py:9`, `kernel_client.py:103`, `:152`,
`llm.py:465-470`, `:2160`, `kernel/athena_kernel/mesh.py:216`, `:226`,
`render.py:6`, `sandbox.py:3`, `server.py:5`, `:36`, `:603`, `state.py:4`,
`edit_record.py`, `rewind_edit.py`, `face_origin.py`, `session.py`,
`runtime.py` (the stage list, `start_in_clean_document`). **Change** where the
sentence says the app/pipeline/lead does something now; **leave** a sentence
that says where a thing came from or what it once did.

**Top-level design notes** (dated records of what was decided when): their
bodies stay. Where a note's own **Status** line says something is built,
in use, or proposed for a front end or runtime that has since gone, one dated
line is added under it saying what has changed and where:
`ANTHROPIC_PROVIDER.md`, `CANVAS.md`, `CANVAS_BOARD.md`, `GITHUB.md`,
`LEAD_AGENT.md`, `PROVIDERS.md`, `SIGNIN.md`, `VISION_AGENT_TREE.md`,
`CHANGES.md`, `REWIND.md`, `DESIGN_FILES.md`, `PROJECT_WORKSPACE.md`,
`CAD_BACKEND.md`, `FRONTIER.md`, `MCP.md`, `SWARM.md`, `CURSOR.md`,
`OBJECT_TOOLS.md`, `PROMPT_FRONTIER_PIVOT.md`, `TREE_BRIEFS.md`,
`OUTPUT_QUALITY.md`, `PIPELINE_REMOVAL.md`, `DESIGN_REVIEW.md`,
`ENGINEERING_MCP.md`, `docs/LICENSE-DRAFT.md`. (`BENCHMARK.md` was read and
left: it states nothing about the app as current.)
`MCP_ONLY.md`, `FULL_ANSWERS.md`, `SOURCES_INFORM.md` and the notes written
after 2026-12-04 are current and are left.

**Dead code** (no reference anywhere, tests included, by the AST pass and
grep): in `llm.py` `STYLE_DIM`, `STYLE_SUCCESS`, `STYLE_FAILURE`,
`STYLE_WARNING`, `RESEARCH_PHOTO_PATH`, `image_data_url`, `_is_number`,
`CONTEXT_WINDOW_TOKENS` (and so `NVIDIA_CONTEXT_TOKENS`, which only it read:
the Mac app's context ring), `last_call_tokens`; in `providers.py`
`EFFORT_ENV`, `RUNTIMES`, `PROVIDER_ENV`, `use_one_agent_by_default`,
`anthropic_key_set`, `openai_compatible_provider`; `design_store._needs_kernel`
(always `None`) and `components.card` (found while editing). **Removed**, each confirmed by grep and by the touched
modules' tests. `runtime.use_chat_kind` (the app set the chat's kind) is
**left**: `pipeline.py` re-exports it by name and its state is in
`_RUNTIME_STATE`. Names the moved-verbatim notes in `docs/notes/` still quote
(`NO_THINK_TURN`, `tokens_used`, `runtime._hr`) are **left**, since
`test_contracts` holds those notes to the code. Code that only tests reach
(`backend.choose`, the parametric fast path, the budget check, the review
sheet, `start_in_clean_document`) is **left**: `MCP_ONLY.md` §6 already hands
those to the owner, and removing it means removing tests.

## For the owner (found, not changed)

- `backend.choose`, `choices`, `fusion_requested`, `is_kernel`, `Choice`:
  reached only by `test_backend` since the front ends went.
- `.codex/hooks.json` names an absolute path on the owner's Mac
  (`/Users/Max/.../worktrees/output-quality-research-b92973/...`).
- Also unreferenced anywhere, left because their modules are the owner's
  (`MCP_ONLY.md` §6 item 3) or are catalog data: `git_repo.rename_branch`,
  `abort_merge`; `github_api.create_repo`, `repo_info`, `merge_pull`,
  `close_pull`, `create_issue`, `set_issue_state`, `create_release`, `invite`
  (the Git page's); `kernel_client.kill_all`; `research.IMAGES`,
  `sizes_stated`; `review_packet.check_lines`; `rewind_edit._LIST_SLOTS`;
  `session.ON_THIS_DESIGN`; `fusion_actions.KERNEL_INJECTED`, `CATALOG_MARK`,
  `hinge_opens_positive`, `MANUAL_MARKER`, `suggest`;
  `design_knowledge.DEVICE_FEATURE_OPENINGS`.
- `providers.py` and the model half of `llm.py` (the NVIDIA and Anthropic
  configuration, retries, timeouts) are read only to fill the ledger's model
  columns (`MCP_ONLY.md` §6 item 6).

## Result

**Lint:** `python3 -m ruff check . --select F,E9`: all checks passed.

**Full suite** (Linux cloud container, Python 3.14.6, the kernel from
`tools/cloud_setup.sh`: FreeCAD 1.1 from conda-forge, CalculiX 2.24, gmsh beside
it): all 182 modules of `tests/` were run, one at a time with `-B` from `tests/`
as `run_tests.py` runs them. It took 3.0 h in two sittings, because a background
command stops at 2 h; the second sitting picked up at the module where the first
stopped and ran nothing twice. **181 passed and 1 failed, with 12,312 assertions.**

- `test_kernel_stress`: **2 FAILED of 101**. Both are the known Lamé thick-tube
  checks on CalculiX 2.24 (`docs/LINUX.md`):
  - mesh 2 mm: hoop stress -3.1 % (inside its 5 %), radial stress -8.97 MPa against
    -10, which is outside its 10 %;
  - mesh 1.5 mm: hoop stress -1.1 % (inside 2 %), radial stress -9.64 against -10,
    which is outside 2 %.

  They are reported here and not loosened. In the kernel this branch changes
  only docstrings and comments (`mesh.py`, `render.py`, `sandbox.py`, `server.py`,
  `state.py`). It does not touch `fem.py` or `stress.py`.

Every other kernel module ran against the real kernel; none skipped. Each touched
module, and `contracts`, also passed after the commit that touched it.

## Not verified

- **macOS.** The suite was run on Linux only. The owner's Mac (ccx 2.23) is where
  the Lamé tolerances were measured.
- **A live Claude Code session** driving the server after these text changes.
  The tool descriptions and instructions are pinned by `test_athena_mcp` and
  `test_contracts`, but no model has read them.
- **`athena_mcp.py install`** against a real Claude Code or Claude Desktop, and
  `doctor` on a Mac.
- **The `.codex/hooks/session-start.sh` copy** has not been run under Codex.
  `.codex/hooks.json` still names an absolute path on the owner's Mac (left for
  the owner, above).
- **`AGENTS.md`** is a copy of `CLAUDE.md` as of this branch. Nothing keeps the two
  in step.
- **Dead code:** each removal was shown unreferenced by grep over the repository
  (`tests/`, `benchmark/` and `research/` included) and by the suite. A caller
  outside this checkout (a script on the owner's machine) would not be seen.
- **The design notes** got a dated line at the top, and their bodies were left as
  history. A sentence deep inside a long note that still reads as current may have
  been missed. The notes read are listed above.
