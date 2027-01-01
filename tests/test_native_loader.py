"""Where the native library is looked for, and that a release carries all five.

An installed copy has no Rust build of its own: it finds the wheel's library
for its platform, or runs numpy. A wrong folder name would be seen by nobody.
"""
import importlib.util
import os
import sys
from pathlib import Path

from _harness import check, report, section
from _tet_box import kernel_module

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("release", ROOT / "tools" / "release.py")
release = importlib.util.module_from_spec(spec)
sys.modules["release"] = release
spec.loader.exec_module(release)

native = kernel_module("native")
hatch = release._HB

section("this platform's library is one the wheel carries")
check("the folder and file name", f"{native.tag()}/{native._name()}" in hatch.NATIVE,
      native.tag())
check("one per platform, five", len({n.split("/")[0] for n in hatch.NATIVE}) == 5)
workflow = (ROOT / ".github" / "workflows" / "native.yml").read_text(encoding="utf-8")
for name in hatch.NATIVE:
    folder, file = name.split("/")
    check(f"native.yml builds {folder}", f"tag: {folder}," in workflow and file in workflow)

section("where it is looked for")
os.environ.pop("AI_CAD_NATIVE_LIB", None)
at = native.path()
check("a checkout's build, else the wheel's",
      at.parts[-3:-1] in (("target", "release"), ("lib", native.tag())), str(at))
os.environ["AI_CAD_NATIVE_LIB"] = str(ROOT / "not-there")
check("a named file that is not there loads nothing", native.load() is None)
os.environ["AI_CAD_NATIVE_LIB"] = str(ROOT / "README.md")
check("a file that is not a library loads nothing", native.load() is None)
os.environ.pop("AI_CAD_NATIVE_LIB")

section("releases")
check("a change to the Rust is released", release.shipped("native/src/flow.rs"))
check("the manifest too", release.shipped("native/Cargo.lock"))
check("a build's output is not", not release.shipped("native/target/release/x"))

raise SystemExit(report(min_checks=13))
