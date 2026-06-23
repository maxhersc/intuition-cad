import json
import importlib.util
import os
import sys
import threading
import time
import traceback

import adsk.core


EVENT_ID = "ai_CAD_action_runner_execute"
POLL_SECONDS = 1.0
RENDER_WIDTH = 1280
RENDER_HEIGHT = 720

ADDIN_DIR = os.path.dirname(__file__)
PROJECT_PATH_FILE = os.path.join(ADDIN_DIR, "project_path.txt")

if os.path.exists(PROJECT_PATH_FILE):
    with open(PROJECT_PATH_FILE, "r", encoding="utf-8") as project_path_file:
        PROJECT_ROOT = project_path_file.read().strip()
else:
    PROJECT_ROOT = os.path.abspath(os.path.join(ADDIN_DIR, "..", ".."))

if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

ACTIONS_PATH = os.path.join(PROJECT_ROOT, "latest_actions.json")
ACTIONS_TMP_PATH = ACTIONS_PATH + ".tmp"
RESULT_PATH = os.path.join(PROJECT_ROOT, "execution_result.json")
RESULT_TMP_PATH = RESULT_PATH + ".tmp"
RENDER_PATH = os.path.join(PROJECT_ROOT, "latest_render.png")
STATUS_PATH = os.path.join(PROJECT_ROOT, "ai_cad_action_runner.log")
COMMAND_VARIABLES_PATH = os.path.join(PROJECT_ROOT, "command_variables.py")

app = None
ui = None
stop_event = None
watcher_thread = None
handlers = []


def timestamp():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def log(message):
    line = f"{timestamp()} {message}"

    try:
        with open(STATUS_PATH, "a", encoding="utf-8") as status_file:
            status_file.write(line + "\n")
    except Exception:
        pass

    try:
        if app:
            app.log(f"ai_CAD_action_runner: {line}")
    except Exception:
        pass


def write_json_atomic(path, tmp_path, payload):
    with open(tmp_path, "w", encoding="utf-8") as output_file:
        json.dump(payload, output_file, indent=2)
    os.replace(tmp_path, path)


def write_result(status, error=None, failed_action_index=None, failed_action=None, actions_executed=0, render_path=None):
    payload = {
        "status": status,
        "success": status == "success",
        "timestamp": timestamp(),
        "actions_path": ACTIONS_PATH,
        "actions_executed": actions_executed,
        "render_path": render_path,
        "error": error,
        "failed_action_index": failed_action_index,
        "failed_action": failed_action,
    }
    write_json_atomic(RESULT_PATH, RESULT_TMP_PATH, payload)


def load_actions():
    with open(ACTIONS_PATH, "r", encoding="utf-8") as actions_file:
        actions = json.load(actions_file)

    if not isinstance(actions, list):
        raise ValueError("latest_actions.json must contain a JSON array.")

    return actions


def save_render():
    viewport = app.activeViewport
    if not viewport:
        raise RuntimeError("Fusion has no active viewport to capture.")

    saved = viewport.saveAsImageFile(RENDER_PATH, RENDER_WIDTH, RENDER_HEIGHT)
    if saved is False:
        raise RuntimeError(f"Fusion did not save the viewport image to {RENDER_PATH}.")

    return RENDER_PATH


def execute_actions_with_stop_on_failure(actions):
    spec = importlib.util.spec_from_file_location("ai_cad_command_variables_live", COMMAND_VARIABLES_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load command variables from {COMMAND_VARIABLES_PATH}")

    command_variables = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(command_variables)
    COMMANDS = command_variables.COMMANDS
    log(f"loaded commands from {COMMAND_VARIABLES_PATH}: {', '.join(sorted(COMMANDS))}")

    if command_variables and hasattr(command_variables, "STATE"):
        command_variables.STATE["current_sketch"] = None
        command_variables.STATE["last_body"] = None

    for index, action in enumerate(actions):
        try:
            if not isinstance(action, dict):
                raise ValueError("Action must be a JSON object.")

            command_name = action.get("command")
            if command_name not in COMMANDS:
                raise ValueError(f"Unknown command: {command_name}")

            COMMANDS[command_name](action)
        except Exception as error:
            message = f"Action {index} failed: {error}"
            log(f"{message}\n{traceback.format_exc()}")
            write_result(
                "failure",
                error=message,
                failed_action_index=index,
                failed_action=action,
                actions_executed=index,
            )
            return False

    return True


class ExecuteActionsHandler(adsk.core.CustomEventHandler):
    def notify(self, args):
        try:
            log(f"detected update: {ACTIONS_PATH}")
            actions = load_actions()

            if not execute_actions_with_stop_on_failure(actions):
                return

            render_path = save_render()
            write_result(
                "success",
                actions_executed=len(actions),
                render_path=render_path,
            )
            log(f"successfully executed {len(actions)} actions and saved {render_path}")
        except Exception as error:
            message = str(error)
            log(f"execution failed: {message}\n{traceback.format_exc()}")
            write_result("failure", error=message)


def watch_actions_file():
    last_mtime_ns = None

    if os.path.exists(ACTIONS_PATH):
        try:
            last_mtime_ns = os.stat(ACTIONS_PATH).st_mtime_ns
        except Exception:
            last_mtime_ns = None

    while not stop_event.is_set():
        try:
            if os.path.exists(ACTIONS_PATH) and not os.path.exists(ACTIONS_TMP_PATH):
                mtime_ns = os.stat(ACTIONS_PATH).st_mtime_ns
                if last_mtime_ns is None:
                    last_mtime_ns = mtime_ns
                elif mtime_ns != last_mtime_ns:
                    last_mtime_ns = mtime_ns
                    app.fireCustomEvent(EVENT_ID, "{}")
        except Exception as error:
            log(f"watcher error: {error}")

        stop_event.wait(POLL_SECONDS)


def run(context):
    global app, ui, stop_event, watcher_thread

    app = adsk.core.Application.get()
    ui = app.userInterface

    try:
        app.unregisterCustomEvent(EVENT_ID)
    except Exception:
        pass

    custom_event = app.registerCustomEvent(EVENT_ID)
    handler = ExecuteActionsHandler()
    custom_event.add(handler)
    handlers.append(handler)

    stop_event = threading.Event()
    watcher_thread = threading.Thread(target=watch_actions_file, daemon=True)
    watcher_thread.start()

    write_result("idle", error=None)
    log(f"watching {ACTIONS_PATH}")

    if os.path.exists(ACTIONS_PATH) and not os.path.exists(ACTIONS_TMP_PATH):
        log("existing latest_actions.json found on startup; executing it once")
        app.fireCustomEvent(EVENT_ID, "{}")


def stop(context):
    global stop_event, watcher_thread

    if stop_event:
        stop_event.set()

    if watcher_thread:
        watcher_thread.join(timeout=2)

    try:
        if app:
            app.unregisterCustomEvent(EVENT_ID)
    except Exception:
        pass

    handlers.clear()
    log("stopped")
