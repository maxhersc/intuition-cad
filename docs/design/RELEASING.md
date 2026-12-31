# Releasing Intuition CAD

**Intuition CAD releases itself.** Every merge to `main` that changes
something a user gets is tested and published with no step from anyone
(the owner's choice, 2026-12-15).

## What happens on each merge

`.github/workflows/release.yml`, using the rules in `tools/release.py`:

1. **plan** (seconds, reads only): did a file a user gets change since the
   last release? That is a file the wheel carries (`hatch_build.py`'s own
   list: the top-level modules, `kernel/`, `parts/`, `agents/`,
   `intuition_cad/`) or `pyproject.toml` / `requirements.txt`. A merge of
   tests, docs or tools alone releases nothing and costs no test run.
2. **test** (`.github/workflows/suite.yml`): lint and the **full suite** on
   GitHub's Linux, with the real kernel, gmsh and ccx (`tools/cloud_setup.sh`),
   split over 16 jobs that run at once, one module at a time in each. The last
   job passes only when all 16 reported and together they ran every
   `tests/test_*.py` exactly once with a passing verdict; its run summary names
   each module, its shard and what failed, and the logs are the run's
   `suite-log` artifact. A failed, cancelled or missing shard stops the
   release.
   **windows** (`.github/workflows/windows.yml`) runs the same full suite on
   GitHub's Windows machines at the same time, with the kernel downloaded as
   `install` gets it, and the same check that every module ran once and passed
   (the owner, 2026-12-30: versions up to 0.8.5 reported 0 N at every joint on
   Windows). macOS is not tested by a release.
3. **tag** (only when both passed): the version is raised (a patch, 0.5.0 → 0.5.1; a merged pull
   request labelled `minor` makes it 0.6.0, `major` 1.0.0), in every file a
   user reads it in (`VERSION_FILES`). The notes are the merged pull
   requests' titles, written to `release-notes/<version>.md`. One
   `Release <version>` commit and its tag `v<version>` are pushed to `main`
   together.
4. **publish**: the wheel is built from that tag and published as release
   `v<version>` on this repository (`maxhersc/intuition-cad`, public since
   2026-12-16), with the notes and the install and try commands for that
   version, using the workflow's own token.
5. **pypi** if the repository variable `PUBLISH_PYPI` is `true`, and
   **website** (Vercel's deploy hook) if the secret `VERCEL_DEPLOY_HOOK` is
   set, after the PyPI upload when that is on, so a page that shows the PyPI
   command never rebuilds before the package is there.

**The Claude plugin** (`plugin/`) locks the package from PyPI, so the
`plugin` job raises it after the upload (`tools/plugin_bump.py <version>`) and
pushes a `Plugin <version>` commit to `main`. If the job fails, run that
command and commit `plugin/`.

**An existing release on PyPI.** Actions → release → Run workflow with
`pypi_existing` set to a published tag (`v0.6.0`) puts that release's wheel on
PyPI as it is and rebuilds the website; it releases nothing and runs no suite
(the release passed it when it was made). PyPI never takes a version twice.

Installed servers notice the new version on PyPI within a day (`updates.py`): `project`
and `doctor` name it with its install command, and `intuition-cad update`
installs it (and brings an older entry in a client's config to it). Nothing updates a person's install by itself.

**Merges while a run is testing** wait. GitHub keeps only the newest waiting
run, and every run compares against the last release, so the next release
carries everything merged so far. If `main` moved while a run tested, its
push is refused and it releases nothing; the newer run releases it all.

**To choose a version yourself**: Actions → release → Run workflow, and type
it. To see what the next release would be: `python3 tools/release.py --plan`.

## One-time setup

1. **No release token.** Until 2026-12-16 releases went to a separate public
   repository and needed a `RELEASE_TOKEN` secret; the source repository is
   public now (renamed from `intuition_cad` to `intuition-cad`) and carries its
   own releases, so the workflow's own token does it.
2. **`VERCEL_DEPLOY_HOOK`** (optional). In Vercel: the website project →
   Settings → Git → Deploy Hooks → create one for `main`, and store its URL as
   that secret. It helps once the website reads the latest release when it
   builds instead of a fixed `WHEEL_URL`.
3. **PyPI** (optional). On pypi.org, add a trusted publisher for
   `intuition-cad` (a pending one before the first upload): owner `maxhersc`,
   repository `intuition-cad` (it was `intuition_cad` before the rename of
   2026-12-16: a publisher still naming the old repository refuses the
   upload), workflow `release.yml`, environment `pypi`.
   In `maxhersc/intuition-cad` create the environment `pypi` (Settings →
   Environments) and the repository variable `PUBLISH_PYPI` = `true`. No PyPI
   token exists anywhere.

## Cost and time

The repository is public (2026-12-16), so standard runners are free and have 4
cores; an account on the Free plan runs at most 20 jobs at once. A release took
about 1 h 35 min to 2 h 40 min with the suite in one job (2026-12-17 and 18);
the suite split over 16 takes 12 to 14 min (2026-12-18). A merge that changes only tests, docs or tools skips the
suite.

The shards are balanced by `tests/module_times.json`. A module with no recorded
time still runs. To refresh the times from a green run, download its
`suite-log` artifact into a folder and run
`python3 tests/_shards.py times <folder> --shards 16`.

`tools/cloud_setup.sh` takes about 40 s on a runner, so it is not cached.
`.github/workflows/suite-check.yml` runs both suites, with no way to
publish, on a pull request that changes how they are run.

The two suites are 32 jobs and at most 20 run at once, so some wait and a
release takes longer than either suite alone.

## When it goes wrong

- **Either suite fails:** nothing is tagged or published. The next merge that
  fixes it releases everything. A failure that is not the code's (a runner or
  download that broke) goes away with "Re-run failed jobs" on the run's page.
- **Publishing fails after the tag was pushed** (an expired token, say):
  fix the cause and rerun the failed jobs from the run's page; the tag and
  the notes are already on `main`.
- **A run was cancelled:** the next merge's run releases everything since
  the last release; or use Run workflow.
