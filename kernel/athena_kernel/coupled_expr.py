"""The formulas that join one simulation to another in `simulate("coupled")`
(docs/sim/coupled.md): `"=hyst(heat.Board, 60, 50) * 45"`.

No FreeCAD, and no `eval`: the text is parsed by Python's own parser and only arithmetic,
comparisons, `a if b else c` and the functions below are walked; anything else is refused in
words. A name is a path: `heat.Board.mean`, or `heat["My board"].mean` where it has a space."""
from __future__ import annotations

import ast
import bisect
import contextvars
import math
import operator

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod}
_COMPARE = {ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
            ast.Eq: operator.eq, ast.NotEq: operator.ne}
_PLAIN = {"min": min, "max": max, "abs": abs, "sqrt": math.sqrt, "exp": math.exp, "log": math.log,
          "sin": lambda x: math.sin(math.radians(x)), "cos": lambda x: math.cos(math.radians(x)),
          "floor": lambda x: float(math.floor(x)), "clip": lambda x, low, high: min(max(x, low), high)}
#: name -> how many arguments
_COUNTS = {"min": None, "max": None, "clip": 3, "hyst": 3, "table": 2, "last": 2, "lag": 2}
FUNCTIONS = sorted([*_PLAIN, "hyst", "table", "last", "lag"])
MAX_LENGTH = 2000
#: The length allowed now: `coupled`'s `max_formula_chars` raises it for its own call.
LENGTH = contextvars.ContextVar("formula_length", default=MAX_LENGTH)


class Wrong(ValueError):
    """The formula cannot be read, or has no value; the words say why."""


def is_formula(value):
    return isinstance(value, str) and value.lstrip().startswith("=")


def _path(node):
    """The parts of a dotted name, or None when *node* is not one."""
    if isinstance(node, ast.Name):
        return (node.id,)
    if isinstance(node, ast.Attribute):
        head = _path(node.value)
        return None if head is None else (*head, node.attr)
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and isinstance(
            node.slice.value, (str, int)):
        head = _path(node.value)
        return None if head is None else (*head, node.slice.value)
    return None


def said(path):
    return "".join(str(p) if not n else f".{p}" if str(p).isidentifier() else f"[{p!r}]"
                   for n, p in enumerate(path))


