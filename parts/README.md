# parts/

Real parts as sourced data, read by `parts_library.py` (design note:
`PARTS_LIBRARY.md`). One JSON file per part, `parts/<category>/<id>.json`, and
one source table, `sources.json`.

The rule: **no dimension comes from memory.** Every value was read from a
document that was fetched (or measured on the part) and carries the id of that
source, or is derived by a formula written beside it from values that are.
A value that cannot be sourced is not committed; a part known only by name is
`"status": "proposed"` and carries no numbers.

## A value

```json
"head_dia": {"value": 5.5, "unit": "mm", "tol": [-0.18, 0],
             "source": ["fastenit-iso4762", "torqbolt-iso4762"],
             "status": "verified"}
```

- `tol` is `[lower deviation, upper deviation]` from `value`, or `null`. A
  tolerance from fewer sources than the value has `tol_source` naming them.
- `status`: `verified` needs sources of two different kinds from two different
  publishers (two websites reproducing one standard are one kind); `single-source`;
  `measured` needs a source of kind `measured`; `outcome-corrected` needs a `note`
  saying what corrected it.
- `formula` (`"thread_dia - pitch"`) makes a value derived: it must equal the
  formula over the entry's other parameters, and is never stronger than they are.

## A source

`kind` (`standard`, `manufacturer-drawing`, `manufacturer-catalogue`,
`distributor-table`, `reference-table`, `measured`), `publisher`, `title`,
`url`, `retrieved` (the day it was read), `pages`, and `redistribution`:
`facts` (dimensions of a published standard or catalogue, cited, none of the
document reproduced) or `permitted` (an explicit licence). A source whose terms
say nothing, or forbid it, is `unstated` / `forbidden`, and the validator
refuses any value that cites it: that entry waits.

## Adding a part

Write the file, then run `python3 parts_library.py`: it loads the library and
prints every problem. `python3 parts_library.py "M3 hex nut"` shows what the
agents are shown. A project's own `parts/` folder (same format, its own
`sources.json` or an inline `sources` object) is merged over this set for that
project only, and never leaves it.

## Interfaces and a solid

An entry may say where it mates (`interfaces`) and how to build it (`body`), and
`place_part` then puts it in a design. Neither holds a number of its own.

```json
"interfaces": [{"name": "shank", "kind": "shaft",
                "frame": {"origin": [0, 0, 0], "axis": [0, 0, -1]},
                "dia": "thread_dia", "params": ["thread_dia"],
                "status": "verified", "source": ["fastenit-iso4762", "torqbolt-iso4762"]}],
"body": [{"op": "add", "shape": "cylinder", "dia": "thread_dia", "z0": "-length", "z1": 0},
         {"op": "cut", "shape": "hex_prism", "across_flats": "hex_socket_size",
          "z0": "head_height - socket_depth_min", "z1": "head_height"}]
```

- A frame's `origin` and `axis` are in the part's own frame; each value is 0, 1, -1,
  a parameter's name or a formula over parameters (`+ - * /`). A `seat`'s axis points
  OUT of the part, toward what it rests on; a `shaft` runs along its axis into a hole.
- A `body` step adds or cuts a `cylinder` (`dia`, and optionally a centre `cx`, `cy`), a
  `hex_prism` (`across_flats`) or a `box` (`x0`, `x1`, `y0`, `y1`) between `z0` and `z1` along Z. `length` is the one name that is not a parameter: a
  screw's length is chosen per use (`length_mm` of `place_part`).
- An interface's `status` and `source` are those of the parameters it is made of. If
  the entry lacks a number an interface or the body needs, leave that out.
