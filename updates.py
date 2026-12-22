"""Whether a newer Intuition CAD has been released (PACKAGING.md, Updates).

An installed copy (`paths.is_installed`) asks PyPI, AT MOST ONCE A DAY, for
the latest version of the `intuition-cad` package: one anonymous HTTPS GET of
`pypi.org/pypi/intuition-cad/json`, carrying nothing about the person,
the project or a design. The answer is kept in the support folder
(`run/update-check.json`).

AUTOMATIC UPDATES (the owner's choice, 2026-12-20: on, with an off switch). When
that release is newer than the running version and carries this package's wheel,
the server runs the NEW version's `update --auto` in the background, once per
version: it moves every client registered at USER scope to the new version (a
project's own shared `.mcp.json` is left as it is, and nothing is registered that
was not). The running server is not touched; the next session starts on the new
version. The registrations stay pinned, so nothing changes in the middle of a
session and a person can pin one back. What happened is kept in
`run/auto-update.json` and said ONCE PER SESSION, in the first tool answer, for a
day after (`said_this_session`): the agent is told so the person hears it.

    intuition-cad auto-update off | on | status
    AI_CAD_AUTO_UPDATE=0    never updates by itself (the notice still says a newer one)
    AI_CAD_UPDATE_CHECK=0   never asks, so never updates
    AI_CAD_RELEASES_API     another URL to ask (the tests)

Never in a CI job or a benchmark run (`ATHENA_RUN_DIR`), whose version is part of
what is measured.

A checkout never asks: a developer updates with git. A check that fails (no
network, PyPI down) is silent in `project` and said in
`doctor`; the last answer kept is used meanwhile.

`update` (the command) asks now and runs the newer version's own `install`
through `uvx`, so the new version does whatever its install needs.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

import paths

API = "https://pypi.org/pypi/intuition-cad/json"
#: Seconds between two asks.
EVERY_S = 24 * 3600
TIMEOUT_S = 4.0


def enabled() -> bool:
    return paths.is_installed() and os.environ.get("AI_CAD_UPDATE_CHECK", "").strip() != "0"


def cache_path() -> Path:
    return paths.support_dir() / "run" / "update-check.json"


def version_tuple(text: str) -> tuple | None:
    """`v0.3.1` or `0.3.1` -> (0, 3, 1); a pre-release or anything else -> None."""
    found = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", str(text or "").strip())
    return tuple(int(x) for x in found.groups()) if found else None


def _read_cache() -> dict | None:
    try:
        return json.loads(cache_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_cache(info: dict) -> None:
    try:
        cache_path().parent.mkdir(parents=True, exist_ok=True)
        tmp = cache_path().with_suffix(".tmp")
        tmp.write_text(json.dumps(info, indent=2), encoding="utf-8")
        tmp.replace(cache_path())
    except OSError:
        pass


def _fetch(opener=None) -> dict:
    url = os.environ.get("AI_CAD_RELEASES_API", "").strip() or API
    if opener is None:
        ctx = None
        try:
            import web_facts
            ctx = web_facts.tls_context()
        except Exception:   # noqa: BLE001 — the system's own store then
            ctx = None
        request = urllib.request.Request(url, headers={
            "Accept": "application/json", "User-Agent": "intuition-cad"})
        opener = lambda: urllib.request.urlopen(request, timeout=TIMEOUT_S, context=ctx)  # noqa: E731
    with opener() as response:
        return json.loads(response.read().decode("utf-8"))


def _from_release(release: dict) -> dict:
    """The fields kept from PyPI's record of the package: the latest version,
    its wheel (None when PyPI lists none for it), and its page. PyPI holds no
    release notes; the page links to the source repository's releases."""
    import intuition_cad
    version = str((release.get("info") or {}).get("version") or "")
    wanted = intuition_cad.wheel_name(version)
    url = next((f.get("url") for f in release.get("urls") or []
                if f.get("filename") == wanted), None)
    return {"version": version, "url": url, "notes": [],
            "page": f"https://pypi.org/project/{intuition_cad.PACKAGE}/{version}/"}