class Formula:
    """One formula. `names`: the paths it reads now; `before`: those it reads one step late."""

    def __init__(self, text, label):
        self.label = label
        self.text = str(text).strip().lstrip("=").strip() if isinstance(text, str) else repr(text)
        if len(self.text) > LENGTH.get():
            raise Wrong(f"{label}: a formula of {len(self.text)} characters, more than the {LENGTH.get()} "
                        f"allowed: `max_formula_chars` raises it (or write it as `code`)")
        try:
            self.tree = ast.parse(self.text, mode="eval").body
        except (SyntaxError, ValueError, RecursionError) as exc:
            raise Wrong(f"{label}: {self.text!r} cannot be read as a formula "
                        f"({getattr(exc, 'msg', exc)})") from None
        self.names, self.before, self.held = [], [], {}
        try:
            self._check(self.tree)
        except RecursionError:
            raise Wrong(f"{label}: the formula nests too deeply to be walked: split it into `signals`, "
                        f"or write it as `code`") from None
        self.constant = not self.names and not self.before

    def _no(self, node, why=None):
        raise Wrong(f"{self.label}: {why or 'a formula does not take ' + type(node).__name__} in "
                    f"{self.text!r}. It takes numbers, names, + - * / ** %, comparisons, and/or/not, "
                    f"`a if b else c`, and {', '.join(FUNCTIONS)}")

    def _check(self, tree):
        # a stack of its own, not the interpreter's: a long sum is a tree as deep as it is long
        todo = [tree]
        while todo:
            todo.extend(reversed(self._parts(todo.pop())))

    def _parts(self, node):
        """*node* checked: what of it is left to check."""
        path = _path(node)
        if path is not None:
            if path != ("pi",):
                self.names.append(path)
            return []
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                self._no(node, f"{node.value!r} is not a number")
            return []
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            parts = [node.left, node.right]
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd, ast.Not)):
            parts = [node.operand]
        elif isinstance(node, ast.Compare) and all(type(o) in _COMPARE for o in node.ops):
            parts = [node.left, *node.comparators]
        elif isinstance(node, ast.BoolOp):
            parts = node.values
        elif isinstance(node, ast.IfExp):
            parts = [node.test, node.body, node.orelse]
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
            name, parts = node.func.id, node.args
            if name not in FUNCTIONS:
                self._no(node, f"there is no function {name!r}")
            want = _COUNTS.get(name, 1)
            if (want is None and not parts) or (want is not None and len(parts) != want):
                self._no(node, f"{name} takes {want or 'one or more'} argument(s), not {len(parts)}")
            if name == "last":
                path = _path(parts[0])
                if path is None:
                    self._no(node, "last(name, first) takes a name, and its value at the start")
                self.before.append(path)
                parts = parts[1:]
            elif name == "table":
                self._rows(parts[1])
                parts = parts[:1]
        else:
            self._no(node)
        return list(parts)

    def _rows(self, node):
        try:
            rows = [(float(a), float(b)) for a, b in ast.literal_eval(node)]
        except (ValueError, TypeError, SyntaxError):
            rows = []
        if len(rows) < 2 or [r[0] for r in rows] != sorted({r[0] for r in rows}):
            self._no(node, "table(x, [[x, y], ...]) takes two rows or more of numbers, x rising")
        self.held[id(node)] = rows
        return rows

    def value(self, look, before, memory):
        """Its number. *look*(path) and *before*(path) (None at the start) give the names';
        *memory* is where `hyst` keeps whether it is on and `lag` its past (which reads the time
        as `look(("t",))`)."""
        try:
            got = float(self._at(self.tree, look, before, memory))
        except ZeroDivisionError:
            raise Wrong(f"{self.label}: {self.text!r} divides by zero") from None
        except RecursionError:
            raise Wrong(f"{self.label}: the formula nests too deeply to be walked: split it into "
                        f"`signals`, or write it as `code`") from None
        except (OverflowError, TypeError) as exc:
            raise Wrong(f"{self.label}: {self.text!r} has no value ({exc})") from None
        except ValueError as exc:
            if isinstance(exc, Wrong):
                raise
            raise Wrong(f"{self.label}: {self.text!r} has no value ({exc})") from None
        if not math.isfinite(got):
            raise Wrong(f"{self.label}: {self.text!r} is not finite")
        return got

    def _at(self, node, look, before, memory):
        path = _path(node)
        if path is not None:
            return math.pi if path == ("pi",) else look(path)
        at = lambda x: self._at(x, look, before, memory)        # noqa: E731
        if isinstance(node, ast.Constant):
            return float(node.value)        # never whole numbers: 9**9**9 would not come back
        if isinstance(node, ast.BinOp):
            spine = []                      # a + b + c + ...: down the left without recursing
            while isinstance(node, ast.BinOp):
                spine.append(node)
                node = node.left
            x = at(node)
            for one in reversed(spine):
                x = _OPS[type(one.op)](x, at(one.right))
            return x
        if isinstance(node, ast.UnaryOp):
            x = at(node.operand)
            return -float(x) if isinstance(node.op, ast.USub) else float(not x) if isinstance(node.op, ast.Not) else x
        if isinstance(node, ast.Compare):
            left = at(node.left)
            for op, right in zip(node.ops, node.comparators):
                right = at(right)
                if not _COMPARE[type(op)](left, right):
                    return 0.0
                left = right
            return 1.0
        if isinstance(node, ast.BoolOp):
            wants = isinstance(node.op, ast.Or)
            return float(any(at(x) for x in node.values) if wants else all(at(x) for x in node.values))
        if isinstance(node, ast.IfExp):
            return at(node.body) if at(node.test) else at(node.orelse)
        name, args = node.func.id, node.args
        if name == "last":
            got = before(_path(args[0]))
            return at(args[1]) if got is None else got
        if name == "table":
            x, rows = at(args[0]), self.held[id(args[1])]
            if x <= rows[0][0]:
                return rows[0][1]
            for (a, u), (b, v) in zip(rows, rows[1:]):
                if x <= b:
                    return u + (v - u) * (x - a) / (b - a)
            return rows[-1][1]
        if name == "hyst":
            x, on, off = (at(a) for a in args)
            key = (self.label, node.col_offset)
            up = on >= off
            if (x > on) if up else (x < on):
                memory[key] = True
            elif (x < off) if up else (x > off):
                memory[key] = False
            return float(memory.setdefault(key, False))
        if name == "lag":
            x, seconds = (at(a) for a in args)
            if seconds < 0:
                raise Wrong(f"{self.label}: lag's time is {seconds:g} s in {self.text!r}: it is 0 or more")
            return _lag(memory.setdefault(("lag", self.label, self.text, node.col_offset), ([], [])),
                        look(("t",)), x, seconds)
        return _PLAIN[name](*(at(a) for a in args))


def _lag(past, now, x, seconds):
    """A first-order lag, T y' = u - y, with u and T held from each instant it was asked at to the
    next: exact for that, whatever the step. y starts at u's first value. *past* is (times, [(u,
    T, y)]), kept so that an instant asked again (a limit judged afterwards) gives the same y."""
    times, rows = past
    k = bisect.bisect_right(times, now)
    if k and times[k - 1] == now:
        return x if seconds == 0 else rows[k - 1][2]
    if not k:
        y = x
    else:
        u, held, was = rows[k - 1]
        y = u if held == 0 else u + (was - u) * math.exp(-(now - times[k - 1]) / held)
    times.insert(k, now)
    rows.insert(k, (x, seconds, y))
    return x if seconds == 0 else y


def number_or_formula(value, label):
    """A Formula of either a number or "=...", for a field that takes both."""
    if is_formula(value):
        return Formula(value, label)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise Wrong(f"{label} is a number, or a formula such as \"=heat.Board * 2\" (it starts with =)")
    return Formula(value, label)


def find(tree, label=""):
    """[(where, text)] of every formula in nested *tree*, `where` the keys down to it."""
    if is_formula(tree):
        return [((), tree)]
    items = tree.items() if isinstance(tree, dict) else enumerate(tree) if isinstance(tree, list) else ()
    return [((k, *where), text) for k, v in items for where, text in find(v)]


def put(tree, values):
    """A copy of *tree* with {where: value} set into it."""
    def copy(node, at):
        if at in values:
            return values[at]
        if isinstance(node, dict):
            return {k: copy(v, (*at, k)) for k, v in node.items()}
        if isinstance(node, list):
            return [copy(v, (*at, n)) for n, v in enumerate(node)]
        return node
    return copy(tree, ())
