"""
designPlannerAgent — turns the requirements into a build plan + parameters.

Pipeline position:
    requirementsAgent → [designPlannerAgent] → partPlan + parameters → geometryAgent

Node schema
    id                  : designPlannerAgent
    input requirements  : requirements (from requirementsAgent)
    output artifacts    : partPlan, parameters
    dependencies        : requirementsAgent
    can pause the user  : yes — may pause the process to query the user

INSTRUCTIONS below is the system message sent to this agent. It is left blank
on purpose — fill it in to teach designPlannerAgent its job.
"""

NAME = "designPlannerAgent"

INSTRUCTIONS = """

"""
