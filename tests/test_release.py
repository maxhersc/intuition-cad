"""`tools/release.py` and the release workflow (RELEASING.md).

No git, GitHub or suite is touched: the pure rules are called directly and
the workflow file is read as text. What it pins:
  * a version is X.Y.Z and a release must be newer than the code's;
  * raising the version changes every whole occurrence of it and nothing
    that only contains it (10.5.0, 0.5.01, 0.5.0.1);
  * every tracked file that names the current release's wheel or version is
    either raised with it (`VERSION_FILES`) or a history file left as it is,
    so a new file that names the release cannot be forgotten;
  * notes are refused while missing, empty or still a draft, and a draft
    is what the script writes;
  * the release's text carries the notes and the install and try commands
    for exactly that version;
  * a pushed tag must match the code's version and have notes;
  * the workflow calls the script's own checks, carries appcast.xml, needs
    RELEASE_TOKEN, and every test module it names exists.
"""
import importlib.util
import re
import subprocess

from _harness import ROOT, check, report, section

spec = importlib.util.spec_from_file_location("release", ROOT / "tools" / "release.py")
release = importlib.util.module_from_spec(spec)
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
tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True,
                         text=True).stdout.split()
naming = set()
needles = (f"releases/download/v{cur}", f'"{cur}"', f"version {cur}")
for rel in tracked:
    path = ROOT / rel
    if rel.startswith(("research/", "tests/")) or not path.is_file():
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
      naming <= set(release.VERSION_FILES) | HISTORY,
      sorted(naming - set(release.VERSION_FILES) - HISTORY))


section("notes")
check("missing notes are refused", release.notes_problem(None) == "missing")
check("empty notes are refused", release.notes_problem("  \n") == "empty")
draft = release.draft_notes("0.6.0", [{"number": 545, "title": "Kernel failures"},
                                      {"number": 544, "title": " Slicer figures "}])
check("a draft is refused", "draft" in (release.notes_problem(draft) or ""))
check("the draft lists each pull request, in order",
      draft.index("Slicer figures (#544)") < draft.index("Kernel failures (#545)"), draft)
check("with the draft line deleted the notes pass",
      release.notes_problem(draft.replace(release.DRAFT, "")) is None)
check("a draft with no pull requests says so", "(none found)" in release.draft_notes("0.6.0", []))


section("the release's text")
body = release.release_body("0.6.0", "Faster.\n\n")
url = "https://github.com/maxhersc/intuition-cad/releases/download/v0.6.0/intuition_cad-0.6.0-py3-none-any.whl"
check("the notes come first", body.startswith("Faster.\n\nInstall"), body[:40])
check("the install command names this version's wheel", f"uvx --from {url} intuition-cad install" in body)
check("so does the try command", f"uvx --from {url} intuition-cad try" in body)
check("appcast.xml is explained", "appcast.xml" in body)
check("no other version is named", "0.5.0" not in body)
import intuition_cad  # noqa: E402
check("the URL agrees with the package's own", release.wheel_url(cur) == intuition_cad.wheel_url(cur))


section("the pushed tag")
check("a tag without v is refused", "start with v" in stops(release.check_tag, "0.6.0", "0.6.0", "n"))
check("a tag that is not the code's version is refused",
      "says 0.5.0" in stops(release.check_tag, "v0.6.0", "0.5.0", "n"))
check("a tag whose notes are a draft is refused",
      "draft" in stops(release.check_tag, "v0.6.0", "0.6.0", draft))
check("a tag with no notes is refused", "missing" in stops(release.check_tag, "v0.6.0", "0.6.0", None))
check("a good tag gives its version", release.check_tag("v0.6.0", "0.6.0", "Notes") == "0.6.0")


def _release_old() -> str:
    try:
        release.release("0.0.1", dry_run=True, skip_suite=True)
    except Stop as why:
        return str(why)
    return ""


check("a release that is not newer stops before git or GitHub", "not newer" in _release_old())
check("the command line says a bad tag and exits 1",
      release.main(["--check-tag", "v99.0.0"]) == 1)
check("the command line refuses a body with no notes", release.main(["--body", "99.0.0"]) == 1)


section("the workflow")
wf = (ROOT / ".github" / "workflows" / "release.yml").read_text()
check("it runs on a pushed v tag", 'tags: ["v*"]' in wf)
check("it checks the tag with the script", "tools/release.py --check-tag" in wf)
check("it writes the text with the script", "tools/release.py --body" in wf)
check("it carries appcast.xml from the latest release", "--pattern appcast.xml" in wf
      and "appcast.xml" in wf.split("gh release create", 1)[1])
check("it needs RELEASE_TOKEN", "secrets.RELEASE_TOKEN" in wf)
check("it publishes to the public repository", "maxhersc/intuition-cad" in wf)
check("PyPI waits for the repository variable", "vars.PUBLISH_PYPI == 'true'" in wf)
check("PyPI uses trusted publishing (no token)", "id-token: write" in wf
      and "password" not in wf)
m = re.search(r"tests/run_tests.py ([^\n]+)", wf)
names = m.group(1).split() if m else []
check("it runs some test modules", len(names) >= 3, names)
for name in names:
    check(f"{name} is a test module", (ROOT / "tests" / f"{name}.py").is_file())
check("the release-notes folder exists", release.NOTES_DIR.is_dir())

raise SystemExit(report(min_checks=50))
