"""What an agent-written script may reach: geometry, and nothing else.

A script is Python written by a model, and the person's client may be any
model, one nobody has vetted. The first recorded `script` runs of a non-Claude model (20261122_222013,
Gemini) built no geometry at all: they called `os.getcwd`, `os.listdir`,
`open()` and `struct.unpack` to find an STL on the disk, and every one ended
`ok`, because `exec` with no `__builtins__` hands a script the whole of Python.

This module narrows that to the pure-computation modules (`math`, `json`, and
since 2026-12-08 `numpy`, `scipy`, `re`, `random` and the rest of
`ALLOWED_IMPORTS`, FULL_ANSWERS.md §2), FreeCAD's `App` and `Part`, and the
kernel's own namespace (`ops`, `model`, `helpers`, ...). A design is a
self-contained, repeatable program: numpy's and scipy's file doors (`np.load`,
`np.save`, `np.loadtxt`, `np.fromfile`, `ndarray.tofile`, `np.memmap`,
`scipy.io`, `scipy.datasets`, ...) are refused as `Part.read` is, and a random
number drawn with no seed is SAID after the script (`NOTES`), not refused.
Three layers, each catching what the one before cannot:

1. `check(source)` reads the script's syntax tree BEFORE it runs and names
   everything it may not do, so the refusal is a sentence with a line number
   and nothing has happened yet: an import outside the list, `open`, `eval`,
   `exec`, a dunder attribute (`().__class__...`), a file or process method
   (`.exportStep`, `.saveAs`, `.system`).
2. `builtins_for_script()` is the only `__builtins__` a script gets: no
   `open`, `eval`, `exec`, `compile`, `globals`, `vars`, `input`; an
   `__import__` that lets in the listed modules only; `getattr`, `hasattr`,
   `setattr` that refuse a computed `"__cl" + "ass__"` the syntax check
   cannot see.
3. `Namespace` wraps `App`, `Part` and the kernel's modules, so a MODULE
   hanging off one (`model.os`, `ops.re`, `measure.inspect`) or a file-touching
   function on one (`Part.read`, `App.openDocument`, `model.open_design`) is
   refused where it is read.

A refusal at run time is also recorded in `REFUSED`, which the server checks
after the script: a script that catches the refusal and carries on still fails.
The script's transaction is aborted either way, so the design is unchanged.

THIS IS NOT A SECURITY BOUNDARY. It runs in the same process as the kernel,
and Python cannot be locked from inside itself: a determined author finds a
way round a denylist (a string `.format` template, a C extension's own
attributes, a loop that never ends). It stops an agent WANDERING the disk,
which is what was seen; it does not stop an attacker. A real boundary is
another process with no file system and no network (a container, or macOS's
`sandbox-exec` profile on the kernel), and it is not built. See
`docs/notes/action-catalog.md`, **Scripts are fenced, not jailed**.
"""
import ast
import builtins
import functools
import re
import sys
import types

#: Modules `import` accepts. The kernel's own names (`ops`, `model`, `pick`,
#: ...) are already in scope and are NOT importable: one copy, in the script's
#: namespace, wrapped.
ALLOWED_IMPORTS = ("math", "cmath", "itertools", "functools", "collections",
                   "json", "FreeCAD", "Part",
                   # FULL_ANSWERS.md §2 (2026-12-08): computation a frontier
                   # model reaches for, with their file doors refused below
                   "numpy", "scipy", "re", "dataclasses", "enum", "typing",
                   "statistics", "fractions", "decimal", "heapq", "bisect",
                   "operator", "copy", "string", "random")

#: Of those, the ones written in C with nothing to reach through, handed over
#: as they are. The rest are wrapped (`Namespace`): `json.codecs` is a module
#: that opens files, and `functools` and `collections` import others.
_PLAIN_MODULES = ("math", "cmath", "itertools")

#: The kernel's own modules, the only `athena_kernel.*` a script can reach.
KERNEL_MODULES = ("ops", "model", "helpers", "assembly", "measure", "pick",
                  "surface", "core", "gears", "parts")

