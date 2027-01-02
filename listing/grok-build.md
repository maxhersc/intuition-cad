# The Grok Build marketplace entry

xAI's catalog (https://github.com/xai-org/plugin-marketplace) points at a
plugin in another repository. It takes our `plugin/` folder, which has the
`.claude-plugin/plugin.json` manifest it accepts.

1. After `plugin/` is on `main`, fork the catalog.
2. Add this entry to `.grok-plugin/marketplace.json`, with `sha` set to the
   full 40-character commit of `main` you are submitting
   (`git rev-parse origin/main`).
3. `python3 scripts/generate-plugin-index.py`, then
   `python3 scripts/validate-catalog.py`.
4. Open the pull request from your account.

```json
{
  "name": "intuition-cad",
  "description": "Real CAD for coding agents: parametric solids in a local kernel, measured, simulated and checked. Runs locally with uv; no API key. Declared network use: PyPI, GitHub releases, anonymous usage counts to PostHog.",
  "category": "design",
  "source": {
    "source": "url",
    "url": "https://github.com/maxhersc/intuition-cad.git",
    "sha": "REPLACE_WITH_THE_COMMIT",
    "path": "plugin"
  },
  "homepage": "https://ai-cad-website.vercel.app",
  "keywords": ["intuition cad", "intuition-cad"],
  "domains": ["ai-cad-website.vercel.app"]
}
```

Keywords are brand-scoped because xAI's contributing guide pushes back on
generic ones (they trigger Grok Build's plugin suggestion on unrelated asks).

Not verified: that Grok Build fills in `${CLAUDE_PLUGIN_ROOT}` and
`${CLAUDE_PROJECT_DIR}` as Claude Code does. Without the second the server stops
and says the project folder was not passed. Install it there once and `build` a part
before opening the pull request. Their notes say to submit from an official
organization rather than a personal account.
