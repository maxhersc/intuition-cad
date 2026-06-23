"""Fusion command registry.

The AI outputs command names.
The executor looks up the command and runs the corresponding function.
"""


def create_sketch(action):
    print("TODO: create sketch", action)

def create_line(action):
    print("TODO: create line", action)

def create_circle(action):
    print("TODO: create circle", action)

def create_rectangle(action):
    print("TODO: create rectangle", action)

def create_extrude(action):
    print("TODO: create extrude", action)

def create_fillet(action):
    print("TODO: create fillet", action)

def create_chamfer(action):
    print("TODO: create chamfer", action)

COMMANDS = {
    "sketch": create_sketch,
    "line": create_line,
    "circle": create_circle,
    "rectangle": create_rectangle,
    "extrude": create_extrude,
    "fillet": create_fillet,
    "chamfer": create_chamfer,
}

def execute_action(action):
    command_name = action["command"]

    if command_name not in COMMANDS:
        raise ValueError(f"Unknown command: {command_name}")

    COMMANDS[command_name](action)