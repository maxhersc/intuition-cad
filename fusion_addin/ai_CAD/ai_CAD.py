import json
import os
import sys
import threading
import time
import traceback

import adsk.core

ADDIN_DIR = os.path.dirname(__file__)
if ADDIN_DIR not in sys.path:
    sys.path.insert(0, ADDIN_DIR)


EVENT_ID = "ai_CAD_run_latest_actions"
POLL_SECONDS = 0.75
PROJECT_PATH_FILE = os.path.join(ADDIN_DIR, "project_path.txt")

if os.path.exists(PROJECT_PATH_FILE):
    with open(PROJECT_PATH_FILE, "r", encoding="utf-8") as project_path_file:
        PROJECT_ROOT = project_path_file.read().strip()
else:
    PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

ACTIONS_PATH = os.path.join(PROJECT_ROOT, "latest_actions.json")
STATUS_PATH = os.path.join(PROJECT_ROOT, "ai_cad_status.log")

if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

app = None
ui = None
stop_event = None
watcher_thread = None
handlers = []


def log(message):
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"{timestamp} {message}"

    try:
        with open(STATUS_PATH, "a", encoding="utf-8") as status_file:
            status_file.write(line + "\n")
    except Exception:
        pass

    try:
        app.log(f"ai_CAD: {line}")
    except Exception:
        pass


def load_actions(path):
    with open(path, "r", encoding="utf-8") as action_file:
        actions = json.load(action_file)

    if not isinstance(actions, list):
        raise ValueError("latest_actions.json must contain a JSON array.")

    for index, action in enumerate(actions):
        if not isinstance(action, dict) or "command" not in action:
            raise ValueError(f"Action {index} must include a command field.")

    return actions


class RunLatestActionsHandler(adsk.core.CustomEventHandler):
    def notify(self, args):
        try:
            from command_variables import execute_actions

            payload = json.loads(args.additionalInfo or "{}")
            path = payload.get("path", ACTIONS_PATH)
            actions = load_actions(path)

            execute_actions(actions)
            log(f"executed {len(actions)} actions from {path}")
        except Exception:
            log("failed:\n{}".format(traceback.format_exc()))
            if ui:
                ui.messageBox("ai_CAD failed:\n{}".format(traceback.format_exc()))


def watch_actions_file():
    last_signature = None

    tmp_path = ACTIONS_PATH + ".tmp"

    while not stop_event.is_set():
        try:
            if os.path.exists(ACTIONS_PATH) and not os.path.exists(tmp_path):
                stat = os.stat(ACTIONS_PATH)
                signature = (stat.st_mtime_ns, stat.st_size)

                if signature != last_signature:
                    last_signature = signature
                    app.fireCustomEvent(EVENT_ID, json.dumps({"path": ACTIONS_PATH}))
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
    handler = RunLatestActionsHandler()
    custom_event.add(handler)
    handlers.append(handler)

    stop_event = threading.Event()
    watcher_thread = threading.Thread(target=watch_actions_file, daemon=True)
    watcher_thread.start()

    log(f"watching {ACTIONS_PATH}")


def stop(context):
    global stop_event, watcher_thread

    if stop_event:
        stop_event.set()

    if watcher_thread:
        watcher_thread.join(timeout=2)

    try:
        app.unregisterCustomEvent(EVENT_ID)
    except Exception:
        pass

    handlers.clear()
    log("stopped")
