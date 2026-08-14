"""The Fusion API surface, read out of Fusion instead of guessed at.

`check_script` has always been able to reject a script for the mistakes this
repo could enumerate BY HAND — `_FUSION_PROPERTIES` in `llm.py` is 24 names
picked off the back of runs that failed, and its own comment says it is
deliberately small because there was no way to know the rest. There is a way.
Fusion's `adsk` module is introspectable from inside Fusion: every class, every
member, and — the part that matters — whether a member is a `property` or a
function. Autodesk's own Fusion MCP sample does exactly this to answer API
questions for a chat client (`get_api_documentation`); the same read gives this
harness the ground truth its preflight was approximating.

So a single read-only probe answers the whole surface at once, rather than one
member per failed build step. That is the "read-only probe beats an assumption"
pattern the root CLAUDE.md already records for the ortho-view and planarity
questions, applied to the API rather than to one enum member.

## Two checks come out of this, and both are narrow on purpose

* **property-called-as-method.** `e.pointOnEdge(0.5)` answers `TypeError:
  'Point3D' object is not callable`, which names the value the property already
  returned and never the member that returned it. A name is reported only when
  it is a property on at least one adsk class, a method on NONE, and not a
  member of any builtin type — `count` and `index` are Fusion properties AND
  real methods on `str`/`list`, and flagging `'abc'.count('a')` would reject a
  valid script.
* **a member that does not exist on a statically-known adsk class.**
  `adsk.core.VisualStyles.ShadedWithEdgesVisualStyle` is resolvable without
  running anything: the receiver is spelled out in the source. This add-in's
  own log carries 41 failures of that exact name and 58 of `deleteMe`. Only the
  exact `adsk.<namespace>.<Class>.<member>` shape is checked, because that is
  the only one where the receiver's type is certain.

## Everything here degrades to silence

The table is generated from the user's own Fusion by `fusion_api_probe.py` and
is NOT in the repo, because it cannot be produced without Fusion running. With
no table, both checks return nothing and `check_script` behaves exactly as it
did before — the hand-written list stays and is unioned with the generated one
rather than replaced, so the table can only ever add catches, never remove one.
A malformed or truncated table is treated as no table at all.

The staleness risk is real but bounded: a table generated against an older
Fusion than the one running could reject a member that a newer build added.
`PREFLIGHT_OVERRIDE_AFTER` already exists for precisely this — after enough
objections the preflight steps aside and lets Fusion judge — so a wrong entry
here can slow a build down but cannot block it forever. The probe records the
Fusion version it read, and `fusion_selftest.py` reports when that no longer
matches the running one.
"""

from __future__ import annotations

import builtins
import difflib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent

#: Where `fusion_api_probe.py` writes the table. Gitignored: it describes one
#: machine's Fusion install, and a stale copy checked in by one person would
#: silently become everyone else's ground truth.
SURFACE_PATH = ROOT / "fusion_api_surface.json"

#: How many classes a table must carry before `every_name` may be read as
#: THE WHOLE VOCABULARY of this Fusion's API.
#:
#: Every other reader here asks a question scoped to one class, so a partial
#: table just answers fewer questions: `members_of` returns None for a class
#: it does not carry and the caller stays silent. `every_name` asks the
#: opposite question — "does this spelling exist ANYWHERE" — and a partial
#: table answers it wrongly for everything it is missing, which is the
#: confident-rejection-of-correct-scripts failure `parse_probe_output` already
#: refuses a truncated read to avoid.
#:
#: 200 because `adsk.core` alone is 366 classes on Fusion 2704.1.36 and
#: `adsk.fusion` is 987, so any table read off a real Fusion clears this by an
#: order of magnitude, while the hand-built fixtures that exercise the
#: per-class checks hold a handful.
MIN_CLASSES_FOR_VOCABULARY = 200

#: Bumped when the on-disk shape changes. A table from a different schema is
#: ignored rather than half-read — so an existing table from schema 1 degrades
#: to "no table" and asks to be re-probed, rather than being read with the
#: signature and doc fields silently absent.
SCHEMA = 2

