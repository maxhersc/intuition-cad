"""GitHub, for the Project page (GITHUB.md §4).

Plain HTTPS to GitHub's REST API through `urllib`: no new dependency, and not
the `gh` command, which a user may not have. Every function takes the owner
and repository and returns plain dicts shaped for the page; every failure is
a `GitHubError` with a sentence.

The token. The plan is a GitHub App signed in with the device flow, its token
in the Keychain (GITHUB.md §4). That App is not registered yet, so for now the
token is `ATHENA_GITHUB_TOKEN` or `GITHUB_TOKEN` if set, else what the GitHub
CLI is signed in with (`gh auth token`), so a Mac signed in to `gh` works with
no further step. `token()` is the one place that changes when the App exists.
"""
from __future__ import annotations

import json
import mimetypes
import os
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import web_facts

API = os.environ.get("ATHENA_GITHUB_API", "https://api.github.com")
UPLOADS = os.environ.get("ATHENA_GITHUB_UPLOADS", "https://uploads.github.com")
TIMEOUT = 30


class GitHubError(Exception):
    """Something GitHub refused or could not be reached for, in a sentence."""


_token_cache: list[str | None] = []


def token(refresh: bool = False) -> str | None:
    if _token_cache and not refresh:
        return _token_cache[0]
    found = os.environ.get("ATHENA_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not found:
        gh = shutil.which("gh") or next((p for p in ("/opt/homebrew/bin/gh", "/usr/local/bin/gh")
                                         if Path(p).exists()), None)
        if gh:
            try:
                done = subprocess.run([gh, "auth", "token"], capture_output=True,
                                      text=True, timeout=10)
                found = done.stdout.strip() if done.returncode == 0 else None
            except (OSError, subprocess.SubprocessError):
                found = None
    _token_cache[:] = [found or None]
    return _token_cache[0]


SIGN_IN_HELP = ("Intuition CAD isn't signed in to GitHub. For now it uses the GitHub "
                "command line's sign-in: run `gh auth login` in Terminal, then "
                "press Refresh.")


def request(method: str, path: str, body=None, *, base: str = API,
            data: bytes | None = None, content_type: str | None = None,
            accept: str = "application/vnd.github+json"):
    tok = token()
    if not tok:
        raise GitHubError(SIGN_IN_HELP)
    url = path if path.startswith("http") else base + path
    payload = data if data is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(url, data=payload, method=method)
    req.add_header("Authorization", f"Bearer {tok}")
    req.add_header("Accept", accept)
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    req.add_header("User-Agent", "Intuition CAD")
    if payload is not None:
        req.add_header("Content-Type", content_type or "application/json")
    try:
        # web_facts.py's context: python.org's Python verifies against an empty
        # store, so every HTTPS call fails without it.
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=web_facts.tls_context()) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        raise GitHubError(_refusal(exc)) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise GitHubError(f"Can't reach GitHub ({getattr(exc, 'reason', exc)}).") from None
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return raw.decode("utf-8", "replace")


def _refusal(exc: urllib.error.HTTPError) -> str:
    try:
        detail = json.loads(exc.read() or b"{}")
    except ValueError:
        detail = {}
    message = detail.get("message") or exc.reason
    errors = "; ".join(str(e.get("message") or e.get("code") or "")
                       for e in detail.get("errors") or [] if isinstance(e, dict))
    if exc.code == 401:
        _token_cache.clear()
        return "GitHub refused the sign-in. " + SIGN_IN_HELP
    if exc.code == 404:
        return "GitHub says that isn't there, or this account can't see it."
    return f"{message}" + (f" ({errors})" if errors else "") + "."


def _repo(owner: str, repo: str) -> str:
    return f"/repos/{urllib.parse.quote(owner)}/{urllib.parse.quote(repo)}"


def _user(u) -> dict:
    u = u or {}
    return {"login": u.get("login") or "", "avatar": u.get("avatar_url") or ""}


# ── the account and repositories ─────────────────────────────────────────────

def me() -> dict:
    return _user(request("GET", "/user"))