def latest(force: bool = False, opener=None, now: float | None = None) -> dict | None:
    """The latest release as `{version, url, notes, page, checked, error?}`,
    from the kept answer when it is under a day old, else asked now. None
    when nothing was ever learned. Never raises."""
    now = time.time() if now is None else now
    kept = _read_cache()
    if kept and not force and now - float(kept.get("checked", 0)) < EVERY_S:
        return kept
    try:
        info = {**_from_release(_fetch(opener)), "checked": now}
    except Exception as exc:   # noqa: BLE001 — a failed check says so, never raises
        if kept:
            return {**kept, "error": f"{type(exc).__name__}: {exc}"}
        return {"version": None, "url": None, "notes": [], "checked": now,
                "error": f"{type(exc).__name__}: {exc}"}
    _write_cache(info)
    return info


def newer(info: dict | None, current: str) -> bool:
    if not info or not info.get("url"):
        return False
    got, have = version_tuple(info.get("version")), version_tuple(current)
    return bool(got and have and got > have)


def install_command(info: dict) -> str:
    import intuition_cad
    return intuition_cad.command("install", info["version"])


def update_command() -> str:
    """`update` from the RUNNING version's wheel: it asks, then runs the
    newer one's install."""
    import intuition_cad
    return intuition_cad.command("update", intuition_cad.__version__)


#: How long the line about an update that was made is said, once per session.
SAY_FOR_S = 24 * 3600
#: How long the new version's `update --auto` may take (it may download the wheel).
RUN_S = 300
OFF_WORDS = ("0", "off", "false", "no")


def state_path() -> Path:
    return paths.support_dir() / "run" / "auto-update.json"


def _state() -> dict:
    try:
        data = json.loads(state_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> bool:
    try:
        path = state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)
        return True
    except OSError:
        return False


def why_manual() -> str:
    """Why this copy does not update itself, in words, or "" when it does."""
    if not enabled():
        return ("this is a checkout, updated with git" if not paths.is_installed()
                else "AI_CAD_UPDATE_CHECK=0 stops the check")
    if os.environ.get("AI_CAD_AUTO_UPDATE", "").strip().lower() in OFF_WORDS:
        return "AI_CAD_AUTO_UPDATE turns it off"
    if _state().get("off"):
        return "you turned it off"
    if os.environ.get("CI", "").strip().lower() not in ("", "0", "false"):
        return "this is a CI job"
    if os.environ.get("ATHENA_RUN_DIR", "").strip():
        return "this is a benchmark run"
    return ""


def notice(current: str | None = None, now: float | None = None) -> str:
    """One line about updates, else "". Asks nothing: `warm` keeps the answer
    fresh. An update made (or being made) by itself is said for a day; one that
    is not made by itself is said with the command that makes it."""
    if not enabled():
        return ""
    import intuition_cad
    current = current or intuition_cad.__version__
    now = time.time() if now is None else now
    info, state = _read_cache(), _state()
    off = " To stop updates by themselves: uvx intuition-cad auto-update off"
    got = state.get("version")
    if got and state.get("ok") and now - float(state.get("at", 0)) < SAY_FOR_S:
        if got == current:
            return (f"Update: Intuition CAD updated itself to {got} (from {state.get('from')})."
                    + off)
        if version_tuple(got) and version_tuple(current) and version_tuple(got) > version_tuple(current):
            return (f"Update: Intuition CAD {got} is installed and starts with the next "
                    f"session; this one runs {current}." + off)
    if not newer(info, current):
        return ""
    what = f" ({info['notes'][0]})" if info.get("notes") else ""
    if got == info["version"] and state.get("running") and now - float(state.get("at", 0)) < RUN_S:
        return f"Update: Intuition CAD {got} is being installed in the background."
    failed = (f" Updating by itself failed: {state.get('why')}."
              if got == info["version"] and state.get("ok") is False else "")
    why = why_manual()
    return (f"Update: Intuition CAD {info['version']} is released (this is {current}){what}."
            f"{failed} To install it, run: {install_command(info)}"
            + (f"  (it does not update by itself: {why})" if why and not failed else ""))


