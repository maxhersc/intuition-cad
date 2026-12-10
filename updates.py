"""Whether a newer Intuition CAD has been released (PACKAGING.md, Updates).

An installed copy (`paths.is_installed`) asks GitHub, AT MOST ONCE A DAY, for
the latest release of the public `maxhersc/intuition-cad` repository: one
anonymous HTTPS GET of `releases/latest`, carrying nothing about the person,
the project or a design. The answer is kept in the support folder
(`run/update-check.json`). When that release is newer than the running
version and carries this package's wheel, the `project` tool's answer and
`doctor` say so, with the one command that installs it. NOTHING IS EVER
UPDATED WITHOUT THE PERSON: the server is pinned to its version on purpose.

    AI_CAD_UPDATE_CHECK=0   never asks
    AI_CAD_RELEASES_API     another URL to ask (the tests)

A checkout never asks: a developer updates with git. A check that fails (no
network, GitHub down, rate-limited) is silent in `project` and said in
`doctor`; the last answer kept is used meanwhile.

`update` (the command) asks now and runs the newer version's own `install`
through `uvx`, so the new version does whatever its install needs.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.request
from pathlib import Path

import paths

API = "https://api.github.com/repos/maxhersc/intuition-cad/releases/latest"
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
            import research
            ctx = research.tls_context()
        except Exception:   # noqa: BLE001 — the system's own store then
            ctx = None
        request = urllib.request.Request(url, headers={
            "Accept": "application/vnd.github+json", "User-Agent": "intuition-cad"})
        opener = lambda: urllib.request.urlopen(request, timeout=TIMEOUT_S, context=ctx)  # noqa: E731
    with opener() as response:
        return json.loads(response.read().decode("utf-8"))


def _from_release(release: dict) -> dict:
    """The fields kept from GitHub's release record: the version, the wheel
    this package installs from (None when the release carries none), and the
    first lines of its notes."""
    import intuition_cad
    tag = str(release.get("tag_name") or "")
    version = tag[1:] if tag.startswith("v") else tag
    wanted = intuition_cad.wheel_name(version)
    url = next((a.get("browser_download_url") for a in release.get("assets") or []
                if a.get("name") == wanted), None)
    notes = [line.strip() for line in str(release.get("body") or "").splitlines()
             if line.strip()][:3]
    return {"version": version, "url": url, "notes": notes,
            "page": release.get("html_url")}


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
    return f"uvx --from {info['url']} intuition-cad install"


def update_command() -> str:
    """`update` from the RUNNING version's wheel: it asks, then runs the
    newer one's install."""
    import intuition_cad
    return intuition_cad.command("update")


def notice(current: str | None = None) -> str:
    """One line when the KEPT answer names a newer release, else "". Asks
    nothing: `warm` keeps the answer fresh."""
    if not enabled():
        return ""
    import intuition_cad
    current = current or intuition_cad.__version__
    info = _read_cache()
    if not newer(info, current):
        return ""
    what = f" ({info['notes'][0]})" if info.get("notes") else ""
    return (f"Update: Intuition CAD {info['version']} is released (this is {current}){what}. "
            f"To install it, run: {install_command(info)}  (nothing updates by itself)")


def warm() -> None:
    """Refresh the kept answer in the background when it is a day old; the
    server starts it and never waits for it."""
    if enabled():
        threading.Thread(target=latest, daemon=True, name="update-check").start()
