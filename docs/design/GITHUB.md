# Git and GitHub for designs — design note

> **2026-12-09:** The Git page and the rest of the Mac app went on 2026-12-08 (`MCP_ONLY.md`). `git_repo.py` and `github_api.py` stay, unused by the product: over MCP the client's own git is used.

Status: **built 2026-11-10, first pass** (slices 1–6 and the Library page's
removal from the app; §11 lists what is not done). Refs MAX-66.

Goal: a project is a real git repository, kept on GitHub, and the Mac app
gives you everything GitHub has (commits, branches, merges, pull requests,
reviews, issues, releases) on one page that shows **parts, never recipes or
JSON**. You never have to open github.com. Anything on the page can also be
asked of the AI ("commit this as 'thicker walls'", "open a PR for the lid
branch").

It works for one designer, and it is built for teams.

The owner's answers (2026-11-10):

1. Solo designers can use it; it is mainly for teams.
2. A real git repo, kept on GitHub.
3. Git controls on a page, and the AI does any of it when asked. **The page
   replaces the Library page.**
4. Branches, with merging. How a merge of two designs works is still open
   (§6).
5. Every real GitHub feature, done through GitHub, with the page drawing parts
   in place of code so Intuition CAD controls the UX.

## 1. What already exists

- **A design is one file**, `<Name>.athena`: JSON written with `indent=2`,
  so git can diff it line by line (`DESIGN_FILES.md`). The recipe in it
  rebuilds the part, and opening the file replays it.
- **A project is a real folder** the user picked (`projects.py`). Its hidden
  `.athena/` folder holds the run papers.
- **An edit is a record**: the actions added, removed and changed, the
  parameters moved, and the size and volume before and after
  (`edit_record.py`). Its diff functions work on any two recipes, not only on
  one edit.
- **Building a part without disturbing the open design**: the Library already
  renders previews in a kernel of its own (`Bridge._preview_kernel`), and
  `kernel_pool.fork` / `shadow.preview` build a recipe on a copy and read the
  checks off it.
- **A geometry diff view** (`EditDiff.swift`).
- `git` and `gh` are on this Mac. A user's Mac may have neither (§3).

## 2. What the user sees

The Library's sidebar row, its menu items and ⇧⌘L become **Project** (the
git page) for the selected design's project. It fills the window the way the
Library does today. Its sections:

| Section | What it shows | GitHub / git underneath |
|---|---|---|
| **Changes** | Every design changed since the last commit, as a card: the part now, the part at the last commit, and in words what changed ("hole 6 → 8 mm, wall 2 → 2.4 mm, +3.1 cm³"). A message box with an AI-drafted message, and **Commit**. Discard per design. | `git status`, `git add`, `git commit`, `git restore` |
| **History** | The branch graph, each commit a row with its message, author, time and a thumbnail of each design it touched. Clicking one shows the part at that commit and its diff from the previous one. **Restore this version**, **Branch from here**. | `git log --graph`, `git show`, `git revert`, `git branch <name> <commit>` |
| **Branches** | Each branch as a card with its latest part, how far ahead and behind it is, and who changed it last. Switch, create, rename, delete, **Merge into…**. | `git branch`, `git switch`, `git merge` |
| **Pull requests** | Open and closed PRs. One PR: each design it changes, before and after side by side, with the change in words; the conversation; reviews (approve, request changes, comment); checks; **Merge**. A comment can point at a face of the part (§5). | GitHub REST: pulls, reviews, review comments, merges |
| **Issues** | Issues for the project, with a part or a face attached by pointing at it. | GitHub REST: issues, comments, labels, assignees |
| **Releases** | A tagged version of the project, with STEP, STL and 3MF of each design attached (`exports.py`), and the part shown. | GitHub REST: releases, release assets; `git tag` |
| **Sync** | Always visible in the page's title: branch, ahead and behind, and **Pull** / **Push** / **Publish to GitHub**. | `git fetch`, `git pull`, `git push`, repo creation |
| **People** | Who has access and their role; invite by GitHub username. | GitHub REST: collaborators, org teams |

