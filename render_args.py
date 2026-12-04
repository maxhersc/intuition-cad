"""
render_args.py — what a `render` request is: the views, a section, a pose, some
bodies, and the words that say what was drawn.

One copy for everything that draws for a model: the MCP server's `render`
(`athena_mcp.py`), and the design review's packet and reviewer
(`review_packet.py`, `reviewer.py`). The kernel draws
(`kernel/athena_kernel/render.py`). No model and no kernel here.
"""

from __future__ import annotations

#: The views `render` draws (`kernel/athena_kernel/render.py`, `DIRECTIONS`;
#: pinned equal by test_athena_mcp).
RENDER_VIEWS = ("iso", "front", "back", "left", "right", "top", "bottom",
                "iso_front_left", "iso_back_right", "iso_back_left", "iso_below")
#: Per section axis, the flat view that looks at the cut face the default
#: `keep` leaves facing an iso camera (x and z keep '-', y keeps '+').
SECTION_FLAT = {"x": "right", "y": "front", "z": "top"}
#: At most this many pictures in one call.
RENDER_MAX_VIEWS = 4

RENDER = {
    "name": "render",
    "description": (
        "Pictures of one design as it stands, shaded with its edges drawn, each a PNG "
        "(kept under `build/` in the project). With no arguments: one isometric view "
        "from the upper front right. `view`: one name or a list of up to 4 of iso, "
        "front, back, left, right, top, bottom, iso_front_left, iso_back_right, "
        "iso_back_left, iso_below (front looks along +Y, right along -X, top down -Z). "
        "`section`: {axis: x | y | z, at: mm (default the middle), keep: '+' | '-'} "
        "cuts everything drawn by that plane and keeps one side; the faces the plane "
        "cut are drawn in red, so walls, pockets and what is inside a closed part "
        "show; with no `view` it gives the iso and the flat view onto the cut. "
        "`pose`: {joint: deg or mm} draws a machine in that pose, every other joint "
        "at 0, computed on copies. `bodies` / `hide`: draw only, or leave out, those "
        "bodies. `labels: true` writes each body's name on it. Reads only: the "
        "design, its state and its file are unchanged. A name that is not there is "
        "refused with the names there are. Numbers come from `state` and `measure`."),
    "inputSchema": {"type": "object", "properties": {
        "view": {"description": "A view name, or a list of up to 4.",
                 "anyOf": [{"type": "string"},
                           {"type": "array", "items": {"type": "string"}}]},
        "section": {"type": "object", "description": (
            "{axis: x | y | z, at: mm, keep: '+' | '-'}; `at` defaults to the "
            "middle of what is drawn, `keep` to the side whose cut faces the first view.")},
        "pose": {"type": "object", "description": "{joint name: degrees or mm}."},
        "bodies": {"type": "array", "items": {"type": "string"},
                   "description": "Draw only these bodies."},
        "hide": {"type": "array", "items": {"type": "string"},
                 "description": "Leave these bodies out."},
        "labels": {"type": "boolean",
                   "description": "Write each body's name at the middle of its box."}}},
}


def render_request(args: dict | None) -> tuple[list[str], dict | None, str]:
    """`render`'s arguments as (views, options for the kernel, problem). No
    options (None) is the plain picture the tool always drew; a problem is a
    sentence and nothing is drawn. Pure, so every shape of request is tested
    without a kernel."""
    args = dict(args or {})
    view = args.get("view")
    views = [view] if isinstance(view, str) else list(view or [])
    if any(not isinstance(v, str) for v in views):
        return [], None, "`view` is a view name or a list of names"
    views = [v.strip().lower() for v in views]
    unknown = [v for v in views if v not in RENDER_VIEWS]
    if unknown:
        return [], None, (f"no view named {unknown[0]!r}; the views are "
                          f"{', '.join(RENDER_VIEWS)}")
    if len(views) > RENDER_MAX_VIEWS:
        return [], None, f"at most {RENDER_MAX_VIEWS} views in one call"
    options: dict = {}
    section = args.get("section")
    if section is not None:
        if isinstance(section, str):
            # "y" or "y=12": the same as {axis, at}
            axis, _, at = section.partition("=")
            section = {"axis": axis.strip()}
            if at.strip():
                section["at"] = at.strip()
        if not isinstance(section, dict) or str(section.get("axis", "")).lower() \
                not in SECTION_FLAT:
            return [], None, "`section` is {axis: x | y | z, at: mm, keep: '+' | '-'}"
        options["section"] = {k: section[k] for k in ("axis", "at", "keep") if k in section}
        options["section"]["axis"] = str(section["axis"]).lower()
        if not views:
            views = ["iso", SECTION_FLAT[options["section"]["axis"]]]
    pose = args.get("pose")
    if pose:
        if not isinstance(pose, dict):
            return [], None, "`pose` is {joint name: degrees or mm}"
        options["pose"] = pose
    for key in ("bodies", "hide"):
        got = args.get(key)
        if got:
            got = [got] if isinstance(got, str) else got
            if not isinstance(got, list) or any(not isinstance(n, str) for n in got):
                return [], None, f"`{key}` is a list of body names"
            options[key] = got
    if args.get("labels"):
        options["labels"] = True
    return views or ["iso"], (options or None), ""


def drawn_words(views: list[str], options: dict | None, said: dict | None) -> list[str]:
    """What a picture shows, from the kernel's own report of what it drew."""
    said = said or {}
    words = [", ".join(views) + (" (in that order)" if len(views) > 1 else "")]
    sec = said.get("section")
    if sec:
        side = ">=" if sec["keep"] == "+" else "<="
        words.append(f"section at {sec['axis']} = {sec['at']:g} mm, keeping "
                     f"{sec['axis']} {side} {sec['at']:g}; the faces the plane cut "
                     f"are red")
    if said.get("pose"):
        words.append("pose " + ", ".join(f"{k} = {v:g}" for k, v in said["pose"].items()))
    if options and (options.get("bodies") or options.get("hide")):
        words.append("drawn: " + ", ".join(said.get("bodies") or []))
    return words
