"""
materialsPlanningAgent — decides which material(s) the passed part should use.

Pipeline position:
    analysisAgent [Y, geometry] → [materialsPlanningAgent] → materialsAgent

Node schema
    id                  : materialsPlanningAgent
    input requirements  : requirements + the passed geometry
    output artifacts    : material / process plan
    dependencies        : analysisAgent (geometry pass)
    can pause the user  : yes — may pause the process to query the user

INSTRUCTIONS below is the system message sent to this agent. It is left blank
on purpose — fill it in to teach materialsPlanningAgent its job.
"""

NAME = "materialsPlanningAgent"

INSTRUCTIONS = """

"""