#: Marks the probe's first and last line. The count on the terminator is what
#: makes a TRUNCATED read detectable — the surface runs to hundreds of
#: kilobytes of stdout, and a half-table would otherwise look like a Fusion
#: whose API is missing everything after `adsk.fusion.M`, which is exactly the
#: shape that produces confident false rejections.
PROBE_HEADER = "APISURFACE"
PROBE_TERMINATOR = "APISURFACE-END"

#: Sent to Fusion by `fusion_api_probe.py`. A module constant so the test suite
#: can EXECUTE it against a fake `adsk` rather than assert on its text — the
#: lesson `HELPER_PROBE` records in `fusion_selftest.py`, where canned stdout
#: meant the shipped script never ran and a scoping bug in it went unnoticed.
#:
#: Creates nothing and reads no document: attribute introspection only.
#:
#: Member NAMES come from `dir(cls)`, which includes inherited ones, and that
#: is the load-bearing choice: Fusion's classes are SWIG-generated and inherit
#: heavily — `cast` lives on a base — so reading `cls.__dict__` instead would
#: report it missing on every subclass, and the existence check would then
#: reject `adsk.fusion.Design.cast(...)`, which nearly every script in the
#: cheatsheets uses. `tests/test_api_surface.py` fails if this is narrowed.
#:
#: The KIND of each member is read from the first `__mro__` entry that defines
#: it, falling back to `getattr`. Both routes see inherited members, so the
#: fallback is not what makes inheritance work — it is there for anything a
#: SWIG class exposes by a route that is not a plain class dict.
#:
#: `thisown` and `cast` are deliberately KEPT. Autodesk's documentation tool
#: filters both out, which is right for a doc listing and wrong here: scripts
#: genuinely call `.cast`, so a table without it rejects working code.
API_SURFACE_PROBE = '''\
import inspect
import re

def _clean(_text, _cap):
    if not _text:
        return ""
    _one = " ".join(str(_text).split())
    _one = _one.replace("|", "/")
    return _one[:_cap]

def _first_sentence(_doc, _cap=140):
    if not _doc:
        return ""
    _flat = " ".join(str(_doc).split())
    _stop = _flat.find(". ")
    if _stop < 0 and _flat.endswith("."):
        _stop = len(_flat) - 1
    if _stop > 0:
        _flat = _flat[:_stop]
    return _clean(_flat, _cap)

def _signature(_fn):
    try:
        _sig = str(inspect.signature(_fn))
    except Exception:
        return ""
    if _sig.startswith("(self"):
        _sig = _sig.replace("(self, ", "(", 1).replace("(self)", "()", 1)
    _sig = _sig.replace("'", "").replace("::", ".")
    _sig = re.sub(r"adsk\\.core\\.Ptr<([^>]+)>", r"\\1", _sig)
    return _clean(_sig, 200)

_version = ""
try:
    _version = str(app.version)
except Exception:
    _version = ""

print("APISURFACE 2 " + _version)
_classes = 0
_members = 0
_namespaces = sorted(adsk.__dict__)
for _ns_name in _namespaces:
    _ns = adsk.__dict__[_ns_name]
    if _ns_name.startswith("_") or type(_ns).__name__ != "module":
        continue
    for _cls_name in sorted(dir(_ns)):
        if _cls_name.startswith("_"):
            continue
        try:
            _cls = getattr(_ns, _cls_name)
        except Exception:
            continue
        if not isinstance(_cls, type):
            continue
        _qual = _ns_name + "." + _cls_name
        _props = []
        _methods = []
        _consts = []
        _detail = []
        for _mem in sorted(dir(_cls)):
            if _mem.startswith("_"):
                continue
            _val = None
            _found = False
            for _base in _cls.__mro__:
                if _mem in _base.__dict__:
                    _val = _base.__dict__[_mem]
                    _found = True
                    break
            if not _found:
                try:
                    _val = getattr(_cls, _mem)
                except Exception:
                    continue
            if isinstance(_val, property):
                _props.append(_mem)
                _detail.append((_mem, "", _first_sentence(_val.__doc__)))
            elif callable(_val):
                _methods.append(_mem)
                _detail.append((_mem, _signature(_val),
                                _first_sentence(_val.__doc__)))
            else:
                _consts.append(_mem)
        print("C " + _qual + "|" + " ".join(_props) + "|" + " ".join(_methods)
              + "|" + " ".join(_consts) + "|"
              + _first_sentence(_cls.__doc__, 200))
        _classes += 1
        for _mem, _sig, _doc in _detail:
            if not _sig and not _doc:
                continue
            print("M " + _qual + "." + _mem + "|" + _sig + "|" + _doc)
            _members += 1
print("APISURFACE-END " + str(_classes) + " " + str(_members))
'''


