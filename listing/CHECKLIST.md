# Listing Intuition CAD: the checklist

Everything here is PREPARED, nothing is submitted. The owner submits each one.
Written 2026-12-13 for version 0.3.1, updated 2026-12-14 for 0.5.0 (the wheel
`https://github.com/maxhersc/intuition-cad/releases/download/v0.5.0/intuition_cad-0.5.0-py3-none-any.whl`).

## The files

| File | For |
|---|---|
| `mcp-registry/server.json` | The official MCP Registry (registry.modelcontextprotocol.io), as a PyPI package. Validated against the 2025-12-11 schema. |
| `smithery/smithery.yaml` | Smithery. A DRAFT: smithery.ai could not be reached from the session that wrote it. |
| `claude-directory.md` | Anthropic's connectors directory, and any directory that asks for a name, summary, description, data handling, setup and example prompts. |
| `pitch.md` | One paragraph and three bullets for every awesome list and directory, and the awesome-mcp-servers line. |
| `../examples/*/picture.png` | Five 640 x 480 pictures drawn by the server's own `render`. |

## Decisions only the owner can make, before most of this

1. **Open source or not.** Most directories list servers with a PUBLIC source
   repository. `maxhersc/intuition-cad` is public but (as far as this repository
   says) holds releases, not the source, and the licence is proprietary. The
   awesome-mcp-servers list says, in its CONTRIBUTING.md: "This list is for
   servers with a public GitHub repository — something you install and run
   yourself." Decide whether the release repository with a README counts, or
   whether the source goes public first.
2. **PyPI.** The official MCP Registry cannot point at a wheel on a GitHub
   release (below). Publishing `intuition-cad` to PyPI unblocks it; so does an
   MCPB bundle.
3. **A logo.** Cline's marketplace asks for a 400 x 400 PNG. The README's
   **Brand** section has the mark; no 400 x 400 PNG is in the repository.

## Each destination

### 1. Official MCP Registry: BLOCKED until PyPI or an MCPB bundle

- URL: https://registry.modelcontextprotocol.io (docs:
  https://github.com/modelcontextprotocol/registry/tree/main/docs).
- What it accepts: package types `npm`, `pypi`, `nuget`, `cargo`, `oci` and
  `mcpb`. The registry hosts metadata only and points at a package in one of
  those registries. **A plain wheel at a GitHub release URL is not one of
  them**: only an `mcpb` package may be a file at a GitHub (or GitLab) release
  URL, and that URL must contain the string "mcp" and the entry must carry the
  file's `fileSha256`.
- `mcp-registry/server.json` is written for the PyPI route (`registryType`
  `pypi`, `identifier` `intuition-cad`, `runtimeHint` `uvx`, argument `serve`).
  It validates against
  https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json.
