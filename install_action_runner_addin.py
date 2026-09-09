"""Install the current Fusion add-in from this checkout.

    python install_action_runner_addin.py            # install
    python install_action_runner_addin.py --dry-run  # show what it would do

This DELETES and replaces the installed add-in directory, and points it at
whichever checkout it is run from via project_path.txt. Both matter: run it from
a worktree and Fusion starts driving that worktree instead of your main
checkout, silently. --dry-run exists because there was previously no way to see
what it would do without doing it, and the destructive step gave no hint of what
it was about to replace.
"""

import argparse
import os
import shutil
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
SOURCE = PROJECT_ROOT / "fusion_addin" / "ai_CAD_action_runner"
FUSION_APP_FOLDERS = (
    "Autodesk Fusion",
    "Autodesk Fusion 360",
    "Neutron Platform",
)


def _autodesk_root() -> Path:
    """Where Fusion keeps its per-user API AddIns folder, by platform.

    Fusion only ships for Windows and macOS, and the two disagree about where
    "Application Support" lives — Windows keeps it under roaming AppData,
    documented by Autodesk as ``%APPDATA%\\Autodesk``. This used to be
    hardcoded to the macOS path unconditionally, so on Windows it searched a
    directory that can never exist (``C:\\Users\\<user>\\Library\\...``) and
    always reported Fusion as not found, however correctly it was installed.
    """
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / "Autodesk"
    return Path.home() / "Library" / "Application Support" / "Autodesk"


AUTODESK_ROOT = _autodesk_root()


def addin_destinations():
    """Where to install, and whether any of it was actually found.

    Returns (destinations, found). *found* is False when no Fusion AddIns
    folder exists and the path is a guess — the caller must say so rather than
    reporting a successful install, because creating a directory tree for a
    Fusion that is not there looks identical to success and leaves the user
    wondering why the add-in never appears in Fusion.
    """
    existing = []

    for folder in FUSION_APP_FOLDERS:
        addins_dir = AUTODESK_ROOT / folder / "API" / "AddIns"
        if addins_dir.exists():
            existing.append(addins_dir / "ai_CAD_action_runner")

    if existing:
        return existing, True

    return ([AUTODESK_ROOT / "Autodesk Fusion" / "API" / "AddIns"
             / "ai_CAD_action_runner"], False)


def _current_target(destination: Path) -> str:
    """The checkout an existing install points at, for reporting before we replace it."""
    marker = destination / "project_path.txt"
    try:
        return marker.read_text(encoding="utf-8").strip()
    except Exception:
        return ""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true",
                        help="report what would change and exit without touching anything")
    args = parser.parse_args()

    if not SOURCE.exists():
        raise SystemExit(f"Missing add-in source folder: {SOURCE}")

    destinations, found = addin_destinations()

    print(f"Installing FROM: {PROJECT_ROOT}")
    if PROJECT_ROOT.match("*/.claude/worktrees/*"):
        print("  NOTE: that is a git WORKTREE, not your main checkout. Fusion will")
        print("  drive this worktree until you re-run the installer from elsewhere.")
    print()

    for destination in destinations:
        previous = _current_target(destination) if destination.exists() else ""
        if previous and previous != str(PROJECT_ROOT):
            print(f"  REPLACING an install that pointed at: {previous}")
        elif destination.exists():
            print("  refreshing the existing install (same checkout)")

        if args.dry_run:
            print(f"  would delete and replace: {destination}")
            continue

        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            shutil.rmtree(destination)

        shutil.copytree(SOURCE, destination, ignore=shutil.ignore_patterns("__pycache__"))
        (destination / "project_path.txt").write_text(str(PROJECT_ROOT), encoding="utf-8")
        print(f"  {'Installed' if found else 'Copied'} add-in to: {destination}")

    if args.dry_run:
        print()
        print("Dry run — nothing was changed. Re-run without --dry-run to install.")
        return

    if not found:
        print()
        print("WARNING: no Fusion AddIns folder was found, so that path is a")
        print("GUESS — the add-in is probably NOT where Fusion will look.")
        print("Searched under " + str(AUTODESK_ROOT) + " for:")
        for folder in FUSION_APP_FOLDERS:
            print(f"  {folder}/API/AddIns")
        print("If Fusion is installed, launch it once so it creates that folder,")
        print("then run this again. Do not expect the add-in to appear yet.")

    print()
    print("Next, in Fusion:")
    print("  Utilities > Add-Ins > Scripts and Add-Ins > Add-Ins tab")
    print("  select 'Athena Action Runner', tick Run on Startup, click Run.")
    print("  Already running from a previous install? Stop it and Run again —")
    print("  Fusion keeps the old copy loaded otherwise.")
    print()
    print("Then check it works:  python fusion_selftest.py")
    print()
    print(f"Bridge files land in: {PROJECT_ROOT}")
    print("  fusion_request.json / fusion_response.json / latest_render*.png")


if __name__ == "__main__":
    main()
