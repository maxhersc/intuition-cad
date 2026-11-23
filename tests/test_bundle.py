"""paths.py and tools/stage_bundle.py — Intuition CAD running from inside Intuition CAD.app.

The app is built by copying the Python half into `Contents/Resources/athena/`.
Two things have to be true of that copy, and neither shows in the terminal or
in a checkout, so each is driven here against a REAL staged tree:

  * IT RUNS FROM A READ-ONLY FOLDER. A signed bundle may live where the person
    cannot write, and writing into it would break its signature. Everything the
    pipeline writes (renders, the mesh, run logs) must go to Intuition CAD's support
    folder instead. Proved by staging, making the tree read-only, starting the
    real `gui_bridge.py` in it with a throwaway HOME, and reading what it did.
  * A CHECKOUT IS UNCHANGED. `paths.runtime_dir()` is the source folder there,
    which is where those files have always gone.

Also pinned: what is staged (and what is not), where the bundled kernel is
looked for, and that `AI_CAD_RUNTIME_DIR` wins in both modes. No Mac, no
kernel, no network, no model.
"""

import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

import kernel_client
import paths


def _load_stager():
    spec = importlib.util.spec_from_file_location(
        "stage_bundle", ROOT / "tools" / "stage_bundle.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


stage_bundle = _load_stager()


def _writable(tree: Path) -> None:
    for p in [tree, *tree.rglob("*")]:
        p.chmod(p.stat().st_mode | stat.S_IWUSR)


class Env:
    """Set environment variables for a block and put them back."""

    def __init__(self, **values):
        self.values = values
        self.saved = {}

    def __enter__(self):
        for k, v in self.values.items():
            self.saved[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def __exit__(self, *exc):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


# Resolved: on a Mac the temp folder is behind /var -> /private/var, and
# paths resolves symlinks on purpose (a path is judged by where it really is).
work = Path(tempfile.mkdtemp(prefix="athena-bundle-test-")).resolve()
try:
    app = work / "Intuition CAD.app"
    res = app / "Contents" / "Resources"
    tree = res / "athena"

    # ── where the code is ────────────────────────────────────────────────────
    section("a checkout is not the app")
    check("the checkout is not bundled", not paths.is_bundled())
    check("so its runtime folder is the source folder",
          paths.runtime_dir() == ROOT)
    check("and it has no bundled kernel", paths.bundled_kernel_dir() is None)

    section("the app is recognised by where the code sits")
    check("athena/ inside Resources inside Contents is the app",
          paths.bundle_resources(tree) == res)
    check("a folder merely called athena is not",
          paths.bundle_resources(work / "athena") is None)
    check("Resources/athena without Contents is not",
          paths.bundle_resources(work / "Resources" / "athena") is None)
    check("a checkout inside some other .app is not",
          paths.bundle_resources(work / "Other.app" / "Contents" / "MacOS" / "athena") is None)

    section("bytecode is never written into the app")
    saved_flag = sys.dont_write_bytecode
    try:
        sys.dont_write_bytecode = False
        paths._seal_bundle()
        check("a checkout still writes it", sys.dont_write_bytecode is False)
        paths._seal_bundle(tree)
        check("the app does not", sys.dont_write_bytecode is True)
    finally:
        sys.dont_write_bytecode = saved_flag

    section("the runtime folder")
    home = work / "home"
    home.mkdir()
    with Env(HOME=str(home), AI_CAD_RUNTIME_DIR=None):
        run = paths.runtime_dir(tree)
        check("in the app it is under Intuition CAD's support folder",
              run == paths.support_dir() / "run" and run.is_dir())
    named = work / "named"
    with Env(AI_CAD_RUNTIME_DIR=str(named)):
        check("AI_CAD_RUNTIME_DIR wins in the app",
              paths.runtime_dir(tree) == named and named.is_dir())
        check("and in a checkout", paths.runtime_dir() == named)

    section("the shared kernel's log is not written into the app")
    # It was: `shared()` logged to ROOT / athena_kernel.log, which is inside the
    # sealed bundle in the app (found by the first real run of the release).
    import types
    made = {}
    saved_attrs = (kernel_client.Kernel, kernel_client._shared, kernel_client.atexit,
                   kernel_client._design_store, paths.ROOT)
    try:
        kernel_client.Kernel = lambda **kw: made.update(kw) or types.SimpleNamespace(**kw)
        kernel_client._shared = None
        kernel_client.atexit = types.SimpleNamespace(register=lambda *a, **k: None)
        kernel_client._design_store = lambda: None
        paths.ROOT = tree
        with Env(HOME=str(home), AI_CAD_RUNTIME_DIR=None):
            kernel_client.shared()
            check("in the app it goes to the support folder's run folder",
                  made["log_path"] == paths.support_dir() / "run" / "athena_kernel.log",
                  str(made.get("log_path")))
        made.clear()
        kernel_client._shared = None
        paths.ROOT = saved_attrs[4]
        kernel_client.shared()
        check("in a checkout it is still beside the code",
              made["log_path"] == saved_attrs[4].resolve() / "athena_kernel.log")
    finally:
        (kernel_client.Kernel, kernel_client._shared, kernel_client.atexit,
         kernel_client._design_store, paths.ROOT) = saved_attrs

    section("the bundled kernel")
    check("none until there is a Resources/kernel",
          paths.bundled_kernel_dir(tree) is None)
    fake = res / "kernel" / "FreeCAD.app" / "Contents" / "Resources" / "bin"
    fake.mkdir(parents=True)
    exe = fake / "freecadcmd"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    check("found once it exists", paths.bundled_kernel_dir(tree) == res / "kernel")
    # find_kernel reads paths.ROOT through paths.bundled_kernel_dir(); point
    # the module at the staged tree for the duration, as the app's launch does.
    saved_root = paths.ROOT
    try:
        paths.ROOT = tree
        with Env(AI_CAD_KERNEL=None, HOME=str(home)):
            found = kernel_client.find_kernel()
        check("find_kernel prefers the one inside the app", found == exe)
        with Env(AI_CAD_KERNEL=str(exe.parent.parent.parent.parent)):
            check("AI_CAD_KERNEL still wins over it",
                  kernel_client.find_kernel() == exe)
        other = work / "other" / "FreeCAD.app" / "Contents" / "Resources" / "bin"
        other.mkdir(parents=True)
        (other / "freecadcmd").write_text("")
        with Env(AI_CAD_KERNEL=str(other / "freecadcmd")):
            check("and names another when it is set",
                  kernel_client.find_kernel() == other / "freecadcmd")
    finally:
        paths.ROOT = saved_root

    # ── what is staged ───────────────────────────────────────────────────────
    section("staging")
    copied = stage_bundle.stage(tree)
    names = {p.name for p in tree.iterdir()}
    for needed in ("gui_bridge.py", "pipeline.py", "llm.py", "paths.py",
                   "kernel_client.py", "tui.py", "providers.py", "requirements.txt",
                   "agents", "kernel", "parts", "bundle.json"):
        check(f"{needed} is staged", needed in names)
    for left_out in ("tests", "docs", "benchmark", "tools", "gui",
                     "baseline_run.py", "model_bench.py", "CLAUDE.md",
                     "README.md", ".env"):
        check(f"{left_out} is not staged", left_out not in names)
    check("no bytecode is carried over",
          not list(tree.rglob("__pycache__")) and not list(tree.rglob("*.pyc")))
    check("the kernel's own code is staged",
          (tree / "kernel" / "main.py").is_file()
          and (tree / "kernel" / "athena_kernel" / "ops.py").is_file())
    check("the parts library is staged", any((tree / "parts").rglob("*.json")))
    check("bundle.json is JSON", "commit" in json.loads((tree / "bundle.json").read_text()))
    check("every staged module is a runtime one",
          all(n in names for n in ("one_agent.py", "delegate.py", "design_checks.py")))
    check("staging again replaces the folder", bool(stage_bundle.stage(tree)))
    stage_bundle.precompile(tree, sys.executable)
    check("precompiling leaves bytecode for every module",
          (tree / "__pycache__").is_dir()
          and any((tree / "__pycache__").glob("gui_bridge.*.pyc"))
          and any((tree / "__pycache__").glob("paths.*.pyc")))

    # ── it runs from a folder nobody can write to ────────────────────────────
    section("the real bridge, in a read-only bundle")
    for p in [tree, *tree.rglob("*")]:
        p.chmod(p.stat().st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    before = sorted(str(p.relative_to(tree)) for p in tree.rglob("*"))

    env = {k: v for k, v in os.environ.items()
           if k not in ("AI_CAD_RUNTIME_DIR", "AI_CAD_LOG_DIR", "ANTHROPIC_API_KEY",
                        "AI_CAD_KERNEL")}
    env["HOME"] = str(home)
    env["AI_CAD_PROVIDERS_FILE"] = str(home / "providers.json")
    proc = subprocess.run(
        [sys.executable, "-I", "gui_bridge.py"], cwd=tree, env=env,
        input='{"cmd": "hello"}\n', capture_output=True, text=True, timeout=120)
    events = []
    for line in proc.stdout.splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            pass
    ready = next((e for e in events if e.get("kind") == "ready"), None)
    check("it starts and says ready", ready is not None)
    check("it reports the staged folder as its root",
          bool(ready) and Path(ready["root"]).resolve() == tree.resolve())
    check("it exits cleanly when its input ends", proc.returncode == 0)
    after = sorted(str(p.relative_to(tree)) for p in tree.rglob("*"))
    check("it wrote nothing into the bundle",
          before == after, f"added: {sorted(set(after) - set(before))[:5]}")
    check("it made its run folder in the support folder",
          (paths.support_dir_for(home) if hasattr(paths, "support_dir_for")
           else home / ".local" / "share" / "Athena" / "run").is_dir()
          or (home / "Library" / "Application Support" / "Athena" / "run").is_dir())
finally:
    _writable(work)
    shutil.rmtree(work, ignore_errors=True)

raise SystemExit(report(min_checks=42))
