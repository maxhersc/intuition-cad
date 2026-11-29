"""The Project page's side of the bridge (GITHUB.md): git and GitHub commands
from the Mac app, and the pictures of past versions of a part.

Every command is `{"cmd": "git", "op": <op>, "project": <folder>, ...}` and
every answer is ONE event, `{"kind": "git", "op": <op>, "project": ..., "ok":
bool, "message": str, "data": ...}`, so the app has one place to read them.
An op that changes the repository is followed by a fresh `status`.

Three threads of its own, never the design worker:

  * git and GitHub writes run one at a time on `_jobs`, so a slow push never
    holds up a Stop and two clicks never race on one repository.
  * What only READS from GitHub (pull requests, issues, releases, people, the
    sidebar's badges) runs on `_net`, so a slow answer from the network never
    holds up the repository's own status and log: the page's first screen is
    local git, and it used to wait behind up to twenty GitHub requests made
    one after another (about 12 s cold).
  * Pictures of past versions are built on `_parts`, in the Library's preview
    kernel (`Bridge._preview_kernel`), with the design scoped to the thread
    (`llm.scoped_design`) and its events muted (`runtime.quiet`), so a replay
    of an old recipe never touches the open design or lands in a chat. They
    are cached by the git blob hash: the same file is drawn once, ever.
"""
from __future__ import annotations

import json
import os
import queue
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import git_repo
import github_api
import kernel_client
import llm
import pipeline
import session as design_session
import recipe_runs
import runtime

#: Ops that rewrite files under open designs: refused while a design runs.
WRITES_FILES = {"switch", "merge", "pull", "restore", "resolve", "discard",
                "merge_abort", "branch_create"}
#: Exports a release takes from the project folder.
EXPORT_SUFFIXES = (".step", ".stp", ".stl", ".3mf")


#: How many of a repository's newest pull requests the sidebar looks through.
PULLS_LOOKED_AT = 20
#: Ops that only read from GitHub: they run on their own thread (`_net`).
NETWORK_READS = {"design_pulls", "pulls", "pull_detail", "issues", "issue_detail",
                 "releases", "people", "me"}
#: How long the sidebar's pull-request badges are kept before GitHub is asked
#: again (a pull request opened, merged or closed from here forgets them).
DESIGN_PULLS_SECONDS = 60
#: How many pull requests' file lists are fetched at once.
PULL_FILES_WORKERS = 8


def designs_in_pulls(pulls: list[dict], files: dict[int, list[str]]) -> dict[str, dict]:
    """The pull request each design file belongs to, for the sidebar's badge.

    *pulls* is newest first. A design in an open pull request shows that one
    (a draft too); with none open, the newest merged one. A closed one that
    was never merged is nobody's badge.
    """
    best: dict[str, tuple[int, dict]] = {}
    for pr in pulls:
        rank = {"open": 0, "merged": 1}.get(pr.get("state"))
        if rank is None:
            continue
        for path in files.get(pr["number"], []):
            if not git_repo.is_design(path) or (path in best and best[path][0] <= rank):
                continue
            best[path] = (rank, {"number": pr["number"], "state": pr["state"],
                                 "draft": bool(pr.get("draft")), "url": pr.get("url"),
                                 "title": pr.get("title") or ""})
    return {path: pr for path, (_, pr) in best.items()}


def mesh_dir() -> Path:
    return kernel_client.private_home().parent / "git-meshes"


