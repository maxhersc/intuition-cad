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
    existing = []

    for folder in FUSION_APP_FOLDERS:
        addins_dir = AUTODESK_ROOT / folder / "API" / "AddIns"
        if addins_dir.exists():
            existing.append(addins_dir / "ai_CAD_action_runner")

    if existing:
        return existing

    return [AUTODESK_ROOT / "Autodesk Fusion" / "API" / "AddIns" / "ai_CAD_action_runner"]


def main():
    if not SOURCE.exists():
        raise SystemExit(f"Missing add-in source folder: {SOURCE}")

    for destination in addin_destinations():
        destination.parent.mkdir(parents=True, exist_ok=True)

        if destination.exists():
            shutil.rmtree(destination)

        shutil.copytree(SOURCE, destination, ignore=shutil.ignore_patterns("__pycache__"))
        (destination / "project_path.txt").write_text(str(PROJECT_ROOT), encoding="utf-8")
        print(f"Installed Fusion add-in to: {destination}")

    print()
    print("New agentic protocol:")
    print(f"  Request file:   {PROJECT_ROOT / 'fusion_request.json'}")
    print(f"  Response file:  {PROJECT_ROOT / 'fusion_response.json'}")
    print(f"  Render output:  {PROJECT_ROOT / 'latest_render.png'}")
    print()
    print("Legacy protocol (backward compat):")
    print(f"  Actions file:   {PROJECT_ROOT / 'latest_actions.json'}")
    print(f"  Result file:    {PROJECT_ROOT / 'execution_result.json'}")


if __name__ == "__main__":
    main()