def _builtin_members() -> frozenset[str]:
    """Every attribute name reachable on a builtin type, plus the builtins.

    The reason this subtraction exists is `count` and `index`: both are Fusion
    properties and both are real methods on `str`/`list`, so a property check
    that did not subtract them would reject `'abc'.count('a')`. Generalised to
    every builtin type rather than those two names, because the same collision
    can arrive with any Fusion release and a check that rejects valid scripts
    is the one failure `check_script` must not have.
    """
    names: set[str] = set(dir(builtins))
    for kind in (str, bytes, bytearray, list, tuple, dict, set, frozenset,
                 int, float, complex, bool, type, object, range, slice):
        names.update(dir(kind))
    return frozenset(names)


BUILTIN_MEMBERS = _builtin_members()


class Surface:
    """One Fusion install's API surface, as the checks need it."""

    def __init__(self, data: dict):
        self.schema: int = data.get("schema", 0)
        self.fusion_version: str = data.get("fusion_version", "")
        self.class_count: int = data.get("class_count", 0)
        self._property_only: frozenset[str] = frozenset(
            data.get("property_only_members", ()))
        self._classes: dict[str, frozenset[str]] = {
            name: frozenset(members.split())
            for name, members in (data.get("class_members") or {}).items()
        }
        self._class_docs: dict[str, str] = dict(data.get("class_docs") or {})
        self._member_detail: dict[str, str] = dict(
            data.get("member_detail") or {})
        self._every_name: frozenset[str] | None = None
        self._every_member: frozenset[str] | None = None

    @property
    def property_only_members(self) -> frozenset[str]:
        """Names that are a property somewhere and a method nowhere."""
        return self._property_only

    @property
    def every_name(self) -> frozenset[str]:
        """Every identifier this Fusion's API uses anywhere.

        The union of member names, bare class names and namespace names — a
        vocabulary rather than a structure, and that is the point. It supports
        the one claim about an attribute whose receiver the source does NOT
        name: not "this member is wrong on that class", which needs the
        receiver's type, but "no class in this API has a member spelled that
        way at all". `setWallThickness` and `setRemoveFaces` are absent from
        all 5513 names here; `normal` is present, which is why `face.normal`
        stays out of reach and has to be caught by other means.

        EMPTY below `MIN_CLASSES_FOR_VOCABULARY`, because that claim is only
        true of a table describing the whole API. A partial one reports every
        class it is missing as nonexistent, and the caller must read empty as
        "cannot speak" — the same contract `members_of` has when it returns
        None.
        """
        if self.class_count < MIN_CLASSES_FOR_VOCABULARY:
            return frozenset()
        if self._every_name is None:
            names: set[str] = set(self._classes)
            for qualname, members in self._classes.items():
                namespace, _, short = qualname.partition(".")
                names.add(namespace)
                names.add(short)
                names |= members
            self._every_name = frozenset(names)
        return self._every_name

    @property
    def every_member(self) -> frozenset[str]:
        """Member names only — no class or namespace names.

        `every_name` is the right vocabulary for deciding whether a spelling
        exists at all, and the wrong one for SUGGESTING a replacement: an
        attribute is being reached for, so answering `setRemoveFaces` with the
        class `RemoveFeatures` sends the agent somewhere it cannot go.

        Gated on the same floor as `every_name`, since its only caller is the
        hint on a rejection `every_name` decided.
        """
        if self.class_count < MIN_CLASSES_FOR_VOCABULARY:
            return frozenset()
        if self._every_member is None:
            members: set[str] = set()
            for names in self._classes.values():
                members |= names
            self._every_member = frozenset(members)
        return self._every_member

    def members_of(self, qualname: str) -> frozenset[str] | None:
        """Members of `namespace.Class`, or None if the class is unknown.

        None is not "no members" — it means this table cannot speak about that
        class, and the caller must stay silent rather than reject.
        """
        return self._classes.get(qualname)

    def resolve(self, name: str) -> list[str]:
        """Qualnames for a class named *name*, with or without its namespace.

        Fusion's own AttributeError names the class BARE — `VisualStyles has no
        attribute ...` — so the qualname has to be recovered before the members
        can be looked up. A bare name can legitimately exist in more than one
        namespace, so this returns every match and the caller decides; picking
        one silently would answer a question about `adsk.cam` with a class from
        `adsk.fusion`.
        """
        if name in self._classes:
            return [name]
        suffix = "." + name
        return sorted(q for q in self._classes if q.endswith(suffix))

    def doc_of(self, qualname: str) -> str:
        """One sentence on what a class is for, or ""."""
        return self._class_docs.get(qualname, "")

    def member_detail(self, qualname: str, member: str) -> tuple[str, str]:
        """`(signature, doc)` for one member — either may be "".

        The signature is the part with a logged failure behind it:
        `shellFeatures.createInput([body], False)` was sent first-try in BOTH
        logged mug builds, because knowing the member exists says nothing about
        it wanting an `ObjectCollection` rather than a list, and Fusion answers
        with a C++ overload dump that names two prototypes and not the mistake.
        """
        raw = self._member_detail.get(f"{qualname}.{member}", "")
        if not raw:
            return "", ""
        signature, _, doc = raw.partition("|")
        return signature, doc

    def search(self, query: str, limit: int = 6) -> list[tuple[str, str]]:
        """`(qualname, why)` for classes matching *query*, best first.

        Five tiers, in the order an answer is useful: the exact class, a class
        whose name contains the query, a class carrying that exact member, a
        class carrying a member whose name contains it, and finally a class
        whose PURPOSE mentions it.

        The last two are what make this a search rather than a lookup. Without
        the substring tier `createInp` finds nothing; without the description
        tier `hollow` finds nothing, because the class is called
        `ShellFeatures` and no amount of name matching gets there from the word
        the plan actually uses.
        """
        needle = query.strip().lower().removeprefix("adsk.")
        if not needle:
            return []

        exact: list[tuple[str, str]] = []
        partial: list[tuple[str, str]] = []
        member_exact: list[tuple[str, str]] = []
        member_partial: list[tuple[str, str]] = []
        by_doc: list[tuple[str, str]] = []

        for qualname, members in sorted(self._classes.items()):
            short = qualname.split(".")[-1].lower()
            if short == needle or qualname.lower() == needle:
                exact.append((qualname, "class"))
                continue
            if needle in short:
                partial.append((qualname, "class name contains it"))
                continue
            hit = next((m for m in sorted(members) if m.lower() == needle), None)
            if hit:
                member_exact.append((qualname, f"has member `{hit}`"))
                continue
            near = next((m for m in sorted(members) if needle in m.lower()), None)
            if near:
                member_partial.append((qualname, f"has member `{near}`"))
                continue
            if needle in self._class_docs.get(qualname, "").lower():
                by_doc.append((qualname, "described as: "
                               + self._class_docs[qualname]))

        return (exact + partial + member_exact + member_partial
                + by_doc)[:limit]

    def __len__(self) -> int:
        return len(self._classes)


