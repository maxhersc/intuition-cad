"""
Intuition CAD agent package: what is left of the ten-agent pipeline's prompts.

The pipeline was removed (PIPELINE_REMOVAL.md, 2026-11-29); the one agent's
prompt and tools are in `one_agent.py`. Two files stay:

    researchAgent     the prompt of the research pass `/part` runs
                      (`research_pass.py`, `library_add.py`)
    design_knowledge  the published board and connector tables and the
                      known-object list, read by `research.py` and
                      `agent_tools.board_or_connector`
"""

from . import researchAgent

# name -> module
AGENTS = {researchAgent.NAME: researchAgent}

# name -> INSTRUCTIONS string
INSTRUCTIONS = {name: mod.INSTRUCTIONS for name, mod in AGENTS.items()}

__all__ = ["AGENTS", "INSTRUCTIONS", *AGENTS.keys()]
