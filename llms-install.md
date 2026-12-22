# Installing Intuition CAD (for an AI agent setting it up)

Intuition CAD is a local stdio MCP server, published on PyPI as
`intuition-cad`. There is nothing to clone or build.

1. Make sure `uv` is installed (`uvx --version`). If it is not:
   `curl -LsSf https://astral.sh/uv/install.sh | sh` (macOS or Linux).
2. Download the CAD kernel once (80 to 130 MB; FreeCAD 1.1, cut down to the
   files it uses):
   ```bash
   uvx intuition-cad kernel
   ```
3. Add the server to the MCP settings:
   ```json
   {
     "mcpServers": {
       "intuition-cad": {
         "command": "uvx",
         "args": ["intuition-cad", "serve"]
       }
     }
   }
   ```
   No API key and no environment variables are needed.
4. Check it: `uvx intuition-cad doctor` says whether everything is in place, and
   `uvx intuition-cad try` builds a sample part in about 15 seconds.

The server treats the folder it is started in as the project: designs are
written to `parts/` and outputs to `build/`.