def parse_probe_output(stdout: str) -> dict:
    """Turn the probe's stdout into the on-disk table.

    Raises ValueError when the output is not a complete probe read. Truncation
    is the failure worth catching: stdout arrives through the same JSON
    response file as everything else, and a table cut off partway would look
    like a Fusion missing half its API — producing confident rejections of
    perfectly good scripts, which is worse than having no table at all.
    """
    lines = [line for line in (stdout or "").splitlines() if line.strip()]
    header = next((i for i, line in enumerate(lines)
                   if line.startswith(PROBE_HEADER + " ")), None)
    if header is None:
        raise ValueError("no APISURFACE header in the probe output — the "
                         "script did not run to completion")

    parts = lines[header].split(" ", 2)
    schema = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    if schema != SCHEMA:
        raise ValueError(f"probe reported schema {schema}, this checkout "
                         f"expects {SCHEMA}")
    fusion_version = parts[2].strip() if len(parts) > 2 else ""

    terminator = next((i for i, line in enumerate(lines)
                       if line.startswith(PROBE_TERMINATOR)), None)
    if terminator is None:
        raise ValueError("probe output has no APISURFACE-END line — it was "
                         "truncated, so the table would be missing classes "
                         "and would reject valid scripts")

    classes: dict[str, tuple[list[str], list[str], list[str]]] = {}
    class_docs: dict[str, str] = {}
    member_detail: dict[str, str] = {}
    for line in lines[header + 1:terminator]:
        if line.startswith("C "):
            fields = line[2:].split("|")
            if len(fields) != 5:
                continue
            qualname, props, methods, consts, doc = fields
            qualname = qualname.strip()
            classes[qualname] = (props.split(), methods.split(), consts.split())
            if doc.strip():
                class_docs[qualname] = doc.strip()
        elif line.startswith("M "):
            fields = line[2:].split("|")
            if len(fields) != 3:
                continue
            path, signature, doc = (f.strip() for f in fields)
            if signature or doc:
                member_detail[path] = f"{signature}|{doc}"

    declared = lines[terminator].split()
    counts = [int(part) for part in declared[1:3] if part.isdigit()]
    expected_classes = counts[0] if counts else -1
    expected_members = counts[1] if len(counts) > 1 else -1
    if expected_classes >= 0 and expected_classes != len(classes):
        raise ValueError(f"probe declared {expected_classes} classes but "
                         f"{len(classes)} parsed — the output was truncated "
                         f"or corrupted")
    if expected_members >= 0 and expected_members != len(member_detail):
        raise ValueError(f"probe declared {expected_members} documented "
                         f"members but {len(member_detail)} parsed — the "
                         f"output was truncated or corrupted")
    if not classes:
        raise ValueError("probe returned no classes")

    return build_table(classes, fusion_version, class_docs, member_detail)


