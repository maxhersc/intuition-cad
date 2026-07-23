"""
geometryAgent — writes the Fusion API script that builds the geometry.

Pipeline position:
    partPlan + parameters → [geometryAgent] → fusionBridge → fusion360Model
                          → screenshotCapture → analysisAgent

Node schema
    id                  : geometryAgent
    input requirements  : partPlan, parameters
    output artifacts    : Fusion API Python script (executed via fusionBridge)
    dependencies        : designPlannerAgent (partPlan, parameters)
    can pause the user  : yes — may pause the process to query the user

INSTRUCTIONS below is the system message sent to this agent. It is left blank
on purpose — fill it in to teach geometryAgent its job.
"""

NAME = "geometryAgent"

INSTRUCTIONS = """

"""
