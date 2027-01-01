"""`tools/release.py` and the release workflow (RELEASING.md).

No git, GitHub or suite is touched: the pure rules are called directly and
the workflow file is read as text. What it pins:
  * a version is X.Y.Z and a release must be newer than the code's;
  * raising the version changes every whole occurrence of it and nothing
    that only contains it (10.5.0, 0.5.01, 0.5.0.1);
  * every tracked file that names the current release's wheel or version is
    either raised with it (`VERSION_FILES`) or a history file left as it is,
    so a new file that names the release cannot be forgotten;
  * a release is a patch unless a merged pull request is labelled minor or
    major; only a change to a file the wheel carries (hatch_build's own list)
    or the dependencies is released;
  * pull requests are found from merge and squash subjects, and the notes are
    their titles;
  * the release's text carries the notes and the install and try commands
    for exactly that version;
  * the workflow runs on every push to main, decides first, runs the FULL
    suite only when there is something to release, tags only main after
    the suite, publishes the tagged commit on this repository with the
    workflow's own token.
"""
import importlib.util
import os
import re
import subprocess
import sys

from _harness import ROOT, check, report, section

spec = importlib.util.spec_from_file_location("release", ROOT / "tools" / "release.py")
release = importlib.util.module_from_spec(spec)
sys.modules["release"] = release  # a dataclass looks its module up
spec.loader.exec_module(release)
Stop = release.Stop


def stops(fn, *args) -> str:
    try:
        fn(*args)
    except Stop as why:
        return str(why)
    return ""


section("versions")
check("0.6.0 parses", release.parse("0.6.0") == (0, 6, 0))
for bad in ("0.6", "v0.6.0", "0.6.0rc1", "", "0.6.0 "):
    check(f"{bad!r} is not a version", "not a version" in stops(release.parse, bad))
check("10 sorts after 9", release.parse("0.10.0") > release.parse("0.9.0"))
check("an older version is refused", "not newer" in stops(release.check_newer, "0.4.9", "0.5.0"))
check("the same version is refused", "not newer" in stops(release.check_newer, "0.5.0", "0.5.0"))
check("a newer one passes", stops(release.check_newer, "0.6.0", "0.5.0") == "")
cur = release.current_version()
check("the code's version is read", bool(re.fullmatch(r"\d+\.\d+\.\d+", cur)), cur)
check("a file with no version line is said",
      "no __version__" in stops(release.current_version, "x = 1\n"))


section("raising the version")
text = ("v0.5.0/intuition_cad-0.5.0-py3 \"0.5.0\" version 0.5.0.\n"
        "10.5.0 0.5.01 0.5.0.1 1.0.5.0\n")
after = release.bump_text(text, "0.5.0", "0.6.0")
check("every whole occurrence is raised",
      after.startswith('v0.6.0/intuition_cad-0.6.0-py3 "0.6.0" version 0.6.0.'), after)
check("a longer version is not touched", after.endswith("10.5.0 0.5.01 0.5.0.1 1.0.5.0\n"), after)

new = ".".join(str(n) for n in (*release.parse(cur)[:2], release.parse(cur)[2] + 1))
for rel in release.VERSION_FILES:
    body = (ROOT / rel).read_text()
    check(f"{rel} names the current version", cur in body)
    raised = release.bump_text(body, cur, new)
    check(f"{rel}: nothing of {cur} is left after raising it",
          re.search(r"(?<![\d.])" + re.escape(cur) + r"(?![\d])(?!\.\d)", raised) is None)
check("the raised version line reads back",
      release.current_version(release.bump_text(release.INIT.read_text(), cur, new)) == new)

HISTORY = {"listing/CHECKLIST.md"}
# Raised after PyPI has the release, by the workflow's `plugin` job
# (tools/plugin_bump.py), so not with the other version files.
PLUGIN_FILES = {"plugin/pyproject.toml", "plugin/.claude-plugin/plugin.json", "plugin/uv.lock",
                "antigravity-plugin/plugin.json", "antigravity-plugin/mcp_config.json"}
tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True,
                         text=True).stdout.split()
naming = set()
needles = (f"releases/download/v{cur}", f'"{cur}"', f"version {cur}", f"intuition-cad@{cur}", f"intuition-cad=={cur}")
for rel in tracked:
    path = ROOT / rel
    if rel.startswith(("benchmark/", "tests/")) or not path.is_file():
        continue
    try:
        body = path.read_text()
    except (UnicodeDecodeError, OSError):
        continue
    if any(n in body for n in needles):
        naming.add(rel)
check("files that name the release were found (the scan is not vacuous)", len(naming) >= 3,
      sorted(naming))
