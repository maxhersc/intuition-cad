"""A project folder as a git repository (GITHUB.md).

The Project page, the Commit button and the lead's `git` tool all come here;
nothing else in Intuition CAD runs git. Every function takes the project folder and
runs ONE git binary (`git_binary`), so behaviour is the same however git was
installed. No model and no kernel.

What is load-bearing:

  * A PROJECT IS A REPOSITORY ONLY WHEN IT IS THE TOP OF ONE. A project folder
    that sits inside some bigger repository (a folder in a checkout) is NOT
    treated as tracked: committing into someone else's repository from the
    design app would be a surprise nobody could see coming.
  * AUTOMATIC COMMITS ARE MARKED. Every accepted change to a design is
    committed by itself (`commit_design`) with the trailer `AUTO_TRAILER`, so
    History can fold them and the Commit button can turn the unpushed ones
    into one named commit (`commit_named`). A pushed commit is never rewritten.
  * A DESIGN'S CHANGE IS SAID IN WORDS: the two versions of the `.athena` file
    are compared with `edit_record`'s recipe and parameter diff, never shown
    as lines of JSON.
  * EVERY FAILURE IS A SENTENCE (`GitError`), never a traceback, and a git
    that is not there says so.

2026-12-09: the Project page and its Commit button went with the Mac app
(MCP_ONLY.md), and the one agent's `git` tool is left off the MCP server;
nothing in the product calls this module now (MCP_ONLY.md §6 item 3).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import edit_record

#: The line every automatic commit ends with.
AUTO_TRAILER = "Athena-Auto: yes"
#: Lines Intuition CAD puts in a new repository's .gitignore: its own run papers,
#: and exports, which reach GitHub as release files instead.
IGNORED = (".athena/", "*.step", "*.stp", "*.stl", "*.3mf", ".DS_Store",
           ".*.tmp")
DESIGN_SUFFIX = ".athena"
ROOT = Path(__file__).resolve().parent


class GitError(Exception):
    """Something git could not do, in a sentence for the user."""


def git_binary() -> str | None:
    """The git Intuition CAD runs: `AI_CAD_GIT`, else the one shipped inside the app
    (`vendor/git/bin/git` beside the pipeline), else the system's."""
    for candidate in (os.environ.get("AI_CAD_GIT"),
                      str(ROOT / "vendor" / "git" / "bin" / "git")):
        if candidate and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return candidate
    found = shutil.which("git")
    if found and found == "/usr/bin/git" and not _xcode_tools():
        return None     # the stub that asks to install the Command Line Tools
    return found