def build_table(classes: dict[str, tuple[list[str], list[str], list[str]]],
                fusion_version: str = "",
                class_docs: dict[str, str] | None = None,
                member_detail: dict[str, str] | None = None) -> dict:
    """Derive the on-disk table from the per-class member lists.

    The derivation that matters is `property_only_members`: a name qualifies
    only if it is a property on at least one class, a method on NO class, and
    not a builtin member. Both subtractions are load-bearing — the first
    because a name that is a method anywhere might legitimately be called on
    the object in hand, the second because of the `count`/`index` collision.
    """
    props_anywhere: set[str] = set()
    methods_anywhere: set[str] = set()
    class_members: dict[str, str] = {}

    for qualname, (props, methods, consts) in classes.items():
        props_anywhere.update(props)
        methods_anywhere.update(methods)
        class_members[qualname] = " ".join(
            sorted(set(props) | set(methods) | set(consts)))

    property_only = sorted(props_anywhere - methods_anywhere - BUILTIN_MEMBERS)

    return {
        "schema": SCHEMA,
        "fusion_version": fusion_version,
        "class_count": len(class_members),
        "property_only_members": property_only,
        "class_members": class_members,
        #: What each class is FOR, one sentence. This is what makes a search
        #: by intent possible at all — "hollow" finds nothing by name, because
        #: the class is called ShellFeatures.
        "class_docs": class_docs or {},
        #: `ns.Class.member` -> "signature|first sentence". Signatures are the
        #: half with a logged failure behind them: knowing `createInput` exists
        #: does not say it wants an ObjectCollection rather than a list, and
        #: Fusion answers that mistake with a C++ overload dump.
        "member_detail": member_detail or {},
    }


