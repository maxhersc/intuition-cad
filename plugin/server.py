"""Start Intuition CAD's MCP server from the plugin's locked environment."""
import os
import sys

from intuition_cad.cli import main

# `uv run --directory` started this in the plugin's own folder. The server's
# project is the folder the person works in, which .mcp.json passes.
project = sys.argv[1] if len(sys.argv) > 1 else ""
if not os.path.isdir(project):
    sys.exit(f"Intuition CAD: the client did not pass the project folder (got {project!r}).")
os.chdir(project)

sys.exit(main(["serve"]))
