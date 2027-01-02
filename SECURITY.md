# Security

## Supported versions

The latest release on [PyPI](https://pypi.org/project/intuition-cad/) gets
fixes. An installed copy updates itself for the next session unless you turned
that off.

## Reporting a vulnerability

Please do not put the details in a public issue.

1. Use **Report a vulnerability** on the repository's
   [Security page](https://github.com/maxhersc/intuition-cad/security).
2. If that button is not there, open an
   [issue](https://github.com/maxhersc/intuition-cad/issues) that says only that
   you have a security report, and you will be given a private way to send it.

Say which version and operating system, what happens, and how to make it happen
again.

## What to know about it

- It is a local server. It runs on your computer as you, started by your MCP
  client, and needs no API key.
- A design program is checked before it runs and can reach geometry and
  computation only. This is a fence against an agent wandering, **not a security
  boundary**: do not build a design file you do not trust.
- `run_code`, and a simulation with a controller, run your project's own Python
  with no fence at all.
- The design page listens on 127.0.0.1 only and refuses a request without its
  token.
- What is sent over the network is in [PRIVACY.md](PRIVACY.md).
