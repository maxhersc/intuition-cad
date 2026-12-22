"""Where each MCP client keeps its servers, and how `install` / `uninstall`
edit those files (`athena_mcp_cli.py`; Claude Code and Claude Desktop stay
there, this module holds the clients that are a file to edit).

EVERY EDIT IS A MERGE: the file is read and parsed first (a file that does not
parse is REFUSED, said, and left exactly as it is), only this server's own
entry is added, replaced or removed, every other server and setting is kept,
the old file is copied to `<file>.bak` beside it, and the new text is written
atomically. A file that does not exist is created with only this server.

Each client's file and schema, and where it was read:

* VS Code (GitHub Copilot). Read 2026-12-13 from the official docs' source,
  github.com/microsoft/vscode-docs `docs/agents/reference/mcp-configuration.md`
  at commit 4a7b499 (2026-12-11), published as
  https://code.visualstudio.com/docs/agents/reference/mcp-configuration
  (that host was refused by this session's network, so the page itself was not
  loaded). "Use a server across your workspaces: `$COPILOT_HOME/mcp-config.json`,
  or `~/.copilot/mcp-config.json` when `COPILOT_HOME` is unset"; "Share server
  definitions with your team: `.mcp.json` at the workspace root"; "Both files use
  a top-level `mcpServers` object"; `type` is "`stdio` for a command"; and "For
  new Copilot configurations, use these native destinations, not
  `.vscode/mcp.json` or profile `mcp.json`. Those files use the deprecated Local
  harness's ... `servers` format." So this writes the native files and never
  `.vscode/mcp.json`. The workspace-root `.mcp.json` is the same file and format
  Claude Code reads for a project.
* OpenAI Codex CLI. Read 2026-12-13 from github.com/openai/codex at commit
  ef5c017 (2026-12-13): `codex-rs/config/src/mcp_types_tests.rs` parses
  `[mcp_servers.<name>]` with `command`, `args`, `env`, `cwd`, and the config
  lives at `$CODEX_HOME/config.toml` (`codex-rs/config/src/state.rs`), whose
  default is `~/.codex`. The published page, https://developers.openai.com/codex/mcp,
  was refused by this session's network. Codex has no project-level file here.
* Cursor: `~/.cursor/mcp.json` (user) and `<project>/.cursor/mcp.json`, a
  top-level `mcpServers` object of `{command, args, env}`. Its page,
  https://cursor.com/docs/context/mcp (formerly
  https://docs.cursor.com/context/model-context-protocol), was refused by this
  session's network on 2026-12-13: NOT RE-READ; this is the format as it stood
  through 2025-2026 and must be checked against the page before a release.
* Windsurf: `~/.codeium/windsurf/mcp_config.json`, a top-level `mcpServers`
  object of `{command, args, env}`; user level only. Its page,
  https://docs.windsurf.com/windsurf/cascade/mcp, was refused by this session's
  network on 2026-12-13: NOT RE-READ, as for Cursor.

Codex's TOML is edited AS TEXT so the person's comments and layout survive:
the `[mcp_servers.<name>]` table (and any `[mcp_servers.<name>.*]` sub-table) is
cut out and a fresh one appended; the result must parse with `tomllib` and hold
exactly this entry, or nothing is written. A server written in another form
(an inline table under `[mcp_servers]`) is refused with a sentence, never
rewritten.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

import portable

#: The clients this module writes a file for, in the order `auto` tries them.
FILE_CLIENTS = ("cursor", "vscode", "windsurf", "codex")
LABELS = {"claude-code": "Claude Code", "claude-desktop": "Claude Desktop",
          "cursor": "Cursor", "vscode": "VS Code (Copilot)", "windsurf": "Windsurf",
          "codex": "Codex CLI"}


class ConfigError(Exception):
    """A file this module will not edit, with the sentence that says why."""


@dataclass
class Target:
    client: str
    path: Path
    fmt: str          # "json" or "toml"
    key: str          # the top-level table: mcpServers / mcp_servers
    typed: bool       # the entry carries "type": "stdio"


def home() -> Path:
    return Path(os.path.expanduser("~"))


def codex_home() -> Path:
    named = os.environ.get("CODEX_HOME", "").strip()
    return Path(named).expanduser() if named else home() / ".codex"


def copilot_home() -> Path:
    named = os.environ.get("COPILOT_HOME", "").strip()
    return Path(named).expanduser() if named else home() / ".copilot"


def target(client: str, scope: str = "user", project: Path | None = None) -> Target | None:
    """The file *client* reads at *scope*, or None when it has no such file."""
    project = Path(project or os.getcwd()).expanduser().resolve()
    if client == "cursor":
        base = project if scope == "project" else home()
        return Target(client, base / ".cursor" / "mcp.json", "json", "mcpServers", False)
    if client == "vscode":
        path = (project / ".mcp.json" if scope == "project"
                else copilot_home() / "mcp-config.json")
        return Target(client, path, "json", "mcpServers", True)
    if client == "windsurf":
        if scope == "project":
            return None
        return Target(client, home() / ".codeium" / "windsurf" / "mcp_config.json",
                      "json", "mcpServers", False)
    if client == "codex":
        if scope == "project":
            return None
        return Target(client, codex_home() / "config.toml", "toml", "mcp_servers", False)
    return None


def present(client: str) -> str | None:
    """Why *client* looks installed here (its program on PATH or its own
    folder in the home folder), else None. A guess, said as one."""
    found = {
        "cursor": (("cursor",), (home() / ".cursor",)),
        "vscode": (("code", "code-insiders", "copilot"), (copilot_home(),)),
        "windsurf": (("windsurf",), (home() / ".codeium" / "windsurf",)),
        "codex": (("codex",), (codex_home(),)),
    }.get(client)
    if not found:
        return None
    programs, folders = found
    for program in programs:
        where = shutil.which(program)
        if where:
            return f"`{program}` at {where}"
    for folder in folders:
        if folder.is_dir():
            return f"{folder} exists"
    return None


def entry_for(t: Target, entry: dict) -> dict:
    out = {"type": "stdio"} if t.typed else {}
    out.update({"command": entry["command"], "args": list(entry["args"])})
    if entry.get("env"):
        out["env"] = dict(entry["env"])
    # What a person added to their own entry (a `cwd`, a timeout) is kept.
    out.update({k: v for k, v in entry.items() if k not in out and k != "env"})
    return out


# ── JSON ──────────────────────────────────────────────────────────────────

def _read_json(path: Path, key: str) -> dict:
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8")
    if not text.strip():
        return {}
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ConfigError(f"{path} is not valid JSON ({exc}); it was left exactly as "
                          "it is. Fix or move it, then run this again.") from None
    if not isinstance(data, dict):
        raise ConfigError(f"{path} does not hold a JSON object; it was left as it is.")
    if key in data and not isinstance(data[key], dict):
        raise ConfigError(f"{path}: `{key}` is not an object; it was left as it is.")
    return data


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".bak"))
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    portable.replace(tmp, path)


# ── TOML (Codex) ──────────────────────────────────────────────────────────

_HEADER = re.compile(r"^\s*\[\[?\s*(?P<key>[^\]]+?)\s*\]\]?\s*(#.*)?$")


def _key_parts(key: str) -> list[str]:
    """`mcp_servers."intuition-cad".env` -> ['mcp_servers', 'intuition-cad', 'env']."""
    parts, buf, quote = [], "", None
    for ch in key:
        if quote:
            if ch == quote:
                quote = None
            else:
                buf += ch
        elif ch in "\"'":
            quote = ch
        elif ch == ".":
            parts.append(buf.strip())
            buf = ""
        else:
            buf += ch
    parts.append(buf.strip())
    return parts


def _cut_table(text: str, key: str, name: str) -> str:
    """The text without `[key.name]` and its sub-tables, comments and all else kept."""
    out, skipping = [], False
    for line in text.splitlines(keepends=True):
        m = _HEADER.match(line)
        if m:
            parts = _key_parts(m.group("key"))
            skipping = parts[:2] == [key, name]
        if not skipping:
            out.append(line)
    return "".join(out)


def _toml_value(value) -> str:
    # A JSON string or list of strings is a valid TOML basic string / array.
    return json.dumps(value, ensure_ascii=False)


def _toml_table(key: str, name: str, entry: dict) -> str:
    bare = re.fullmatch(r"[A-Za-z0-9_-]+", name) is not None
    label = name if bare else json.dumps(name)
    lines = [f"[{key}.{label}]",
             f"command = {_toml_value(entry['command'])}",
             f"args = {_toml_value(entry['args'])}"]
    # A table here would not read back, and `register` then writes nothing.
    lines += [f"{json.dumps(k)} = {_toml_value(v)}" for k, v in entry.items()
              if k not in ("command", "args", "env") and not isinstance(v, dict)]
    if entry.get("env"):
        lines.append(f"[{key}.{label}.env]")
        lines += [f"{json.dumps(k)} = {_toml_value(v)}" for k, v in entry["env"].items()]
    return "\n".join(lines) + "\n"


def _read_toml(path: Path) -> tuple[str, dict]:
    if not path.exists():
        return "", {}
    text = path.read_text(encoding="utf-8")
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path} is not valid TOML ({exc}); it was left exactly as "
                          "it is. Fix or move it, then run this again.") from None
    return text, data


def _toml_without(path: Path, key: str, name: str) -> tuple[str, dict, bool]:
    """(text without the entry, its parse, whether the entry was there)."""
    text, data = _read_toml(path)
    had = name in (data.get(key) or {})
    cut = _cut_table(text, key, name)
    try:
        after = tomllib.loads(cut)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: taking out `[{key}.{name}]` would leave text that "
                          f"does not parse ({exc}); nothing was written. Edit it by hand.") from None
    if name in (after.get(key) or {}):
        raise ConfigError(f"{path} defines `{name}` under `[{key}]` in a form this "
                          "command does not edit (an inline table); nothing was written. "
                          f"Edit it by hand, or remove it and run this again.")
    return cut, after, had


# ── the two operations ────────────────────────────────────────────────────

def register(t: Target, name: str, entry: dict) -> str:
    """Add or replace *name* in *t*'s file. Returns what was done, in words;
    raises ConfigError (nothing written) for a file it will not edit."""
    want = entry_for(t, entry)
    if t.fmt == "json":
        data = _read_json(t.path, t.key)
        existed = t.path.exists()
        replaced = name in (data.get(t.key) or {})
        data.setdefault(t.key, {})[name] = want
        _write(t.path, json.dumps(data, indent=2) + "\n")
    else:
        cut, _, replaced = _toml_without(t.path, t.key, name)
        existed = t.path.exists()
        text = (cut.rstrip("\n") + "\n\n" if cut.strip() else "") + _toml_table(t.key, name, want)
        parsed = tomllib.loads(text)
        if (parsed.get(t.key) or {}).get(name) != want:
            raise ConfigError(f"{t.path}: the edited text did not read back as the entry "
                              "written; nothing was written.")
        _write(t.path, text)
    how = "Replaced" if replaced else "Added"
    backup = " (the old file is beside it as .bak)" if existed else " (a new file)"
    return f"{how} `{name}` in {t.path}{backup}."


def unregister(t: Target, name: str) -> str | None:
    """Take *name* out of *t*'s file. Returns what was done, or None when the
    file or the entry is not there; raises ConfigError for a file it will not edit."""
    if not t.path.exists():
        return None
    if t.fmt == "json":
        data = _read_json(t.path, t.key)
        servers = data.get(t.key) or {}
        if name not in servers:
            return None
        del servers[name]
        _write(t.path, json.dumps(data, indent=2) + "\n")
    else:
        cut, _, had = _toml_without(t.path, t.key, name)
        if not had:
            return None
        _write(t.path, cut)
    return f"Removed `{name}` from {t.path} (the old file is beside it as .bak)."


def has(t: Target, name: str) -> bool:
    try:
        if t.fmt == "json":
            return name in (_read_json(t.path, t.key).get(t.key) or {})
        return name in (_read_toml(t.path)[1].get(t.key) or {})
    except ConfigError:
        return False


def read_entry(t: Target, name: str) -> dict | None:
    """The entry *name* has in *t*'s file, or None when it has none; raises
    ConfigError for a file that does not parse."""
    data = _read_json(t.path, t.key) if t.fmt == "json" else _read_toml(t.path)[1]
    entry = (data.get(t.key) or {}).get(name)
    return entry if isinstance(entry, dict) else None


def start_folder_note(client: str) -> str:
    """The server's start folder is the project; say what is known of where
    each client starts it."""
    if client == "vscode":
        return ("VS Code: the server treats the folder it is started in as the project "
                "(not verified here which folder Copilot starts it in).")
    return (f"{LABELS.get(client, client)}: the server treats the folder it is started in as "
            "the project (not verified here which folder this client starts it in).")


if __name__ == "__main__":   # pragma: no cover — a quick look at the paths
    for c in FILE_CLIENTS:
        for s in ("user", "project"):
            t = target(c, s)
            print(f"{c:9} {s:8} {t.path if t else '(none)'}  present: {present(c)}",
                  file=sys.stdout)