def _xcode_tools() -> bool:
    try:
        return subprocess.run(["xcode-select", "-p"], capture_output=True,
                              timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return True     # not a Mac, or no xcode-select: trust the binary


def _env(extra: dict | None = None) -> dict:
    env = dict(os.environ)
    env.update({"GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C",
                "GIT_OPTIONAL_LOCKS": "0"})
    env.setdefault("GIT_AUTHOR_NAME", _identity("user.name") or "Intuition CAD")
    env.setdefault("GIT_AUTHOR_EMAIL", _identity("user.email") or "athena@localhost")
    env.setdefault("GIT_COMMITTER_NAME", env["GIT_AUTHOR_NAME"])
    env.setdefault("GIT_COMMITTER_EMAIL", env["GIT_AUTHOR_EMAIL"])
    if extra:
        env.update(extra)
    return env


_identities: dict[str, str] = {}


def _identity(key: str) -> str:
    """The user's own git name or email, read once; '' when unset."""
    if key not in _identities:
        git = git_binary()
        value = ""
        if git:
            try:
                value = subprocess.run([git, "config", "--global", key],
                                       capture_output=True, text=True,
                                       timeout=5).stdout.strip()
            except (OSError, subprocess.SubprocessError):
                value = ""
        _identities[key] = value
    return _identities[key]


def run(project: str | Path, *args: str, check: bool = True, timeout: float = 60,
        env: dict | None = None, input: str | None = None) -> subprocess.CompletedProcess:
    git = git_binary()
    if git is None:
        raise GitError("git is not installed on this Mac. Install Apple's "
                       "Command Line Tools (xcode-select --install) and try again.")
    try:
        done = subprocess.run([git, *args], cwd=str(project), capture_output=True,
                              text=True, timeout=timeout, env=_env(env), input=input)
    except subprocess.TimeoutExpired:
        raise GitError(f"git {args[0]} took longer than {timeout:g} s and was stopped.") from None
    except OSError as exc:
        raise GitError(f"git could not be started: {exc}") from None
    if check and done.returncode != 0:
        raise GitError(_said(done.stderr or done.stdout) or f"git {args[0]} failed.")
    return done


def _said(text: str) -> str:
    """git's own complaint, without its hints and prefixes."""
    lines = [ln.strip() for ln in (text or "").splitlines()
             if ln.strip() and not ln.startswith("hint:")]
    out = " ".join(ln.removeprefix("fatal: ").removeprefix("error: ") for ln in lines[:3])
    return out[:400]


def _out(project, *args, **kw) -> str:
    return run(project, *args, **kw).stdout


# ── the repository ───────────────────────────────────────────────────────────

def folder(project: str | Path) -> Path:
    path = Path(project).expanduser().resolve()
    if not path.is_dir():
        raise GitError(f"The project folder {path} is not there.")
    return path


def is_repo(project: str | Path) -> bool:
    """Whether *project* is the TOP of a repository (see the module notes)."""
    try:
        path = folder(project)
        done = run(path, "rev-parse", "--show-toplevel", check=False, timeout=10)
    except GitError:
        return False
    return done.returncode == 0 and Path(done.stdout.strip()).resolve() == path


def init(project: str | Path) -> str:
    """Start tracking changes: a repository on `main`, Intuition CAD's .gitignore
    lines, and a first commit of everything in the folder."""
    path = folder(project)
    if is_repo(path):
        return "This project is already tracked."
    run(path, "init", "-b", "main")
    ensure_ignored(path)
    run(path, "add", "-A")
    run(path, "commit", "--allow-empty", "-m", "Start tracking changes")
    return f"Started tracking changes in {path.name}."


def ensure_ignored(project: str | Path) -> None:
    """Add Intuition CAD's lines to .gitignore. Adds, never removes."""
    path = folder(project) / ".gitignore"
    have = path.read_text().splitlines() if path.exists() else []
    missing = [line for line in IGNORED if line not in have]
    if missing:
        text = "\n".join(have).rstrip("\n")
        block = "\n".join(missing)
        path.write_text((text + "\n\n" if text else "") +
                        "# Intuition CAD: run papers and exports\n" + block + "\n")


def head(project) -> str | None:
    done = run(project, "rev-parse", "--verify", "-q", "HEAD", check=False)
    return done.stdout.strip() or None


def branch(project) -> str:
    done = run(project, "symbolic-ref", "--short", "-q", "HEAD", check=False)
    return done.stdout.strip() or "(detached)"


def upstream(project) -> str | None:
    done = run(project, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}",
               check=False)
    return done.stdout.strip() if done.returncode == 0 else None


def ahead_behind(project) -> tuple[int, int]:
    if not upstream(project):
        return 0, 0
    done = run(project, "rev-list", "--left-right", "--count", "HEAD...@{u}", check=False)
    try:
        a, b = done.stdout.split()
        return int(a), int(b)
    except ValueError:
        return 0, 0


def remote_url(project, name: str = "origin") -> str | None:
    done = run(project, "remote", "get-url", name, check=False)
    return done.stdout.strip() or None


_GITHUB = re.compile(r"github\.com[:/](?P<owner>[^/\s]+)/(?P<repo>[^/\s]+?)(?:\.git)?/?$")


def github_repo(url: str | None) -> tuple[str, str] | None:
    """(owner, repo) of a GitHub remote, else None."""
    m = _GITHUB.search(url or "")
    return (m["owner"], m["repo"]) if m else None


# ── designs, and their changes in words ─────────────────────────────────────

def design_name(path: str) -> str:
    return Path(path).name.removesuffix(DESIGN_SUFFIX)


