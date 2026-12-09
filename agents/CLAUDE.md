# agents/ — what is left of the ten-agent pipeline's prompts

The ten-agent pipeline was removed on 2026-11-29 (`PIPELINE_REMOVAL.md`), and
the research pass's prompt (`researchAgent.py`), which the Mac app's `/part`
and Library page ran, went with the app on 2026-12-08 (`MCP_ONLY.md`). The one
agent's prompt and tools are in `one_agent.py` and `agent_tools.py`, not here.
One file stays, because live code reads it:

- **`design_knowledge.py`** — the published board and connector tables
  (`BOARDS`, `CONNECTORS`, `board_named`, `board_answer`), read by
  `agent_tools.board_or_connector` (the `part` tool's answer for a board or a
  connector the parts library has no entry for) and `research.py`. The
  known-object list (`KNOWN_OBJECTS`, `describes`) decided which briefs the
  research pass skipped; its only reader now is `research.targets`, behind
  `research.should_research`, which nothing in the server calls. Most of the
  rest of its prose (families, finishing, the D1–D9 rubric,
  `PROPORTION_LIBRARY`) was the removed planner's, reviewers' and research
  prompt's and is read by nothing now; trimming it is a separate change.

`__init__.py` holds only the package docstring. The history of the ten
prompts is in `docs/notes/` and in git.
