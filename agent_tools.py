"""
agent_tools.py — what the ten agents had, as tools of the one agent (2026-11-29).

The owner: "I want all the tools and everything those agents were given to be
ported to the single agent. But remember how this has to work as a Claude code
mcp." So every tool here is MODEL-FREE: the model driving it, the one agent's
or a Claude Code session's over `athena_mcp.py`, is the intelligence, and the
tool only reads, fetches, checks or writes. Nothing here calls a model, so it
runs on a person's Claude login with no API key. Each tool's rules are in its
own description, because Claude Code cuts a server's instructions at about
2,000 characters and a tool description arrives whole.

Where each agent's tools went (PIPELINE_REMOVAL.md, section 3):

    lead            note, research (search / fetch / facts), use_photo (photo),
                    recipe, undo, git, component, doc, start_chat (app only);
                    inspect is `state`, part is `part`, rewind is `rewind`,
                    review is `look` / `render`, amend is `program_edit`
    researchAgent   search, fetch, facts (the quote check, `web_facts.verify`)
    geometryAgent   the whole action catalog, inside a program as `ops.<id>()`
                    (`catalog` gives each one's slots); get_state is `state`
    materials       `ops.set_material(material, [bodies])` in a program
    requirements,   the acceptance list (`accept`) and the model's own plan;
    planner, gate,  `check`, the measurements and `simulate` measure what the
    analysis,       reviewers judged; `look` / `render` show the part
    critique
    (every agent's) `pause` was `ask_user` in the app; over MCP the client asks

The design knowledge the prompts carried (published board drawings and
connector openings) is answered by `part` when the parts library has no
entry (`board_or_connector`).
"""
from __future__ import annotations

import difflib
import json
from pathlib import Path

import faults
import fusion_actions
import llm
import web_facts
import rewind_edit
import workspace_tools
import runtime

#: Most pages a run keeps for the quote check.
MAX_SOURCES = 24
#: Characters of a fetched page shown to the model.
PAGE_CHARS = 6000
#: Programs kept for `undo`, per design.
MAX_UNDO = 20
#: Result limits, for a caller that has one, of the tools whose answer is
#: whole or useless: a program (`recipe`), a page (`fetch`), the operations'
#: index (`catalog`). Such a caller (the app's loop until 2026-12-08; now only
#: the tests' scripted loop, `tests/_tool_driver.py`) clips every other result
#: from the front at `one_agent.RESULT_CHARS`, and asks a `simulate` answer for
#: its shorter form (`one_agent.fit`, the numbers cut to SIMULATE_CHARS /
#: PRINT_CHARS). A handler answers whole (FULL_ANSWERS.md §1); over MCP these
#: are only floors under the 20,000-character reply.
RESULT_CHARS = {"recipe": 16000, "fetch": PAGE_CHARS + 400, "catalog": 6000, "simulate": 4000,
                "study": 8000}

GIT_ACTIONS = ("status", "history", "commit", "branch", "push", "pull_request")


def _object(props: dict | None = None, required=()) -> dict:
    return {"type": "object", "properties": props or {}, "required": list(required)}


def _s(text: str) -> dict:
    return {"type": "string", "description": text}


