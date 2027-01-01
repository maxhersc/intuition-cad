#!/usr/bin/env python3
"""Intuition CAD releases itself on every merge to main (RELEASING.md).

`.github/workflows/release.yml` runs on each push to `main` and calls this
script; nobody runs a release by hand.

    python3 tools/release.py --plan          what a release now would be (reads only)
    python3 tools/release.py --auto          the workflow: raise, commit, tag, push
    python3 tools/release.py --body 0.6.0    the release's text (reads only)

The rules, in one place so the workflow and the tests share them:

* **Only a change a user gets is released.** A release happens when a file
  the wheel carries changed since the last release (`shipped`, the same
  rule as `hatch_build.py`), or `pyproject.toml` / `requirements.txt`. A
  merge of tests, docs or tools alone releases nothing.
* **The version is raised by the pull requests' labels.** A patch release
  by default (0.5.0 -> 0.5.1); a merged pull request labelled `minor` makes
  it 0.6.0, `major` makes it 1.0.0. The workflow's manual run can name a
  version outright.
* **The notes are the merged pull requests' titles**, written to
  `release-notes/<version>.md` and committed with the release, then
  published with the install and try commands for that version.
* **A release is one commit and one tag, pushed together.** If `main` moved
  while the suite ran, the push is refused and this run releases nothing:
  the run for the newer commit releases everything, this change included.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import types
import importlib.util
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INIT = ROOT / "intuition_cad" / "__init__.py"
NOTES_DIR = ROOT / "release-notes"
#: The source repository, which also carries the releases since 2026-12-16.
PRODUCT_REPO = RELEASE_REPO = "maxhersc/intuition-cad"
#: Files that name the current release and are raised with it. Every
#: occurrence of the old version in them is the current release (pinned by
#: tests/test_release.py). History files (listing/CHECKLIST.md) are left.
VERSION_FILES = (
    "intuition_cad/__init__.py",
    "listing/claude-directory.md",
    "listing/mcp-registry/server.json",
    "listing/smithery/smithery.yaml",
)
#: Files outside the wheel's tree whose change still reaches a user.
#: README.md is the package's PyPI page (`readme` in pyproject.toml since
#: 2026-12-21), so a change to it reaches users too: the listings merge that
#: added the MCP Registry's `mcp-name` line released nothing until this.
ALSO_SHIPPED = {"pyproject.toml", "requirements.txt", "README.md"}
LEVELS = ("patch", "minor", "major")
_VERSION = re.compile(r"^\d+\.\d+\.\d+$")


class Stop(Exception):
    """A reason this run cannot release, said and exit code 1."""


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


def next_version(old: str, level: str) -> str:
    a, b, c = parse(old)
    if level == "major":
        return f"{a + 1}.0.0"
    if level == "minor":
        return f"{a}.{b + 1}.0"
    return f"{a}.{b}.{c + 1}"


def level_of(labels: list[str]) -> str:
    """The largest level any merged pull request's labels ask for."""
    names = {lab.lower().removeprefix("release:") for lab in labels}
    for level in ("major", "minor"):
        if level in names:
            return level
    return "patch"


def bump_text(text: str, old: str, new: str) -> str:
    """Every whole occurrence of `old` (not part of a longer version, so
    0.5.0 never touches 10.5.0 or 0.5.01) becomes `new`."""
    pattern = re.compile(r"(?<![\d.])" + re.escape(old) + r"(?![\d])(?!\.\d)")
    return pattern.sub(new, text)


