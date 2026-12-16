#!/usr/bin/env python3
"""Cut a release of Intuition CAD with one command (RELEASING.md).

    python3 tools/release.py 0.6.0              check, test, bump, tag, push
    python3 tools/release.py 0.6.0 --dry-run    everything but commit and push
    python3 tools/release.py 0.6.0 --skip-suite when the full suite just passed

What it does, in order, stopping at the first thing that is wrong:

1. The version is X.Y.Z and newer than `intuition_cad.__version__`, and the
   public repository has no release of it yet.
2. The checkout is on `main`, has no uncommitted change to a tracked file,
   and is exactly `origin/main`.
3. `release-notes/<version>.md` exists and is no longer a draft. If it is
   missing, a draft listing every pull request merged since the last
   release is written there and the script stops so a person (or Claude in
   a session) can turn it into notes a user reads; the release commit
   carries the file, so it need not be committed first.
4. Lint, then the full test suite on this Mac (about two hours; run under
   `caffeinate` so a sleeping Mac does not stretch it to fifteen hours).
5. The version is raised everywhere a user reads it (`VERSION_FILES`), and
   that change and the notes are committed as `Release <version>`, tagged
   `v<version>` and pushed together (`git push --atomic`).

Pushing the tag starts `.github/workflows/release.yml`, which builds the
wheel and publishes the release. Nothing here builds or publishes.

The workflow calls two read-only modes of this script so that the rules
live in one place: `--check-tag v0.6.0` (the tag matches the version in the
code and the notes are ready) and `--body 0.6.0` (the release's text: the
notes plus the install and try commands for that version).
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INIT = ROOT / "intuition_cad" / "__init__.py"
NOTES_DIR = ROOT / "release-notes"
PRODUCT_REPO = "maxhersc/intuition_cad"
RELEASE_REPO = "maxhersc/intuition-cad"
#: The marker a drafted notes file starts with; it must be removed before a
#: release, so a raw list of pull-request titles is never published by accident.
DRAFT = "<!-- DRAFT: edit this into notes a user reads, then delete this line. -->"
#: Files that name the current release and are raised with it. Every
#: occurrence of the old version in them is the current release (pinned by
#: tests/test_release.py). History files (listing/CHECKLIST.md) are left.
VERSION_FILES = (
    "intuition_cad/__init__.py",
    "listing/claude-directory.md",
    "listing/mcp-registry/server.json",
    "listing/smithery/smithery.yaml",
)
_VERSION = re.compile(r"^\d+\.\d+\.\d+$")


class Stop(Exception):
    """A reason not to release, said to the person and exit code 1."""


# --- pure rules (tests/test_release.py) -------------------------------------

def parse(version: str) -> tuple[int, int, int]:
    if not _VERSION.match(version):
        raise Stop(f"{version!r} is not a version like 0.6.0")
    a, b, c = (int(p) for p in version.split("."))
    return a, b, c


def current_version(text: str | None = None) -> str:
    text = INIT.read_text() if text is None else text
    m = re.search(r'^__version__ = "([^"]+)"', text, re.M)
    if not m:
        raise Stop("no __version__ line in intuition_cad/__init__.py")
    return m.group(1)


def check_newer(new: str, old: str) -> None:
    if parse(new) <= parse(old):
        raise Stop(f"{new} is not newer than the current version {old}")


def bump_text(text: str, old: str, new: str) -> str:
    """Every whole occurrence of `old` (not part of a longer version, so
    0.5.0 never touches 10.5.0 or 0.5.01) becomes `new`."""
    pattern = re.compile(r"(?<![\d.])" + re.escape(old) + r"(?![\d])(?!\.\d)")
    return pattern.sub(new, text)


def notes_path(version: str) -> Path:
    return NOTES_DIR / f"{version}.md"


def notes_problem(text: str | None) -> str | None:
    """Why these notes cannot be published, or None."""
    if text is None:
        return "missing"
    if DRAFT in text:
        return "still a draft (the first line says so)"
    if not text.strip():
        return "empty"
    return None


def draft_notes(version: str, prs: list[dict]) -> str:
    lines = [DRAFT, "", f"What's new in {version}.", "",
             "Pull requests merged since the last release (titles only; "
             "rewrite them for a user, drop what a user never sees):", ""]
    if not prs:
        lines.append("- (none found)")
    for pr in sorted(prs, key=lambda p: p.get("number", 0)):
        lines.append(f"- {pr.get('title', '').strip()} (#{pr.get('number')})")
    return "\n".join(lines) + "\n"


def wheel_url(version: str) -> str:
    return (f"https://github.com/{RELEASE_REPO}/releases/download/"
            f"v{version}/intuition_cad-{version}-py3-none-any.whl")


def release_body(version: str, notes: str) -> str:
    """The release's text: the notes, then the commands for this version."""
    url = wheel_url(version)
    return (notes.rstrip() + "\n\n"
            "Install, or update from an earlier version:\n\n"
            f"```\nuvx --from {url} intuition-cad install\n```\n\n"
            "Then:\n\n"
            f"```\nuvx --from {url} intuition-cad try\n```\n\n"
            "`appcast.xml` keeps the retired Mac app's update feed readable.\n")


def check_tag(tag: str, code_version: str, notes: str | None) -> str:
    """The version a pushed tag releases, or Stop."""
    if not tag.startswith("v"):
        raise Stop(f"tag {tag!r} does not start with v")
    version = tag[1:]
    parse(version)
    if version != code_version:
        raise Stop(f"tag {tag} but intuition_cad/__init__.py says {code_version}")
    problem = notes_problem(notes)
    if problem:
        raise Stop(f"release-notes/{version}.md is {problem}")
    return version