SPECS = [
    {"name": "search",
     "description": "Search the web for pages about a real object, part or standard "
                    "(a datasheet, a maker's drawing). Returns titles and URLs; read "
                    "one with `fetch`. Search engines often refuse automated "
                    "searches (DuckDuckGo asks for a human, 2026-11-29): when your "
                    "client has a web search of its own, use that, then `fetch` "
                    "the pages here so `facts` can check what you quote.",
     "input_schema": _object({"query": _s("What to search for.")}, ["query"])},
    {"name": "fetch",
     "description": "Read a web page or PDF and return its text (the parts about "
                    "`focus` first). The page is kept for this run so `facts` can "
                    "check a quote against it.",
     "input_schema": _object({"url": _s("http(s) URL."),
                              "focus": _s("Optional: words to put first, e.g. "
                                          "'mounting holes'.")}, ["url"])},
    {"name": "facts",
     "description": "Check facts you read: each {field, value, source, quote}, where "
                    "`quote` is copied from a page you fetched this run and contains "
                    "`value`. A fact is VERIFIED only when the quote is in that "
                    "page and the number is in the quote; any other is RECALLED, "
                    "and should be treated as a guess. Use verified numbers for "
                    "real parts you design around.",
     "input_schema": _object({"facts": {"type": "array", "items": {
         "type": "object", "properties": {
             "field": _s("What it is, e.g. 'mounting hole spacing'."),
             "value": _s("The number with its unit, as the page gives it."),
             "source": _s("The URL you fetched."),
             "quote": _s("The words from that page, copied exactly.")},
         "required": ["field", "value", "source", "quote"]}}}, ["facts"])},
    {"name": "photo",
     "description": "Fetch an image from a URL (a photo of the real object found "
                    "with `search`/`fetch`) and look at it. It becomes the design's "
                    "reference photo.",
     "input_schema": _object({"url": _s("The image's URL.")}, ["url"])},
    {"name": "catalog",
     "description": "The kernel's ready-made operations, callable INSIDE a program as "
                    "`ops.<id>(slot=value, ...)`, acting on bodies by name: involute "
                    "spur gears that mesh (`spur_gear` with `mesh_with`), gear "
                    "trains, hinges, pins, helices and threads, shells, drafts, "
                    "patterns, text, perforations, ribs, holes of every kind; and a program's "
                    "`wing`, `blade` and `airfoil`. With no "
                    "`ids` it lists every one; name ids for their slots. "
                    "`ops.set_material(material, [bodies])` gives bodies a material "
                    "(and so a mass).",
     "input_schema": _object({"ids": {"type": "array", "items": {"type": "string"},
                                      "description": "Operation ids to show in full."}})},
    {"name": "recipe",
     "description": "The design as the harness holds it: the program that built it "
                    "(or the numbered actions), and its parameters. Read it before "
                    "`program_edit` when you no longer have the program's text.",
     "input_schema": _object()},
    {"name": "undo",
     "description": "Put the design back as the previous program built it (one step "
                    "per call).",
     "input_schema": _object()},
    {"name": "note",
     "description": "Keep a decision made with the person (\"a 3 mm wall, it is for a "
                    "child\") with the design, so later work in it is told.",
     "input_schema": _object({"text": _s("The decision, in a sentence.")}, ["text"])},
    {"name": "git",
     "description": "The project's git history: `status`, `history`, `commit` (with "
                    "`message`), `branch` (with `name`), `push`, `pull_request`. "
                    "Push and pull_request publish to GitHub: only when the person "
                    "asked for it, with `person_confirmed: true`.",
     "input_schema": _object({"action": {"type": "string", "enum": list(GIT_ACTIONS)},
                              "message": _s("Commit message or pull request title."),
                              "name": _s("Branch name."),
                              "person_confirmed": {"type": "boolean"}}, ["action"])},
    {"name": "doc",
     "description": "The project's markdown notes: `list`, `read` (path), `write` "
                    "(path, text), `append` (path, text). Only inside the project; "
                    "`ATHENA.md` is the person's and is never written.",
     "input_schema": _object({"action": {"type": "string",
                                         "enum": list(workspace_tools.DOC_ACTIONS)},
                              "path": _s("A .md path inside the project."),
                              "text": _s("Markdown to write or append.")}, ["action"])},
    {"name": "component",
     "description": "The project's components (parts the person uses, published from "
                    "a design): `list`, `show` (name), `publish` (name, and each "
                    "stated dimension with its source). " + workspace_tools.PUBLISH_HELP,
     "input_schema": _object({"action": {"type": "string",
                                         "enum": list(workspace_tools.COMPONENT_ACTIONS)},
                              "name": _s("The component's name."),
                              "dimensions": {"type": "array", "items": {"type": "object"}},
                              "bodies": {"type": "array", "items": {"type": "string"}},
                              "description": _s("What it is.")}, ["action"])},
    {"name": "start_chat",
     "description": "Ask the person to start a new chat in this project for a "
                    "separate piece of work (a component, a variant). The app asks "
                    "them first.",
     "input_schema": _object({"title": _s("A short title."),
                              "brief": _s("What the new chat should design.")},
                             ["title", "brief"])},
]

#: Tools a client over MCP cannot offer: the app queued a new chat (the app
#: went on 2026-12-08, MCP_ONLY.md, so nothing offers it now).
APP_ONLY = ("start_chat",)
NAMES = tuple(t["name"] for t in SPECS)


# ─── research ───────────────────────────────────────────────────────────────

def search(run, args):
    query = " ".join(str(args.get("query") or "").split())
    if not query:
        return "`search` needs a `query`.", True
    hits = web_facts.search(query)
    if not hits:
        why = web_facts.unreachable()
        return (f"No results{': ' + why if why else ''}."), not hits
    return "\n".join(f"- {title} — {url}" for title, url in hits), False