- What the owner does (PyPI route):
  1. Publish `intuition-cad` 0.5.0 to PyPI (`uv build --wheel`, then
     `uv publish`), with this line in the README PyPI shows (the package's
     long description), which is how the registry proves the package is yours:
     `<!-- mcp-name: io.github.maxhersc/intuition-cad -->`.
     Today `pyproject.toml` sets no `readme`, so the line has nowhere to go
     until it does.
  2. Install `mcp-publisher` (https://github.com/modelcontextprotocol/registry/releases/latest).
  3. `mcp-publisher login github` as `maxhersc` (the name must start with
     `io.github.maxhersc/`).
  4. From `listing/mcp-registry/`: `mcp-publisher validate`, then
     `mcp-publisher publish`.
  5. Check: `curl "https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.maxhersc/intuition-cad"`.
- The MCPB route instead: build a `.mcpb` bundle (https://github.com/modelcontextprotocol/mcpb;
  its manifest supports `server.type` `uv`, with a `pyproject.toml` in the bundle),
  attach it to the GitHub release under a name containing "mcp" (for example
  `intuition-cad-mcp-0.5.0.mcpb`), and replace the package in `server.json` with
  `registryType` `mcpb`, `identifier` the asset's URL, and `fileSha256` its
  SHA-256. Not prepared here: no bundle exists, and the kernel (about 1 GB,
  downloaded on first install) is not something a bundle carries.
- Each new version: bump `version` in both places in `server.json` and publish again.

### 2. Smithery: DRAFT, NOT VERIFIED

- URL: https://smithery.ai (docs: https://smithery.ai/docs).
- `smithery/smithery.yaml` is the long-standing local stdio form (start
  `uvx --from <wheel URL> intuition-cad serve`, no configuration). smithery.ai
  could not be reached from the writing session (the host did not resolve), so
  check its current docs first: whether it still lists local-only servers,
  whether it needs a public source repository, and the current file format.
- What the owner does: read the docs, fix the file if needed, put it at the
  root of the repository Smithery is pointed at, sign in with GitHub, submit.

### 3. Anthropic's connectors directory

- URL: the submission page linked from Anthropic's help centre (support.claude.com);
  the article could not be reached from the writing session, so its current form
  fields and rules were not read.
- Text: `claude-directory.md` (name, summary under 100 characters, description,
  data handling, setup, example prompts). Pictures: `examples/*/picture.png`.
- What is already true and a reviewer is likely to ask about: every tool has an
  explicit `readOnlyHint` (`athena_mcp.ANNOTATIONS`, pinned by
  `tests/test_athena_mcp.py`); no API key; anonymous usage counts, on by default and off in one command
  (`PRIVACY.md`, which is also the privacy policy to link); the network use is
  listed in `claude-directory.md`.
- What the owner does: find the current submission page, check whether a local
  server must be packaged as an MCPB desktop extension (the same bundle as the
  registry's MCPB route), whether a privacy policy URL is needed (`PRIVACY.md` on GitHub),
  then submit.

### 4. awesome-mcp-servers (punkpeye): needs a public repo and a Glama listing

- URL: https://github.com/punkpeye/awesome-mcp-servers (CONTRIBUTING.md).
- Line: in `pitch.md` (legend 🐍 Python, 🏠 local, 🍎 macOS, 🐧 Linux; no 🪟 yet:
  Windows (x86_64) is supported from 0.4.0 but has not yet run on a real Windows machine (`docs/WINDOWS.md`), so add 🪟 only once it has). Category: none is CAD; "Art & Culture"
  and "Architecture & Design" are the candidates. Check where the other CAD
  servers sit and keep alphabetical order.
- Blockers: the list is for servers with a public GitHub repository (decision 1);
  and "PRs must include a backlink to your https://glama.ai/mcp/servers MCP
  server listing", so list on Glama first (5).
- What the owner does: fork, add the line, open a pull request from their own
  account.

### 5. Glama, mcp.so, PulseMCP, mcpservers.org

- https://glama.ai/mcp/servers, https://mcp.so, https://www.pulsemcp.com,
  https://mcpservers.org. None could be reached from the writing session, so
  their submission rules were not read. Each takes a repository URL and a short
  description: use `pitch.md`'s paragraph. Glama is needed for (4).

### 6. Cline MCP marketplace

- URL: https://github.com/cline/mcp-marketplace (an issue on
  https://github.com/cline/mcp-marketplace/issues/new?template=mcp-server-submission.yml).
- Asks for: the GitHub repository URL, a 400 x 400 PNG logo (decision 3), a
  reason, and confirmation that Cline set the server up from the README alone.
- What the owner does: make the logo, test the README's install line in Cline,
  open the issue.

## Before submitting anywhere

- [ ] Open-source decision made (1).
- [ ] The release repository `maxhersc/intuition-cad` has a README with the
      install line, a picture and the examples (README.md's **Examples** and
      **Where to find it** sections can be copied).
- [ ] PyPI published, or an MCPB bundle built (2), for the registry.
- [ ] `server.json`'s versions match the release being listed.
- [ ] A 400 x 400 logo (3), for Cline.
- [ ] Smithery's and Anthropic's current docs read (2, 3).
- [ ] Glama listing made before the awesome-mcp-servers pull request (4, 5).
