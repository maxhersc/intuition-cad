"""The design page: a person looks at a design, moves its joints, and presses Run
and Check themselves, beside the agent and not through it.

A LOCAL PAGE. `ensure(project)` starts one small server per project folder, a
process of its own (`intuition-cad open --serve`) with CAD kernels of its own, or
finds the one already running, and returns its address on 127.0.0.1. The MCP tool
`page` and the command `intuition-cad open` give that address. NOTHING OPENS IT BY
ITSELF (the owner, 2026-12-16): the agent gives the link when the person asks, and
the harness shows it in its side panel or built-in browser.

IT IS SEPARATE FROM THE AGENT. Run builds the design's FILE as the `build` tool
does, in this process's kernel, with no model and no tokens. Moving a joint
computes a pose on copies (`posed`, `kernel/athena_kernel/posing.py`) and changes
nothing. Check measures what the agent measures: the acceptance items it declared
(left by its last `check` in `build/<design>.check.json`), the project's
requirements, and `held`; it never writes the agent's record. When the agent has
built the file the page runs it too, so the view follows the work; a file that
changed and was not built yet is only said to have changed.

WHO MAY ASK. The address holds a random token, the server listens on 127.0.0.1
only, and a request whose Host or Origin is another site's is refused, so a web
page elsewhere cannot run a design here. It stops by itself when no page has
asked anything for `IDLE_SECONDS`.

`page(data)` with the data put in is the same view as ONE FILE
(`build/page/<design>.html`, the page's Save button): it turns, and its joints
move, with no server; Run, Check and collisions need the local page.
"""
from __future__ import annotations

import ast
import base64
import contextlib
import hashlib
import http.server
import io
import json
import math
import os
import re
import secrets
import struct
import subprocess
import sys
import threading
import time
import tokenize
import urllib.parse
import urllib.request
from pathlib import Path

import page_marks
import portable

HERE = Path(__file__).resolve().parent
VIEWER = HERE / "viewer"

#: The server stops when no page has asked anything for this long.
IDLE_SECONDS = 60 * 60.0
#: How long `ensure` waits for a started server to answer.
START_SECONDS = 60.0


def _b64(fmt: str, values) -> str:
    values = list(values)
    return base64.b64encode(struct.pack(f"<{len(values)}{fmt}", *values)).decode("ascii")


#: The kernel's named joint axes (`assembly.AXES`), as vectors.
AXES = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1),
        "-x": (-1, 0, 0), "-y": (0, -1, 0), "-z": (0, 0, -1)}


def _axis(value):
    """A joint's axis as three numbers: a name (`z`, `-x`, `+Z`) or a vector."""
    if isinstance(value, str):
        got = AXES.get(value.strip().lower().lstrip("+"))
        return list(got) if got else None
    if (isinstance(value, (list, tuple)) and len(value) == 3
            and all(isinstance(v, (int, float)) and math.isfinite(v) for v in value)
            and any(value)):
        return [float(v) for v in value]
    return None


def _segments(polylines) -> list[float]:
    """Edge polylines (flat x,y,z lists) as line-segment pairs."""
    out: list[float] = []
    for line in polylines or []:
        pts = [line[i:i + 3] for i in range(0, len(line) - len(line) % 3, 3)]
        for a, b in zip(pts, pts[1:]):
            out += a + b
    return out


def _dims(box: dict | None):
    lo, hi = (box or {}).get("min"), (box or {}).get("max")
    if lo and hi and len(lo) == len(hi) == 3:
        return [round(float(b) - float(a), 3) for a, b in zip(lo, hi)]
    return None