#: Where a script must look instead, said with every refusal.
ALLOWED_SAY = ("A script can import `math`, `cmath`, `numpy`, `scipy`, `re`, "
               "`random`, `statistics`, `fractions`, `decimal`, `itertools`, "
               "`functools`, `collections`, `heapq`, `bisect`, `operator`, `copy`, "
               "`string`, `dataclasses`, `enum`, `typing` and `json`, and use "
               "FreeCAD's `App` and `Part` and the kernel's own names (`ops`, "
               "`model`, `helpers`, `assembly`, `measure`, `pick`, `V`, `body`, "
               "`add_body`, ...). It cannot touch files (numpy's and scipy's file "
               "functions included), run programs, reach the network or reach "
               "Python's internals.")


class SandboxError(Exception):
    """A script reached for something scripts may not use."""

    fault_kind, fault_stage = "validation", "fence"


#: What a script reached for at run time, in order. Cleared by `begin()` before
#: each script and read by the server after it.
REFUSED = []


#: What is SAID after a script that ran (a random number drawn with no seed),
#: in order; cleared by `begin()`. Never a refusal.
NOTES = []

#: Random draws in this script: whether the module-level generators were
#: seeded, and whether anything was drawn unseeded.
_RANDOM = {"seeded": False, "unseeded": False}


#: Every operation that raised inside a script, as (name, line, error), in
#: order; cleared by `begin()`. A script that SUCCEEDED caught each of them
#: (one that did not would have failed the script), so `said` lists them as
#: not done (FULL_ANSWERS.md §3: a try/except round an operation is allowed
#: and reported, where the preflight used to refuse it).
CAUGHT = []

#: The program and script names that change the design, watched as `ops.*` is.
WATCHED = ("add_body", "set_body", "remove_body", "rename_body", "round_edges",
           "chamfer_edges", "boss", "rib", "hole", "counterbore", "make_part",
           "joint", "mount", "link", "library_part", "use", "airfoil", "wing", "blade")

#: The file names a script's and a program's own lines carry.
_SCRIPT_FILES = ("<design program>", "<fusion_script>")


def begin():
    del REFUSED[:]
    del NOTES[:]
    del CAUGHT[:]
    _RANDOM.update(seeded=False, unseeded=False)


def _script_line():
    """The line of the script or program that made the call, or None."""
    frame = sys._getframe(2)
    while frame is not None:
        if frame.f_code.co_filename in _SCRIPT_FILES:
            return frame.f_lineno
        frame = frame.f_back
    return None


