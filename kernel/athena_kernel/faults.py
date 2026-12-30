"""WHAT WENT WRONG, AS LABELS AND NOTHING ELSE: the usage counts' account of an
error (`telemetry.py`, PRIVACY.md). Free of FreeCAD, used on both sides of the
bridge.

An error becomes `{"kind", "code", "stage"}`:

    kind   the bucket, one of `KINDS`
    code   the exception class's own name (`NameError`, `OCCError`, ...)
    stage  where in the work it was raised, one of `STAGES`

NEVER the message, the traceback or anything else of the exception. A design
program may define its own exception class and name it after the person's part,
so a name is used only when the class is the very object its module holds under
that name (`known`): the sandbox gives a program no module to put one in. What
cannot be told is `other`, never guessed.

There is no list of error names here. A new exception class reports its own
name, and takes its kind from what it inherits; it says otherwise with a class
attribute `fault_kind` (and `fault_stage`).
"""
from __future__ import annotations

import re
import sys
import threading

OTHER = "other"

#: validation   refused with a reason: what was asked cannot be done as asked
#: geometry     the CAD kernel's geometry failed
#: program      the design program itself is broken Python
#: internal     a fault in Intuition CAD's own code
#: timeout      no answer in time
#: unavailable  the kernel, or something else it needs, could not be used
#: cancelled    the client gave the call up
KINDS = ("validation", "geometry", "program", "internal", "timeout", "unavailable",
         "cancelled", OTHER)

#: input, parse, resolve (library parts, imports, placed designs), fence (the
#: script's sandbox), run, verify (declared postconditions), and the kernel's
#: request types.
STAGES = ("input", "parse", "resolve", "fence", "run", "verify", "tool", "state",
          "measure", "render", "export", "import", "revert", "document", "mesh", OTHER)

_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,59}")

#: What a kernel request is called among the stages; any other is `other`.
REQUEST_STAGES = {
    "execute_script": "run", "get_state": "state", "revert": "revert", "measure": "measure",
    "render": "render", "visual": "render", "mesh": "mesh", "export": "export",
    "print_plates": "export", "export_bodies": "export", "dynamics_export": "export",
    "import_file": "import", "new_document": "document", "open_document": "document",
    "save_document": "document", "close_document": "document"}

#: Errors of Python's own that are a broken program when the person's program
#: raised them, and a bug of ours when our code did.
_CODE_ERRORS = (ArithmeticError, AssertionError, AttributeError, ImportError, LookupError,
                NameError, RecursionError, RuntimeError, TypeError, UnboundLocalError)


def known(cls) -> bool:
    """*cls* is what its module calls by its name, so the name is the code's and
    not something a program made up."""
    name = getattr(cls, "__module__", None) or ""
    module = sys.modules.get(name)
    if name == "Base":      # FreeCAD's own `Base` is an attribute, not an import
        module = getattr(sys.modules.get("FreeCAD"), "Base", None)
    return module is not None and getattr(module, cls.__name__, None) is cls


def code_of(cls) -> str:
    name = getattr(cls, "__name__", "")
    return name if known(cls) and _NAME.fullmatch(name) else OTHER


def _said(cls, attribute: str, allowed) -> str:
    """A class attribute of *cls* or of what it inherits from, off *allowed*."""
    value = getattr(cls, attribute, None)
    return value if value in allowed else ""


def _kind(exc, in_program: bool) -> str:
    cls = type(exc)
    said = _said(cls, "fault_kind", KINDS)
    if said:
        return said
    # OpenCascade's errors, through FreeCAD (`Part.OCCError` and what derives from it)
    if any(known(c) and (c.__name__.startswith("OCC") or c.__module__ in ("Part", "Base"))
           for c in cls.__mro__):
        return "geometry"
    if issubclass(cls, SyntaxError):
        return "program"
    if issubclass(cls, TimeoutError):
        return "timeout"
    if issubclass(cls, _CODE_ERRORS):
        return "program" if in_program else "internal"
    if issubclass(cls, ValueError):
        return "program" if in_program else "validation"
    if issubclass(cls, MemoryError):
        return "internal"
    return OTHER


def raised_in(exc, filenames) -> bool:
    """The deepest frame that raised *exc* is in one of *filenames* (a C
    function called there has no frame of its own)."""
    tb = getattr(exc, "__traceback__", None)
    while tb is not None and tb.tb_next is not None:
        tb = tb.tb_next
    return tb is not None and tb.tb_frame.f_code.co_filename in filenames


def label(kind=OTHER, code=OTHER, stage=OTHER) -> dict:
    """The three labels, each held to its list or pattern."""
    return {"kind": kind if kind in KINDS else OTHER,
            "code": code if isinstance(code, str) and _NAME.fullmatch(code) else OTHER,
            "stage": stage if stage in STAGES else OTHER}


def of(exc, stage: str = OTHER, program_files=()) -> dict:
    """The labels of one exception. One raised in another's place carries the
    first one's as `exc.fault`."""
    carried = getattr(exc, "fault", None)
    if isinstance(carried, dict):
        return label(carried.get("kind"), carried.get("code"), carried.get("stage") or stage)
    # an error that only reports a SyntaxError (a program that does not parse)
    cause = exc.__cause__ or exc.__context__
    if isinstance(cause, SyntaxError):
        exc = cause
    cls = type(exc)
    if issubclass(cls, SyntaxError):
        stage = "parse"
    return label(_kind(exc, raised_in(exc, program_files)), code_of(cls),
                 _said(cls, "fault_stage", STAGES) or stage)


# ── the call a thread is answering ──────────────────────────────────────────

_call = threading.local()


def clear() -> None:
    _call.value = None


def note(fault) -> None:
    """Keep *fault* (labels, or an exception) as what went wrong with this call.
    The last one noted is the call's; it is counted only if the call fails."""
    if isinstance(fault, BaseException):
        fault = of(fault)
    if isinstance(fault, dict):
        _call.value = label(fault.get("kind"), fault.get("code"), fault.get("stage"))


def taken() -> dict:
    """This call's labels, and forget them. Nothing noted is `other`."""
    value = getattr(_call, "value", None)
    clear()
    return value or label()