def fetch(run, args):
    url = str(args.get("url") or "").strip()
    if not url:
        return "`fetch` needs a `url`.", True
    got = web_facts.fetch(url, focus=str(args.get("focus") or ""))
    if not got.ok:
        return f"Could not read {url}: {got.error or 'no text'}", True
    run.sources = [s for s in run.sources if s.url != got.url][-(MAX_SOURCES - 1):] + [got]
    head = f"{got.final_url or got.url}" + (f" — {got.title}" if got.title else "")
    return f"{head}\n\n{got.text[:PAGE_CHARS]}", False


def facts(run, args):
    raw = args.get("facts")
    if not isinstance(raw, list) or not raw:
        return "`facts` takes a list of {field, value, source, quote}.", True
    if not run.sources:
        return ("No page has been fetched this run, so no quote can be checked: "
                "`fetch` the page first."), True
    graded = web_facts.verify(raw, run.sources)
    run.facts = (run.facts + graded)[-60:]
    lines = []
    for f in graded:
        mark = "VERIFIED" if f.verified() else f.status.upper()
        lines.append(f"- {mark} {f.field}: {f.value}"
                     + (f" ({f.source})" if f.source else "")
                     + (f" — {f.note}" if f.note else ""))
    return "\n".join(lines), False


def photo(run, args):
    url = str(args.get("url") or "").strip()
    if not url:
        return "`photo` needs a `url`.", True
    shot = web_facts.fetch_reference_photo(url, llm.REFERENCE_PATH)
    if not shot.ok:
        return f"No photo: {shot.error or 'nothing was read'}", True
    try:
        Path(shot.path + ".source").write_text(shot.url + "\n", encoding="utf-8")
    except OSError:
        pass
    sess = run.sess
    sess.reference_image = shot.path
    sess.photo_is_researched = True
    sess.image_kind = "photo"
    run.picture = Path(shot.path)
    return f"The photo from {shot.url}; it is now the design's reference photo.", False


# ─── the design ─────────────────────────────────────────────────────────────

CATALOG_HEAD = (
    "Call these INSIDE a program as `ops.<id>(slot=value, ...)`. Each acts on "
    "bodies by NAME (it makes, changes or reads the body you name), so give a body "
    "its name with `add_body` first when an operation changes one. A meshing gear "
    "is placed and phased by `mesh_with`; turn trains with `link(...)`. In a "
    "program, a library part is `library_part(...)`, not `place_part`. "
    "`ops.set_material(material, [bodies])` sets a material: "
    "{materials}.")


def material_names() -> list[str]:
    """The kernel's material table's names, read from `ops.py`'s source (the
    module imports FreeCAD, so it is not imported here)."""
    import ast
    path = Path(__file__).parent / "kernel" / "athena_kernel" / "ops.py"
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if (isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "MATERIALS"
                                                 for t in node.targets)
                and isinstance(node.value, ast.Dict)):
            return [k.value for k in node.value.keys if isinstance(k, ast.Constant)]
    return []


def _slot_line(slot) -> str:
    bits = [f"  {slot.name}: {slot.describe}"]
    if not slot.required:
        bits.append(f" (optional, default {slot.default!r})")
    if slot.choices:
        bits.append(f" one of {', '.join(map(str, slot.choices))}")
    return "".join(bits)


#: Names a program calls plainly, not as `ops.<id>`, whose arguments are too long for `build`'s
#: text: read from the kernel's own source, so the two cannot differ.
LIFTING = {"wing": "a wing, tail, fin, sail, rudder, hydrofoil or vane from its sections",
           "blade": "a propeller, fan or turbine rotor from its sections",
           "airfoil": "a section as a flat face or wire"}


def _lifting_text(name: str) -> str:
    import ast
    folder = Path(__file__).parent / "kernel" / "athena_kernel"
    tree = ast.parse((folder / "lifting_build.py").read_text(encoding="utf-8"))
    made = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    spec = ast.get_docstring(ast.parse((folder / "airfoil_shape.py").read_text(encoding="utf-8")))
    spec = "A section (`section`) is" + spec.split("A spec is", 1)[1].split("\n\n`blend", 1)[0]
    return f"{name}({ast.unparse(made.args)}), called plainly in a program:\n{ast.get_docstring(made)}\n{spec}"


