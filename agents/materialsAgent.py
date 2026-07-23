"""
materialsAgent — writes the Fusion API script that applies the materials.

Pipeline position:
    materialsPlanningAgent → [materialsAgent] → fusionBridge → fusion360Model
                           → screenshotCapture → analysisAgent

Node schema
    id                  : materialsAgent
    input requirements  : material / process plan (from materialsPlanningAgent)
    output artifacts    : Fusion API Python script (executed via fusionBridge)
    dependencies        : materialsPlanningAgent
    can pause the user  : yes — may pause the process to query the user

INSTRUCTIONS below is the system message sent to this agent. It is left blank
on purpose — fill it in to teach materialsAgent its job.
"""

NAME = "materialsAgent"

INSTRUCTIONS = """

"""