def create_repo(name: str, *, private: bool = True, description: str = "") -> dict:
    data = request("POST", "/user/repos", {"name": name, "private": private,
                                           "description": description, "auto_init": False})
    return {"owner": data["owner"]["login"], "repo": data["name"],
            "url": data["html_url"], "clone_url": data["clone_url"]}


def repo_info(owner: str, repo: str) -> dict:
    data = request("GET", _repo(owner, repo))
    return {"owner": owner, "repo": repo, "url": data.get("html_url"),
            "private": data.get("private"), "default_branch": data.get("default_branch"),
            "description": data.get("description") or "",
            "permissions": data.get("permissions") or {}}


# ── pull requests ────────────────────────────────────────────────────────────

def _pr(p: dict) -> dict:
    return {"number": p["number"], "title": p.get("title") or "", "body": p.get("body") or "",
            "state": "merged" if p.get("merged_at") else p.get("state"),
            "draft": bool(p.get("draft")), "author": _user(p.get("user")),
            "head": (p.get("head") or {}).get("ref"), "base": (p.get("base") or {}).get("ref"),
            "head_sha": (p.get("head") or {}).get("sha"), "base_sha": (p.get("base") or {}).get("sha"),
            "url": p.get("html_url"), "created": p.get("created_at"), "updated": p.get("updated_at"),
            "comments": (p.get("comments") or 0) + (p.get("review_comments") or 0),
            "mergeable": p.get("mergeable"), "mergeable_state": p.get("mergeable_state")}


def pulls(owner: str, repo: str, state: str = "open") -> list[dict]:
    data = request("GET", f"{_repo(owner, repo)}/pulls?state={state}&per_page=50&sort=updated&direction=desc")
    return [_pr(p) for p in data or []]


def pull_files(owner: str, repo: str, number: int) -> list[dict]:
    files = request("GET", f"{_repo(owner, repo)}/pulls/{number}/files?per_page=100") or []
    return [{"path": f["filename"], "status": f["status"]} for f in files]


def pull(owner: str, repo: str, number: int) -> dict:
    base = f"{_repo(owner, repo)}"
    p = _pr(request("GET", f"{base}/pulls/{number}"))
    p["files"] = pull_files(owner, repo, number)
    reviews = request("GET", f"{base}/pulls/{number}/reviews?per_page=100") or []
    comments = request("GET", f"{base}/issues/{number}/comments?per_page=100") or []
    line_comments = request("GET", f"{base}/pulls/{number}/comments?per_page=100") or []
    timeline = [{"kind": "review", "author": _user(r.get("user")), "state": r.get("state"),
                 "body": r.get("body") or "", "date": r.get("submitted_at")}
                for r in reviews if r.get("state") != "PENDING"]
    timeline += [{"kind": "comment", "author": _user(c.get("user")), "body": c.get("body") or "",
                  "date": c.get("created_at")} for c in comments]
    timeline += [{"kind": "comment", "author": _user(c.get("user")), "body": c.get("body") or "",
                  "date": c.get("created_at"), "path": c.get("path")} for c in line_comments]
    timeline.sort(key=lambda t: t.get("date") or "")
    p["timeline"] = timeline
    checks = request("GET", f"{base}/commits/{p['head_sha']}/check-runs?per_page=50") if p["head_sha"] else {}
    p["checks"] = [{"name": c.get("name"), "status": c.get("status"), "conclusion": c.get("conclusion")}
                   for c in (checks or {}).get("check_runs") or []]
    return p


def create_pull(owner: str, repo: str, *, title: str, head: str, base: str, body: str = "",
                draft: bool = False) -> dict:
    return _pr(request("POST", f"{_repo(owner, repo)}/pulls",
                       {"title": title, "head": head, "base": base, "body": body, "draft": draft}))


def merge_pull(owner: str, repo: str, number: int, method: str = "merge") -> str:
    data = request("PUT", f"{_repo(owner, repo)}/pulls/{number}/merge", {"merge_method": method})
    return (data or {}).get("message") or "Merged."


def close_pull(owner: str, repo: str, number: int) -> None:
    request("PATCH", f"{_repo(owner, repo)}/pulls/{number}", {"state": "closed"})