def _watching(label, fn):
    """*fn*, recording a failure it raises before letting it raise."""
    @functools.wraps(fn)
    def operation(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except SandboxError:
            raise
        except Exception as exc:
            CAUGHT.append((label, _script_line(),
                           f"{type(exc).__name__}: {' '.join(str(exc).split())}"))
            raise
    return operation


def said():
    """The lines to print after a script that ran: its `NOTES`, and a random
    number drawn with no seed (the design would differ on each build)."""
    lines = list(NOTES)
    for label, line, error in CAUGHT:
        at = f" at line {line}" if line else ""
        lines.append(f"Caught inside the program and not done: `{label}`{at} ({error})")
    if _RANDOM["unseeded"]:
        lines.append("note: this program drew random numbers with no seed, so it may "
                     "build a different design each time; seed it (`random.seed(1)`, "
                     "`numpy.random.default_rng(1)`) for a repeatable design.")
    return lines


def refuse(message):
    REFUSED.append(message)
    raise SandboxError(message + " " + ALLOWED_SAY)


# ─── what is refused, by name ───────────────────────────────────────────────

#: Called by name. These are not in the script's builtins either, so without
#: this they would read `NameError: name 'open' is not defined`.
_DENIED_NAMES = {
    "open": "reads and writes files",
    "input": "reads from the keyboard",
    "eval": "runs a string as code",
    "exec": "runs a string as code",
    "compile": "builds code from a string",
    "breakpoint": "stops in a debugger",
    "globals": "reads the script's own namespace",
    "locals": "reads the script's own namespace",
    "vars": "reads an object's internals",
    "help": "opens an interactive help session",
    "exit": "stops the process",
    "quit": "stops the process",
}

#: A name on ANY object: a module Python would reach the system through, and
#: the methods that read, write or run something outside the design.
_DENIED_ATTRS = {
    # modules
    **{m: f"is a module (`{m}`)" for m in (
        "os", "sys", "subprocess", "importlib", "builtins", "shutil", "pathlib",
        "io", "tempfile", "socket", "ctypes", "inspect", "pickle", "marshal",
        "multiprocessing", "threading", "signal", "glob", "urllib", "http",
        # numpy's and scipy's ways out (FULL_ANSWERS.md §2)
        "ctypeslib", "npyio", "f2py", "distutils", "datasets")},
    # files and processes
    **{m: "reads or writes a file" for m in (
        "read", "write", "readline", "readlines", "writelines", "open",
        "save", "saveAs", "saveCopy", "load", "restore", "restoreContent",
        "getTempFileName", "exportGraphviz", "exportBinary", "exportBrep",
        "exportIges", "exportStep", "exportStl", "importBinary", "importBrep",
        "writeInventor", "listdir", "scandir", "getcwd", "chdir",
        "unlink", "rmdir", "mkdir", "makedirs", "startfile",
        # numpy and scipy (FULL_ANSWERS.md §2): `load` and `save` are above
        "savez", "savez_compressed", "loadtxt", "savetxt", "genfromtxt",
        "fromfile", "tofile", "fromregex", "memmap", "open_memmap", "DataSource",
        "dump", "load_npz", "save_npz", "imread", "imsave", "loadmat", "savemat")},
    **{m: "runs a program or reads the environment" for m in (
        "system", "popen", "getenv", "environ")},
    # a frame or a traceback leads back to the real namespace
    **{m: "reaches Python's frames, and through them the real namespace" for m in (
        "gi_frame", "gi_code", "cr_frame", "cr_code", "ag_frame", "ag_code",
        "f_back", "f_globals", "f_locals", "f_builtins", "f_code", "tb_frame",
        "tb_next", "mro")},
}

#: A name that is only wrong on the namespaces `Namespace` wraps: `Part.read`
#: loads a file, a list's `insert` does not.
_DENIED_ON_NAMESPACE = {
    **{m: "reads or writes a file" for m in (
        "open", "read", "insert", "export", "openDocument", "loadFile",
        "saveParameter", "open_design", "autosave_path", "store_dir",
        "restore")},
    **{m: "reveals where files are kept" for m in (
        "getTempPath", "getUserAppDataDir", "getUserCachePath",
        "getUserConfigDir", "getUserMacroDir", "getHomePath",
        "getResourceDir", "getLibraryDir", "getHelpDir",
        "ApplicationDirectories")},
    **{m: "changes how FreeCAD reads and writes files" for m in (
        "addExportType", "addImportType", "changeExportModule",
        "changeImportModule", "getExportType", "getImportType")},
    # a module a design has no use for that reaches files or the network
    **{m: "is a module that reads files or the network" for m in (
        "misc", "testing")},
    **{m: "runs a test suite in the kernel" for m in ("test",)},
    # a name given as a string, turned into an object: `string.Formatter`'s
    # `get_field`, `operator.attrgetter("__globals__")`, `typing`'s evaluation
    # of a string annotation all walk past the syntax check
    **{m: "looks up an object by a name given as a string, past the fence" for m in (
        "Formatter", "attrgetter", "methodcaller", "get_type_hints", "ForwardRef",
        "evaluate_forward_ref", "get_annotations")},
}

#: The one dunder a script has a use for.
_ALLOWED_DUNDER_ATTRS = ("__init__",)
_ALLOWED_DUNDER_NAMES = ("__name__",)

#: A `str.format` template that walks an object's attributes: `"{0.__globals__}"`.
_FORMAT_WALK = re.compile(r"\{[^{}]*__[^{}]*\}")


def _no(what, why):
    """`what` is quoted unless it already is; `why` is a verb phrase."""
    what = what if what.startswith(("a ", "`")) else f"`{what}`"
    return f"{what} {why}, which a script may not use"


def _bad_submodule(name):
    """Why a dotted import of an allowed module is refused (`scipy.io`,
    `numpy.lib.npyio`), or ''."""
    for part in name.split(".")[1:]:
        why = _bad_attr(part) or _DENIED_ON_NAMESPACE.get(part, "")
        if why:
            return why
    return ""


def _bad_attr(name):
    """Why `x.<name>` is refused, or ''."""
    if name.startswith("_") and name not in _ALLOWED_DUNDER_ATTRS \
            and name not in _ALLOWED_DUNDER_NAMES:
        return "reaches into Python's internals"
    return _DENIED_ATTRS.get(name, "")


class _Checker(ast.NodeVisitor):
    def __init__(self):
        self.problems = []

    def add(self, node, what):
        self.problems.append(f"line {getattr(node, 'lineno', '?')}: {what}")

    # imports ----------------------------------------------------------------
    def visit_Import(self, node):
        for alias in node.names:
            self._module(node, alias.name)

    def visit_ImportFrom(self, node):
        if node.level:
            self.add(node, _no("a relative import", "is not available"))
        elif node.module:
            self._module(node, node.module)
        for alias in node.names:
            if alias.name == "*":
                self.add(node, _no("`import *`", "is not available; name what "
                                   "you import"))
            elif alias.name in _DENIED_ATTRS:
                self.add(node, _no(alias.name, _DENIED_ATTRS[alias.name]))
            elif alias.name in _DENIED_ON_NAMESPACE:
                self.add(node, _no(alias.name, _DENIED_ON_NAMESPACE[alias.name]))

    def _module(self, node, name):
        if name.split(".")[0] not in ALLOWED_IMPORTS:
            self.add(node, _no(f"import {name}", "is not available (the kernel's "
                               "names, `ops`, `model`, ..., are already in "
                               "scope and need no import)"))
            return
        why = _bad_submodule(name)
        if why:
            self.add(node, _no(f"import {name}", why))

    # names and attributes ---------------------------------------------------
    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Load) and node.id in _DENIED_NAMES:
            self.add(node, _no(node.id, _DENIED_NAMES[node.id]))
        elif (node.id.startswith("__") and node.id.endswith("__")
              and node.id not in _ALLOWED_DUNDER_NAMES):
            self.add(node, _no(node.id, "reaches into Python's internals"))

    def visit_Attribute(self, node):
        why = _bad_attr(node.attr)
        owner = node.value
        # `self._x` in a class the script defines is its own business
        if (why and node.attr.startswith("_") and not node.attr.startswith("__")
                and isinstance(owner, ast.Name) and owner.id in ("self", "cls")):
            why = ""
        if why:
            self.add(node, _no("." + node.attr, why))
        self.generic_visit(node)

    def visit_Constant(self, node):
        if isinstance(node.value, str) and _FORMAT_WALK.search(node.value):
            self.add(node, _no("a `{...}` template with `__` in it",
                               "walks an object's internals"))