def payload(mesh: dict, state: dict, records: dict | None = None, *, design: str = "",
            generated: str = "") -> dict:
    """What the page draws: every body of the kernel's `mesh` scene, joined to
    its state record by name, plus the parts and the joint records."""
    listed = {b.get("name"): b for b in state.get("bodies") or [] if isinstance(b, dict)}
    bodies = []
    for one in mesh.get("bodies") or []:
        name = str(one.get("name"))
        info = listed.get(name) or {}
        verts = one.get("vertices") or []
        tris = one.get("triangles") or []
        kind = info.get("kind") or "made"
        colour = list(one.get("colour") or [180, 186, 196])
        edges = _segments(one.get("edges"))
        # which of the drawn segments are which edge, to pick one by a click
        said, runs, first = one.get("edge_info") or [], [], 0
        for n, line in enumerate(one.get("edges") or []):
            count = max(len(line) // 3 - 1, 0)
            if n < len(said) and count:
                runs.append({**{k: said[n][k] for k in ("index", "kind", "length_mm", "radius_mm", "centre_mm")
                                if k in said[n]}, "first": first, "count": count})
            first += count
        bodies.append({
            "name": name,
            "kind": kind,
            "kind_stated": bool(info.get("kind_stated")),
            "material": one.get("material") or info.get("material"),
            "part": one.get("component") or info.get("component"),
            "colour": colour,
            "finish": one.get("finish"),
            "size_mm": _dims(info.get("bounding_box_mm")),
            "box_mm": info.get("bounding_box_mm"),
            "volume_cm3": info.get("volume_cm3"),
            "mass_g": info.get("mass_g"),
            "library": (info.get("library") or {}).get("id")
            if isinstance(info.get("library"), dict) else None,
            "vertex_count": len(verts) // 3,
            "triangle_count": len(tris) // 3,
            "edge_segments": len(edges) // 6,
            "positions": _b64("f", verts),
            "normals": _b64("f", one.get("normals") or []),
            "indices": _b64("I", tris),
            "edges": _b64("f", edges),
            "edge_runs": runs,
            "faces": [{k: f[k] for k in ("first_triangle", "triangle_count", "kind", "area_mm2",
                                         "centroid_mm", "bbox_mm", "normal", "axis", "radius_mm",
                                         "concave") if k in f}
                      for f in one.get("faces") or []],
        })
    parts = [{"name": c.get("name"), "kind": c.get("kind"), "grounded": bool(c.get("is_grounded")),
              "bodies": list(c.get("bodies") or [])}
             for c in state.get("components") or [] if isinstance(c, dict)]
    shown_joints = []
    for j in (records or {}).get("joints") or []:
        if not isinstance(j, dict):
            continue
        axis = _axis(j.get("axis"))
        origin = j.get("origin_mm")
        ok = (axis is not None and isinstance(origin, (list, tuple)) and len(origin) == 3
              and all(isinstance(v, (int, float)) for v in origin))
        shown_joints.append({"name": j.get("name"), "motion": j.get("motion"),
                             "moving": j.get("moving"), "fixed": j.get("fixed"),
                             "axis": axis if ok else None,
                             "origin_mm": list(origin) if ok else None,
                             "min": j.get("min"), "max": j.get("max"),
                             "suppressed": bool(j.get("suppressed")),
                             "mount": bool(j.get("mount"))})
    links = [{k: one.get(k) for k in ("name", "joint_one", "joint_two", "ratio")}
             for one in (records or {}).get("links") or [] if one.get("ratio")]
    return {"design": design, "generated": generated,
            "deflection_mm": mesh.get("deflection_mm"),
            "bodies": bodies, "parts": parts, "joints": shown_joints, "links": links}


def _script_safe(text: str) -> str:
    """Text that cannot end the `<script>` element it is put in."""
    return text.replace("</", "<\\/").replace("<!--", "<\\!--")


def page(data: dict | None, title: str = "", design: str = "", app: bool = False) -> str:
    """The whole HTML document. With *data* it is one file that needs no
    server; without, it asks the server it came from for *design*, or, as an
    *app* shown in a conversation (MCP Apps), the client it is shown by."""
    title = title or (data or {}).get("design") or design or "design"
    fills = {"__TITLE__": _html(f"{title} - Intuition CAD"),
             "__STYLE__": (VIEWER / "page.css").read_text(encoding="utf-8"),
             "__THREE__": _script_safe((VIEWER / "three-viewer.min.js").read_text(encoding="utf-8")),
             "__APP__": _script_safe((VIEWER / "viewer.js").read_text(encoding="utf-8")),
             "__DATA__": json.dumps({"live": data is None, "app": app, "design": design, "data": data},
                                    separators=(",", ":")).replace("<", "\\u003c")}
    # one pass, so a placeholder's name inside three.js or the data is left alone
    return re.sub("|".join(fills), lambda m: fills[m.group(0)],
                  (VIEWER / "page.html").read_text(encoding="utf-8"))


def _html(text: str) -> str:
    import html
    return html.escape(text)


# ── the engine: the product's own build and checks, in this process ─────────

def _engine_class():
    """`athena_mcp.AthenaServer`, imported when a server starts (its import
    starts the work) and told never to write the agent's check record."""
    import athena_mcp

    class Engine(athena_mcp.AthenaServer):
        @staticmethod
        def _write_check_record(slot, tool, results) -> None:
            return None

    return Engine


def has_code(path: Path) -> bool:
    """Whether a design's file holds anything to run: not one that is missing,
    empty, or only comments and a docstring. One that does not parse has code,
    and Run says what is wrong with it."""
    try:
        body = ast.parse(path.read_text(encoding="utf-8")).body
    except OSError:
        return False
    except (SyntaxError, ValueError):
        return True
    return any(not (isinstance(s, ast.Pass)
                    or isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant)) for s in body)