def _hatch_build():
    """`hatch_build.py`'s own rule for what the wheel carries, loaded without
    hatchling (a stub stands in for the one base class it imports)."""
    names = ["hatchling", "hatchling.builders", "hatchling.builders.hooks",
             "hatchling.builders.hooks.plugin", "hatchling.builders.hooks.plugin.interface"]
    saved = {n: sys.modules.get(n) for n in names}
    try:
        for n in names:
            sys.modules[n] = types.ModuleType(n)
        sys.modules[names[-1]].BuildHookInterface = object
        spec = importlib.util.spec_from_file_location("_hatch_build", ROOT / "hatch_build.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        for n, m in saved.items():
            if m is None:
                sys.modules.pop(n, None)
            else:
                sys.modules[n] = m


_HB = _hatch_build()


def shipped(path: str) -> bool:
    """Whether a changed repository path reaches a user: a file the wheel
    carries (`hatch_build.product_files`' rule), the package itself, or the
    dependencies."""
    if path in ALSO_SHIPPED:
        return True
    parts = path.split("/")
    name = parts[-1]
    if len(parts) == 1:
        return bool(_HB.MODULE.match(name)) and name not in _HB.NOT_PRODUCT
    if parts[0] == "native":
        return parts[1] in ("src", "Cargo.toml", "Cargo.lock")
    if parts[0] == "intuition_cad":
        return "__pycache__" not in parts
    if parts[0] in _HB.FOLDERS:
        return (not _HB.SKIP_PARTS.intersection(parts) and not name.endswith(".pyc")
                and " " not in name)
    return False


def pr_numbers(subjects: list[str]) -> list[int]:
    """Pull requests named by merge or squash commit subjects."""
    found = []
    for s in subjects:
        m = re.match(r"Merge pull request #(\d+)", s) or re.search(r"\(#(\d+)\)\s*$", s)
        if m and int(m.group(1)) not in found:
            found.append(int(m.group(1)))
    return found


def notes_for(version: str, titles: list[str]) -> str:
    lines = [f"Changes in {version}:", ""]
    lines += [f"- {t.strip()}" for t in titles if t.strip()] or ["- Maintenance."]
    return "\n".join(lines) + "\n"


def notes_path(version: str) -> Path:
    return NOTES_DIR / f"{version}.md"


def release_body(version: str, notes: str) -> str:
    """The release's text: the notes, then the commands for this version."""
    return (notes.rstrip() + "\n\n"
            "Install, or update from an earlier version:\n\n"
            f"```\nuvx intuition-cad@{version} install\n```\n\n"
            "Then:\n\n"
            f"```\nuvx intuition-cad@{version} try\n```\n")


# --- the plan, read from git and GitHub -------------------------------------

@dataclass
class Plan:
    old: str
    since: str | None              # the last release's tag here, or None
    changed: list[str] = field(default_factory=list)
    prs: list[dict] = field(default_factory=list)
    level: str = "patch"
    version: str = ""

    @property
    def release(self) -> bool:
        return self.since is None or bool(self.changed)

    def say(self) -> str:
        if not self.release:
            return (f"No release: nothing a user gets changed since {self.since} "
                    f"(tests, docs and tools are not released).")
        since = self.since or "the last published release (no release tag here yet)"
        shown = ", ".join(self.changed[:8]) + (" ..." if len(self.changed) > 8 else "")
        lines = [f"Release {self.version} ({self.level}, from {self.old}), since {since}."]
        if self.changed:
            lines.append(f"Shipped files changed: {shown}")
        lines += [f"  #{p['number']} {p['title']}  {p.get('labels') or ''}" for p in self.prs]
        return "\n".join(lines)


def run(*cmd: str, check: bool = True) -> str:
    done = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True)
    if check and done.returncode != 0:
        detail = (done.stderr or done.stdout or "").strip()
        raise Stop(f"`{' '.join(cmd)}` failed" + (f": {detail}" if detail else ""))
    return (done.stdout or "").strip()


def _pr(number: int) -> dict:
    out = run("gh", "pr", "view", str(number), "-R", PRODUCT_REPO,
              "--json", "number,title,labels")
    data = json.loads(out)
    return {"number": data["number"], "title": data["title"],
            "labels": [lab["name"] for lab in data.get("labels", [])]}