def catalog(run, args):
    """An index short enough for one tool result (each purpose's first clause),
    or the named operations in full. A tool result is clipped from the front,
    so the whole catalog at once (9.4k characters) lost its head."""
    ids = [str(i) for i in (args.get("ids") or []) if isinstance(i, str)][:6]
    head = CATALOG_HEAD.format(materials=", ".join(material_names()))
    if not ids:
        index = [f"{a.id}: {a.purpose.split('. ')[0].split(' — ')[0][:70]}"
                 for a in fusion_actions.ACTIONS if a.id != "place_part"]
        index += [f"{name} (called plainly, no `ops.`): {what}" for name, what in LIFTING.items()]
        return head + "\nName ids for their slots.\n" + "\n".join(index), False
    out, unknown = [head], []
    for i in ids:
        if i in LIFTING:
            out.append(_lifting_text(i))
            continue
        action = fusion_actions.get(i)
        if action is None:
            unknown.append(i)
            continue
        out.append(f"ops.{action.id}(...): {action.purpose}")
        out += [_slot_line(s) for s in action.slots]
    if unknown:
        names = [a.id for a in fusion_actions.ACTIONS if a.id != "place_part"] + list(LIFTING)
        close = dict.fromkeys(m for u in unknown for m in difflib.get_close_matches(u, names))
        out.append(f"NOT IN THE CATALOG: {', '.join(unknown)}. "
                   + (f"Closest: {', '.join(close)}." if close else
                      "Call `catalog` with no `ids` for the list."))
    refused = bool(unknown) and len(unknown) == len(ids)
    if refused:
        faults.note(faults.label("validation", "UnknownOperation", "input"))
    return "\n".join(out), refused


def recipe(run, args):
    if getattr(run, "file", None) is not None:
        text, why = run.file.text()
        if text is not None:
            params = (run.ctx.plan or {}).get("parameters") or []
            head = ("PARAMETERS: " + ", ".join(f"{p.get('name')} = {p.get('value_mm')}"
                                               for p in params if isinstance(p, dict))
                    if params else "")
            return ((head + "\n" if head else "")
                    + f"THE PROGRAM (the file {run.file.ref.rel}, as it is now):\n" + text), False
    entries = run.ctx.recipe or run.sess.recipe or []
    if not entries:
        return "Nothing is built yet: there is no recipe.", False
    code = next((e["args"].get("code") for e in reversed(entries)
                 if e.get("action") == "program"), None)
    params = (run.ctx.plan or {}).get("parameters") or []
    head = ("PARAMETERS: " + ", ".join(f"{p.get('name')} = {p.get('value_mm')}"
                                       for p in params if isinstance(p, dict))
            if params else "")
    if code is not None:
        return (head + "\n" if head else "") + "THE PROGRAM:\n" + code, False
    return (head + "\n" if head else "") + rewind_edit.numbered(entries), False


def remember_program(sess, code: str) -> None:
    """Called before a program replaces the design: the code it replaces."""
    history = getattr(sess, "program_history", None)
    if history is None:
        history = sess.program_history = []
    history.append(code)
    del history[:-MAX_UNDO]


def undo(run, args):
    history = getattr(run.sess, "program_history", None) or []
    if not history:
        return ("There is nothing to undo: no program in this design has been "
                "replaced yet."), True
    previous = history.pop()
    text, bad = run.program({"code": previous, "why": "undo"}, keep_history=False)
    if bad:
        history.append(previous)
        return f"Undo failed, and the design is as it was: {text}", True
    return "Undone: the design is as the previous program built it.\n" + text, False


def note(run, args):
    text = " ".join(str(args.get("text") or "").split())
    if not text:
        return "`note` needs the decision as `text`.", True
    run.sess.add_note(text)
    runtime._save_between_runs(run.sess)
    return f"Noted: {text}", False


# ─── the project ────────────────────────────────────────────────────────────

