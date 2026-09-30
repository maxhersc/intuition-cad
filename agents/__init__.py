"""
Athena agent package.

One module per teachable agent in the /design pipeline. Each module exposes:
    NAME          — the agent's id (exact name from the pipeline diagram)
    INSTRUCTIONS  — the system message sent to that agent (blank until you
                    fill it in, mirroring `instructions.py`)

Teach an agent by editing the INSTRUCTIONS string in its own file.

Mechanical nodes in the diagram (fusionBridge, fusion360Model,
screenshotCapture, partPlan, parameters, improvementProposals, iterate,
finishDesign) are not agents and have no instructions —
they appear in PIPELINE below for reference only.

────────────────────────────────────────────────────────────────────────────
PIPELINE — exact flow as drawn
────────────────────────────────────────────────────────────────────────────

    userPrompt
        → parametric fast path       (one parameter changed; no agent)
        → leadAgent                  (the user's point of contact; starts ONE
                                      run per turn, at the stage it chooses)
        → researchAgent                (only when the brief names something
                                        real to look up — see research.py)
        → requirementsAgent            (may pause to query the user)
        → designPlannerAgent → designIntent + partPlan + parameters
        → designReviewAgent  [design ok? y/n]
              ├─ N ─► back to designPlannerAgent (revise, before any build)
              └─ Y ─► geometryAgent
        → geometryAgent
        → fusionBridge → fusion360Model → screenshotCapture
        → analysisAgent  [pass? y/n]
              │
              ├─ N ─► GEOMETRY REVIEW LOOP
              │         critiqueAgent → improvementProposals → iterate
              │         → fusionBridge → screenshotCapture
              │         → analysisAgent [pass? y/n]
              │               ├─ N ─► back to critiqueAgent
              │               └─ Y ─► materialsPlanningAgent
              │
              └─ Y ─► materialsPlanningAgent
        → materialsAgent
        → fusionBridge → fusion360Model → screenshotCapture
        → analysisAgent  [pass? y/n]
              │
              ├─ N ─► MATERIALS REVIEW LOOP
              │         critiqueAgent → improvementProposals → iterate
              │         → fusionBridge → screenshotCapture
              │         → analysisAgent [pass? y/n]
              │               ├─ N ─► back to critiqueAgent
              │               └─ Y ─► finishDesign
              │
              └─ Y ─► finishDesign
        → back to the user

Any agent can pause the process to query the user; the question is shown to
them verbatim. Between runs, the user talks to the leadAgent.
"""

from . import (
    leadAgent,
    researchAgent,
    requirementsAgent,
    designPlannerAgent,
    designReviewAgent,
    geometryAgent,
    analysisAgent,
    critiqueAgent,
    materialsPlanningAgent,
    materialsAgent,
)

# name → module, in pipeline order
AGENTS = {
    leadAgent.NAME: leadAgent,
    researchAgent.NAME: researchAgent,
    requirementsAgent.NAME: requirementsAgent,
    designPlannerAgent.NAME: designPlannerAgent,
    designReviewAgent.NAME: designReviewAgent,
    geometryAgent.NAME: geometryAgent,
    analysisAgent.NAME: analysisAgent,
    critiqueAgent.NAME: critiqueAgent,
    materialsPlanningAgent.NAME: materialsPlanningAgent,
    materialsAgent.NAME: materialsAgent,
}

# name → INSTRUCTIONS string, for quick lookup when dispatching
INSTRUCTIONS = {name: mod.INSTRUCTIONS for name, mod in AGENTS.items()}

__all__ = ["AGENTS", "INSTRUCTIONS", *AGENTS.keys()]