check("every file naming the current release is raised or is history",
      naming <= set(release.VERSION_FILES) | HISTORY | PLUGIN_FILES,
      sorted(naming - set(release.VERSION_FILES) - HISTORY - PLUGIN_FILES))


section("what is released")
check("a patch by default", release.level_of([]) == "patch" and release.level_of(["bug"]) == "patch")
check("a minor label makes a minor release", release.level_of(["docs", "minor"]) == "minor")
check("release:minor works too", release.level_of(["release:minor"]) == "minor")
check("major wins over minor", release.level_of(["minor", "Major"]) == "major")
check("0.5.0 patch is 0.5.1", release.next_version("0.5.0", "patch") == "0.5.1")
check("0.5.3 minor is 0.6.0", release.next_version("0.5.3", "minor") == "0.6.0")
check("0.5.3 major is 1.0.0", release.next_version("0.5.3", "major") == "1.0.0")
for path, want in (("athena_mcp.py", True), ("kernel/athena_kernel/ops.py", True),
                   ("parts/fasteners/iso-4762-m3.json", True), ("intuition_cad/cli.py", True),
                   ("pyproject.toml", True), ("requirements.txt", True), ("README.md", True),
                   ("tests/test_kernel.py", False), ("docs/LINUX.md", False),
                   ("CLAUDE.md", False), ("tools/release.py", False),
                   ("hatch_build.py", False), ("one_agent 2.py", False),
                   ("kernel/athena_kernel/__pycache__/ops.cpython-314.pyc", False),
                   ("release-notes/0.6.0.md", False), (".github/workflows/release.yml", False)):
    check(f"{path} {'is' if want else 'is not'} a change a user gets", release.shipped(path) is want)
carried = [rel for _src, rel in release._HB.product_files(ROOT)]
check("the wheel's own list is read (not vacuous)", len(carried) > 100, len(carried))
check("every file the wheel carries counts as shipped",
      all(release.shipped(rel) for rel in carried),
      [rel for rel in carried if not release.shipped(rel)][:5])
check("pull requests are read from merge and squash subjects",
      release.pr_numbers(["Merge pull request #545 from maxhersc/x", "Fix (#540)",
                          "Release 0.5.1 [skip ci]", "Merge pull request #545 from y",
                          "a (#12) in the middle"]) == [545, 540])
notes = release.notes_for("0.6.0", ["Slicer figures ", "Kernel failures"])
check("the notes list each title", notes == "Changes in 0.6.0:\n\n- Slicer figures\n- Kernel failures\n", notes)
check("no pull request at all still gives notes", "Maintenance" in release.notes_for("0.5.1", []))
plan = release.Plan(old="0.5.0", since="v0.5.0")
check("nothing shipped changed since a release tag: no release", plan.release is False
      and "No release" in plan.say())
plan.changed = ["kernel/athena_kernel/ops.py"]
check("a shipped change since the tag is released", plan.release is True)
check("with no release tag yet it releases", release.Plan(old="0.5.0", since=None).release is True)


section("the release's text")
body = release.release_body("0.6.0", "Faster.\n\n")
check("the notes come first", body.startswith("Faster.\n\nInstall"), body[:40])
check("the install command names this version on PyPI", "uvx intuition-cad@0.6.0 install" in body)
check("so does the try command", "uvx intuition-cad@0.6.0 try" in body)
check("no GitHub download link and no appcast", "--from" not in body and "appcast" not in body)
check("no other version is named", "0.5.0" not in body)
import intuition_cad  # noqa: E402
check("the commands agree with the package's own",
      intuition_cad.command("install", "0.6.0") in body)
check("the command line refuses a body with no notes", release.main(["--body", "99.0.0"]) == 1)
check("the command line refuses a bad version", release.main(["--plan", "--version", "6"]) == 1)


section("the workflow")
wf = (ROOT / ".github" / "workflows" / "release.yml").read_text()
check("it runs on every push to main", re.search(r"branches: \[main", wf) is not None)
check("it decides with the script first", "tools/release.py --plan --github-output" in wf)
check("the suite runs only when there is something to release",
      "needs.plan.outputs.release == 'true'" in wf)
suite = (ROOT / ".github" / "workflows" / "suite.yml").read_text()
check("the release runs the suite workflow", "uses: ./.github/workflows/suite.yml" in wf)
check("it runs the FULL suite, with the kernel set up",
      "tools/cloud_setup.sh" in suite and "tests/run_tests.py --shard" in suite
      and not re.search(r"tests/run_tests.py [a-z]", suite))
