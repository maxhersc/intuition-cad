# agents/ — what is left of the ten-agent pipeline's prompts

The ten-agent pipeline was removed on 2026-11-29 (`PIPELINE_REMOVAL.md`). The
one agent's prompt and tools are in `one_agent.py` and `agent_tools.py`, not
here. Two files stay, because live code reads them:

- **`researchAgent.py`** — the prompt of the research pass (`research_pass.py`),
  which `library_add.py` runs for `/part` and the Library page's +. Every fact
  it reports is checked against the page text the harness fetched
  (`research.verify`), and `test_contracts` holds the prompt's claims about
  that check to the harness. Its tools are typed in
  `research_pass.AGENT_TOOL_SPECS`; a tool added to the prompt needs an entry
  there or its output is rejected.
- **`design_knowledge.py`** — the published board and connector tables
  (`BOARDS`, `CONNECTORS`, `board_named`, `board_answer`) and the known-object
  list (`KNOWN_OBJECTS`, `describes`), read by `research.py` and
  `agent_tools.board_or_connector`; `PROPORTION_LIBRARY` is composed into the
  research prompt. Most of the rest of its prose (families, finishing, the
  D1–D9 rubric) was the removed planner's and reviewers' and is read by
  nothing now; trimming it is a separate change. Adding a word to
  `KNOWN_OBJECTS` is still a decision to STOP researching that object.

`__init__.py` exposes the `AGENTS` registry (name → module), which now holds
the research agent only. The history of the other nine prompts is in
`docs/notes/` and in git.
