# Listing Intuition CAD: what to submit, in order

Everything here is ready; the owner submits each one from their own GitHub
login. Updated 2026-12-21 for 0.6.12. The release script keeps the version in
`claude-directory.md`, `mcp-registry/server.json` and `smithery/smithery.yaml`
in step with each release.

## The files

| File | For |
|---|---|
| `mcp-registry/server.json` | The official MCP Registry, as the PyPI package `intuition-cad`, run with `uvx intuition-cad serve`. |
| `mcp-registry/SECURITY.md`, `mcp-registry/LICENSE.md` | HOL's scan, which reads that folder as a package of its own. |
| `smithery/smithery.yaml` | Smithery: the local stdio form, run from PyPI. |
| `claude-directory.md` | Anthropic's connectors directory, and any directory that asks for a name, a summary, a description, data handling, setup and example prompts. |
| `pitch.md` | One paragraph and three bullets for every list and directory, and the awesome-mcp-servers line. |
| `openai-request.md` | The request to OpenAI for a local server to be let in. |
| `grok-build.md` | The entry for xAI's Grok Build marketplace. |
| `../antigravity-plugin/` | The plugin for Google Antigravity's marketplace. |
| `../plugin/` | The plugin Anthropic's directory takes. |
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

Listed, and claimed on 2026-12-22 (rated A). Its **Admin** tab holds the
profile (description, categories), re-syncs and the container build. The badge
in the README is the backlink awesome-mcp-servers checks for.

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

Listed (seen in its catalog 2027-01-02). Its scan must score 75 or more; ours
scores 100, and `.github/workflows/hol-plugin-scanner.yml` runs it on every pull
request (HOL takes 10% off the trust score of a repository that does not). It
scans `plugin/` and `mcp-registry/` as packages of their own, which is why each
has its own `SECURITY.md` and licence, and `plugin/` a Dependabot file. To run
it here: `pipx run plugin-scanner scan .`. Its public security score also runs
Cisco's `mcp-scanner` over `plugin/`, which the workflow does not: one high
finding there (an `os.environ` in `server.py` was one) caps the score at 69. With
`cisco-ai-mcp-scanner` installed beside the scanner:
`plugin-scanner scan . --ecosystem mcp --cisco-mcp-scan on`. HOL's other route, its agent registry
(`/api/v1/register`), is for hosted agents and is not used.

### 5. Smithery (smithery.ai)

Sign in with GitHub and add the server from the repository. Its documentation
was not readable from outside, so check its current format for a local stdio
server against `smithery/smithery.yaml` before sending.

### 6. mcp.so, mcpservers.org

Each takes the repository URL and a short description: the paragraph from
`pitch.md`.

### 7. Anthropic's directory (the list inside the Claude apps)

A local server is listed only inside a plugin (MCPB desktop extensions are no
longer accepted): the plugin is `plugin/` here. Checked 2026-12-31 against
https://claude.com/docs/plugins/submit and its pre-submission checklist.

1. At claude.ai, on a paid plan, connect the GitHub account that can push here.
2. https://claude.ai/directory/manage, **Submit new**, **Plugin bundle**.
3. Repository `maxhersc/intuition-cad`, plugin path `plugin`, branch `main`.
4. The text is `claude-directory.md`; `PRIVACY.md` is the privacy policy. It
   sends anonymous usage counts to PostHog: say so on the data handling step.
5. The icon is `plugin/.claude-plugin/icon.png`. It can only be set the first
   time the plugin is saved, so look at it before saving.

Expect a reviewer to hold it: every `uv run` plugin is held. The checklist
allows PyPI packages to organizations with Verified status and does not say
what happens without it; the portal's Validate step will. A plugin loads this
server in Claude Code and Cowork, not in chat.

### 8. OpenAI's directory (the list inside ChatGPT and Codex)

Not open to submit: a plugin with a local server is taken from approved
partners only. Send `openai-request.md` to ask. OpenAI's own pages could not be
read from here; this is from search results quoting
https://developers.openai.com/plugins/deploy/submission (2026-12-31).

### 9. Google Antigravity Marketplace

The plugin is `antigravity-plugin/`. Submit it on the Antigravity Marketplace
partner intake form, https://forms.gle/2EX5RFYPoJe1UgxR9 (the address is from
another project's pull request, ngrok/skills #47: check it is Google's before
filling it in). First `agy plugin validate --strict antigravity-plugin` on a
machine with Antigravity, and add it there once to see which folder the server
starts in: that is not verified. Every example read was a hosted server, so a
local one may be turned down.

### 10. xAI: the Grok Build plugin marketplace

Submitted by pull request to https://github.com/xai-org/plugin-marketplace,
not a form: `grok-build.md` has the entry and the steps.

The lists inside grok.com and Grok Bot take servers at a public web address
only, which this is not.

### Meta

Nothing to submit. Meta's connector directories ask for a hosted HTTPS server
(from search results; its pages were not read), which this is not.

## When the domain arrives

Change `websiteUrl` in `server.json` and the address in `claude-directory.md`,
and publish the registry entry again; the other listings link the repository.
