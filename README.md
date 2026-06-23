# ai_CAD

This is like vibe coding with AI agents, but for CAD design.

The project converts natural-language design requests into a constrained list of CAD
actions that can be executed by an Autodesk Fusion add-in.

## Current Flow

1. Run `llm.py`.
2. Prefix a prompt with `/design`.
3. The local Ollama model returns a Python-style list of action dictionaries.
4. The command executor maps each action to a CAD operation.

## Example

```bash
python llm.py
```

```text
> /design Create a 100 mm diameter cylinder that is 50 mm tall
```

Expected action output:

```python
[
    {"command": "sketch", "plane": "xy"},
    {"command": "circle", "x": 0, "y": 0, "radius": 50},
    {"command": "extrude", "distance": 50}
]
```

## Goal

The next step is to make the output run automatically inside Autodesk Fusion by:

- writing generated actions to `latest_actions.json`
- creating a Fusion add-in that watches or loads that file
- implementing the command functions in `command_variables.py` using the Fusion API
