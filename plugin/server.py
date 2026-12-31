"""Start Intuition CAD's MCP server from the plugin's locked environment."""
import os
import sys

from intuition_cad.cli import main

# `uv run --directory` started this in the plugin's own folder. The server's
# project is the folder the person works in, so go back there.
project = os.environ.get("CLAUDE_PROJECT_DIR") or os.environ.get("PWD")
if project and os.path.isdir(project):
    os.chdir(project)

sys.exit(main(["serve"]))