def check(source):
    """The problems with a script, as sentences, before any of it runs. A
    syntax error is left for `compile`, which says it better."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    checker = _Checker()
    checker.visit(tree)
    return list(dict.fromkeys(checker.problems))


def refusal(problems):
    # what was refused comes LAST: an error is read (and condensed) from its end
    return ("the script was NOT run, and the design is unchanged: it reaches "
            "for what a script may not use. " + ALLOWED_SAY + " Refused: "
            + "; ".join(problems) + ".")


# ─── at run time ────────────────────────────────────────────────────────────

def _module_ok(module, owner_is_c):
    """May a module found hanging off a wrapped one be handed to the script?"""
    name = getattr(module, "__name__", "") or ""
    root = name.split(".")[0]
    if root in ALLOWED_IMPORTS:
        return True
    if root == "athena_kernel":
        return name.split(".")[-1] in KERNEL_MODULES
    # a C extension's own submodules (`Part.BRepOffsetAPI`): anything that is
    # not part of Python's standard library
    return owner_is_c and root not in sys.stdlib_module_names \
        and root != "builtins"


def _wrap(module, owner_is_c=False):
    name = getattr(module, "__name__", "") or ""
    root = name.split(".")[0]
    if root in _PLAIN_MODULES:
        return module
    if not _module_ok(module, owner_is_c):
        refuse(_no(name, "is a module"))
    return Namespace(module)


class Namespace:
    """A module as a script sees it: its public names, minus the ones that
    touch files and the modules it happens to have imported."""
    __slots__ = ("_ns_module", "_ns_name", "_ns_c")

    def __init__(self, module):
        name = getattr(module, "__name__", "?").split(".")[-1]
        object.__setattr__(self, "_ns_module", module)
        object.__setattr__(self, "_ns_name", name)
        # FreeCAD's and Part's modules are C extensions; the kernel's are Python
        object.__setattr__(self, "_ns_c", not getattr(
            module, "__name__", "").startswith("athena_kernel"))

    def __getattr__(self, attr):
        why = _bad_attr(attr) or _DENIED_ON_NAMESPACE.get(attr, "")
        if why:
            refuse(_no(f"{self._ns_name}.{attr}", why) + ".")
        value = getattr(self._ns_module, attr)
        if isinstance(value, types.ModuleType):
            return _wrap(value, self._ns_c)
        if getattr(self._ns_module, "__name__", "") in _RANDOM_MODULES:
            return _watched(attr, value)
        if (getattr(self._ns_module, "__name__", "") == "athena_kernel.ops"
                and callable(value) and not isinstance(value, type)):
            return _watching(f"ops.{attr}", value)
        return value

    def __setattr__(self, attr, value):
        refuse(_no(f"{self._ns_name}.{attr} = ...", "changes a module the "
                   "kernel itself runs on") + ".")

    def __delattr__(self, attr):
        refuse(_no(f"del {self._ns_name}.{attr}", "changes a module the "
                   "kernel itself runs on") + ".")

    def __dir__(self):
        return [n for n in dir(self._ns_module)
                if not _bad_attr(n) and n not in _DENIED_ON_NAMESPACE]

    def __repr__(self):
        return f"<module {self._ns_name}>"


#: The modules whose draws are watched for a seed (a design is repeatable).
_RANDOM_MODULES = ("random", "numpy.random")
#: Seed the module-level generator.
_SEEDERS = ("seed", "setstate", "set_state")
#: Make a generator of its own: seeded when given a seed.
_MAKERS = ("default_rng", "Random", "RandomState")
_MADE = {}


def _seeded(args, kwargs):
    given = args[0] if args else kwargs.get("seed", kwargs.get("a"))
    return given is not None


def _watched(attr, value):
    """A name read off `random` or `numpy.random`: drawing from the module's
    own generator before it is seeded, or making a generator with no seed, is
    noted (`said`), never refused."""
    if attr in _SEEDERS and callable(value):
        def seeder(*args, **kwargs):
            if attr != "seed" or _seeded(args, kwargs):
                _RANDOM["seeded"] = True
            else:
                _RANDOM["unseeded"] = True
            return value(*args, **kwargs)
        return seeder
    if attr in _MAKERS and isinstance(value, type):
        # a class stays a class (subclassing and isinstance still work)
        if value not in _MADE:
            def __init__(self, *args, _cls=value, **kwargs):
                if not _seeded(args, kwargs):
                    _RANDOM["unseeded"] = True
                _cls.__init__(self, *args, **kwargs)
            _MADE[value] = builtins.type(value.__name__, (value,), {"__init__": __init__})
        return _MADE[value]
    if attr in _MAKERS and callable(value):
        def maker(*args, **kwargs):
            if not _seeded(args, kwargs):
                _RANDOM["unseeded"] = True
            return value(*args, **kwargs)
        return maker
    if callable(value) and not isinstance(value, type):
        def draw(*args, **kwargs):
            if not _RANDOM["seeded"]:
                _RANDOM["unseeded"] = True
            return value(*args, **kwargs)
        return draw
    return value


def wrap(module):
    """The script's view of a kernel or FreeCAD module."""
    return Namespace(module)