The JSON is never on screen. An expert can open the file in their own editor
from the "…" menu; that is the only place it shows.

**The AI does the same things.** The lead and the one agent get git tools,
with the same functions behind them as the page's buttons (§7).

## 3. Under it: git

**`git_repo.py`, running the system `git` binary from the Python side**,
reached through the bridge like everything else (`gui_bridge.py`). There is
no libgit2. The CLI is what GitHub documents, it handles credentials, hooks
and LFS the way the user's other tools do, and the tests can drive real
repositories in a temporary folder.

- **One repo per project folder.** A project that is not a repository gets
  **Start tracking changes** (`git init`, a first commit). One that already is
  a repository (the user's own) is used as it is.
- **What is committed:** the `.athena` files and anything else the user keeps
  in the folder (photos, notes, `ATHENA.md`). **What is not:** the hidden
  `.athena/` run folder and exports. Intuition CAD writes those lines into a
  `.gitignore` when it starts tracking, and adds lines to it, never removes
  any. Exports reach GitHub as release assets (§2), so there are no large
  binaries in history and no LFS in the first version.
- **The `saved` field has to go.** `design_file` writes the time of every
  save that changed something into the file (a save that changed nothing
  writes nothing). Two branches that each change a design then always
  conflict on that line, whatever else they did. Take it
  out of the file (the commit has the time), or make the merge driver (§6)
  ignore it. `id` stays: it is the same on both sides.
- **Switching branch rewrites the `.athena` files** under the open designs.
  The app reopens each changed design from its file (`design_store.open_file`,
  a replay of its recipe, about 6 s for the Pi 5 case). Switching is refused
  mid-run. If there are uncommitted changes, the app asks: commit them, take
  them along, or discard them.
- **git ships inside Intuition CAD.app** (Q1), so a Mac without the Command Line
  Tools works the same as one with them.
- **Every accepted edit is a commit** (Q5), made locally on the current
  branch; pushing is never automatic.

## 4. Under it: GitHub

- **Sign-in: a GitHub App, using the device flow.** The app shows a code,
  opens github.com/login/device, the user approves, and the app gets a user
  token. It is stored in the Keychain, never in `.env` or in the user's git
  config. A GitHub App, not an OAuth App, because the user picks which
  repositories Intuition CAD can touch and the tokens expire and refresh. The device
  flow needs no client secret in the app. This is a separate sign-in from the
  model gateway's Google one (`SIGNIN.md`); one account system later is Q2.
- **git uses the token through `GIT_ASKPASS`**, set only on the processes
  Intuition CAD starts, so the user's own git setup is untouched.
- **Everything else is the REST API** (`github_api.py`, plain HTTPS through
  `urllib`, no new dependency): repos, pulls, reviews, issues, releases,
  collaborators. Not `gh`, which the user may not have.
- **Repositories are private by default** when Intuition CAD creates them.
- **Offline**: everything local (commit, branch, switch, history, merge) works.
  Sync and the GitHub sections say "Can't reach GitHub" and keep what they
  last fetched.

## 5. Showing parts instead of files

- **A design at any commit is built from its recipe** in a kernel of the
  page's own, the way Library previews are built. That kernel is never the
  design's, so it never waits behind a run. Meshes and thumbnails are cached
  by **the git blob hash of the `.athena` file**: the same file content is
  built once, ever, whichever commit or branch it is in.
- **A recipe that no longer replays** (an action changed since) shows the step
  that failed in place of the part, never an empty card.
- **A diff is two parts and a sentence.** Before and after drawn side by side
  or overlaid, with the material added and removed tinted (`EditDiff.swift`),
  and the change in words from `edit_record`'s diff of the two recipes: steps
  added, removed and changed, parameters moved, size and volume.
- **Pointing at a face in a comment.** A PR review comment or an issue can
  carry picked faces. They are written into the comment's body as a short
  hidden marker (`faces.py`'s whitelist) under the text, so github.com shows
  the text and Intuition CAD draws the face. The comment is anchored to the
  `.athena` file, because GitHub anchors review comments to file lines.

## 6. Merging two designs (open, per the owner)

A merge where only one side changed a design is git's own, and it is fine.
The open question is **both sides changing the same design**. Steps, from
safe to clever:

1. **Every merge is built before it is committed.** Whatever git's text merge
   produces, the merged recipe is replayed on a kernel copy (`shadow.preview`'s
   pattern) and the blocking checks are read. A merge that does not replay, or
   brings a new finding, is not committed: the user sees both parts and the
   reason. Valid JSON is not a valid part, so this step is not optional.
2. **Conflict view**: the two parts and the common ancestor side by side; per
   design, keep mine / keep theirs.
3. **A merge driver for `.athena`** (`.gitattributes`: `*.athena merge=athena`)
   that merges by recipe entry and by parameter rather than by line:
   parameters three-way by name, recipe entries matched by position and
   action, a change on one side applied over the other, a real clash (both
   moved the same parameter to different values) asked. This is the "figure
   it out" part.

Step 1 goes in with merging. Steps 2 and 3 follow, once real merges show what
actually conflicts.

## 7. The AI as a git user

New tools for the lead and the one agent, sharing the page's functions:
`git_status`, `git_commit(message)`, `git_branch(name)`, `git_switch(name)`,
`git_merge(branch)`, `git_history(design)`, `git_restore(design, commit)`,
`github_push`, `github_pull`, `github_open_pr(title, body)`,
`github_comment(...)`.

- **Local actions run when asked**: commit, branch, switch, merge, restore.
  All of them can be undone locally.
- **Anything that reaches GitHub is shown as a card the user confirms**:
  push, open PR, merge a PR, comment, release, invite. It is other people's
  view of the project, and a push cannot be quietly taken back.
- **Commit messages** are drafted from the edit records since the last commit,
  the same words the Changes card shows.
- **Never** force-push, rewrite published history or delete a remote branch
  without the user typing it.

## 8. Slices

Each slice is its own PR, with tests green per commit. Each is tested on the
kernel with a real repo in a temporary folder, and GitHub against a fake HTTP
server (the way `test_baseline_run` fakes its MCP server).

1. **Local git, no GitHub.** The bundled git; `git_repo.py`; the `saved`
   field out of the file; `.gitignore`; a commit per accepted edit; bridge
   commands; the page with Changes, History (automatic commits folded) and
   Branches showing words and thumbnails, in the Library's sidebar row;
   reopening designs on switch; the AI's local tools.
2. **Parts per commit.** The page's own kernel, the blob-hash cache, diffs as
   two parts.
3. **GitHub sign-in and sync.** GitHub App, device flow, Keychain, `GIT_ASKPASS`;
   publish, clone, fetch, pull, push.
4. **Pull requests.** List, open, the part diff, reviews, comments with faces,
   merge.
5. **Merging designs.** Replay-checked merge first, then the conflict view, then
   the merge driver.
6. **Issues, releases, people.**
7. **The Library page's code goes** (Q3): its Swift views, `library_page.py`
   and its bridge commands. The parts library and `/part` stay.

## 9. The owner's answers to the questions (2026-11-10)

- **Q1. git on the user's Mac: ship it inside Intuition CAD.app.** A git build
  (about 30 MB) goes in the app bundle, and `git_repo.py` always runs that
  one, never `/usr/bin/git`, so behaviour is the same on every Mac and nobody
  is asked to install the Command Line Tools. Consequences: the bundled git is
  updated with Intuition CAD's releases (git security fixes become Intuition CAD releases);
  it is signed and notarized with the app; development runs from a checkout
  use `AI_CAD_GIT` if set, else the system git. Where the build comes from
  (Homebrew's bottle, a build of our own in CI) is decided in slice 1.
- **Q2. Two sign-ins: no answer, so the default.** GitHub's sign-in stays
  separate from the model gateway's Google one. It is only asked for when the
  user first publishes, clones or opens a GitHub section, so a solo designer
  who never uses GitHub never sees it. Merging them later changes nothing in
  this note.
- **Q3. The Library page goes, with nothing in its place.** The owner finds it
  unnecessary as it is. The parts library itself stays (the agents' `part`
  tool, `/part <name>`, the user's own parts); only the page is removed, and
  there is no other place to browse it. Slice 1 puts the git page in the
  Library's sidebar row and ⇧⌘L; slice 7 deletes `LibraryView.swift`,
  `LibraryModel.swift`, the bridge's `library`/`library_item`/`library_mesh`
  commands and `library_page.py`, keeping `library_add` for `/part`.
- **Q4. The GitHub App's registration.** For a Mac app to sign in to GitHub,
  it must be registered on github.com once, by the company, as a "GitHub App".
  That registration gives it the name users see on the "Authorize Intuition CAD?"
  screen, the permissions it asks for (repository contents, pull requests,
  issues) and a client id the app ships with. It takes about ten minutes in
  github.com's settings. Decided default: register it as **Intuition CAD**, under a
  GitHub organization that owns the product, not a personal account, so it
  can be handed over. Needed before slice 3; slices 1 and 2 need no GitHub.
- **Q5. Commit by itself: yes.** Every accepted edit (agent run, fast path,
  rewind, face edit, hand edit) is committed automatically, on the current
  branch, locally, with the drafted message and the edit's record. An undo or
  revert is its own commit, never a history rewrite. Nothing is pushed by
  itself: pushing stays the user's (or the AI's when confirmed). Because these
  commits are many and small, the History section folds consecutive automatic
  commits into one row per working session ("12 edits to Lid plate, 10:02 to
  10:40"), opened on click; a commit the user or the AI made with a message
  of its own is always a row of its own. Changes then usually shows nothing
  uncommitted, except files the user changed outside Intuition CAD. A design in a
  project that is not a repository is not committed (no repository is
  created without asking).

## 10. Not verified

- That a GitHub App's user tokens work for `git push` over HTTPS through
  `GIT_ASKPASS`, and the exact device-flow steps. Both are from memory of
  GitHub's documentation and must be checked against it before slice 3.
- How long building a part per commit takes over a long history. The Library
  measured 38 previews in under 2 s cold, but those are fasteners; the Pi 5
  case replays in about 6 s.
- That `indent=2` JSON gives git a usable line diff and merge for real recipes.
  Slice 1 measures it on a saved Pi 5 case changed on two branches.

## 11. What was built, and what is not

Built: `git_repo.py`, `github_api.py`, `git_bridge.py`, the lead's `git`
tool, the automatic commit after every saved change, the Project page
(Changes, History, Branches, Pull Requests, Issues, Releases, People) in the
Library's place, and the Commit button right of Export. Past versions are
drawn by replaying their recipe in the preview kernel, cached by blob hash:
checked live on a plate committed at 4 mm and then 8 mm thick, whose two
meshes span z 0–4 and 0–8, with no event reaching a chat and the open
design's scope unchanged. Not timed; the cache was not checked live.

Not done:

- **git is not shipped inside the app yet** (Q1). `git_repo.git_binary` looks
  for `vendor/git/bin/git` first, but nothing puts one there: the system git
  is used.
- **GitHub sign-in uses the `gh` command line's token** until the GitHub App
  is registered (Q4); no device flow, no Keychain item of Intuition CAD's own.
- **Merges are git's text merge**, with mine/theirs per design on a conflict.
  The merged recipe is not yet built on a copy before it is committed (§6,
  step 1), and there is no recipe-aware merge driver (step 3).
- **Faces in comments** (§5) are not written or drawn.
- The Library's Python side (`library_page.py`, the bridge's `library*`
  commands) is still there, unused by the app; `/part` still adds parts.
- Not tried in the running app against a real GitHub repository: the GitHub
  calls were checked read-only against this repository from Python.
