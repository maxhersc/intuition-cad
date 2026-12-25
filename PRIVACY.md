# Privacy

Intuition CAD runs on your machine. Your designs, prompts and project files are
never sent to us.

## Anonymous usage counts

An installed copy counts how it is used, so we know how many people use it and
what breaks. It is on by default, and no count is sent before this notice has been given:

- `install` says so when it runs.
- If your client was set up another way (the MCP Registry, or an entry you added
  yourself), Intuition CAD's first answer in your client says so, once, and asks
  the agent to tell you (what it passes on is up to the agent). No count leaves your machine for at least 30 seconds
  after that; then the counts of that session, from its start, are sent.

| Event | When | What is in it |
|---|---|---|
| `server started` | your client starts Intuition CAD | the client (Claude Code, Cursor, ...; a name not on our list is sent as `other`) |
| `tool used` | from 30 seconds after it starts, then every 5 minutes, and when it stops | a tool's name (`build`, `check`, ...), the client, how many calls, how many answered an error, how many seconds |

Both also carry a random id made on your machine, Intuition CAD's version, your
operating system, its processor type (`arm64`) and Python's version.

**Never sent:** designs, prompts, what a tool was asked or answered, error
messages, names of files, folders or projects, your name, account or machine name.

The counts are stored by [PostHog](https://posthog.com) in the US. PostHog sees
the IP address a message comes from, as any website does; we ask it not to look
up your location.

### Turn it off

```bash
uvx intuition-cad telemetry off
```

`AI_CAD_TELEMETRY=0` or `DO_NOT_TRACK=1` in the environment does the same.
`telemetry status` says whether it is on, and `telemetry on` turns it back on
under a new random id. The code is one file, `telemetry.py`.

## Other network use

- `install` and `update` download from PyPI, and the CAD kernel from FreeCAD's
  GitHub releases.
- An installed copy asks PyPI at most once a day whether a newer version exists
  (`AI_CAD_UPDATE_CHECK=0` stops it). When one does, it downloads and installs
  it from PyPI for your next session (`uvx intuition-cad auto-update off` stops that).
- The `search` and `fetch` tools reach the web when your client calls them.

Your coding tool (Claude Code, Cursor, ...) has its own privacy policy: it sends
your conversation, including what Intuition CAD answers, to its model.
