# Releasing Intuition CAD

**Intuition CAD releases itself.** Every merge to `main` that changes
something a user gets is tested and published with no step from anyone
(the owner's choice, 2026-12-15).

## What happens on each merge

`.github/workflows/release.yml`, using the rules in `tools/release.py`:

1. **plan** (seconds, reads only): did a file a user gets change since the
   last release? That is a file the wheel carries (`hatch_build.py`'s own
   list: the top-level modules, `kernel/`, `parts/`, `agents/`, `viewer/`,
   `intuition_cad/`) or `pyproject.toml` / `requirements.txt`. A merge of
   tests, docs or tools alone releases nothing and costs no test run.
2. **test**: lint and the **full suite** on GitHub's Linux, with the real
   kernel, gmsh and ccx (`tools/cloud_setup.sh`), one module at a time
   (about 3 h 20 min on 2026-12-16). A
   failing module stops the release; its log is kept as the run's
   `suite-log` artifact.
3. **tag**: the version is raised (a patch, 0.5.0 → 0.5.1; a merged pull
   request labelled `minor` makes it 0.6.0, `major` 1.0.0), in every file a
   user reads it in (`VERSION_FILES`). The notes are the merged pull
   requests' titles, written to `release-notes/<version>.md`. One
   `Release <version>` commit and its tag `v<version>` are pushed to `main`
   together.
4. **publish**: the wheel is built from that tag and published as release
   `v<version>` on the public `maxhersc/intuition-cad`, with the notes, the
   install and try commands for that version, and the latest release's
   `appcast.xml` (the retired Mac app's update feed) unchanged.
5. **pypi** if the repository variable `PUBLISH_PYPI` is `true`, and
   **website** (Vercel's deploy hook) if the secret `VERCEL_DEPLOY_HOOK` is
   set, after the PyPI upload when that is on, so a page that shows the PyPI
   command never rebuilds before the package is there.

**An existing release on PyPI.** Actions → release → Run workflow with
`pypi_existing` set to a published tag (`v0.6.0`) puts that release's wheel on
PyPI as it is and rebuilds the website; it releases nothing and runs no suite
(the release passed it when it was made). PyPI never takes a version twice.

Installed servers notice the release within a day (`updates.py`): `project`
and `doctor` name it with its install command, and `intuition-cad update`
installs it. Nothing updates a person's install by itself.

**Merges while a run is testing** wait. GitHub keeps only the newest waiting
run, and every run compares against the last release, so the next release
carries everything merged so far. If `main` moved while a run tested, its
push is refused and it releases nothing; the newer run releases it all.

**To choose a version yourself**: Actions → release → Run workflow, and type
it. To see what the next release would be: `python3 tools/release.py --plan`.

## One-time setup

1. **`RELEASE_TOKEN`** (required). On GitHub: Settings → Developer settings →
   Fine-grained tokens → Generate. Repository access: only
   `maxhersc/intuition-cad`. Permissions: Contents, read and write. Store it
   in `maxhersc/intuition_cad`: Settings → Secrets and variables → Actions →
   New repository secret, name `RELEASE_TOKEN`; or
   `gh secret set RELEASE_TOKEN -R maxhersc/intuition_cad`, which asks for the
   value so it never lands in your shell history. The token expires; when it
   does, a release fails at "Publish the release" saying so.
2. **`VERCEL_DEPLOY_HOOK`** (optional). In Vercel: the website project →
   Settings → Git → Deploy Hooks → create one for `main`, and store its URL as
   that secret. It helps once the website reads the latest release when it
   builds instead of a fixed `WHEEL_URL`.
3. **PyPI** (optional). On pypi.org, add a trusted publisher for
   `intuition-cad` (a pending one before the first upload): owner `maxhersc`,
   repository `intuition_cad`, workflow `release.yml`, environment `pypi`.
   In `maxhersc/intuition_cad` create the environment `pypi` (Settings →
   Environments) and the repository variable `PUBLISH_PYPI` = `true`. No PyPI
   token exists anywhere.

## Cost

The repository is private, so the suite uses Actions minutes: one run took
3 h 23 min of the test job on 2026-12-16, about 205 minutes with the other
jobs, so GitHub Free's 2,000 minutes a month hold about nine releases. A
merge that changes only tests, docs or tools uses about one minute.

Running modules at once does not help there. A private repository's
standard runner has 2 cores; four at a time (`-j 4`) took 2 h 28 min and
failed 15 modules that pass alone (kernel operations and gmsh/ccx past
their time limits, a file-lock race past its wait), because every module
ran about three times slower. On the owner's Mac (more cores) `-j 4` runs
the whole suite in 37 minutes with every module passing. A faster gate
means a bigger machine: a self-hosted runner (the Mac, or a Linux server),
a paid larger GitHub runner, or a public repository (4 cores, no minutes
counted).

## When it goes wrong

- **The suite fails:** nothing is tagged or published. The next merge that
  fixes it releases everything.
- **Publishing fails after the tag was pushed** (an expired token, say):
  fix the cause and rerun the failed jobs from the run's page; the tag and
  the notes are already on `main`.
- **A run was cancelled:** the next merge's run releases everything since
  the last release; or use Run workflow.

Not verified: no release has been published by the workflow yet; the full
suite's first run on GitHub's runners was made on this branch before merging
(see the pull request).