def is_design(path: str) -> bool:
    return path.endswith(DESIGN_SUFFIX)


def file_at(project, commit: str, path: str) -> str | None:
    """A file's text at *commit*, None where it did not exist."""
    done = run(project, "show", f"{commit}:{path}", check=False)
    return done.stdout if done.returncode == 0 else None


def blob(project, commit: str, path: str) -> str | None:
    """The git hash of a file at *commit*: the same content has the same hash
    on every branch, which is what part pictures are cached by."""
    done = run(project, "rev-parse", "-q", "--verify", f"{commit}:{path}", check=False)
    return done.stdout.strip() or None


def _recipe(text: str | None) -> list[dict] | None:
    if text is None:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    recipe = data.get("recipe") if isinstance(data, dict) else None
    return recipe if isinstance(recipe, list) else None


def describe(before: str | None, after: str | None) -> dict:
    """A design's change between two versions of its file, in words."""
    if before is None and after is None:
        return {"summary": "", "lines": []}
    if before is None:
        steps = len(_recipe(after) or [])
        return {"summary": f"new design, {steps} step{'s' if steps != 1 else ''}",
                "lines": []}
    if after is None:
        return {"summary": "deleted", "lines": []}
    a, b = _recipe(before), _recipe(after)
    if a is None or b is None:
        return {"summary": "the file changed (it is not a design Intuition CAD can read)",
                "lines": []}
    actions = edit_record.diff_recipes(a, b)
    params = edit_record.diff_parameters(a, b)
    lines = [f"{p['name']} {p['from'] or '—'} → {p['to'] or '—'}" for p in params]
    lines += [x["line"] for x in actions if x["action"] != "user_parameters"]
    if lines:
        summary = "; ".join(lines[:3]) + (f"; and {len(lines) - 3} more" if len(lines) > 3 else "")
    else:
        summary = "no step changed (the brief or plan did)" if before != after else "unchanged"
    return {"summary": summary, "lines": lines}


# ── status ───────────────────────────────────────────────────────────────────

@dataclass
class Change:
    path: str
    status: str             # added | modified | deleted | renamed | untracked | conflicted
    design: bool
    summary: str = ""
    lines: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"path": self.path, "status": self.status, "design": self.design,
                "name": design_name(self.path) if self.design else Path(self.path).name,
                "summary": self.summary, "lines": self.lines}


_CODES = {"A": "added", "M": "modified", "D": "deleted", "R": "renamed",
          "C": "added", "?": "untracked", "U": "conflicted", "T": "modified"}


