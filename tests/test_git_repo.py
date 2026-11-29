"""git_repo.py, git_bridge.auto_commit and the lead's git tool, against real
git in a temporary folder (GITHUB.md). GitHub is never called.

What is load-bearing:

  * A FOLDER INSIDE ANOTHER REPOSITORY IS NOT TRACKED. Intuition CAD must never
    commit into a repository the project folder merely sits in.
  * AUTOMATIC COMMITS ARE MARKED, AND THE COMMIT BUTTON FOLDS ONLY UNPUSHED
    ONES. A commit on the remote is never rewritten.
  * A DESIGN'S CHANGE IS WORDS, from the recipe, never lines of JSON.
  * A DESIGN CHANGED ON BOTH BRANCHES STOPS THE MERGE with its name, and
    picking a side finishes it.
  * TWO SAVES OF ONE DESIGN DO NOT CONFLICT on a time (design_file has none).
"""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from _harness import check, report, section

import git_repo as g  # noqa: E402
import git_bridge  # noqa: E402
import design_file  # noqa: E402

if g.git_binary() is None:
    print("SKIP  no git on this machine")
    print("\nRESULT: ALL PASSED  (0 assertions, skipped)")
    raise SystemExit(0)

TMP = Path(tempfile.mkdtemp(prefix="athena-git-"))


def design(folder: Path, h: int, hole: bool = False, name: str = "Mug") -> Path:
    recipe = [{"action": "user_parameters", "args": {"names": "h", "values_mm": str(h)}},
              {"action": "block", "args": {"w": 10}}]
    if hole:
        recipe.append({"action": "hole", "args": {"d": 6}})
    data = design_file.contents({"id": "a", "recipe": recipe}, name=name)
    return design_file.write(folder / f"{name}.athena", data)


# ═════════════════════════════════════════════════════════════════════════════
section("A project becomes a repository only when asked, and only at its top")

proj = TMP / "proj"
proj.mkdir()
design(proj, 90)
check("an untracked folder is not a repository", not g.is_repo(proj))
check("its status says so and nothing more", g.status(proj)["repo"] is False)
check("no commit is made in an untracked project",
      git_bridge.auto_commit(None, str(proj / "Mug.athena"), str(proj)) is None)
g.init(proj)
check("start tracking makes a repository", g.is_repo(proj))
ignore = (proj / ".gitignore").read_text()
check("run papers and exports are ignored", ".athena/" in ignore and "*.step" in ignore)
check("the first commit holds the design",
      g.log(proj)[0]["designs"][0]["path"] == "Mug.athena")
inner = proj / "sub"
inner.mkdir()
check("a folder INSIDE a repository is not a repository of its own", not g.is_repo(inner))
check("and so it is never committed into",
      git_bridge.auto_commit(None, str(design(inner, 1)), str(inner)) is None)
shutil.rmtree(inner)

# ═════════════════════════════════════════════════════════════════════════════
section("Changes are said in words")

design(proj, 95)
ch = g.status(proj)["changes"]
check("the changed design is listed by name", ch and ch[0]["name"] == "Mug", ch)
check("its change is the parameter, in words", ch[0]["summary"] == "h 90 → 95", ch)
design(proj, 95, hole=True)
check("an added step is said as the step",
      "added [hole] d=6" in g.status(proj)["changes"][0]["summary"])


# ═════════════════════════════════════════════════════════════════════════════
section("Automatic commits, and the Commit button")

class Sess:
    edits = [{"request": "add a 6 mm hole", "diff": {"summary": "1 added"}}]


sha = git_bridge.auto_commit(Sess(), str(proj / "Mug.athena"), str(proj), "add a 6 mm hole")
check("a changed design is committed by itself", bool(sha))
top = g.log(proj)[0]
check("the commit says the design and what was asked",
      top["subject"] == "Mug: add a 6 mm hole", top["subject"])
check("and is marked automatic", top["auto"])
check("nothing changed is no commit",
      git_bridge.auto_commit(Sess(), str(proj / "Mug.athena"), str(proj)) is None)
design(proj, 100, hole=True)
git_bridge.auto_commit(Sess(), str(proj / "Mug.athena"), str(proj), "taller")
check("two automatic saves are waiting to be named", g.status(proj)["unnamed"] == 2)
draft = g.draft_message(proj)
check("the drafted message names the design and the change",
      draft.startswith("Update Mug") and "h 90 → 100" in draft, draft)
