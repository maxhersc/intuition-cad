from pathlib import Path
import shutil


PROJECT_ROOT = Path(__file__).resolve().parent
SOURCE = PROJECT_ROOT / "fusion_addin" / "ai_CAD"
AUTODESK_ROOT = Path.home() / "Library" / "Application Support" / "Autodesk"
FUSION_APP_FOLDERS = (
    "Autodesk Fusion",
    "Autodesk Fusion 360",
    "Neutron Platform",
)


def addin_destinations():
    existing = []

    for folder in FUSION_APP_FOLDERS:
        addins_dir = AUTODESK_ROOT / folder / "API" / "AddIns"
        if addins_dir.exists():
            existing.append(addins_dir / "ai_CAD")

    if existing:
        return existing

    return [AUTODESK_ROOT / "Autodesk Fusion" / "API" / "AddIns" / "ai_CAD"]


def main():
    if not SOURCE.exists():
        raise SystemExit(f"Missing add-in source folder: {SOURCE}")

    destinations = addin_destinations()

    for destination in destinations:
        destination.parent.mkdir(parents=True, exist_ok=True)

        if destination.exists():
            shutil.rmtree(destination)

        shutil.copytree(SOURCE, destination, ignore=shutil.ignore_patterns("__pycache__"))
        (destination / "project_path.txt").write_text(str(PROJECT_ROOT), encoding="utf-8")
        print(f"Installed Fusion add-in to: {destination}")

    print(f"Watching actions file at: {PROJECT_ROOT / 'latest_actions.json'}")
    print("Open Fusion, enable ai_CAD in Scripts and Add-Ins, and turn on Run on Startup.")


if __name__ == "__main__":
    main()
