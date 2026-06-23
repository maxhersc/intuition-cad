import json
from pathlib import Path


ACTIONS_PATH = Path(__file__).with_name("latest_actions.json")

SAMPLE_ACTIONS = [
    {"command": "sketch", "plane": "xy"},
    {"command": "circle", "x": 0, "y": 0, "radius": 50},
    {"command": "extrude", "distance": 50},
]


def main():
    tmp_path = ACTIONS_PATH.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(SAMPLE_ACTIONS, indent=2), encoding="utf-8")
    tmp_path.replace(ACTIONS_PATH)
    print(f"Wrote {ACTIONS_PATH}")
    print("If the ai_CAD add-in is running in Fusion, it should create a cylinder.")


if __name__ == "__main__":
    main()