def _guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
    # FreeCAD's own C++ imports through the CALLING frame's `__import__`
    # (`Part.makeCompound` imports `PartEnums`), and an import it cannot make
    # is a null it does not check: the kernel SEGFAULTED the first time this
    # hook refused one. Python's `import` statement passes `None` or a tuple
    # as the fromlist; `PyImport_Import` passes a list. The script's own
    # statements were vetted by `check` before it ran, so those are the ones
    # this hook is a second line for.
    if isinstance(fromlist, list):
        return builtins.__import__(name, globals, locals, fromlist, level)
    root = name.split(".")[0]
    if level or root not in ALLOWED_IMPORTS:
        refuse(_no(f"import {name}", "is not available") + ".")
    why = _bad_submodule(name)
    if why:
        refuse(_no(f"import {name}", why) + ".")
    real = builtins.__import__(name, globals, locals, fromlist, level)
    if root in _PLAIN_MODULES:
        return real
    # `import Part.X` binds the top module, `from Part.X import y` the leaf
    target = sys.modules.get(name, real) if fromlist else \
        sys.modules.get(root, real)
    for item in fromlist or ():
        if item in _DENIED_ATTRS or item in _DENIED_ON_NAMESPACE or item.startswith("_"):
            refuse(_no(f"from {name} import {item}", "reaches what scripts may not") + ".")
    return Namespace(target)