_CACHE: dict[str, Surface | None] = {}


def load(path: Path | str | None = None) -> Surface | None:
    """The generated surface, or None when there is not a usable one.

    None on every failure path — missing file, unreadable file, wrong schema,
    malformed JSON — because every caller's correct response to "I cannot tell"
    is to say nothing. A table this function refuses to load leaves
    `check_script` exactly as it was before the table existed.
    """
    target = Path(path) if path is not None else SURFACE_PATH
    key = str(target)
    if key in _CACHE:
        return _CACHE[key]

    surface: Surface | None = None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("schema") == SCHEMA:
            candidate = Surface(data)
            # A table with no classes cannot answer anything, and treating it
            # as present would only add a load per call.
            surface = candidate if len(candidate) else None
    except (OSError, ValueError):
        surface = None

    _CACHE[key] = surface
    return surface


def clear_cache() -> None:
    """Forget any loaded surface — for tests, and after a fresh probe."""
    _CACHE.clear()


def property_only_members(path: Path | str | None = None) -> frozenset[str]:
    """Generated property-only names, empty when there is no table."""
    surface = load(path)
    return surface.property_only_members if surface else frozenset()


#: How many members one class contributes to a prompt. Capped because these
#: strings go into the builder's context, and prompt bloat is one of the two
#: measured causes of a run failing to finish (see CLAUDE.md) — an uncapped
#: dump of a large class would trade one problem for the other.
MEMBERS_SHOWN = 40


def _member_list(members, shown: int = MEMBERS_SHOWN) -> str:
    ordered = sorted(members)
    head = ", ".join(ordered[:shown])
    extra = len(ordered) - shown
    return head + (f", +{extra} more" if extra > 0 else "")


def describe_class(qualname: str, path: Path | str | None = None,
                   shown: int = MEMBERS_SHOWN) -> str:
    """`adsk.ns.Class has: a, b, c` — or "" when the table cannot say."""
    surface = load(path)
    if surface is None:
        return ""
    members = surface.members_of(qualname)
    if not members:
        return ""
    doc = surface.doc_of(qualname)
    lead = f"`adsk.{qualname}`" + (f" — {doc}" if doc else "")
    return f"{lead}\n  has: {_member_list(members, shown)}"


def members_note(class_name: str, wanted: str = "",
                 path: Path | str | None = None) -> str:
    """What a class really has, for an error that says it lacks something.

    Fusion's AttributeError is accurate and useless — it repeats the name that
    failed and never offers the one that would work. This is the half that was
    missing, and it costs no agent call: the answer is already on disk by the
    time the error arrives.

    Empty whenever the table cannot speak, so every caller degrades to the
    wording it had before.
    """
    surface = load(path)
    if surface is None:
        return ""
    matches = surface.resolve(class_name)
    if not matches:
        return ""

    parts: list[str] = []
    for qualname in matches[:2]:
        members = surface.members_of(qualname) or frozenset()
        if wanted:
            close = difflib.get_close_matches(wanted, sorted(members), n=1,
                                              cutoff=0.6)
            if close:
                parts.append(
                    f"`adsk.{qualname}` has no `{wanted}` — the closest real "
                    f"member is `{close[0]}`.")
                continue
        parts.append(describe_class(qualname, path))
    return " ".join(p for p in parts if p)


