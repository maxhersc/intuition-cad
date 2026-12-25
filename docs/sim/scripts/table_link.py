"""A `coupled` code link that reads a table of two inputs, straight between its points: what a
script worked out once, such as `few_fine.py`'s corrected table, is then read at every instant of
a run without a query being solved again.

"code": {"drag": {"file": "scripts/table_link.py",
                  "values": {"x": "=30 + 2*t", "y": "=35"},
                  "state": {"rows": [...the table: [x, y, value, ...], every x with every y...]}}}

and `drag.value` is then a name in any formula. `drag.outside` is 1 where an input was past the
table, where the edge's value is given: put it under a limit (`{"of": "drag.outside", "max": 0}`).
The table's own miss is not known to the run: carry it beside the answer.

An example to read and change; more inputs are one more loop."""
from bisect import bisect_right


def _between(nodes, x):
    """(lower node's place, share of the way to the next), held to the ends."""
    i = min(max(bisect_right(nodes, x) - 1, 0), len(nodes) - 2)
    return i, min(max((x - nodes[i]) / (nodes[i + 1] - nodes[i]), 0.0), 1.0)


def link(t, values, state):
    if "at" not in state:
        state["at"] = {(row[0], row[1]): row[2] for row in state["rows"]}
        state["xs"] = sorted({row[0] for row in state["rows"]})
        state["ys"] = sorted({row[1] for row in state["rows"]})
    xs, ys, at = state["xs"], state["ys"], state["at"]
    i, a = _between(xs, values["x"])
    j, b = _between(ys, values["y"])
    value = sum(wx * wy * at[(xs[i + p], ys[j + q])]
                for p, wx in ((0, 1 - a), (1, a)) for q, wy in ((0, 1 - b), (1, b)))
    inside = xs[0] <= values["x"] <= xs[-1] and ys[0] <= values["y"] <= ys[-1]
    return {"value": value, "outside": 0.0 if inside else 1.0}