class Designs:
    """What the page asks for, answered from one `Engine`."""

    def __init__(self, project: Path):
        self.project = project.resolve()
        self.engine = _engine_class()(session_id=f"page-{secrets.token_hex(4)}")
        self._shown: dict[str, dict] = {}        # design -> its last payload
        self._tried: dict[str, str] = {}         # design -> the text last run, built or not
        self._writing = threading.Lock()         # one change of a file at a time

    def _ref(self, design):
        import project_files
        ref = project_files.resolve(self.project, design)
        if not ref.exists:
            raise project_files.DesignError(f"{ref.rel} does not exist.")
        return ref

    def listing(self, design: str = "") -> dict:
        import project_files
        shown = ""
        if design:
            with contextlib.suppress(project_files.DesignError):
                shown = self._ref(design).rel
        refs = project_files.parts_listing(self.project)
        return {"ok": True, "shown": shown, "project": self.project.name,
                "designs": [r.rel for r in refs],
                "empty": [r.rel for r in refs if not has_code(self.project / r.rel)]}

    def _slot(self, ref):
        return self.engine._slot(f"file:{ref.rel}", ref)

    def run(self, design) -> dict:
        """Build the file as it is now, and the picture of what it made."""
        import assembly_files
        import llm
        import project_files
        ref = self._ref(design)
        self._tried[ref.rel] = assembly_files.tree_of(self.project, ref)[0]
        blocks, bad = self.engine.call_tool("build", {"design": ref.rel})
        text = "\n".join(b.get("text", "") for b in blocks)
        if bad:
            return {"ok": False, "text": text, "design": ref.rel}
        slot = self._slot(ref)
        folder = project_files.build_dir(self.project)
        folder.mkdir(parents=True, exist_ok=True)
        mesh_file = folder / f".{ref.slug}.{os.getpid()}.mesh.json"
        with slot.lock, self.engine._aim(slot):
            state = llm.get_fusion_state().get("state") or {}
            try:
                reply = llm.send_request_to_fusion("mesh", path=str(mesh_file), timeout=180)
                if reply.get("status") != "success" or not mesh_file.exists():
                    why = str(reply.get("error") or "the kernel drew nothing").strip()
                    return {"ok": False, "design": ref.rel, "text": why.splitlines()[-1]}
                mesh = json.loads(mesh_file.read_text(encoding="utf-8"))
            finally:
                with contextlib.suppress(OSError):
                    mesh_file.unlink()
            records = llm.measure("joint_records") if state.get("joints") else {}
        data = payload(mesh, state, records, design=ref.rel, generated=project_files.now_text())
        data["numbers"] = self.numbers(ref)
        data["marks"] = page_marks.kept(self.project, ref.rel)
        self._shown[ref.rel] = data
        return {"ok": True, "text": text, "design": ref.rel, "data": data}

    def numbers(self, ref) -> list[dict]:
        """The design's stated numbers (`P`), in the file's order: name, value and the
        comment beside it."""
        import program_recipe
        try:
            code = (self.project / ref.rel).read_text(encoding="utf-8")
            stated = program_recipe.params(code)
        except (OSError, ValueError, SyntaxError):
            return []
        said = {}
        if stated:
            with contextlib.suppress(tokenize.TokenError, IndentationError, SyntaxError):
                tokens = tokenize.generate_tokens(io.StringIO(code).readline)
                notes = {t.start[0]: t.string.lstrip("# ").strip()
                         for t in tokens if t.type == tokenize.COMMENT}
                node = program_recipe._p_node(code)
                lines = [v.end_lineno for v in node.values]
                for key, value in zip(node.keys, node.values):
                    # a comment is about a number only when the number has the line to itself
                    if isinstance(key, ast.Constant) and lines.count(value.end_lineno) == 1:
                        said[key.value] = notes.get(value.end_lineno, "")
        return [{"name": n, "value": v, "note": said.get(n, "")} for n, v in stated.items()]

    def set(self, design, values, was=None) -> dict:
        """Write new values for numbers in `P` into the file and build it. A design that
        does not build with them gets its file back as it was. *was* is what the page
        showed: a number someone else has changed since is not written over."""
        import program_recipe
        import project_files
        ref = self._ref(design)
        path = self.project / ref.rel
        if not isinstance(values, dict) or not values or not all(
                isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
                for v in values.values()):
            return {"ok": False, "text": "Give each number a value."}
        with self._writing:
            before = path.read_text(encoding="utf-8")
            now = program_recipe.params(before)
            moved = [n for n in values if n in (was or {}) and now.get(n) != was[n]]
            if moved:
                return {"ok": False, "moved": True, "numbers": self.numbers(ref),
                        "text": f"{', '.join(moved)} changed in the file since this was shown."}
            try:
                after = program_recipe.with_params(before, values)
            except program_recipe.ProgramError as exc:
                return {"ok": False, "text": str(exc)}
            project_files.write_atomic(path, after)
            got = self.run(ref.rel)
            if not got["ok"] and path.read_text(encoding="utf-8") == after:
                project_files.write_atomic(path, before)
                self.run(ref.rel)
                got.update(put_back=True, numbers=self.numbers(ref))
        return got

    def pose(self, design, values, shapes=False) -> dict:
        import llm
        ref = self._ref(design)
        slot = self._slot(ref)
        if slot.file.built is None:
            return {"ok": False, "text": "Run the design first."}
        with slot.lock.shared(), self.engine._aim(slot), \
                self.engine.reads.mode("balance", slot.design_id):
            try:
                got = llm.measure("posed", pose=values or {}, shapes=bool(shapes))
            except llm.PipelineError as exc:
                return {"ok": False, "text": str(exc)}
        return {"ok": True, **got}

    def marks(self, design, sent: dict) -> dict:
        """Keep what the person has picked, pinned and drawn (`page_marks`), each
        face and edge with the selector the kernel checked for it."""
        import llm
        import project_files
        ref = self._ref(design)
        slot = self._slot(ref)
        if slot.file.built is None:
            return {"ok": False, "text": "Run the design first."}
        text, _ = slot.file.text()

        def select(picks):
            with slot.lock.shared(), self.engine._aim(slot), \
                    self.engine.reads.mode("balance", slot.design_id):
                return llm.measure("picked", picks=picks).get("picked") or []

        return page_marks.save(self.project, ref.rel, sent, project_files.sha(text or ""), select)

    def check(self, design) -> dict:
        """The agent's items, the project's requirements and `held`, measured
        here on the file as it is now."""
        import acceptance
        import project_files
        ran = self.run(design)
        if not ran["ok"]:
            return ran
        ref = self._ref(design)
        slot = self._slot(ref)
        record = project_files.read_check(ref) or {}
        rows = []
        with slot.lock.shared(), self.engine._aim(slot), \
                self.engine.reads.mode("balance", slot.design_id):
            state = slot.state
            # as `accept` kept them: normalised already, so not declared again
            items = [dict(i) for i in record.get("declared") or []
                     if isinstance(i, dict) and i.get("id") and i.get("kind")]
            for item, says, problem in self.engine._requirements_of(self.project, ref):
                if item is None or problem:
                    rows.append({"id": (item or {}).get("id") or "requirement", "says": says,
                                 "status": acceptance.UNMEASURED,
                                 "measured": f"cannot be measured as written: {problem}"})
                else:
                    items.append(item)
            state.items[:] = items
            state.ctx.refresh_state()
            rows = [r.as_dict() for r in state.results(deep=True)] + rows
            facts = state.unasked_facts()
        return {**ran, "results": rows, "facts": facts,
                "declared": len(record.get("declared") or [])}

    def status(self, design) -> dict:
        """Whether what is shown is still the file, and what the agent last found."""
        import assembly_files
        import project_files
        ref = self._ref(design)
        slot = self._slot(ref)
        out = {"ok": True, "design": ref.rel, "code": has_code(self.project / ref.rel), "built": slot.file.built is not None}
        now = assembly_files.tree_of(self.project, ref)[0]
        out["marks_read"] = page_marks.read_stamp(self.project, ref.rel)
        out["changed"] = self._tried.get(ref.rel) != now
        if out["changed"]:
            record = project_files.read_record(ref) or {}
            out["agent_built"] = (record.get("pid") != os.getpid()
                                  and (record.get("tree_sha") or record.get("sha256")) == now)
        check = project_files.read_check(ref)
        if check:
            text, _ = slot.file.text()
            out["agent_check"] = {
                "at": check.get("at"), "results": check.get("results") or [],
                "current": check.get("sha256") == project_files.sha(text or "")}
        return out

    def save(self, design) -> dict:
        """The view as one file under `build/page/`."""
        import project_files
        ref = self._ref(design)
        data = self._shown.get(ref.rel)
        if data is None:
            return {"ok": False, "text": "Run the design first."}
        path = (project_files.build_dir(self.project) / "page"
                / (ref.rel.removesuffix(".py").replace("/", "-") + ".html"))
        path.parent.mkdir(parents=True, exist_ok=True)
        project_files.write_atomic(path, page(data))
        return {"ok": True, "path": path.relative_to(self.project).as_posix()}


