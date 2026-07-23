"""
critiqueAgent — on a failed check, proposes how to improve the design.

Pipeline position (runs inside both review loops, on analysisAgent = N):
    analysisAgent [N] → [critiqueAgent] → improvementProposals → iterate
                      → fusionBridge → screenshotCapture → analysisAgent

Node schema
    id                  : critiqueAgent
    input requirements  : failed render + analysisAgent verdict
    output artifacts    : improvementProposals
    dependencies        : analysisAgent
    can pause the user  : yes — may pause the process to query the user

INSTRUCTIONS below is the system message sent to this agent. It is left blank
on purpose — fill it in to teach critiqueAgent its job.
"""

NAME = "critiqueAgent"

INSTRUCTIONS = """

"""