def changes(project) -> list[Change]:
    """Every file not yet committed, designs said in words."""
    path = folder(project)
    raw = _out(path, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    items = raw.split("\0")
    out: list[Change] = []
    i = 0
    has_head = head(path) is not None
    while i < len(items):
        entry = items[i]
        i += 1
        if len(entry) < 4:
            continue
        x, y, name = entry[0], entry[1], entry[3:]
        if x == "R":
            i += 1          # the old name follows a rename
        code = "U" if "U" in (x, y) or (x, y) in (("A", "A"), ("D", "D")) else (
            x if x not in (" ", "?") else y)
        status = _CODES.get(code, "modified")
        change = Change(name, status, is_design(name))
        if change.design:
            before = file_at(path, "HEAD", name) if has_head else None
            current = path / name
            after = current.read_text() if current.exists() else None
            if status == "conflicted":
                change.summary = "changed on both sides: pick a version"
            else:
                d = describe(before, after)
                change.summary, change.lines = d["summary"], d["lines"]
        out.append(change)
    return out


def merging(project) -> bool:
    return (folder(project) / ".git" / "MERGE_HEAD").exists()


def status(project: str | Path) -> dict:
    """Everything the page's header and Changes section show."""
    path = folder(project)
    git = git_binary()
    base = {"project": str(path), "name": path.name, "has_git": git is not None,
            "repo": False}
    if git is None or not is_repo(path):
        return base
    ahead, behind = ahead_behind(path)
    url = remote_url(path)
    gh = github_repo(url)
    auto = unpushed_auto(path)
    return {**base, "repo": True, "branch": branch(path), "upstream": upstream(path),
            "ahead": ahead, "behind": behind, "remote": url,
            "github": {"owner": gh[0], "repo": gh[1]} if gh else None,
            "merging": merging(path),
            "changes": [c.to_dict() for c in changes(path)],
            "unnamed": len(auto), "has_commits": head(path) is not None}


# ── history ──────────────────────────────────────────────────────────────────

_SEP, _END, _STOP = "\x1f", "\x1e", "\x1d"


def log(project, limit: int = 200, ref: str = "HEAD", all_branches: bool = False) -> list[dict]:
    """Commits newest first, each with the designs it changed, in words."""
    path = folder(project)
    if head(path) is None:
        return []
    fmt = _END + _SEP.join(["%H", "%h", "%P", "%an", "%ae", "%aI", "%s", "%b", "%D"]) + _STOP
    args = ["log", f"--max-count={limit}", f"--format={fmt}", "--name-status", "-z",
            "--diff-merges=first-parent"]
    args += ["--all"] if all_branches else [ref]
    raw = _out(path, *args)
    commits: list[dict] = []
    for chunk in raw.split(_END):
        if _STOP not in chunk:
            continue
        head_part, files_part = chunk.split(_STOP, 1)
        fields = head_part.split(_SEP)
        if len(fields) < 9:
            continue
        sha, short, parents, author, email, date, subject, body, refs = fields[:9]
        files = _name_status(files_part.replace("\n", ""))
        commits.append({
            "sha": sha, "short": short, "parents": parents.split(), "author": author,
            "email": email, "date": date, "subject": subject, "body": body.strip(),
            "refs": [r.strip() for r in refs.split(",") if r.strip()],
            "auto": AUTO_TRAILER in body, "files": files,
            "designs": [f for f in files if is_design(f["path"])]})
    return commits


def _name_status(raw: str) -> list[dict]:
    parts = [p for p in raw.split("\0") if p != ""]
    out, i = [], 0
    while i < len(parts):
        code = parts[i].strip()
        if not code or code[0] not in "AMDRCTU":
            i += 1
            continue
        if code[0] in "RC" and i + 2 < len(parts) + 1:
            path = parts[i + 2] if i + 2 < len(parts) else parts[i + 1]
            i += 3
        else:
            path = parts[i + 1] if i + 1 < len(parts) else ""
            i += 2
        if path:
            out.append({"path": path, "status": _CODES.get(code[0], "modified"),
                        "name": design_name(path) if is_design(path) else Path(path).name})
    return out


def commit_detail(project, sha: str) -> dict:
    """One commit: every design it changed, before and after, in words."""
    path = folder(project)
    commits = log(path, limit=1, ref=sha)
    if not commits:
        raise GitError(f"There is no commit {sha[:12]}.")
    c = commits[0]
    parent = c["parents"][0] if c["parents"] else None
    for d in c["designs"]:
        before = file_at(path, parent, d["path"]) if parent else None
        after = file_at(path, sha, d["path"])
        d.update(describe(before, after))
        d["blob_before"] = blob(path, parent, d["path"]) if parent else None
        d["blob_after"] = blob(path, sha, d["path"])
    c["parent"] = parent
    return c


def compare(project, base: str, other: str) -> list[dict]:
    """Designs that differ between two commits or branches, in words."""
    path = folder(project)
    mb = _out(path, "merge-base", base, other, check=False).strip() or base
    names = _out(path, "diff", "--name-status", "-z", mb, other)
    out = []
    for f in _name_status(names):
        if not is_design(f["path"]):
            out.append(f)
            continue
        f.update(describe(file_at(path, mb, f["path"]), file_at(path, other, f["path"])))
        f["blob_before"], f["blob_after"] = blob(path, mb, f["path"]), blob(path, other, f["path"])
        out.append(f)
    return out


# ── commits ──────────────────────────────────────────────────────────────────

def _message(subject: str, body: str = "", auto: bool = False) -> str:
    text = subject.strip() or "Update designs"
    if body.strip():
        text += "\n\n" + body.strip()
    if auto:
        text += "\n\n" + AUTO_TRAILER
    return text


def commit_design(project, file: str | Path, subject: str, body: str = "") -> str | None:
    """The automatic commit after an accepted change: only this design's file,
    marked `AUTO_TRAILER`. None when there is nothing to commit, or the project
    is not tracked (no repository is ever made without asking)."""
    path = folder(project)
    if not is_repo(path) or merging(path):
        return None
    try:
        rel = str(Path(file).resolve().relative_to(path))
    except ValueError:
        return None
    run(path, "add", "--", rel)
    if run(path, "diff", "--cached", "--quiet", "--", rel, check=False).returncode == 0:
        return None
    run(path, "commit", "-m", _message(subject, body, auto=True), "--", rel)
    return head(path)


def save_changes(project) -> int:
    """Commit each design that changed and was not committed, one automatic
    save each, as every accepted change is, so a pull request leaves out
    nothing the user made. Other files and conflicted designs are left alone.
    Returns how many were saved."""
    path = folder(project)
    saved = 0
    for c in changes(path):
        if c.design and c.status != "conflicted":
            saved += bool(commit_design(path, path / c.path, f"{design_name(c.path)}: update"))
    return saved


def unpushed_auto(project) -> list[str]:
    """The automatic commits at the tip of the branch that have not been
    pushed, newest first: what the Commit button names."""
    path = folder(project)
    if head(path) is None:
        return []
    up = upstream(path)
    rng = [f"{up}..HEAD"] if up else ["HEAD"]
    raw = _out(path, "log", f"--format=%H{_SEP}%P{_SEP}%b{_END}", *rng)
    out = []
    for chunk in raw.split(_END):
        chunk = chunk.strip()
        if not chunk:
            continue
        sha, parents, body = (chunk.split(_SEP) + ["", ""])[:3]
        if AUTO_TRAILER not in body or len(parents.split()) != 1:
            break
        out.append(sha)
    return out


def draft_message(project) -> str:
    """A commit message from what changed since the last named commit."""
    path = folder(project)
    names: list[str] = []
    summaries: list[str] = []
    auto = unpushed_auto(path)
    base = (_out(path, "rev-parse", f"{auto[-1]}^", check=False).strip() or None) if auto else "HEAD"
    if base and head(path):
        for f in compare(path, base, "HEAD") if auto else []:
            if is_design(f["path"]) and f.get("summary"):
                names.append(design_name(f["path"]))
                summaries.append(f"{design_name(f['path'])}: {f['summary']}")
    for c in changes(path):
        if c.design and c.summary:
            names.append(design_name(c.path))
            summaries.append(f"{design_name(c.path)}: {c.summary}")
    names = list(dict.fromkeys(names))
    if not names:
        return ""
    subject = "Update " + (", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else ""))
    return subject + "\n\n" + "\n".join(f"- {s}" for s in dict.fromkeys(summaries))


def default_base(project) -> str:
    """The branch a pull request goes into: main, else master, else main."""
    path = folder(project)
    for name in ("main", "master"):
        for ref in (f"refs/heads/{name}", f"refs/remotes/origin/{name}"):
            if run(path, "show-ref", "--verify", "--quiet", ref, check=False).returncode == 0:
                return name
    return "main"


def draft_pull(project, base: str | None = None) -> dict:
    """A pull request's title and description for the branch as it stands
    against `base`, written from what changed and without a model: the commits
    someone named, and the designs touched, each in words. `commits` counts
    what the branch holds that `base` does not (0: nothing to propose), and
    `files` is each design it changes, in words (the card's "since the last
    pull request" list)."""
    path = folder(project)
    base = base or default_base(path)
    out = {"base": base, "title": "", "body": "", "commits": 0, "designs": 0, "files": []}
    if head(path) is None:
        return out
    try:
        ahead = int(_out(path, "rev-list", "--count", f"{base}..HEAD").strip() or 0)
        files = [f for f in compare(path, base, "HEAD") if is_design(f["path"])]
        named = [c for c in log(path, ref=f"{base}..HEAD") if not c["auto"]]
    except (GitError, ValueError):
        return out
    names = list(dict.fromkeys(design_name(f["path"]) for f in files))
    if len(named) == 1:
        title = named[0]["subject"]
    elif names:
        title = "Update " + ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
    else:
        title = branch(path).replace("-", " ").replace("_", " ").strip().capitalize()
    sections = []
    if files:
        sections.append("## What changed\n" + "\n".join(
            f"- **{design_name(f['path'])}**" + (f": {f['summary']}" if f.get("summary") else "")
            for f in files))
    if len(named) > 1:
        sections.append("## Commits\n" + "\n".join(f"- {c['subject']}" for c in reversed(named)))
    out.update(title=title, body="\n\n".join(sections), commits=ahead, designs=len(files),
               files=[{"path": f["path"], "name": design_name(f["path"]), "status": f["status"],
                       "summary": f.get("summary", ""), "lines": f.get("lines", []), "design": True}
                      for f in files])
    return out


def commit_named(project, message: str) -> str:
    """The Commit button: everything not yet committed, plus the automatic
    commits not yet pushed, as ONE commit with the user's message. Pushed
    commits are never touched."""
    path = folder(project)
    if not message.strip():
        raise GitError("Write a message for the commit.")
    if merging(path):
        run(path, "add", "-A")
        run(path, "commit", "-m", message.strip())
        return "Merge committed."
    auto = unpushed_auto(path)
    parent = ""
    if auto:
        parent = _out(path, "rev-parse", "-q", "--verify", f"{auto[-1]}^", check=False).strip()
        if parent:
            run(path, "reset", "--soft", parent)
        elif len(auto) > 1:
            # The automatic commits reach the first commit: fold the rest into it.
            run(path, "reset", "--soft", auto[-1])
    run(path, "add", "-A")
    if auto and not parent:
        run(path, "commit", "--amend", "-m", message.strip())
        return "Committed."
    if run(path, "diff", "--cached", "--quiet", check=False).returncode == 0:
        raise GitError("There is nothing to commit.")
    run(path, "commit", "-m", message.strip())
    n = len(auto)
    return "Committed" + (f", folding in {n} automatic save{'s' if n != 1 else ''}." if n else ".")


def discard(project, file: str) -> str:
    """Put one file back as it was at the last commit (or remove a new one)."""
    path = folder(project)
    tracked = run(path, "ls-files", "--error-unmatch", "--", file, check=False).returncode == 0
    if tracked:
        run(path, "restore", "--staged", "--worktree", "--", file)
    else:
        target = (path / file).resolve()
        if path in target.parents and target.is_file():
            target.unlink()
    return f"Discarded the changes to {Path(file).name}."


def restore(project, file: str, commit: str) -> str:
    """Bring a design back to how it was at *commit*, as a new commit."""
    path = folder(project)
    if file_at(path, commit, file) is None:
        raise GitError(f"{Path(file).name} did not exist at that version.")
    run(path, "checkout", commit, "--", file)
    short = _out(path, "rev-parse", "--short", commit).strip()
    run(path, "commit", "-m", f"Restore {design_name(file)} to {short}", "--", file)
    return f"{design_name(file)} is back to version {short}."


# ── branches ─────────────────────────────────────────────────────────────────

def branches(project) -> list[dict]:
    path = folder(project)
    if head(path) is None:
        return []
    fmt = _SEP.join(["%(refname)", "%(refname:short)", "%(objectname)", "%(upstream:short)",
                     "%(upstream:track)", "%(authorname)", "%(committerdate:iso-strict)",
                     "%(contents:subject)", "%(HEAD)"])
    raw = _out(path, "for-each-ref", f"--format={fmt}", "refs/heads", "refs/remotes")
    current = branch(path)
    out, local = [], set()
    for line in raw.splitlines():
        f = line.split(_SEP)
        if len(f) < 9:
            continue
        ref, short, sha, up, track, author, date, subject, mark = f[:9]
        remote = ref.startswith("refs/remotes/")
        # origin/HEAD only says which branch GitHub opens on; git shortens
        # it to plain "origin", so it is told by its full name.
        if remote and (ref.endswith("/HEAD") or "/" not in short):
            continue
        if not remote:
            local.add(short)
        m_a, m_b = re.search(r"ahead (\d+)", track), re.search(r"behind (\d+)", track)
        ahead, behind = int(m_a[1]) if m_a else 0, int(m_b[1]) if m_b else 0
        out.append({"name": short, "remote": remote, "sha": sha, "upstream": up or None,
                    "ahead": ahead, "behind": behind, "author": author, "date": date,
                    "subject": subject, "current": mark.strip() == "*" or short == current and not remote})
    # A remote branch that has a local copy is shown once, as the local one.
    return [b for b in out if not (b["remote"] and b["name"].split("/", 1)[-1] in local)]


def _valid_name(name: str) -> str:
    name = name.strip().replace(" ", "-")
    if not name or run(".", "check-ref-format", "--branch", name, check=False).returncode != 0:
        raise GitError(f"{name or 'That'} is not a name a branch can have.")
    return name


def create_branch(project, name: str, start: str | None = None, switch_to: bool = True) -> str:
    path = folder(project)
    name = _valid_name(name)
    if switch_to:
        _refuse_dirty(path, "making a branch")
        run(path, "switch", "-c", name, *([start] if start else []))
        return f"Made the branch {name} and switched to it."
    run(path, "branch", name, *([start] if start else []))
    return f"Made the branch {name}."


def _refuse_dirty(path: Path, doing: str) -> None:
    dirty = [c for c in changes(path) if c.status != "untracked"]
    if dirty:
        names = ", ".join(Path(c.path).name for c in dirty[:3])
        raise GitError(f"Commit or discard the changes to {names} before {doing}.")


def switch(project, name: str) -> list[str]:
    """Switch branch. Returns the designs whose files the switch changed, so
    the app can reopen them. A remote-only branch gets a local one."""
    path = folder(project)
    _refuse_dirty(path, "switching branch")
    before = head(path)
    local = name.split("/", 1)[1] if name.startswith("origin/") else name
    exists = run(path, "rev-parse", "-q", "--verify", f"refs/heads/{local}", check=False).returncode == 0
    if exists:
        run(path, "switch", local)
    else:
        run(path, "switch", "--track", f"origin/{local}" if not name.startswith("origin/") else name)
    return _changed_designs(path, before, head(path))


def _changed_designs(path: Path, a: str | None, b: str | None) -> list[str]:
    if not a or not b or a == b:
        return []
    names = _out(path, "diff", "--name-only", "-z", a, b).split("\0")
    return [str(path / n) for n in names if n and is_design(n)]


def delete_branch(project, name: str) -> str:
    path = folder(project)
    if name == branch(path):
        raise GitError("Switch to another branch before deleting this one.")
    done = run(path, "branch", "-d", name, check=False)
    if done.returncode != 0:
        raise GitError(f"{name} has commits that are on no other branch. Merge it first.")
    return f"Deleted the branch {name}."


def rename_branch(project, old: str, new: str) -> str:
    path = folder(project)
    run(path, "branch", "-m", old, _valid_name(new))
    return f"Renamed {old} to {new}."


@dataclass
class Merged:
    ok: bool
    message: str
    conflicts: list = field(default_factory=list)
    changed: list = field(default_factory=list)


def merge(project, other: str) -> Merged:
    """Merge *other* into the current branch. A design changed on both sides
    stops the merge with its name; nothing is committed half merged."""
    path = folder(project)
    _refuse_dirty(path, "merging")
    before = head(path)
    done = run(path, "merge", "--no-edit", other, check=False)
    if done.returncode == 0:
        after = head(path)
        if before == after:
            return Merged(True, f"Already up to date with {other}.")
        return Merged(True, f"Merged {other} into {branch(path)}.",
                      changed=_changed_designs(path, before, after))
    conflicts = [c.path for c in changes(path) if c.status == "conflicted"]
    if not conflicts:
        run(path, "merge", "--abort", check=False)
        raise GitError(_said(done.stderr or done.stdout) or f"Could not merge {other}.")
    return Merged(False, f"{', '.join(design_name(c) for c in conflicts)} changed on "
                         f"both branches. Pick which version to keep.", conflicts=conflicts)


def resolve(project, file: str, side: str) -> str:
    """Keep *side* ('mine' or 'theirs') of a design changed on both branches."""
    path = folder(project)
    flag = {"mine": "--ours", "theirs": "--theirs"}.get(side)
    if flag is None:
        raise GitError("Pick mine or theirs.")
    run(path, "checkout", flag, "--", file)
    run(path, "add", "--", file)
    left = [c.path for c in changes(path) if c.status == "conflicted"]
    if not left:
        run(path, "commit", "--no-edit")
        return "Merge finished."
    return f"Kept {side} for {design_name(file)}. {len(left)} still to pick."


def abort_merge(project) -> str:
    run(folder(project), "merge", "--abort")
    return "Merge cancelled: everything is as it was."


def merge_preview(project, other: str) -> dict:
    """What merging *other* would bring, without merging."""
    path = folder(project)
    return {"branch": other, "into": branch(path),
            "designs": [f for f in compare(path, "HEAD", other) if is_design(f["path"])]}


# ── the remote ───────────────────────────────────────────────────────────────

def _auth_env(token: str | None) -> dict:
    """Hand git a GitHub token through GIT_ASKPASS on this process only, so the
    user's own git setup is never changed."""
    if not token:
        return {}
    script = Path(tempfile.gettempdir()) / f"athena-askpass-{os.getpid()}.sh"
    if not script.exists():
        script.write_text('#!/bin/sh\ncase "$1" in\n  Username*) echo x-access-token ;;\n'
                          '  *) echo "$ATHENA_GIT_TOKEN" ;;\nesac\n')
        script.chmod(0o700)
    return {"GIT_ASKPASS": str(script), "ATHENA_GIT_TOKEN": token,
            "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "credential.helper",
            "GIT_CONFIG_VALUE_0": ""}


def set_remote(project, url: str) -> None:
    path = folder(project)
    if remote_url(path):
        run(path, "remote", "set-url", "origin", url)
    else:
        run(path, "remote", "add", "origin", url)


def fetch(project, token: str | None = None) -> str:
    run(folder(project), "fetch", "--prune", "origin", env=_auth_env(token), timeout=120)
    return "Fetched."


def push(project, token: str | None = None) -> str:
    path = folder(project)
    name = branch(path)
    args = ["push", "origin", name] + ([] if upstream(path) else ["--set-upstream"])
    run(path, *args, env=_auth_env(token), timeout=180)
    return f"Pushed {name} to GitHub."


def pull(project, token: str | None = None) -> Merged:
    path = folder(project)
    _refuse_dirty(path, "pulling")
    if not upstream(path):
        raise GitError(f"{branch(path)} is not on GitHub yet. Push it first.")
    fetch(path, token)
    before = head(path)
    done = run(path, "merge", "--no-edit", "@{u}", check=False)
    if done.returncode != 0:
        conflicts = [c.path for c in changes(path) if c.status == "conflicted"]
        if conflicts:
            return Merged(False, "Someone else changed the same design. Pick which "
                                 "version to keep.", conflicts=conflicts)
        raise GitError(_said(done.stderr or done.stdout))
    after = head(path)
    if before == after:
        return Merged(True, "Already up to date.")
    return Merged(True, "Pulled the latest changes.", changed=_changed_designs(path, before, after))


def clone(url: str, into: str | Path, token: str | None = None) -> Path:
    target = Path(into).expanduser()
    if target.exists() and any(target.iterdir()):
        raise GitError(f"{target} already has files in it.")
    target.parent.mkdir(parents=True, exist_ok=True)
    run(target.parent, "clone", url, str(target), env=_auth_env(token), timeout=600)
    return target


def tag(project, name: str, message: str = "") -> None:
    run(folder(project), "tag", "-a", name, "-m", message or name)
