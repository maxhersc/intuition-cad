"""projects.py — a run's results copied into the folder the user picked.

What is load-bearing:

  * THE USER'S FOLDER GETS THE RESULT, NOT THE LOG TREE. The request, the
    summary, the spec-and-plan and the last render are copied; the per-step
    directories (hundreds of files on a long run) are not.
  * IT NEVER OVERWRITES. Two runs of the same request land in two folders.
  * A FAILURE IS REPORTED, NEVER RAISED PAST THE BRIDGE. A folder that was
    deleted or turned read-only after the project was added must read as one
    notice and leave the run as finished as it was.
  * THE BRIDGE DOES IT IN `_run`'s FINALLY, so a stopped run saves what it got
    as far as. Every unit check against `export_run` passes with that call
    deleted, so the bridge half drives the real `Bridge` in a real process.
"""

import os
import stat
import tempfile
from pathlib import Path

from _harness import check, report, section

import projects  # noqa: E402 — _harness puts the repo on sys.path


def make_run(base: Path, name: str = "20261001_184200", request: str = "Design an L-bracket",
             renders: tuple[str, ...] = ("02", "05")) -> Path:
    run = base / name
    run.mkdir(parents=True)
    (run / "request.txt").write_text(request + "\n", encoding="utf-8")
    (run / "summary.txt").write_text("ended: completed\n", encoding="utf-8")
    (run / "context.json").write_text('{"spec": {"part": "bracket"}}', encoding="utf-8")
    for n in range(1, 9):
        step = run / f"{n:02d}_geometryAgent"
        step.mkdir()
        (step / "decision.json").write_text("{}", encoding="utf-8")
        if f"{n:02d}" in renders:
            (step / "render.png").write_bytes(f"png{n}".encode())
    return run


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)

    # ──────────────────────────────────────────────────────────────────────
    section("slug: a short, safe phrase from the request")

    check("it keeps the words", projects.slug("Design an L-bracket") == "Design an L-bracket")
    check("it drops punctuation and path separators",
          projects.slug('a "mug"/handle: 80% done?') == "a mughandle 80 done")
    check("it uses only the first line", projects.slug("first\nsecond") == "first")
    check("it is bounded, on a word boundary",
          len(projects.slug("word " * 40)) <= projects.MAX_SLUG
          and not projects.slug("word " * 40).endswith(" "))
    check("an empty request gives an empty slug", projects.slug("") == "" == projects.slug("  \n"))

    # ──────────────────────────────────────────────────────────────────────
    section("export_run copies the result and nothing else")

    runs = tmp / "logs"
    project = tmp / "Brackets"
    project.mkdir()
    run = make_run(runs)
    target = projects.export_run(run, project)
    check("it lands in Intuition CAD's own hidden folder inside the project",
          target.parent == project / ".athena" and target.parent.name.startswith("."))
    check("and the project folder itself gets nothing else",
          [p.name for p in project.iterdir()] == [".athena"], [p.name for p in project.iterdir()])
    check("named by run id and request", target.name == "20261001_184200 Design an L-bracket",
          target.name)
    check("the request is there", (target / "request.txt").read_text().strip() == "Design an L-bracket")
    check("the summary is there", (target / "summary.txt").is_file())
    check("the spec and plan are there", (target / "context.json").is_file())
    check("the LATEST render is the one kept",
          (target / "render.png").read_bytes() == b"png5")
    check("the step directories are not copied",
          sorted(p.name for p in target.iterdir())
          == ["context.json", "render.png", "request.txt", "summary.txt"],
          sorted(p.name for p in target.iterdir()))
    check("the log tree is left exactly as it was", (run / "05_geometryAgent" / "render.png").is_file())

    again = projects.export_run(run, project)
    check("a second export never overwrites the first",
          again != target and target.is_dir() and again.name.endswith("(2)"), again.name)

    section("old run folders are recognised, a person's own folders are not")
    for name in ("20261001_184200 Design an L-bracket", "20261001_184200", "20261001_184200 box (2)"):
        check(f"{name!r} is a run folder", projects.is_run_folder(name))
    for name in ("Brackets", "2026 plans", "20261001 notes", "notes_20261001_184200", ".athena", "20261001_18420"):
        check(f"{name!r} is not", not projects.is_run_folder(name))

    section("a run that got part of the way still exports")
    partial = runs / "20261001_190000"
    partial.mkdir()
    (partial / "request.txt").write_text("a cube\n", encoding="utf-8")
    saved = projects.export_run(partial, project)
    check("missing artifacts are skipped, not errors",
          sorted(p.name for p in saved.iterdir()) == ["request.txt"],
          sorted(p.name for p in saved.iterdir()))

    # ──────────────────────────────────────────────────────────────────────
    section("failures name their cause")

    def raises(fn, needle: str) -> bool:
        try:
            fn()
        except projects.ProjectError as exc:
            return needle in str(exc)
        return False

    check("a folder that no longer exists",
          raises(lambda: projects.export_run(run, tmp / "gone"), "no longer exists"))
    plain = tmp / "file.txt"
    plain.write_text("x")
    check("a path that is a file", raises(lambda: projects.export_run(run, plain), "not a folder"))
    check("a run folder that does not exist",
          raises(lambda: projects.export_run(tmp / "nope", project), "does not exist"))
    if os.name != "nt" and os.geteuid() != 0:
        locked = tmp / "Locked"
        locked.mkdir()
        locked.chmod(stat.S_IRUSR | stat.S_IXUSR)
        try:
            check("a read-only folder", raises(lambda: projects.export_run(run, locked), "Could not save"))
        finally:
            locked.chmod(stat.S_IRWXU)
    else:
        # Root writes through any mode bits (a Claude Code cloud container
        # runs as root, docs/LINUX.md), so there the copy is made to fail the
        # way a read-only folder fails it: the check still runs and the floor
        # still holds.
        real_copy = projects.shutil.copy2

        def denied(*_args, **_kw):
            raise PermissionError(13, "Permission denied")

        projects.shutil.copy2 = denied
        try:
            check("a read-only folder", raises(lambda: projects.export_run(run, project), "Could not save"))
        finally:
            projects.shutil.copy2 = real_copy

# 8 checks of the Mac app's bridge went with the app (MCP_ONLY.md).
raise SystemExit(report(min_checks=29))
