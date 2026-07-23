"""
orchestrator — pipeline conductor and the user's point of contact.

Pipeline position:
    userPrompt → [orchestrator] → requirementsAgent → ... → returnToOrchestrator

Node schema
    id                  : orchestrator
    input requirements  : userPrompt; pause/query events raised by any agent
    output artifacts    : dispatch to the next stage; messages back to the user
    dependencies        : none (entry point)
    can pause the user  : this IS the user channel — every other agent's pause
                          is surfaced to the user through the orchestrator

Notes
    - The user messages with the orchestrator (per the design notes).
    - Any agent can pause the process to query the user; those queries route
      here and back.
    - finishDesign returns control here (returnToOrchestrator).

INSTRUCTIONS below is the system message sent to this agent. It is left blank
on purpose — fill it in to teach the orchestrator its job.
"""

NAME = "orchestrator"

INSTRUCTIONS = """

"""
