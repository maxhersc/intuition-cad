# Listing Intuition CAD: what to submit, in order

Everything here is ready; the owner submits each one from their own GitHub
login. Updated 2026-12-21 for 0.6.12. The release script keeps the version in
`claude-directory.md`, `mcp-registry/server.json` and `smithery/smithery.yaml`
in step with each release.

## The files

| File | For |
|---|---|
| `mcp-registry/server.json` | The official MCP Registry, as the PyPI package `intuition-cad`, run with `uvx intuition-cad serve`. |
| `smithery/smithery.yaml` | Smithery: the local stdio form, run from PyPI. |
| `claude-directory.md` | Anthropic's connectors directory, and any directory that asks for a name, a summary, a description, data handling, setup and example prompts. |
| `pitch.md` | One paragraph and three bullets for every list and directory, and the awesome-mcp-servers line. |
| `logo-400.png` | The logo at 400 x 400, the website's, for Cline and any directory that asks for one. |
| `../llms-install.md` | How an agent installs it (Cline reads it when it sets a server up). |
| `../examples/*/picture.png` | Five 640 x 480 pictures drawn by the server's own `render`. |

## In this order

### 1. The official MCP Registry (registry.modelcontextprotocol.io)

Listed as `io.github.maxhersc/intuition-cad`, a name tied to the GitHub
account, so it never changes when the domain arrives. PyPI is the package;
the README carries the line that proves the package is ours
(`<!-- mcp-name: io.github.maxhersc/intuition-cad -->`), on PyPI from the
release after 2026-12-21.

1. Install the publisher: `brew install mcp-publisher`.
2. `cd listing/mcp-registry`, then `mcp-publisher login github` (enter the code it
   prints at https://github.com/login/device).
3. `mcp-publisher validate`, then `mcp-publisher publish`.
4. Check: `curl "https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.maxhersc/intuition-cad"`.

Published 2026-12-21 (0.6.13). Each release since publishes its new version
there by itself (the `registry` job of `.github/workflows/release.yml`, logged
in by GitHub's own token for the workflow); if that job fails, `mcp-publisher
publish` from this folder does it by hand. Many directories (PulseMCP
among them) read from the registry, so this one comes first.

### 2. Glama (glama.ai/mcp/servers/maxhersc/intuition-cad)

Already listed (Glama found the repository itself, seen 2026-12-22). Claim it
from its **Admin** tab by signing in with GitHub as the repository's owner; that
opens the profile (description, categories), re-syncs and the container build.

### 3. awesome-mcp-servers (github.com/punkpeye/awesome-mcp-servers)

Fork it, add the line from `pitch.md` in the right category in alphabetical
order (no category is CAD: look where the other CAD servers sit; "Art &
Culture" and "Architecture & Design" are the candidates), include the Glama
link in the pull request, and open it from your account.

### 4. Cline's MCP marketplace (github.com/cline/mcp-marketplace)

Open an issue with the submission template: the repository URL,
`logo-400.png`, and a reason (the paragraph from `pitch.md`). They ask that
Cline can set the server up from the README and `llms-install.md` alone, so try
that in Cline first.

### HOL (github.com/hashgraph-online/awesome-ai-plugins, shown at hol.org/registry/plugins)

A pull request adding the line from `pitch.md` under **Tools & Integrations**,
alphabetically. Its author must have starred that repository, and HOL's own
scan of ours must score 75 or more. HOL's other route, its agent registry
(`/api/v1/register`), is for hosted agents and is not used.

### 5. Smithery (smithery.ai)

Sign in with GitHub and add the server from the repository. Its documentation
was not readable from outside, so check its current format for a local stdio
server against `smithery/smithery.yaml` before sending.

### 6. mcp.so, mcpservers.org

Each takes the repository URL and a short description: the paragraph from
`pitch.md`.

### 7. Anthropic's connectors directory

The text is `claude-directory.md` and the pictures are `examples/*/picture.png`;
`PRIVACY.md` on GitHub is the privacy policy. Every tool has an explicit
`readOnlyHint`, no API key is needed, and the network use is listed. Find the
current submission page in Anthropic's help centre and check whether a local
server must be sent as an MCPB desktop extension.

## When the domain arrives

Change `websiteUrl` in `server.json` and the address in `claude-directory.md`,
and publish the registry entry again; the other listings link the repository.