g.commit_named(proj, "Taller mug with a hole")
log = g.log(proj)
check("the Commit button folds them into one named commit",
      log[0]["subject"] == "Taller mug with a hole" and not log[0]["auto"]
      and len(log) == 2, [c["subject"] for c in log])
check("nothing is left unnamed", g.status(proj)["unnamed"] == 0)

# A pushed automatic commit is never folded.
remote = TMP / "remote.git"
subprocess.run(["git", "init", "--bare", "-b", "main", str(remote)], capture_output=True, check=True)
g.set_remote(proj, str(remote))
design(proj, 110, hole=True)
git_bridge.auto_commit(Sess(), str(proj / "Mug.athena"), str(proj), "110")
g.push(proj)
pushed = g.head(proj)
design(proj, 120, hole=True)
git_bridge.auto_commit(Sess(), str(proj / "Mug.athena"), str(proj), "120")
check("only the unpushed automatic save waits to be named", g.status(proj)["unnamed"] == 1)
g.commit_named(proj, "Even taller")
check("the pushed commit is still there, unchanged",
      g.log(proj)[1]["sha"] == pushed)
check("the status counts what there is to push", g.status(proj)["ahead"] == 1)
g.push(proj)
check("after a push there is nothing to push", g.status(proj)["ahead"] == 0)

# ═════════════════════════════════════════════════════════════════════════════
section("A commit's detail and restoring a version")

detail = g.commit_detail(proj, "HEAD")
check("a commit says each design's change", detail["designs"][0]["summary"] == "h 110 → 120",
      detail["designs"])
check("and the two file versions' hashes, which pictures are cached by",
      detail["designs"][0]["blob_before"] and detail["designs"][0]["blob_after"])
first = g.log(proj)[-1]["sha"]
g.restore(proj, "Mug.athena", first)
check("restoring a version is a new commit with the old file",
      json.loads((proj / "Mug.athena").read_text())["recipe"][0]["args"]["values_mm"] == "90"
      and g.log(proj)[0]["subject"].startswith("Restore Mug"))

# ═════════════════════════════════════════════════════════════════════════════
section("Branches, and a merge that conflicts")

g.create_branch(proj, "wide lid")
check("a name with a space becomes a branch name", g.branch(proj) == "wide-lid")
design(proj, 130)
git_bridge.auto_commit(Sess(), str(proj / "Mug.athena"), str(proj), "130")
changed = g.switch(proj, "main")
check("switching says which design files changed, to reopen them",
      changed == [str(proj.resolve() / "Mug.athena")], changed)
design(proj, 77)
try:
    g.switch(proj, "wide-lid")
    refused = False
except g.GitError as exc:
    refused = "Commit or discard" in str(exc)
check("a switch with uncommitted changes is refused, naming the file", refused)
g.discard(proj, "Mug.athena")
check("discard puts the file back", g.status(proj)["changes"] == [])
design(proj, 80)
git_bridge.auto_commit(Sess(), str(proj / "Mug.athena"), str(proj), "80")
preview = g.merge_preview(proj, "wide-lid")
check("a merge preview says what the branch changed",
      "h" in preview["designs"][0]["summary"], preview)
m = g.merge(proj, "wide-lid")
check("a design changed on both branches stops the merge with its name",
      not m.ok and m.conflicts == ["Mug.athena"] and "Mug" in m.message, m)
check("the status shows the merge and the conflict",
      g.status(proj)["merging"] and g.status(proj)["changes"][0]["status"] == "conflicted")
g.resolve(proj, "Mug.athena", "theirs")
check("picking a side finishes the merge", not g.merging(proj)
      and json.loads((proj / "Mug.athena").read_text())["recipe"][0]["args"]["values_mm"] == "130")
names = [b["name"] for b in g.branches(proj)]
check("branches are listed, a pushed one once", names.count("main") == 1 and "wide-lid" in names, names)
check("the merged branch can be deleted", "Deleted" in g.delete_branch(proj, "wide-lid"))

# ═════════════════════════════════════════════════════════════════════════════
section("GitHub's own HEAD is not listed as a branch")
bare = TMP / "remote.git"
subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
g.run(proj, "remote", "add", "origin", str(bare), check=False)
g.run(proj, "push", "-q", "origin", "--all")
g.run(proj, "fetch", "-q", "origin")
g.run(proj, "remote", "set-head", "origin", "-a", check=False)
names = [b["name"] for b in g.branches(proj)]
check("origin/HEAD (shortened by git to plain 'origin') is left out", "origin" not in names, names)
check("a pushed branch is shown once, as the local one", names.count("main") == 1 and "origin/main" not in names, names)
g.run(proj, "remote", "remove", "origin", check=False)

