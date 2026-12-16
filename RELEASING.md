# Releasing Intuition CAD

A release is one command on the owner's Mac; GitHub Actions does the rest.

```bash
python3 tools/release.py 0.6.0
```

## What happens

1. **`tools/release.py`** (on the Mac, from `main`):
   - checks the version is newer than `intuition_cad.__version__` and not
     released yet, and that the checkout is clean and exactly `origin/main`;
   - needs `release-notes/<version>.md`. If it is missing, it writes a draft
     listing the pull requests merged since the last release and stops. Edit
     it into notes a user reads (or ask Claude to), delete its first line, and
     run the command again;
   - runs lint and the **full test suite** (about two hours, under
     `caffeinate`; `--skip-suite` when it has just passed);
   - raises the version in every file a user reads it in (`VERSION_FILES`:
     the package, the directory listing text, the MCP registry and Smithery
     entries), commits `Release <version>` with the notes, tags `v<version>`
     and pushes both at once.
   - `--dry-run` does every check and prints the release's text, and
     changes nothing.
2. **`.github/workflows/release.yml`** (on the pushed tag):
   - checks the tag matches the code and the notes are ready;
   - runs lint and the fast checks on Linux (`test_contracts`,
     `test_packaging`, `test_updates`, `test_release`, `test_athena_mcp`);
   - builds the wheel and publishes release `v<version>` on the public
     `maxhersc/intuition-cad`, with the notes, the install and try commands
     for that version, and an unchanged copy of `appcast.xml` (the retired Mac
     app's update feed);
   - publishes to PyPI if `PUBLISH_PYPI` is `true` (below);
   - asks Vercel to rebuild the website if `VERCEL_DEPLOY_HOOK` is set.
3. **Installed servers** notice the release within a day (`updates.py`):
   `project` and `doctor` name it with its install command, and
   `intuition-cad update` installs it. Nothing updates by itself.

The full suite runs on the Mac, not in Actions: it is the platform every
module passes on (`docs/LINUX.md` lists two Lamé figures that differ on
Linux), and on Linux it takes about 160 minutes of a private repository's
Actions minutes for each release.

## One-time setup

1. **`RELEASE_TOKEN`** (required). On GitHub: Settings → Developer settings →
   Fine-grained tokens → Generate. Repository access: only
   `maxhersc/intuition-cad`. Permissions: Contents, read and write. Then in
   `maxhersc/intuition_cad`: Settings → Secrets and variables → Actions → New
   repository secret, name `RELEASE_TOKEN`. Or from a terminal:
   `gh secret set RELEASE_TOKEN -R maxhersc/intuition_cad` (it asks for the
   value, so it never lands in your shell history). The token expires; when
   it does, a release fails at "Publish the release" saying so.
2. **`VERCEL_DEPLOY_HOOK`** (optional). In Vercel: the website project →
   Settings → Git → Deploy Hooks → create one for `main`. Store its URL as the
   secret `VERCEL_DEPLOY_HOOK`. Useful only once the website reads the latest
   release when it builds instead of a fixed `WHEEL_URL`.
3. **PyPI** (optional). On pypi.org: the `intuition-cad` project (or, before
   the first upload, Publishing → Add a pending publisher) → add a trusted
   publisher: owner `maxhersc`, repository `intuition_cad`, workflow
   `release.yml`, environment `pypi`. In `maxhersc/intuition_cad`: create the
   environment `pypi` (Settings → Environments) and the repository variable
   `PUBLISH_PYPI` = `true`. No PyPI token exists anywhere.

## When it goes wrong

- **The script stops:** it says why and has changed nothing, except writing
  a draft notes file.
- **The workflow fails before "Publish the release":** nothing is public, and
  the version commit is already on `main`, so the script would now say the
  version is not newer. Fix the cause on `main` and move the tag to the fix:
  `git tag -fa v0.6.0 -m "Intuition CAD 0.6.0" && git push -f origin v0.6.0`,
  which starts the workflow again.
- **It fails after:** the GitHub release exists; rerun the failed job from the
  Actions page (PyPI or the website) rather than releasing again.

Not verified: the workflow has not run yet, so the first release is its
test. `test_release` pins the script's rules and the workflow's text, not
that GitHub runs it.