def _uvx() -> str | None:
    found = shutil.which("uvx")
    if found:
        return found
    for folder in ([Path(os.environ["UV"]).parent] if os.environ.get("UV") else []) + [
            Path.home() / ".local" / "bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin")]:
        if os.access(folder / "uvx", os.X_OK):
            return str(folder / "uvx")
    return None


def auto_update(info: dict | None, current: str | None = None, run=subprocess.run,
                now: float | None = None) -> str:
    """Run the newer release's `update --auto` once per version, when this copy
    updates itself. Returns what was done in words ("" for nothing). Never raises."""
    import intuition_cad
    current = current or intuition_cad.__version__
    now = time.time() if now is None else now
    if why_manual() or not newer(info, current):
        return ""
    state = _state()
    if state.get("version") == info["version"] and (
            not state.get("running") or now - float(state.get("at", 0)) < RUN_S):
        return ""                      # tried, or another server is trying now
    lock = state_path().with_suffix(".lock")
    try:
        lock.parent.mkdir(parents=True, exist_ok=True)
        if lock.exists() and now - lock.stat().st_mtime > RUN_S:
            lock.unlink()
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
    except OSError:
        return ""
    try:
        base = {"off": False} if not state.get("off") else {"off": True}
        _save({**base, "version": info["version"], "from": current, "at": now, "running": True})
        uvx = _uvx()
        if not uvx:
            ok, why = False, "uvx was not found"
        else:
            try:
                done = run([uvx, f"{intuition_cad.PACKAGE}@{info['version']}", "update", "--auto"],
                           capture_output=True, text=True, timeout=RUN_S,
                           cwd=str(paths.support_dir()), stdin=subprocess.DEVNULL)
                out = ((done.stdout or "") + (done.stderr or "")).strip()
                ok = done.returncode == 0
                why = "" if ok else (out.splitlines()[-1] if out else f"exit {done.returncode}")
            except (OSError, subprocess.SubprocessError) as exc:
                ok, why = False, f"{type(exc).__name__}: {exc}"
        _save({**base, "version": info["version"], "from": current, "at": time.time(),
               "ok": ok, **({"why": why} if why else {})})
        return (f"updated the clients to {info['version']}" if ok
                else f"could not update to {info['version']}: {why}")
    finally:
        try:
            lock.unlink()
        except OSError:
            pass


def command(action: str) -> int:
    """`intuition-cad auto-update off | on | status`."""
    if action in ("off", "on"):
        if not _save({**_state(), "off": action == "off"}):
            print(f"Could not write {state_path()}. Set AI_CAD_AUTO_UPDATE=0 instead.")
            return 1
        print("Automatic updates are off. Intuition CAD still says when a newer release "
              "is out; `uvx intuition-cad@latest update` installs it." if action == "off" else
              "Automatic updates are on: a newer release is installed in the background and "
              "starts with the next session.")
        return 0
    why = why_manual()
    print("Automatic updates: " + (f"off ({why})." if why else
          "on (`uvx intuition-cad auto-update off` stops them)."))
    state = _state()
    if state.get("version"):
        print(f"Last: {state['version']} from {state.get('from')}, "
              + ("installed." if state.get("ok") else "failed: " + str(state.get("why"))
                 if state.get("ok") is False else "in progress."))
    return 0


def _check_and_update() -> None:
    try:
        auto_update(latest())
    except Exception:   # noqa: BLE001 — a background update never stops a server
        pass


def warm() -> None:
    """Refresh the kept answer in the background when it is a day old, and update
    when a newer release is out; the server starts it and never waits for it."""
    if enabled():
        threading.Thread(target=_check_and_update, daemon=True, name="update-check").start()