# --- the steps that touch git, GitHub and the suite -------------------------

def run(*cmd: str, check: bool = True, capture: bool = True) -> str:
    done = subprocess.run(cmd, cwd=ROOT, text=True,
                          capture_output=capture)
    if check and done.returncode != 0:
        detail = (done.stderr or done.stdout or "").strip() if capture else ""
        raise Stop(f"`{' '.join(cmd)}` failed" + (f": {detail}" if detail else ""))
    return (done.stdout or "").strip() if capture else ""


def released(version: str) -> bool:
    done = subprocess.run(["gh", "release", "view", f"v{version}", "-R", RELEASE_REPO],
                          cwd=ROOT, capture_output=True, text=True)
    return done.returncode == 0


def merged_since_last_release() -> list[dict]:
    when = run("gh", "release", "view", "-R", RELEASE_REPO,
               "--json", "publishedAt", "-q", ".publishedAt")
    out = run("gh", "pr", "list", "-R", PRODUCT_REPO, "--state", "merged",
              "--search", f"merged:>={when}", "--json", "number,title",
              "--limit", "300")
    return json.loads(out or "[]")


def check_git() -> None:
    branch = run("git", "rev-parse", "--abbrev-ref", "HEAD")
    if branch != "main":
        raise Stop(f"on branch {branch}; a release is cut from main")
    if run("git", "status", "--porcelain", "--untracked-files=no"):
        raise Stop("tracked files have uncommitted changes; commit or set them aside")
    run("git", "fetch", "-q", "origin", "main")
    if run("git", "rev-parse", "HEAD") != run("git", "rev-parse", "origin/main"):
        raise Stop("main is not exactly origin/main; pull or push first")


def run_suite() -> None:
    print("release: lint")
    run(sys.executable, "-m", "ruff", "check", ".", "--select", "F,E9", capture=False)
    cmd = [sys.executable, "tests/run_tests.py"]
    if sys.platform == "darwin" and shutil.which("caffeinate"):
        cmd = ["caffeinate", "-is", *cmd]
    print("release: the full test suite (about two hours; keep the lid open)")
    done = subprocess.run(cmd, cwd=ROOT)
    if done.returncode != 0:
        raise Stop(f"the test suite failed (exit {done.returncode}); nothing was changed")


def bump_files(old: str, new: str) -> list[str]:
    changed = []
    for rel in VERSION_FILES:
        path = ROOT / rel
        text = path.read_text()
        after = bump_text(text, old, new)
        if after != text:
            path.write_text(after)
            changed.append(rel)
    if "intuition_cad/__init__.py" not in changed:
        raise Stop("the version line was not changed")
    return changed


def release(version: str, *, dry_run: bool, skip_suite: bool) -> None:
    old = current_version()
    check_newer(version, old)
    if released(version):
        raise Stop(f"{RELEASE_REPO} already has a release v{version}")
    check_git()

    notes = notes_path(version)
    text = notes.read_text() if notes.is_file() else None
    if text is None:
        NOTES_DIR.mkdir(exist_ok=True)
        notes.write_text(draft_notes(version, merged_since_last_release()))
        raise Stop(f"wrote a draft to {notes.relative_to(ROOT)}: edit it into "
                   "notes a user reads, delete its first line and run this "
                   "again (the release commit carries it)")
    problem = notes_problem(text)
    if problem:
        raise Stop(f"{notes.relative_to(ROOT)} is {problem}")

    if skip_suite:
        print("release: --skip-suite: the test suite is NOT run")
    else:
        run_suite()

    if dry_run:
        print(f"release: dry run: would raise {old} -> {version} in "
              f"{', '.join(VERSION_FILES)}, commit, tag v{version} and push.")
        print("\n" + release_body(version, text))
        return

    changed = bump_files(old, version)
    run("git", "add", "--", *changed, str(notes.relative_to(ROOT)))
    suite = "suite not run (--skip-suite)" if skip_suite else "full suite passed"
    run("git", "commit", "-q", "-m", f"Release {version}\n\nLint clean, {suite}.")
    run("git", "tag", "-a", f"v{version}", "-m", f"Intuition CAD {version}")
    run("git", "push", "--atomic", "origin", "main", f"v{version}", capture=False)
    print(f"release: pushed v{version}. The workflow builds and publishes it: "
          f"https://github.com/{PRODUCT_REPO}/actions/workflows/release.yml")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("version", nargs="?")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--skip-suite", action="store_true")
    ap.add_argument("--check-tag", metavar="TAG")
    ap.add_argument("--body", metavar="VERSION")
    args = ap.parse_args(argv)
    try:
        if args.check_tag:
            version = args.check_tag.lstrip("v")
            path = notes_path(version)
            notes = path.read_text() if path.is_file() else None
            print(check_tag(args.check_tag, current_version(), notes))
            return 0
        if args.body:
            path = notes_path(args.body)
            problem = notes_problem(path.read_text() if path.is_file() else None)
            if problem:
                raise Stop(f"release-notes/{args.body}.md is {problem}")
            sys.stdout.write(release_body(args.body, path.read_text()))
            return 0
        if not args.version:
            ap.error("give the version to release, e.g. 0.6.0")
        release(args.version, dry_run=args.dry_run, skip_suite=args.skip_suite)
        return 0
    except Stop as why:
        print(f"release: {why}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