class GitBridge:
    def __init__(self, bridge) -> None:
        self.bridge = bridge
        self._jobs: queue.Queue = queue.Queue()
        self._parts: queue.Queue = queue.Queue()
        self._net: queue.Queue = queue.Queue()
        self._pending_parts: set[str] = set()
        #: The sidebar's badges by (owner, repository): (when, designs).
        self._design_pulls: dict[tuple, tuple[float, dict]] = {}
        #: A pull request's files by (repository, number, head commit): the
        #: same commit is asked about once.
        self._pr_files: dict[tuple, list[str]] = {}
        threading.Thread(target=self._loop, args=(self._jobs, self._run_op),
                         daemon=True, name="athena-git").start()
        threading.Thread(target=self._loop, args=(self._net, self._run_op),
                         daemon=True, name="athena-git-net").start()
        threading.Thread(target=self._loop, args=(self._parts, self._build_part),
                         daemon=True, name="athena-git-parts").start()

    # ── plumbing ─────────────────────────────────────────────────────────

    @staticmethod
    def _loop(jobs: queue.Queue, handler) -> None:
        while True:
            cmd = jobs.get()
            try:
                handler(cmd)
            except Exception:  # noqa: BLE001 — one job must not end the thread
                traceback.print_exc()

    def reply(self, cmd: dict, ok: bool, message: str = "", data=None, **extra) -> None:
        self.bridge.send("git", op=cmd.get("op"), project=cmd.get("project"),
                         ok=ok, message=message, data=data, request=cmd.get("request"), **extra)

    def handle(self, cmd: dict) -> None:
        op = str(cmd.get("op") or "")
        if op == "part":
            key = f"{cmd.get('project')}|{cmd.get('sha')}|{cmd.get('path')}"
            if key not in self._pending_parts:
                self._pending_parts.add(key)
                self._parts.put(dict(cmd, _key=key))
            return
        if op in WRITES_FILES and self.bridge.worker is not None:
            self.reply(cmd, False, "A design is running. Wait for it to finish, or stop it, "
                                   "before changing branches or files.")
            return
        (self._net if op in NETWORK_READS else self._jobs).put(cmd)

    def _run_op(self, cmd: dict) -> None:
        op = str(cmd.get("op") or "")
        fn = getattr(self, f"op_{op}", None)
        if fn is None:
            self.reply(cmd, False, f"Unknown git op {op!r}.")
            return
        try:
            fn(cmd)
        except (git_repo.GitError, github_api.GitHubError) as exc:
            self.reply(cmd, False, str(exc))
            if op not in ("status", "log", "pull_draft") and op not in NETWORK_READS:
                self._status(cmd)
        except Exception as exc:  # noqa: BLE001 — reported, never raised
            traceback.print_exc()
            self.reply(cmd, False, f"{type(exc).__name__}: {exc}")

    @staticmethod
    def _project(cmd: dict) -> Path:
        project = cmd.get("project")
        if not isinstance(project, str) or not project:
            raise git_repo.GitError("This design is in no project folder.")
        return git_repo.folder(project)

    def _gh(self, cmd: dict) -> tuple[str, str]:
        url = git_repo.remote_url(self._project(cmd))
        gh = git_repo.github_repo(url)
        if gh is None:
            raise github_api.GitHubError("This project is not on GitHub yet. Publish it first.")
        if cmd.get("op") in ("pull_create", "pull_merge", "pull_close"):
            self._design_pulls.pop(gh, None)  # the badges are out of date now
        return gh

    def _status(self, cmd: dict) -> None:
        project = self._project(cmd)
        data = git_repo.status(project)
        if data.get("repo"):
            try:
                data["draft"] = git_repo.draft_message(project)
            except git_repo.GitError:
                data["draft"] = ""
        self.bridge.send("git", op="status", project=str(project), ok=True,
                         message="", data=data)

    def _done(self, cmd: dict, message: str, data=None, changed=None) -> None:
        self.reply(cmd, True, message, data)
        if changed:
            self.bridge.send("git_designs_changed", project=cmd.get("project"),
                             paths=list(changed))
        self._status(cmd)

    # ── the repository ───────────────────────────────────────────────────

    def op_status(self, cmd):
        self._status(cmd)

    def op_init(self, cmd):
        self._done(cmd, git_repo.init(self._project(cmd)))

    def op_log(self, cmd):
        project = self._project(cmd)
        commits = git_repo.log(project, limit=int(cmd.get("limit") or 300),
                               all_branches=bool(cmd.get("all")))
        self.reply(cmd, True, "", {"commits": commits})

    def op_commit_detail(self, cmd):
        self.reply(cmd, True, "", git_repo.commit_detail(self._project(cmd), str(cmd.get("sha"))))

    def op_compare(self, cmd):
        project = self._project(cmd)
        self.reply(cmd, True, "", {"base": cmd.get("base"), "head": cmd.get("head"),
                                   "files": git_repo.compare(project, str(cmd.get("base")),
                                                             str(cmd.get("head")))})

    def op_commit(self, cmd):
        message = git_repo.commit_named(self._project(cmd), str(cmd.get("message") or ""))
        if cmd.get("push"):
            project = self._project(cmd)
            if git_repo.remote_url(project):
                message += " " + git_repo.push(project, github_api.token())
        self._done(cmd, message)

    def op_discard(self, cmd):
        project = self._project(cmd)
        path = str(cmd.get("path") or "")
        self._done(cmd, git_repo.discard(project, path),
                   changed=[str(project / path)] if git_repo.is_design(path) else None)

    def op_restore(self, cmd):
        project = self._project(cmd)
        path = str(cmd.get("path") or "")
        self._done(cmd, git_repo.restore(project, path, str(cmd.get("sha"))),
                   changed=[str(project / path)])

    def op_branches(self, cmd):
        self.reply(cmd, True, "", {"branches": git_repo.branches(self._project(cmd))})

    def op_branch_create(self, cmd):
        project = self._project(cmd)
        before = git_repo.head(project)
        message = git_repo.create_branch(project, str(cmd.get("name") or ""),
                                         start=cmd.get("start") or None,
                                         switch_to=cmd.get("switch", True) is not False)
        changed = git_repo._changed_designs(project, before, git_repo.head(project))
        self._done(cmd, message, changed=changed)
        self.op_branches(dict(cmd, op="branches"))

    def op_switch(self, cmd):
        name = str(cmd.get("name") or "")
        changed = git_repo.switch(self._project(cmd), name)
        self._done(cmd, f"Switched to {name.removeprefix('origin/')}.", changed=changed)
        self.op_branches(dict(cmd, op="branches"))

    def op_branch_delete(self, cmd):
        self._done(cmd, git_repo.delete_branch(self._project(cmd), str(cmd.get("name") or "")))
        self.op_branches(dict(cmd, op="branches"))

    def op_branch_rename(self, cmd):
        self._done(cmd, git_repo.rename_branch(self._project(cmd), str(cmd.get("name") or ""),
                                               str(cmd.get("to") or "")))
        self.op_branches(dict(cmd, op="branches"))

    def op_merge_preview(self, cmd):
        self.reply(cmd, True, "", git_repo.merge_preview(self._project(cmd), str(cmd.get("branch"))))

    def _merged(self, cmd, merged: git_repo.Merged):
        if merged.ok:
            self._done(cmd, merged.message, changed=merged.changed)
        else:
            self.reply(cmd, False, merged.message, {"conflicts": merged.conflicts})
            self._status(cmd)

    def op_merge(self, cmd):
        self._merged(cmd, git_repo.merge(self._project(cmd), str(cmd.get("branch") or "")))
        self.op_branches(dict(cmd, op="branches"))

    def op_resolve(self, cmd):
        project = self._project(cmd)
        path = str(cmd.get("path") or "")
        self._done(cmd, git_repo.resolve(project, path, str(cmd.get("side") or "")),
                   changed=[str(project / path)])

    def op_merge_abort(self, cmd):
        self._done(cmd, git_repo.abort_merge(self._project(cmd)))

    # ── the remote ───────────────────────────────────────────────────────

    def op_fetch(self, cmd):
        self._done(cmd, git_repo.fetch(self._project(cmd), github_api.token()))

    def op_push(self, cmd):
        self._done(cmd, git_repo.push(self._project(cmd), github_api.token()))

    def op_pull(self, cmd):
        self._merged(cmd, git_repo.pull(self._project(cmd), github_api.token()))

    def op_publish(self, cmd):
        """Make a GitHub repository for the project and push to it."""
        project = self._project(cmd)
        if not git_repo.is_repo(project):
            git_repo.init(project)
        if git_repo.remote_url(project):
            raise git_repo.GitError("This project already has a GitHub repository.")
        name = str(cmd.get("name") or project.name).strip().replace(" ", "-")
        made = github_api.create_repo(name, private=cmd.get("private", True) is not False,
                                      description=str(cmd.get("description") or ""))
        git_repo.set_remote(project, made["clone_url"])
        git_repo.push(project, github_api.token())
        self._done(cmd, f"Published to github.com/{made['owner']}/{made['repo']}.", made)

    def op_clone(self, cmd):
        url = str(cmd.get("url") or "").strip()
        if "/" in url and not url.startswith(("http", "git@")):
            url = f"https://github.com/{url.removesuffix('.git')}.git"
        into = Path(str(cmd.get("into") or "")).expanduser()
        target = git_repo.clone(url, into, github_api.token())
        self.reply(cmd, True, f"Cloned into {target}.", {"path": str(target)})

    # ── GitHub ───────────────────────────────────────────────────────────

    def op_me(self, cmd):
        self.reply(cmd, True, "", github_api.me())

    def op_pulls(self, cmd):
        owner, repo = self._gh(cmd)
        state = str(cmd.get("state") or "open")
        self.reply(cmd, True, "", {"state": state, "pulls": github_api.pulls(owner, repo, state)})

    def op_pull_detail(self, cmd):
        owner, repo = self._gh(cmd)
        project = self._project(cmd)
        pr = github_api.pull(owner, repo, int(cmd.get("number")))
        # The designs it changes, in words, from the repository itself.
        try:
            git_repo.fetch(project, github_api.token())
            git_repo.run(project, "fetch", "origin", f"pull/{pr['number']}/head", check=False,
                         env=git_repo._auth_env(github_api.token()))
            pr["designs"] = [f for f in git_repo.compare(project, pr["base_sha"], pr["head_sha"])
                             if git_repo.is_design(f["path"])]
        except git_repo.GitError as exc:
            pr["designs"], pr["designs_problem"] = [], str(exc)
        self.reply(cmd, True, "", pr)

    def op_pull_draft(self, cmd):
        """The title and description a pull request would open with."""
        self.reply(cmd, True, "", git_repo.draft_pull(self._project(cmd), cmd.get("base") or None))

    def op_pull_create(self, cmd):
        owner, repo = self._gh(cmd)
        project = self._project(cmd)
        head = str(cmd.get("head") or git_repo.branch(project))
        git_repo.save_changes(project)
        # The branch has to be on GitHub, with everything committed so far.
        if head == git_repo.branch(project) and (
                not git_repo.upstream(project) or git_repo.ahead_behind(project)[0] > 0):
            git_repo.push(project, github_api.token())
        pr = github_api.create_pull(owner, repo, title=str(cmd.get("title") or head),
                                    head=head, base=str(cmd.get("base") or "main"),
                                    body=str(cmd.get("body") or ""))
        self._done(cmd, f"Opened pull request #{pr['number']}.", pr)

    def op_pull_merge(self, cmd):
        owner, repo = self._gh(cmd)
        msg = github_api.merge_pull(owner, repo, int(cmd.get("number")), str(cmd.get("method") or "merge"))
        self._done(cmd, msg)

    def op_pull_close(self, cmd):
        owner, repo = self._gh(cmd)
        github_api.close_pull(owner, repo, int(cmd.get("number")))
        self.reply(cmd, True, "Closed.")

    def op_review(self, cmd):
        owner, repo = self._gh(cmd)
        github_api.review(owner, repo, int(cmd.get("number")), str(cmd.get("event") or "comment"),
                          str(cmd.get("body") or ""))
        self.reply(cmd, True, "Review sent.")

    def op_comment(self, cmd):
        owner, repo = self._gh(cmd)
        github_api.comment(owner, repo, int(cmd.get("number")), str(cmd.get("body") or ""))
        self.reply(cmd, True, "Comment sent.")

    def op_issues(self, cmd):
        owner, repo = self._gh(cmd)
        state = str(cmd.get("state") or "open")
        self.reply(cmd, True, "", {"state": state, "issues": github_api.issues(owner, repo, state)})

    def op_issue_detail(self, cmd):
        owner, repo = self._gh(cmd)
        self.reply(cmd, True, "", github_api.issue(owner, repo, int(cmd.get("number"))))

    def op_issue_create(self, cmd):
        owner, repo = self._gh(cmd)
        issue = github_api.create_issue(owner, repo, str(cmd.get("title") or ""), str(cmd.get("body") or ""))
        self.reply(cmd, True, f"Opened issue #{issue['number']}.", issue)

    def op_issue_state(self, cmd):
        owner, repo = self._gh(cmd)
        github_api.set_issue_state(owner, repo, int(cmd.get("number")), str(cmd.get("state") or "closed"))
        self.reply(cmd, True, "Done.")

    def op_releases(self, cmd):
        owner, repo = self._gh(cmd)
        self.reply(cmd, True, "", {"releases": github_api.releases(owner, repo)})

    def op_release_create(self, cmd):
        owner, repo = self._gh(cmd)
        project = self._project(cmd)
        tag = str(cmd.get("tag") or "").strip()
        if not tag:
            raise git_repo.GitError("A release needs a version, such as v1.0.")
        if git_repo.upstream(project) is None or git_repo.ahead_behind(project)[0]:
            git_repo.push(project, github_api.token())
        files = [p for p in sorted(project.iterdir())
                 if p.suffix.lower() in EXPORT_SUFFIXES and p.is_file()]
        made = github_api.create_release(owner, repo, tag=tag, name=str(cmd.get("name") or tag),
                                         body=str(cmd.get("body") or ""),
                                         target=git_repo.branch(project), files=files)
        note = (f" with {len(files)} exported file{'s' if len(files) != 1 else ''}" if files
                else " (no exports in the project folder to attach: use Export first)")
        self.reply(cmd, True, f"Released {tag}{note}.", made)

    def op_design_pulls(self, cmd):
        """Which pull request each design file is in, for the sidebar."""
        owner, repo = self._gh(cmd)
        kept = self._design_pulls.get((owner, repo))
        if kept and time.monotonic() - kept[0] < DESIGN_PULLS_SECONDS:
            self.reply(cmd, True, "", {"designs": kept[1]})
            return
        prs = github_api.pulls(owner, repo, "all")[:PULLS_LOOKED_AT]
        # Each pull request's files are one request: ask for the ones not
        # already known together instead of one after another.
        wanted = [pr for pr in prs if (owner, repo, pr["number"], pr["head_sha"]) not in self._pr_files]
        if wanted:
            with ThreadPoolExecutor(max_workers=PULL_FILES_WORKERS) as pool:
                found = list(pool.map(
                    lambda pr: [f["path"] for f in github_api.pull_files(owner, repo, pr["number"])], wanted))
            for pr, paths in zip(wanted, found):
                self._pr_files[(owner, repo, pr["number"], pr["head_sha"])] = paths
        files = {pr["number"]: self._pr_files[(owner, repo, pr["number"], pr["head_sha"])] for pr in prs}
        designs = designs_in_pulls(prs, files)
        self._design_pulls[(owner, repo)] = (time.monotonic(), designs)
        self.reply(cmd, True, "", {"designs": designs})

    def op_people(self, cmd):
        owner, repo = self._gh(cmd)
        self.reply(cmd, True, "", {"people": github_api.collaborators(owner, repo)})

    def op_invite(self, cmd):
        owner, repo = self._gh(cmd)
        self.reply(cmd, True, github_api.invite(owner, repo, str(cmd.get("login") or ""),
                                                str(cmd.get("role") or "write")))

    # ── pictures of past versions ────────────────────────────────────────

    def _build_part(self, cmd: dict) -> None:
        key = cmd.pop("_key", "")
        try:
            ok, path, message, blob = self._part(cmd)
        except Exception as exc:  # noqa: BLE001 — one picture must not end the others
            traceback.print_exc()
            ok, path, message, blob = False, None, f"{type(exc).__name__}: {exc}", None
        finally:
            self._pending_parts.discard(key)
        self.bridge.send("git_part", project=cmd.get("project"), sha=cmd.get("sha"),
                         path=cmd.get("path"), ok=ok, mesh=path, message=message, blob=blob)

    def _part(self, cmd: dict) -> tuple[bool, str | None, str, str | None]:
        project = self._project(cmd)
        sha, rel = str(cmd.get("sha") or ""), str(cmd.get("path") or "")
        if sha:
            blob = git_repo.blob(project, sha, rel)
            text = None
        else:
            # The file as it is on disk, not yet committed.
            file = project / rel
            if not file.is_file():
                return False, None, "This design's file is not there.", None
            text = file.read_text()
            blob = git_repo.run(project, "hash-object", "--", rel).stdout.strip()
        if blob is None:
            return False, None, "This design did not exist at that version.", None
        out = mesh_dir() / f"{blob}.json"
        if out.exists():
            return True, str(out), "", blob
        if text is None:
            text = git_repo.file_at(project, sha, rel)
        try:
            data = json.loads(text or "")
        except ValueError:
            return False, None, "That version of the file is not a design Intuition CAD can read.", blob
        recipe = data.get("recipe") if isinstance(data, dict) else None
        if not isinstance(recipe, list) or not recipe:
            return False, None, "That version has no part yet.", blob
        kernel = self.bridge._preview_kernel()
        if kernel is None:
            return False, None, "Past versions are drawn by Intuition CAD's own CAD, which isn't installed.", blob
        sess = design_session.DesignSession(
            id=f"git-{blob[:16]}", brief=data.get("brief") or "",
            requirements=data.get("requirements"), plan=data.get("plan"),
            materials_plan=data.get("materials_plan"), recipe=list(recipe))
        out.parent.mkdir(parents=True, exist_ok=True)
        scratch = out.with_suffix(".writing.json")
        with llm.scoped_design(), runtime.quiet(), kernel_client.using(kernel):
            try:
                error, _entries, _state = recipe_runs.replay_recipe(sess, label=data.get("name") or "Part")
            except (llm.PipelineError, pipeline.PipelineCancelled) as exc:
                error = str(exc) or "stopped"
            if error:
                return False, None, f"This version could not be rebuilt: {error}", blob
            reply = kernel.request("mesh", path=str(scratch), design=sess.id, timeout=60)
        if reply.get("status") != "success" or not scratch.exists():
            return False, None, str(reply.get("error") or "The kernel drew no picture."), blob
        os.replace(scratch, out)
        return True, str(out), "", blob


# ── the automatic commit ─────────────────────────────────────────────────────

def auto_commit(sess, file: str | None, project: str | None, request: str = "") -> str | None:
    """Commit a design's file after a turn changed it (GITHUB.md §9, Q5):
    locally, on the current branch, marked automatic. Pushes nothing. None when
    the project is not tracked or nothing changed. The message is what the
    user asked (*request*, the turn's words) and what changed, in words."""
    if not file or not project or not git_repo.is_repo(project):
        return None
    name = git_repo.design_name(Path(file).name)
    words = " ".join((request or "").split())
    body = ""
    edits = getattr(sess, "edits", None) or []
    if edits and isinstance(edits[-1], dict):
        body = str(((edits[-1].get("diff") or {}).get("summary")) or "")
        words = words or " ".join(str(edits[-1].get("request") or "").split())
    subject = f"{name}: {words}" if words else f"Update {name}"
    if len(subject) > 72:
        subject = subject[:71].rstrip() + "…"
    return git_repo.commit_design(project, file, subject, body)