def git_action(decision: dict, folder, ask) -> str:
    """The project's git, through `git_repo` and `github_api` (the functions
    the Mac app's Git page used until 2026-12-08). Defined for a research arm;
    the MCP server leaves it out (`athena_mcp.LEFT_OUT`).
    *ask* returns the person's answer to a question, or None when the caller
    has already been told by them (MCP's `person_confirmed`)."""
    import git_repo
    import github_api
    action = str(decision.get("action") or "").strip()
    if action not in GIT_ACTIONS:
        return f"REFUSED: git action is one of {', '.join(GIT_ACTIONS)}."
    if not folder:
        return "REFUSED: this design is in no project folder, so it has no history."
    try:
        if not git_repo.is_repo(folder):
            return ("REFUSED: this project's changes are not tracked yet: the folder "
                    "is not the top of a git repository (`git init` there starts one).")
        if action == "status":
            st = git_repo.status(folder)
            changed = ", ".join(f"{c['name']} ({c['summary'] or c['status']})"
                                for c in st["changes"]) or "nothing uncommitted"
            return (f"On branch {st['branch']}; {st['unnamed']} automatic save(s) not yet "
                    f"named; {changed}; {st['ahead']} to push, {st['behind']} to pull"
                    + ("" if st.get("github") else "; not on GitHub") + ".")
        if action == "history":
            lines = [f"{c['short']} {c['subject']}" for c in git_repo.log(folder, limit=12)]
            return "Latest commits:\n" + "\n".join(lines) if lines else "No commits yet."
        if action == "commit":
            message = str(decision.get("message") or "").strip() or git_repo.draft_message(folder)
            return git_repo.commit_named(folder, message)
        if action == "branch":
            return git_repo.create_branch(folder, str(decision.get("name")
                                                      or decision.get("message") or ""))
        what = ("push this branch to GitHub" if action == "push"
                else "open a pull request on GitHub for this branch")
        answer = ask(f"Should I {what}? (yes / no)")
        if answer is not None and not answer.strip().lower().startswith(("y", "ok", "sure", "go")):
            return f"Not done: the person did not confirm ({answer or 'no answer'})."
        if action == "push":
            return git_repo.push(folder, github_api.token())
        gh = git_repo.github_repo(git_repo.remote_url(folder))
        if gh is None:
            return "REFUSED: this project is not on GitHub yet: it has no GitHub remote."
        branch = git_repo.branch(folder)
        git_repo.push(folder, github_api.token())
        pr = github_api.create_pull(gh[0], gh[1], title=str(decision.get("message") or branch),
                                    head=branch, base="main")
        return f"Opened pull request #{pr['number']}: {pr['url']}"
    except (git_repo.GitError, github_api.GitHubError) as exc:
        return f"REFUSED: {exc}"


def git(run, args):
    folder = runtime._project_folder
    if args.get("action") in ("push", "pull_request") and run.client_asks:
        if args.get("person_confirmed") is not True:
            return ("Not done: publishing to GitHub needs the person's yes. Ask "
                    "them, then call again with `person_confirmed: true`."), True
        ask = lambda question: None    # noqa: E731 — the person already said yes
    else:
        ask = runtime.ask_user
    text = git_action(args, folder, ask)
    return text, text.startswith(("REFUSED", "Not done"))


def doc(run, args):
    text = workspace_tools.doc(args, runtime._project_folder,
                               workspace_tools._chat_name(run.sess))
    return text, text.startswith("REFUSED")


def component(run, args):
    def export(path, bodies):
        reply = llm.export_part(path, bodies, design=getattr(run.sess, "id", None))
        size = reply.get("size_mm")
        return (tuple(float(v) for v in size)
                if isinstance(size, list) and len(size) == 3 else None)
    words = [run.ctx.brief or ""] + [str(t.get("user", "")) for t in run.history]
    text = workspace_tools.component(args, runtime._project_folder, sess=run.sess,
                                     user_words=words, export=export)
    return text, text.startswith("REFUSED")


def start_chat(run, args):
    text = workspace_tools.start_chat(args, project=runtime._project_folder,
                                      started=run.chats_started, ask=runtime.ask_user,
                                      emit=runtime.emit, session=run.sess.id)
    if not text.startswith(("REFUSED", "Not started")):
        run.chats_started += 1
    return text, text.startswith("REFUSED")


HANDLERS = {"search": search, "fetch": fetch, "facts": facts, "photo": photo,
            "catalog": catalog, "recipe": recipe, "undo": undo, "note": note,
            "git": git, "doc": doc, "component": component, "start_chat": start_chat}


# ─── what the prompts carried ───────────────────────────────────────────────

def board_or_connector(query: str) -> str:
    """A published board's or a standard connector's numbers from the design
    knowledge, for `part` when the parts library has no entry; '' for none."""
    from agents import design_knowledge as dk
    board = dk.board_named(query)
    if board is not None:
        return ("From the published board drawings (the design knowledge, not a "
                f"sourced parts-library entry): {board.name}: board "
                f"{board.size_mm[0]:g} x {board.size_mm[1]:g} mm; mounting holes "
                f"({board.screw}) at " + ", ".join(f"({x:g}, {y:g})" for x, y in board.holes_mm)
                + f" mm from its corner; {board.edges}.")
    words = query.lower()
    named = [n for n in dk.CONNECTORS if n.lower() in words]
    if named:                    # the longest name: "USB-A stacked pair" over "USB-A"
        conn = dk.CONNECTORS[max(named, key=len)]
        return ("From the standard connector openings (the design knowledge): "
                + json.dumps({k: v for k, v in conn.__dict__.items()
                              if not k.startswith("_")}, default=str))
    return ""
