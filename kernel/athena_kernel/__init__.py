"""Intuition CAD's CAD kernel: the code that runs inside the hidden FreeCAD process.

Intuition CAD never shows this program. `kernel_client.py` starts it headless and
talks to it over a pipe, one JSON object per line:

    model.py    the document: bodies, parts, parameters and the operation log
    state.py    the design state the pipeline's checks read
    helpers.py  what a script can call without importing anything
    ops.py      the catalog's operations, each with its own outcome guards
    measure.py  read-only measurements: distance, clearance, interference,
                wall thickness, section
    mesh.py     triangles and edge lines for Intuition CAD's own renderer
    render.py   the review images, drawn from that mesh
    server.py   the request loop

DIRECT MODELLING. Each body is one named solid and an operation replaces its
shape. There is no feature tree to recompute and so no topological naming to
go wrong; the operation log in `model` is what the state reports as the
timeline. See section 9 of CAD_BACKEND.md for the measurements behind that.

EVERYTHING IS IN MILLIMETRES AND DEGREES. The kernel's own unit is the
millimetre, so there is no conversion helper to forget or to apply twice.
"""

PROTOCOL = 1
