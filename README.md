# ai_CAD

Natural-language CAD with an agentic Fusion 360 loop.

Describe what you want, and an LLM generates real Autodesk Fusion API Python
scripts, executes them inside Fusion, reads back the resulting geometry, and
iterates until the design is correct.

---

## Architecture

```
User prompt (/design)
      │
      ▼
  llm.py — agentic_design_loop()
      │
      ├── get_fusion_state()      ← reads live geometry + parameters
      │         │
      │   fusion_request.json  →  Fusion add-in
      │   fusion_response.json ←  state (bodies/sketches/params/timeline)
      │
      ├── LLM picks a tool:  run_script | get_state | done
      │
      ├── run_script(script)      ← Fusion executes Fusion API Python
      │         │
      │   fusion_request.json  →  Fusion add-in (exec + stdout capture)
      │   fusion_response.json ←  updated state + stdout + latest_render.png
      │
      └── done  ←  LLM signals design is complete
```

The LLM has access to the full Autodesk Fusion 360 API through Python scripts,
with helpful mm-unit wrappers pre-injected so it can stay in millimeters.

---

## How It Works

1. Run `python llm.py` and prefix a prompt with `/design`.
2. `llm.py` queries Fusion for the current design state.
3. The LLM receives the state (bodies, sketches, user parameters, timeline)
   and writes a Fusion API Python script.
4. The Fusion add-in executes the script, captures stdout/stderr, exports
   updated state, and saves a render.
5. The LLM sees the result and decides to run another script, request a state
   refresh, or declare completion.
6. Repeats for up to 12 tool calls per design session.

Prompts without `/design` are treated as normal chat.

---

## Quick Start

```bash
python llm.py
```

```
> /design Create a 100 mm diameter cylinder that is 50 mm tall
```

The LLM will:
- Create user parameters (`diameter = 100 mm`, `height = 50 mm`)
- Generate a sketch + circle on the XY plane
- Extrude it
- Add fillets
- Verify geometry from the returned state
- Call `done` with a summary

---

## Autodesk Fusion Setup

Install the add-in:

```bash
python install_action_runner_addin.py
```

Enable it in Fusion:

1. Go to `Utilities > Add-Ins > Scripts and Add-Ins`.
2. Open the `Add-Ins` tab.
3. Select `ai_CAD_action_runner`.
4. Enable `Run on Startup` and click `Run`.

The add-in writes `fusion_response.json` on startup.  `llm.py` will check for
this file and raise a clear error if it doesn't exist.

---

## IPC Protocol

### New (agentic) protocol

| File | Direction | Description |
|---|---|---|
| `fusion_request.json` | Python → Fusion | `execute_script` or `get_state` request |
| `fusion_response.json` | Fusion → Python | State, stdout, render flag, error |
| `latest_render.png` | Fusion → Python | Viewport screenshot after each script |

**Request format:**
```json
{
  "request_id": "uuid4",
  "type": "execute_script",
  "script": "# Python code\nbody = root.bRepBodies.item(0)\n..."
}
```

**Response format:**
```json
{
  "request_id": "uuid4",
  "status": "success",
  "stdout": "print() output captured here",
  "error": null,
  "render_updated": true,
  "state": {
    "design_name": "Untitled",
    "bodies": [...],
    "sketches": [...],
    "parameters": [...],
    "timeline": [...]
  }
}
```

### Legacy protocol (backward compat)

`latest_actions.json` / `execution_result.json` still work for `test_fusion_watch.py`.

---

## LLM Tool-Call Format

Each LLM response is a single JSON object:

```json
{
  "thought": "I'll create a parametric sketch and extrude it",
  "tool": "run_script",
  "script": "userParams = design.userParameters\n..."
}
```

```json
{
  "thought": "Design confirmed correct.",
  "tool": "done",
  "summary": "Created a 100mm × 50mm parametric cylinder with 2mm fillets."
}
```

---

## Pre-Injected Script Context

Every script runs with these already available (no imports needed):

| Name | Type | Description |
|---|---|---|
| `adsk` | module | adsk.core and adsk.fusion |
| `app` | Application | Running Fusion instance |
| `ui` | UserInterface | Fusion UI handle |
| `design` | Design | Active Fusion design |
| `root` | Component | Root component |
| `mm(v)` | function | mm → cm (Fusion internal) |
| `p3d(x,y,z)` | function | Point3D from mm coords |
| `val_mm(v)` | function | ValueInput from mm value |
| `val_deg(d)` | function | ValueInput from degrees |

---

## Self-Correction Logs

Each `/design` run creates a timestamped directory in `self_correction_logs/`:

```
self_correction_logs/
  20260623_010000/
    request.txt
    step_01/
      tool_call.json
      response.json
      render.png
    step_02/
      ...
```

---

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| (none required) | — | — |

The model is set in `llm.py`:  `MODEL = "qwen3-coder:480b-cloud"`

---

## Testing Without Fusion

Test the legacy watcher (creates a cylinder via flat action list):

```bash
python test_fusion_watch.py
```

---

## Supported Fusion API Operations

The LLM can use the full Fusion 360 API.  The system prompt (`instructions.py`)
includes working code examples for:

- User parameters with expressions
- Sketches on standard and offset planes
- Circles, rectangles, line segments
- Extrude (new body, join, cut)
- Revolve
- Shell (hollow out)
- Fillet / chamfer
- Hole (circle sketch + cut extrude)
- Rectangular and circular patterns
- Mirror
