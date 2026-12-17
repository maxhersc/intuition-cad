"""`updates`: whether a newer Intuition CAD is released (PACKAGING.md, Updates).

No network: GitHub's answer is a fake opener, and HOME is a throwaway folder,
so the kept answer (`run/update-check.json`) is this test's own. The package
is made to look installed by replacing `paths.is_installed`; a checkout never
asks (the last section).

What it pins: at most one ask a day, unless forced; a failed ask is said and
never raises, keeping the last answer; a release is newer only by its version
AND only when it carries this package's wheel; the notice reads only the kept
answer (it never asks) and names the one command to run; nothing is asked in
a checkout or with AI_CAD_UPDATE_CHECK=0.
"""
import io
import json
import os
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="intuition-cad-updates-"))
os.environ["HOME"] = str(TMP)
os.environ.pop("AI_CAD_UPDATE_CHECK", None)
os.environ.pop("AI_CAD_RELEASES_API", None)

from _harness import check, report, section  # noqa: E402

import intuition_cad  # noqa: E402
import paths  # noqa: E402
import updates  # noqa: E402

REAL_INSTALLED = paths.is_installed
paths.is_installed = lambda root=None: True


def release(tag, with_wheel=True):
    """PyPI's JSON record of the package at version `tag` (v stripped)."""
    version = tag[1:]
    urls = [{"filename": f"intuition_cad-{version}.tar.gz", "url": "https://x/sdist"}]
    if with_wheel:
        urls.append({"filename": intuition_cad.wheel_name(version),
                      "url": f"https://x/{tag}/{intuition_cad.wheel_name(version)}"})
    return {"info": {"version": version}, "urls": urls}


asked = []


def opener_for(payload):
    def opener():
        asked.append(1)
        if isinstance(payload, Exception):
            raise payload
        return io.BytesIO(json.dumps(payload).encode())
    return opener


def never():
    raise AssertionError("asked GitHub when the kept answer was fresh")


section("versions")
check("v0.3.1 and 0.3.1 read the same", updates.version_tuple("v0.3.1") == (0, 3, 1)
      == updates.version_tuple("0.3.1"))
check("a pre-release or a stray tag is no version",
      updates.version_tuple("v0.4.0rc1") is None and updates.version_tuple("latest") is None)
check("this package's own version reads", updates.version_tuple(intuition_cad.__version__) is not None)

section("asking at most once a day")
info = updates.latest(opener=opener_for(release("v9.9.9")), now=1000.0)
check("the first ask reads the version, the wheel's URL and the PyPI page",
      info["version"] == "9.9.9" and info["url"].endswith(intuition_cad.wheel_name("9.9.9"))
      and info["page"] == "https://pypi.org/project/intuition-cad/9.9.9/", info)
check("  ...and keeps it in the support folder", updates.cache_path().is_file()
      and str(updates.cache_path()).startswith(str(TMP)), updates.cache_path())
again = updates.latest(opener=never, now=1000.0 + updates.EVERY_S - 1)
check("within a day the kept answer is used and GitHub is not asked", again["version"] == "9.9.9")
asked.clear()
updates.latest(opener=opener_for(release("v9.9.10")), now=1000.0 + updates.EVERY_S + 1)
check("after a day it asks again", asked == [1] and updates._read_cache()["version"] == "9.9.10")
asked.clear()
updates.latest(force=True, opener=opener_for(release("v9.9.11")), now=1000.0 + updates.EVERY_S + 2)
check("forced (doctor, update), it asks even when fresh", asked == [1]
      and updates._read_cache()["version"] == "9.9.11")

section("a failed ask")
failed = updates.latest(force=True, opener=opener_for(OSError("no network")))
check("it never raises, keeps the last answer and says what failed",
      failed["version"] == "9.9.11" and "no network" in failed["error"], failed)
updates.cache_path().unlink()
blank = updates.latest(force=True, opener=opener_for(OSError("no network")))
check("with nothing kept, it says so with no version", blank["version"] is None
      and "no network" in blank["error"], blank)

section("what counts as newer")
current = intuition_cad.__version__
check("a higher version with this package's wheel is newer",
      updates.newer(updates._from_release(release("v99.0.0")), current))
check("the same version is not", not updates.newer(updates._from_release(release(f"v{current}")), current))
check("a lower version is not", not updates.newer(updates._from_release(release("v0.0.1")), current))
check("a release with no wheel of this package is not (the old app's releases)",
      not updates.newer(updates._from_release(release("v99.0.0", with_wheel=False)), current))
check("a failed ask is not", not updates.newer({"version": None, "url": None}, current))

section("the notice")
updates.latest(force=True, opener=opener_for(release("v99.0.0")))
line = updates.notice()
check("with a newer release kept, one line naming both versions and the command",
      "99.0.0" in line and current in line
      and "uvx intuition-cad@99.0.0 install" in line and "--from" not in line
      and "nothing updates by itself" in line, line)
check("  ...and `update` runs from the running version on PyPI, never a GitHub download",
      updates.update_command() == f"uvx intuition-cad@{intuition_cad.__version__} update",
      updates.update_command())
updates.latest(force=True, opener=opener_for(release(f"v{current}")))
check("with the latest installed, nothing is said", updates.notice() == "")
updates.latest(force=True, opener=opener_for(release("v99.0.0")))
os.environ["AI_CAD_UPDATE_CHECK"] = "0"
check("AI_CAD_UPDATE_CHECK=0: nothing is said", updates.notice() == "" and not updates.enabled())
os.environ.pop("AI_CAD_UPDATE_CHECK")
paths.is_installed = REAL_INSTALLED
check("a checkout never says or asks (git updates it)",
      not updates.enabled() and updates.notice() == "")

raise SystemExit(report(min_checks=20))