def signature_note(class_name: str, member: str,
                   path: Path | str | None = None) -> str:
    """The real signature of a member, for an error about how it was CALLED.

    The sibling of `members_note`, for the other half of Fusion's unhelpful
    wording. `TypeError: ShellFeatures.createInput() takes from 2 to 3
    positional arguments but 5 were given` says how many the call had and
    never what the member wants, so the agent has to guess a different arity
    — and one logged run guessed four times in a row (`createInput()`,
    `createInput(faces, ShellFeatureTypes.InsideShellType)`,
    `createInput(faces, val_mm(4), val_mm(0), False)`) across the last eleven
    steps of its budget, having already spent FOUR `lookup_api` calls that
    could not answer it: that tool was asked for the class `ShellFeatureInput`
    and returned a bare member list, which names `createInput` nowhere.

    The answer was on disk the whole time. Empty whenever the table cannot
    speak, so the caller degrades to the wording it had before.
    """
    surface = load(path)
    if surface is None:
        return ""
    for qualname in surface.resolve(class_name)[:2]:
        signature, doc = surface.member_detail(qualname, member)
        if signature:
            return (f"`adsk.{qualname}.{member}` takes "
                    f"`{member}{signature}`"
                    + (f" — {doc}." if doc else ".")
                    + " Count the arguments against that, and pass an "
                      "`adsk.core.ObjectCollection` where it asks for one — "
                      "a Python list is a different mistake with a different "
                      "message.")
    return ""


def lookup(query: str, path: Path | str | None = None) -> str:
    """Answer a builder's API question from the generated table.

    Deliberately terse. This is spent from the same step budget as a build
    step, so an answer that runs to a page costs the prompt what the call cost
    the clock; the useful part is almost always the member list of one class.
    """
    query = (query or "").strip()
    if not query:
        return "Empty query — name a class or member, e.g. `ExtrudeFeatures`."

    surface = load(path)
    if surface is None:
        return ("No API surface table on this machine, so this tool cannot "
                "answer. Run `python fusion_api_probe.py` with Fusion open to "
                "generate one. Write the script from the cheatsheet instead — "
                "do not spend another step here.")

    # `adsk.fusion.Design.cast` — the member is the question, not the class.
    # The stem is resolved as well as matched, so a builder that writes
    # `ShellFeatures.createInput` without the namespace still gets an answer;
    # making it spell the namespace would cost a second step to learn it.
    stem, _, tail = query.strip().removeprefix("adsk.").rpartition(".")
    candidates = surface.resolve(stem) if stem else []
    if candidates:
        qualname = candidates[0]
        members = surface.members_of(qualname) or frozenset()
        if tail not in members:
            close = difflib.get_close_matches(tail, sorted(members), n=1,
                                              cutoff=0.6)
            hint = f" The closest real member is `{close[0]}`." if close else ""
            return (f"`adsk.{qualname}.{tail}` DOES NOT EXIST.{hint}\n"
                    + describe_class(qualname, path))
        signature, doc = surface.member_detail(qualname, tail)
        lines = [f"`adsk.{qualname}.{tail}` EXISTS."]
        if signature:
            # The answer the builder came for: what it takes, not that it is
            # there. `createInput(inputEntities: ObjectCollection, ...)` is the
            # whole difference between a working shell and a SWIG overload dump.
            lines.append(f"  {tail}{signature}")
        if doc:
            lines.append(f"  {doc}")
        if not signature and not doc:
            lines.append(describe_class(qualname, path))
        return "\n".join(lines)

    hits = surface.search(query)
    if not hits:
        return (f"Nothing in this Fusion's API matches `{query}`. Check the "
                f"spelling, or search for the class you expect to find it on.")

    lines = []
    for qualname, why in hits:
        if why == "class":
            lines.append(describe_class(qualname, path))
        else:
            lines.append(f"`adsk.{qualname}` — {why}")
    return "\n".join(line for line in lines if line)


def describe(path: Path | str | None = None) -> str:
    """One line about the loaded table, for the self-test and the probe CLI."""
    surface = load(path)
    if surface is None:
        return ("no API surface table — run `python fusion_api_probe.py` with "
                "Fusion open to generate one")
    version = surface.fusion_version or "unknown build"
    return (f"API surface: {len(surface)} classes from Fusion {version}, "
            f"{len(surface.property_only_members)} property-only members")