section("Two saves of one design do not conflict on a time")

a = design_file.contents({"id": "a", "recipe": []}, name="X")
check("a design file has no time in it", "saved" not in a)

# ═════════════════════════════════════════════════════════════════════════════
section("The agent's git tool, as the app runs it")
# The lead's `git` tool went with the lead; the one agent's is
# `agent_tools.git_action`, asked through the app's `ask_user` (PIPELINE_REMOVAL.md).

import agent_tools  # noqa: E402
import pipeline  # noqa: E402
import runtime  # noqa: E402


def _git(decision):
    return agent_tools.git_action(decision, runtime._project_folder, runtime.ask_user)


pipeline.use_project(str(proj))
check("an unknown action is refused", _git({"action": "rebase"}).startswith("REFUSED"))
check("status is said in words", "On branch main" in _git({"action": "status"}))
check("history lists commits", "Latest commits" in _git({"action": "history"}))
check("a branch is made", "lid-v2" in _git({"action": "branch", "name": "lid-v2"}))
asked = []
pipeline.set_ask_handler(lambda q: asked.append(q) or "no")
out = _git({"action": "push"})
check("a push asks the user first, and a no does nothing",
      asked and "GitHub" in asked[0] and out.startswith("Not done"), out)
pipeline.set_ask_handler(None)
pipeline.use_project(None)
check("with no project there is no history",
      _git({"action": "status"}).startswith("REFUSED"))

section("the pull request a design shows in the sidebar")
prs = [{"number": 9, "state": "closed", "title": "Dropped", "url": "u9"},
       {"number": 8, "state": "merged", "title": "Taller", "url": "u8"},
       {"number": 7, "state": "open", "title": "Wide lid", "url": "u7", "draft": True},
       {"number": 3, "state": "merged", "title": "Old", "url": "u3"}]
shown = git_bridge.designs_in_pulls(prs, {9: ["Mug.athena"], 8: ["Mug.athena", "Lid.athena", "README.md"],
                                          7: ["Mug.athena"], 3: ["Lid.athena", "Cup.athena"]})
check("an open pull request wins over a newer merged one", shown["Mug.athena"]["number"] == 7)
check("a draft is said to be one", shown["Mug.athena"]["draft"] is True)
check("with none open, the newest merged one", shown["Lid.athena"]["number"] == 8)
check("an older merged one still marks a design nothing newer touches", shown["Cup.athena"]["number"] == 3)
check("a closed, unmerged one is nobody's badge", all(v["number"] != 9 for v in shown.values()))
check("only designs get a badge", "README.md" not in shown)

# ═════════════════════════════════════════════════════════════════════════════
section("A pull request's words are drafted from what changed")

check("the base is the project's main branch", g.default_base(proj) == "main", g.default_base(proj))
none = g.draft_pull(proj)
check("a branch with nothing ahead of its base has nothing to propose", none["commits"] == 0, none)
g.create_branch(proj, "wider-mug")
design(proj, 105, hole=True)
g.commit_named(proj, "Wider mug")
pr = g.draft_pull(proj)
check("one named commit is the title", pr["title"] == "Wider mug", pr["title"])
check("the commits ahead are counted", pr["commits"] == 1, pr)
check("the body names the design and its change in words",
      "**Mug**" in pr["body"] and "h 130 → 105" in pr["body"], pr["body"])
check("the base is named in the draft", pr["base"] == "main", pr)
check("the designs it changes are listed with their words",
      [(f["name"], f["design"]) for f in pr["files"]] == [("Mug", True)]
      and "h 130 → 105" in pr["files"][0]["summary"], pr["files"])
design(proj, 110, hole=True)
g.commit_named(proj, "Taller again")
pr2 = g.draft_pull(proj)
check("several named commits make the title the designs", pr2["title"] == "Update Mug", pr2["title"])
check("and are listed, oldest first, in the body",
      pr2["body"].index("Wider mug") < pr2["body"].index("Taller again"), pr2["body"])

design(proj, 120, hole=True)
(proj / "notes.txt").write_text("not a design")
before = len(g.log(proj))
check("a design left uncommitted is saved before a pull request", g.save_changes(proj) == 1)
check("as an automatic save, one commit", len(g.log(proj)) == before + 1 and g.log(proj)[0]["auto"])
check("a file that is not a design is left alone",
      [c["path"] for c in g.status(proj)["changes"]] == ["notes.txt"], g.status(proj)["changes"])
check("saving again changes nothing", g.save_changes(proj) == 0)

shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=53))
