"""
analysisAgent — inspects the render and decides pass / fail (y/n).

Pipeline position (runs at every checkpoint after a build):
    screenshotCapture → [analysisAgent] pass?
        Y → advance to the next stage
        N → critiqueAgent

    Reached after: the geometry build, each geometry iterate, the materials
    build, and each materials iterate.

Node schema
    id                  : analysisAgent
    input requirements  : screenshotCapture (render) + current design state
    output artifacts    : pass/fail verdict (y/n)
    dependencies        : screenshotCapture
    can pause the user  : yes — may pause the process to query the user

INSTRUCTIONS below is the system message sent to this agent. It is left blank
on purpose — fill it in to teach analysisAgent its job.
"""

NAME = "analysisAgent"

INSTRUCTIONS = """

"""
