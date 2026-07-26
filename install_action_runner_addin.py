from pathlib import Path
import shutil


PROJECT_ROOT = Path(__file__).resolve().parent
SOURCE = PROJECT_ROOT / "fusion_addin" / "ai_CAD_action_runner"
AUTODESK_ROOT = Path.home() / "Library" / "Application Support" / "Autodesk"
FUSION_APP_FOLDERS = (
    "Autodesk Fusion",
    "Autodesk Fusion 360",
    "Neutron Platform",
)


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


def main():
    if not SOURCE.exists():
        raise SystemExit(f"Missing add-in source folder: {SOURCE}")

    destinations, found = addin_destinations()

    for destination in destinations:
        destination.parent.mkdir(parents=True, exist_ok=True)

        if destination.exists():
            shutil.rmtree(destination)

        shutil.copytree(SOURCE, destination, ignore=shutil.ignore_patterns("__pycache__"))
        (destination / "project_path.txt").write_text(str(PROJECT_ROOT), encoding="utf-8")
        print(f"{'Installed' if found else 'Copied'} add-in to: {destination}")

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
    print("  select 'ai_CAD_action_runner', tick Run on Startup, click Run.")
    print("  Already running from a previous install? Stop it and Run again —")
    print("  Fusion keeps the old copy loaded otherwise.")
    print()
    print("Then check it works:  python fusion_selftest.py")
    print()
    print(f"Bridge files land in: {PROJECT_ROOT}")
    print("  fusion_request.json / fusion_response.json / latest_render*.png")


if __name__ == "__main__":
    main()