# ── the server ──────────────────────────────────────────────────────────────

class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _send(self, code: int, body: bytes, kind: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        with contextlib.suppress(OSError):
            self.wfile.write(body)

    def _json(self, value, code: int = 200) -> None:
        self._send(code, json.dumps(value).encode(), "application/json")

    def _route(self) -> tuple[str, dict] | None:
        """(what is asked, its query), or None after refusing the request."""
        mine = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
        origin = self.headers.get("Origin")
        url = urllib.parse.urlsplit(self.path)
        parts = url.path.split("/", 2)
        if (self.headers.get("Host") not in mine
                or (origin is not None and origin.removeprefix("http://") not in mine)
                or len(parts) < 3 or not secrets.compare_digest(
                    parts[1].encode(), self.server.token.encode())):
            self.close_connection = True
            self._json({"ok": False, "text": "not here"}, 404)
            return None
        self.server.last = time.monotonic()
        return parts[2], {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}

    def _answer(self, fn) -> None:
        import kernel_client
        import llm
        import project_files
        self.server.busy += 1
        try:
            got = fn()
        except (project_files.DesignError, llm.PipelineError, kernel_client.KernelError) as exc:
            got = {"ok": False, "text": str(exc)}
        except Exception as exc:   # noqa: BLE001 - said on the page, not a dead page
            got = {"ok": False, "text": f"{type(exc).__name__}: {exc}"}
        finally:
            self.server.busy -= 1
            self.server.last = time.monotonic()
        self._json(got)

    def do_GET(self):
        route = self._route()
        if route is None:
            return
        what, query = route
        designs = self.server.designs
        if what == "":
            body = page(None, design=query.get("design", "")).encode()
            self._send(200, body, "text/html; charset=utf-8")
        elif what == "api/ping":
            self._json({"ok": True, "pid": os.getpid()})
        elif what == "api/designs":
            self._answer(lambda: designs.listing(query.get("design", "")))
        elif what == "api/status":
            self._answer(lambda: designs.status(query.get("design", "")))
        else:
            self._json({"ok": False, "text": "not here"}, 404)

    def do_POST(self):
        route = self._route()
        if route is None:
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            sent = json.loads(self.rfile.read(min(length, 10_000_000)) or b"{}")
            if not isinstance(sent, dict):
                raise ValueError
        except ValueError:
            self._json({"ok": False, "text": "the request is not a JSON object"}, 400)
            return
        what, designs, design = route[0], self.server.designs, sent.get("design", "")
        if what == "api/run":
            self._answer(lambda: designs.run(design))
        elif what == "api/set":
            self._answer(lambda: designs.set(design, sent.get("values"), sent.get("was")))
        elif what == "api/pose":
            self._answer(lambda: designs.pose(design, sent.get("pose"), sent.get("shapes")))
        elif what == "api/marks":
            self._answer(lambda: designs.marks(design, sent))
        elif what == "api/check":
            self._answer(lambda: designs.check(design))
        elif what == "api/save":
            self._answer(lambda: designs.save(design))
        elif what == "api/quit":
            self._json({"ok": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        else:
            self._json({"ok": False, "text": "not here"}, 404)


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, designs, token: str | None = None, port: int = 0):
        super().__init__(("127.0.0.1", port), _Handler)
        self.designs = designs
        self.token = token or secrets.token_urlsafe(18)
        self.last, self.busy = time.monotonic(), 0
        self.url = f"http://127.0.0.1:{self.server_port}/{self.token}/"

    def handle_error(self, request, client_address):
        pass                                    # a page closed mid-answer

    def stop_when_idle(self, seconds: float) -> None:
        def watch():
            while time.monotonic() - self.last < seconds or self.busy:
                time.sleep(min(5.0, seconds / 4))
            self.shutdown()
        threading.Thread(target=watch, daemon=True).start()


# ── one server per project ──────────────────────────────────────────────────

def _version() -> str:
    with contextlib.suppress(ImportError):
        import intuition_cad
        return str(intuition_cad.__version__)
    return ""


def _note(project: Path) -> Path:
    import paths
    name = hashlib.sha256(str(project.resolve()).encode()).hexdigest()[:16]
    return paths.runtime_dir() / "pages" / f"{name}.json"


def _ask(url: str, what: str, post: bool = False, timeout: float = 3.0) -> dict | None:
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(urllib.request.Request(url + what, data=b"{}" if post else None),
                         timeout=timeout) as got:
            return json.loads(got.read())
    except (OSError, ValueError):
        return None


def running(project: Path) -> str | None:
    """The address of this project's page server, when one answers."""
    try:
        note = json.loads(_note(project).read_text(encoding="utf-8"))
        url = str(note["url"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not (_ask(url, "api/ping") or {}).get("ok"):
        return None
    if note.get("version") != _version():
        _ask(url, "api/quit", post=True)        # an older release's: replaced
        return None
    return url


def serve(project: Path, idle: float = IDLE_SECONDS) -> int:
    """Run the page's server until nobody has used it for *idle* seconds."""
    project = project.resolve()
    os.chdir(project)                 # the engine's project is where it starts
    server = Server(Designs(project))
    note = _note(project)
    note.parent.mkdir(parents=True, exist_ok=True)
    draft = note.with_suffix(f".{os.getpid()}")
    with open(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w",
              encoding="utf-8") as out:
        json.dump({"url": server.url, "pid": os.getpid(), "project": str(project),
                   "version": _version()}, out)
    portable.replace(draft, note)
    server.stop_when_idle(idle)
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        with contextlib.suppress(OSError, ValueError):
            if json.loads(note.read_text(encoding="utf-8")).get("pid") == os.getpid():
                note.unlink()
        server.designs.engine.close()
    return 0


def _command(project: Path) -> list[str]:
    import paths
    start = ([sys.executable, "-m", "intuition_cad"] if paths.is_installed()
             else [sys.executable, str(HERE / "athena_mcp.py")])
    return [*start, "open", "--serve", "--project", str(project)]


def ensure(project: Path) -> str:
    """This project's page address, its server started when none is running."""
    project = project.resolve()
    url = running(project)
    if url:
        return url
    log = _note(project).with_suffix(".log")
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "wb") as said:
        env = {k: v for k, v in os.environ.items() if k != "ATHENA_RUN_DIR"}
        child = subprocess.Popen(_command(project), cwd=str(project), env=env,
                                 stdin=subprocess.DEVNULL,
                                 stdout=said, stderr=said, start_new_session=True)
    until = time.monotonic() + START_SECONDS
    while time.monotonic() < until:
        url = running(project)
        if url:
            return url
        if child.poll() is not None:
            break
        time.sleep(0.1)
    why = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()
    raise RuntimeError("the design page did not start" + (f": {why[-1]}" if why else ""))


#: The longest answer given to a page in a conversation in one reply.
PART_CHARS = 400_000
_PARTS: dict[str, list[str]] = {}


def relay(project: Path, what: str, send: dict | None) -> str:
    """One question of a page shown in a conversation, asked of the project's
    page server: `run`, `set`, `pose`, `marks`, `check`, `save`, `designs`, `status`, or `part`
    (the next piece of an answer too long for one reply). JSON text."""
    send = send if isinstance(send, dict) else {}
    if what == "part":
        parts = _PARTS.get(str(send.get("id")), [])
        text = parts.pop(0) if parts else ""
        if not parts:
            _PARTS.pop(str(send.get("id")), None)
        return json.dumps({"ok": bool(text), "part": text, "left": len(parts)})
    if what not in ("run", "set", "pose", "marks", "check", "save", "designs", "status"):
        return json.dumps({"ok": False, "text": "not here"})
    try:
        url = ensure(project)
        if what in ("designs", "status"):
            request = urllib.request.Request(
                f"{url}api/{what}?design={urllib.parse.quote(str(send.get('design') or ''))}")
        else:
            request = urllib.request.Request(f"{url}api/{what}", data=json.dumps(send).encode())
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=600) as got:
            text = got.read().decode("utf-8")
    except (OSError, ValueError, RuntimeError) as exc:
        return json.dumps({"ok": False, "text": f"The design page's server did not answer: {exc}"})
    if len(text) <= PART_CHARS:
        return text
    name = secrets.token_hex(6)
    while len(_PARTS) >= 8:                     # a page closed midway
        _PARTS.pop(next(iter(_PARTS)), None)
    _PARTS[name] = [text[i:i + PART_CHARS] for i in range(0, len(text), PART_CHARS)]
    return json.dumps({"parts": name})


def link(project: Path, design: str = "") -> str:
    return ensure(project) + (f"?design={urllib.parse.quote(design)}" if design else "")