check("over shares that each run one module at a time",
      "run_tests.py -j" not in suite and "--jobs" not in suite)
check("only main triggers it", re.search(r"branches: \[main\]", wf) is not None)
check("only main is ever tagged", "if: github.ref == 'refs/heads/main'" in wf)
check("the tag waits for the suite on Linux, Windows AND macOS, and for the native libraries",
      re.search(r"tag:\n    needs: \[test, windows, macos, native\]\n", wf) is not None)
check("a release wheel cannot be built without all five libraries",
      'AI_CAD_NATIVE_REQUIRED: "1"' in wf)
for system in ("windows", "macos", "native"):
    check(f"the release runs the {system} workflow, when there is something to release",
          re.search(rf"  {system}:\n    needs: plan\n    if: needs\.plan\.outputs\.release == 'true'\n"
                    rf"    uses: \./\.github/workflows/{system}\.yml\n", wf) is not None)
check("nothing lets the tag run past a failed suite", "always()" not in wf.split("  tag:", 1)[1].split("  publish:", 1)[0])
check("it tags with the script", "tools/release.py --auto" in wf)
check("it writes the text with the script", "tools/release.py --body" in wf)
check("it publishes the tagged commit", "ref: ${{ needs.tag.outputs.tag }}" in wf)
check("it carries no appcast.xml", "appcast" not in wf)
check("it publishes with the workflow's own token, which may write releases",
      "secrets.RELEASE_TOKEN" not in wf and "GH_TOKEN: ${{ github.token }}" in wf
      and "contents: write" in wf.split("  publish:", 1)[1].split("  pypi:", 1)[0])
check("pypi_existing releases nothing: plan is skipped",
      re.search(r"  plan:\n    if: inputs\.pypi_existing == ''", wf) is not None)
check("pypi_existing puts a published release on PyPI by trusted publishing",
      re.search(r"  pypi-existing:\n(?:    #.*\n)*    if: inputs\.pypi_existing != ''\n(?:.*\n)*?    environment: pypi\n    permissions:\n      id-token: write", wf) is not None
      and "gh release download \"$TAG\" -R \"${{ github.repository }}\"" in wf)
check("the website rebuilds after PyPI, and still when PyPI is off",
      re.search(r"website:\n(?:    #.*\n)*    needs: \[publish, pypi\]\n    if: always\(\) && needs\.publish\.result == 'success'", wf) is not None)
check("it publishes on this repository", "REPO: ${{ github.repository }}" in wf)
check("PyPI waits for the repository variable", "vars.PUBLISH_PYPI == 'true'" in wf)
check("PyPI uses trusted publishing (no token)", "id-token: write" in wf and "password" not in wf)
check("runs never cancel one that is testing", "cancel-in-progress: false" in wf)
reg = wf.split("  registry:", 1)[1].split("\n  website:", 1)[0] if "  registry:" in wf else ""
check("each release goes to the MCP Registry after PyPI, by GitHub's OIDC (no secret)",
      "needs: [tag, pypi]" in reg and "id-token: write" in reg and "login github-oidc" in reg
      and "secrets." not in reg and "ref: ${{ needs.tag.outputs.tag }}" in reg, reg[:300])
check("  ...with a pinned publisher whose checksum is checked",
      re.search(r"PUBLISHER: v\d+\.\d+\.\d+", reg) is not None
      and re.search(r"PUBLISHER_SHA256: [0-9a-f]{64}", reg) is not None and "sha256sum -c" in reg)
check("the release-notes folder exists", release.NOTES_DIR.is_dir())


section("the runner's -j")
_rspec = importlib.util.spec_from_file_location("run_tests", ROOT / "tests" / "run_tests.py")
run_tests = importlib.util.module_from_spec(_rspec)
_rspec.loader.exec_module(run_tests)
check("no -j is one at a time", run_tests._jobs(["contracts"]) == (1, ["contracts"]))
check("-j 4 is four, and leaves the filters", run_tests._jobs(["-j", "4", "kernel"]) == (4, ["kernel"]))
check("-j4 and --jobs 4 too", run_tests._jobs(["-j4"])[0] == 4 and run_tests._jobs(["--jobs", "4"])[0] == 4)
check("-j 0 is one per CPU", run_tests._jobs(["-j", "0"])[0] == (os.cpu_count() or 1))
out, code, took = run_tests._run_module(ROOT / "tests" / "test_updates.py",
                                        {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, True)
check("a module run in parallel gives its whole output and exit code",
      code == 0 and "RESULT: ALL PASSED" in out and took > 0, (code, round(took, 1)))

raise SystemExit(report(min_checks=50))
