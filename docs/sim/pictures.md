# Pictures of solved results: `show` `field` and `graph` (2026-12-24)

A result is numbers first. When where, or when, is the question, `show` draws it: for the agent to look at and for the person to keep. It draws from what the solver left on disk, so a second view, cut or range never solves again. Nothing is drawn unless it is asked for.

## Call shapes

```python
simulate("stress", ...)            # its answer begins {"drawable": {"result": "stress-4dd6797498", "fields": [...], "mb": 0.9}, ...}

show(kind="field")                                                   # this design's last result, its first field
show(kind="field", field="stress_xx", section={"axis": "z"}, flat=True, mesh=True)
show(kind="field", result=["stress-4dd6797498", "stress-91c0..."])   # side by side, one scale
show(kind="field", result="flow-988acc47a0", field="pressure", section={"axis": "y", "at": 30}, streamlines=True)
show(kind="field", field="pressure", view="front")                   # air: on the skin
show(kind="field", streamlines={"count": 60})                        # air: paths in space, coloured by speed
show(kind="field", at=["start", 20, "peak", "end"])                  # a transient: one sheet
show(kind="field", video=True, seconds=6)                            # it moves
show(kind="field", mode=2, video=True)                               # `modal`, `buckling`
show(kind="field", result="coupled-a68c...", field="air.speed", video=True)   # every state run `air` was solved in
show(kind="replay", at=[0.1, 0.203])                                 # the machine as `motion` or `coupled` moved it
show(kind="graph", names=["heat", "joint.Hinge"])                    # `motion`, `coupled`, a `thermal` transient
show(kind="graph", file="build/run_code/x.jsonl")                    # what a script logged
```

| Option | Meaning |
|---|---|
| `field` | `von_mises`, `displacement`, `principal_max`, `principal_min`, `stress_xx`...; `temperature`; `shape`; `speed`, `velocity_x`..., `pressure`, `temperature`, `friction` (fitted engine, on the skin). One that is not there is answered with those there are |
| `section`, `flat`, `window` | a cut: standing in the part, or square on with axes in mm. Air with no `view` is flat, along the stream and through the middle of the bodies |
| `range` | the scale's two ends. Default: from what is drawn |
| `exaggerate` | how much larger the movement is drawn. `displacement` picks one and says it; stress is at true size |
| `bodies`, `hide`, `view`, `mesh`, `size` | as named |
| `events` | graph: mark what met, lifted, hit its stop, and the largest loads |

## What comes back

The person gets a PNG or an MP4 (a GIF without PyAV) under `build/show/`. The agent gets the numbers at both ends of what is drawn with their places, the scale, what is in doubt, and one JPEG of at most 1400 px: the picture, or a sheet of the frames that matter (the start, the hottest, a limit passed, a contact, the largest load, the end), each with its time, or those named in `at`. An MCP result can hold text, images, audio and links, not a video ([specification](https://modelcontextprotocol.io/specification/2025-06-18/server/tools)), and Claude Code shows the model PNG, JPEG, GIF and WebP ([its page](https://code.claude.com/docs/en/mcp)): so a video goes to the person as a file, and to the agent as frames.

## What makes a picture honest

- A pixel's colour is the number there on the scale beside it: no light, shadow or smoothing. Values between nodes are interpolated and then coloured. Air is drawn cell by cell, each its own number.
- Magnitudes are in viridis, which only grows lighter; what has a sign is in blue to red about 0. Lines in a graph differ in dash and carry their names.
- One scale over everything in a request: panels, frames, compared designs. Where a few points would take most of the scale it stops at the 99.7th percentile. What is past an end is pink (over) or black (under), and the words say how far it goes.
- `NOT SETTLED`, a cut-short run, a doubt, a heat balance that does not close, and `NOT THE DESIGN AS IT IS NOW` are stamped on the picture (in a comparison, over the panel it is true of). Estimates, the mesh and the pose are in its foot.
- An instant between two kept ones is drawn straight between them, and says between which. States of a stress or a flow are each held still: nothing is made up between them.

## What is kept

`field_store.py`: one `.npz` a result, 32-bit, named by its kind and a hash of its contents, in `solved-fields/` of the workspace. It outlives a restart. Past `AI_CAD_FIELDS_KEEP_GB` (1) those longest unused go; `AI_CAD_FIELDS` names another folder, or `off`. A march keeps at most 80 instants and the hottest. The fitted airflow engine keeps its own run folder, which is read as it is.

Measured on this Mac: 6,500 tetrahedra with stress 0.9 MB; 54,000 air cells 1.2 MB; a million air cells 22 MB; 61 instants of 3,400 tetrahedra 2 MB. A picture takes 0.3 to 2.5 s, a 36-frame video of a transient 5 s, a `replay` 0.2 to 0.6 s a frame.

## Checked by

`tests/test_field_pictures.py` (no FreeCAD): numbers read back by colour from finished pictures of a field no mirrored, turned or swapped axis leaves the same, on cuts across each axis and from six sides. `tests/test_kernel_field_pictures.py`: a bar in tension, a wall between two temperatures, a block warming frame by frame, a channel's parabola, an arm's angle in the frames of a replay, and a flow round an uneven body against the solver's own probes, for both engines.

## Not built, not verified

- Stress on parts that move, carried from frame to frame: a stress run inside `coupled` is drawn as the states it was solved in, each in its own pose.
- Air over time: both engines solve steady air, or the mean of one that swings.
- In-plane paths follow each cell's one speed, so they are angular where cells are large.
- If a `flow`, `modal` or `buckling` answer comes from memory after its record was removed, there is nothing to draw until an input changes.
- A live agent choosing these by itself; Linux; colours checked with colour-blind people.