def make_plan(version: str | None = None) -> Plan:
    old = current_version()
    since = run("git", "describe", "--tags", "--match", "v*", "--abbrev=0", check=False) or None
    plan = Plan(old=old, since=since)
    if since:
        diff = run("git", "diff", "--name-only", f"{since}..HEAD")
        plan.changed = [p for p in diff.splitlines() if shipped(p)]
        subjects = run("git", "log", "--format=%s", f"{since}..HEAD").splitlines()
        plan.prs = [_pr(n) for n in pr_numbers(subjects)]
    else:
        when = run("gh", "release", "view", "-R", RELEASE_REPO,
                   "--json", "publishedAt", "-q", ".publishedAt")
        out = run("gh", "pr", "list", "-R", PRODUCT_REPO, "--state", "merged",
                  "--search", f"merged:>={when}", "--json", "number,title,labels",
                  "--limit", "300")
        plan.prs = [{"number": p["number"], "title": p["title"],
                     "labels": [lab["name"] for lab in p.get("labels", [])]}
                    for p in sorted(json.loads(out or "[]"), key=lambda p: p["number"])]
    plan.level = level_of([lab for p in plan.prs for lab in p["labels"]])
    plan.version = version or next_version(old, plan.level)
    check_newer(plan.version, old)
    return plan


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


def output(**values: str) -> None:
    """Step outputs for the workflow (`$GITHUB_OUTPUT`), and the log."""
    target = os.environ.get("GITHUB_OUTPUT")
    for k, v in values.items():
        print(f"{k}={v}")
        if target:
            with open(target, "a") as fh:
                fh.write(f"{k}={v}\n")


def auto(version: str | None) -> None:
    plan = make_plan(version)
    print(plan.say())
    if not plan.release and not version:
        output(release="false")
        return
    if run("gh", "release", "view", f"v{plan.version}", "-R", RELEASE_REPO, check=False):
        raise Stop(f"{RELEASE_REPO} already has a release v{plan.version}")
    NOTES_DIR.mkdir(exist_ok=True)
    notes = notes_path(plan.version)
    notes.write_text(notes_for(plan.version, [p["title"] for p in plan.prs]))
    changed = bump_files(plan.old, plan.version)
    run("git", "add", "--", *changed, str(notes.relative_to(ROOT)))
    run("git", "commit", "-q", "-m", f"Release {plan.version} [skip ci]\n\n"
        "Made by .github/workflows/release.yml after the full suite passed.")
    run("git", "tag", "-a", f"v{plan.version}", "-m", f"Intuition CAD {plan.version}")
    pushed = subprocess.run(["git", "push", "--atomic", "origin", "HEAD:main",
                             f"v{plan.version}"], cwd=ROOT, text=True, capture_output=True)
    if pushed.returncode != 0:
        print("main moved on while this run tested; the run for the newer commit "
              "releases everything, this change included.\n" + pushed.stderr.strip())
        output(release="false")
        return
    output(release="true", version=plan.version, tag=f"v{plan.version}")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--plan", action="store_true", help="say what a release now would be")
    ap.add_argument("--auto", action="store_true", help="the workflow's release step")
    ap.add_argument("--version", help="release this version instead of the computed one")
    ap.add_argument("--body", metavar="VERSION", help="print the release's text")
    ap.add_argument("--github-output", action="store_true",
                    help="with --plan: write release=true|false for the workflow")
    args = ap.parse_args(argv)
    try:
        if args.version:
            parse(args.version)
        if args.body:
            path = notes_path(args.body)
            if not path.is_file():
                raise Stop(f"release-notes/{args.body}.md is missing")
            sys.stdout.write(release_body(args.body, path.read_text()))
        elif args.auto:
            auto(args.version)
        elif args.plan:
            plan = make_plan(args.version)
            print(plan.say())
            if args.github_output:
                output(release="true" if (plan.release or args.version) else "false",
                       version=plan.version)
        else:
            ap.error("nothing to do: --plan, --auto or --body")
        return 0
    except Stop as why:
        print(f"release: {why}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