def _guard_name(name, verb):
    if not isinstance(name, str):
        return
    why = _bad_attr(name)
    if why:
        refuse(_no(f"{verb}(..., {name!r})", f"asks for `{name}`, which {why}") + ".")


def _getattr(obj, name, *default):
    _guard_name(name, "getattr")
    return getattr(obj, name, *default)


def _hasattr(obj, name):
    _guard_name(name, "hasattr")
    return hasattr(obj, name)


def _setattr(obj, name, value):
    _guard_name(name, "setattr")
    if isinstance(obj, Namespace):
        refuse(_no("setattr on a module", "changes a module the kernel runs on") + ".")
    return setattr(obj, name, value)


def _delattr(obj, name):
    _guard_name(name, "delattr")
    return delattr(obj, name)


def _type(obj):
    # one argument only: `type(name, bases, dict)` builds a class from parts
    return type(obj)


_SAFE = (
    "abs all any ascii bin bool bytearray bytes callable chr classmethod "
    "complex dict dir divmod enumerate filter float format frozenset hash hex "
    "id int isinstance issubclass iter len list map max min next object oct "
    "ord pow print property range repr reversed round set slice sorted "
    "staticmethod str sum super tuple zip "
    "True False None Ellipsis NotImplemented __build_class__"
).split()


def builtins_for_script():
    """The only `__builtins__` a script has."""
    table = {n: getattr(builtins, n) for n in _SAFE}
    # every ordinary exception, so `except ValueError` works; not
    # BaseException, which is what a bare `except` would otherwise swallow
    for n in dir(builtins):
        v = getattr(builtins, n)
        if isinstance(v, type) and issubclass(v, Exception):
            table[n] = v
    table.update({"__import__": _guarded_import, "getattr": _getattr,
                  "hasattr": _hasattr, "setattr": _setattr,
                  "delattr": _delattr, "type": _type})
    return table


def sandboxed(names):
    """A script's globals from the kernel's own: the modules wrapped, the
    restricted builtins in place."""
    out = {}
    for key, value in names.items():
        out[key] = wrap(value) if isinstance(value, types.ModuleType) \
            and key != "math" else value
        if key in WATCHED and callable(value):
            out[key] = _watching(key, value)
    out["__builtins__"] = builtins_for_script()
    out["__name__"] = "<fusion_script>"
    return out