def review(owner: str, repo: str, number: int, event: str, body: str = "") -> None:
    event = {"approve": "APPROVE", "changes": "REQUEST_CHANGES",
             "comment": "COMMENT"}.get(event, event)
    request("POST", f"{_repo(owner, repo)}/pulls/{number}/reviews", {"event": event, "body": body})


def comment(owner: str, repo: str, number: int, body: str) -> None:
    """A comment on a pull request or an issue (GitHub keeps both as issues)."""
    request("POST", f"{_repo(owner, repo)}/issues/{number}/comments", {"body": body})


# ── issues ───────────────────────────────────────────────────────────────────

def _issue(i: dict) -> dict:
    return {"number": i["number"], "title": i.get("title") or "", "body": i.get("body") or "",
            "state": i.get("state"), "author": _user(i.get("user")), "url": i.get("html_url"),
            "labels": [lab.get("name") for lab in i.get("labels") or [] if isinstance(lab, dict)],
            "assignees": [_user(a)["login"] for a in i.get("assignees") or []],
            "comments": i.get("comments") or 0, "created": i.get("created_at"),
            "updated": i.get("updated_at")}


def issues(owner: str, repo: str, state: str = "open") -> list[dict]:
    data = request("GET", f"{_repo(owner, repo)}/issues?state={state}&per_page=50&sort=updated")
    return [_issue(i) for i in data or [] if "pull_request" not in i]


def issue(owner: str, repo: str, number: int) -> dict:
    i = _issue(request("GET", f"{_repo(owner, repo)}/issues/{number}"))
    comments = request("GET", f"{_repo(owner, repo)}/issues/{number}/comments?per_page=100") or []
    i["timeline"] = [{"kind": "comment", "author": _user(c.get("user")), "body": c.get("body") or "",
                      "date": c.get("created_at")} for c in comments]
    return i


def create_issue(owner: str, repo: str, title: str, body: str = "") -> dict:
    return _issue(request("POST", f"{_repo(owner, repo)}/issues", {"title": title, "body": body}))


def set_issue_state(owner: str, repo: str, number: int, state: str) -> None:
    request("PATCH", f"{_repo(owner, repo)}/issues/{number}", {"state": state})


# ── releases ─────────────────────────────────────────────────────────────────

def releases(owner: str, repo: str) -> list[dict]:
    data = request("GET", f"{_repo(owner, repo)}/releases?per_page=30")
    return [{"id": r["id"], "tag": r.get("tag_name"), "name": r.get("name") or r.get("tag_name"),
             "body": r.get("body") or "", "date": r.get("published_at") or r.get("created_at"),
             "url": r.get("html_url"), "draft": r.get("draft"),
             "assets": [{"name": a.get("name"), "size": a.get("size"), "url": a.get("browser_download_url")}
                        for a in r.get("assets") or []]} for r in data or []]


def create_release(owner: str, repo: str, *, tag: str, name: str, body: str = "",
                   target: str | None = None, files: list[str | Path] = ()) -> dict:
    payload = {"tag_name": tag, "name": name or tag, "body": body}
    if target:
        payload["target_commitish"] = target
    r = request("POST", f"{_repo(owner, repo)}/releases", payload)
    for file in files:
        path = Path(file)
        kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        request("POST", f"{UPLOADS}{_repo(owner, repo)}/releases/{r['id']}/assets?"
                        f"name={urllib.parse.quote(path.name)}",
                data=path.read_bytes(), content_type=kind)
    return {"id": r["id"], "tag": tag, "url": r.get("html_url")}


# ── people ───────────────────────────────────────────────────────────────────

def collaborators(owner: str, repo: str) -> list[dict]:
    data = request("GET", f"{_repo(owner, repo)}/collaborators?per_page=100")
    out = []
    for c in data or []:
        perms = c.get("permissions") or {}
        role = ("admin" if perms.get("admin") else "maintain" if perms.get("maintain")
                else "write" if perms.get("push") else "read")
        out.append({**_user(c), "role": role})
    return out


def invite(owner: str, repo: str, login: str, role: str = "push") -> str:
    role = {"write": "push", "read": "pull"}.get(role, role)
    request("PUT", f"{_repo(owner, repo)}/collaborators/{urllib.parse.quote(login)}",
            {"permission": role})
    return f"Invited {login}."
