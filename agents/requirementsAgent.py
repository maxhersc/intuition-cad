"""
requirementsAgent — turns the raw user prompt into a design specification.

Pipeline position:
    orchestrator → [requirementsAgent] → designPlannerAgent

Node schema
    id                  : requirementsAgent
    input requirements  : userPrompt
    output artifacts    : requirements (structured spec of what to build)
    dependencies        : orchestrator
    can pause the user  : yes — may pause the process to query the user

INSTRUCTIONS below is the system message sent to this agent. It is left blank
on purpose — fill it in to teach requirementsAgent its job.
"""

NAME = "requirementsAgent"

INSTRUCTIONS = """

"""
