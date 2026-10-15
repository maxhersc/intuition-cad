"""fusion_selftest.py — does it actually tell a working add-in from a broken one?

The self-test exists so the user can validate what these tests cannot: the
add-in's behaviour inside Fusion. That only helps if it reports correctly, and
a self-test that passes against a broken add-in is worse than none — so drive
it against a fake bridge in three states and check the verdict each time.

Fusion is replaced at llm.run_script_in_fusion, the same seam the pipeline
mocks.
"""

import re
import importlib
import io
import contextlib
import types

from _harness import check, report, section

import llm

CYLINDER = {"name": "SelfTestCylinder", "volume_cm3": 282.7, "is_solid": True,
            "face_count": 3, "edge_count": 2, "bbox_fill": 0.785,
            "base_footprint_mm2": 2827.4,
            "bounding_box_mm": {"min": [-30, -30, 0], "max": [30, 30, 100]}}
CONE = {"name": "SelfTestCone", "volume_cm3": 94.2, "is_solid": True,
        "face_count": 2, "edge_count": 1, "bbox_fill": 0.262,
        "base_footprint_mm2": 0.0,
        "bounding_box_mm": {"min": [-30, -30, 0], "max": [30, 30, 100]}}


class _FakeFusion:
    """Just enough Fusion to EXECUTE llm.FRESH_DOCUMENT_SCRIPT for real.

    Canned stdout is what hid a real bug in HELPER_PROBE (see its comment in
    fusion_selftest.py): the bridge matched on a substring and returned an
    answer, so the shipped script never ran and a scoping error in it went
    unnoticed. The fresh-document script is the same shape of risk — it decides
    whether to create a document — so this runs it instead of miming it.

    *activates* False models a Fusion where documents.add() does NOT bring the
    new document forward. That would leave every later bridge request landing
    in the old, dirty document while the log claimed a clean sheet, which is
    precisely the confusion the whole feature exists to remove.

    *swig_like* True models a second, independently found failure: on a real
    Fusion build, `app.activeDocument is doc` read False for a document
    `doc.isActive` reported True and `doc.name` matched on — Fusion's SWIG
    bindings hand back a fresh Python wrapper object on every property read,
    so two references to the SAME document compare unequal under `is`. A
    probe written with `is` would report a genuinely working Fusion as
    broken. `_SwigLikeDoc` reproduces exactly that: never `is` any other
    wrapper of the same document, `.name` and `.close()` still correct.

    *same_name* True models a THIRD, independently found failure, discovered
    only once `swig_like` had already forced the comparison over to `.name`:
    on a real Fusion build, two DIFFERENT documents created back to back both
    read back as the literal string "Untitled" — Fusion does not auto-number
    new documents the way file-manager naming does. A `.name` comparison
    between two genuinely different documents then reads as "nothing
    changed" even though activation worked correctly, which is a false
    alarm indistinguishable from a real one without a live Fusion. Both
    quirks are real on the SAME machine, so the regression coverage below
    drives them together — a fix that only survives one is not the fix.
    """

    class Params:
        def __init__(self): self._d = {}
        @property
        def count(self): return len(self._d)
        def add(self, name, value, unit, comment): self._d[name] = value; return name
        def itemByName(self, name): return self._d.get(name)

    class Design:
        def __init__(self):
            self.userParameters = _FakeFusion.Params()
            self.timeline = types.SimpleNamespace(count=0)
            self.rootComponent = types.SimpleNamespace(
                bRepBodies=types.SimpleNamespace(count=0))

    class Doc:
        def __init__(self, app, name):
            self.app, self.name, self.design = app, name, _FakeFusion.Design()
            self.products = types.SimpleNamespace(
                itemByProductType=lambda _t: self.design)
        # Computed by comparing the REAL underlying Doc objects, never the
        # wrapper — this is the fake's OWN internal bookkeeping, standing in
        # for whatever Fusion does inside its C++ layer, where such a
        # comparison is legitimate. Only comparisons crossing back out to
        # Python, between two separately-fetched wrappers, are unreliable.
        @property
        def isActive(self): return self.app.active is self
        def close(self, _save):
            self.app.docs.remove(self)
            self.app.active = self.app.docs[-1]

    class _SwigLikeDoc:
        """A NEW object every time, wrapping the same underlying Doc.

        Deliberately no `__eq__` override either — SWIG's own proxies do not
        define value equality here, so `==` is exactly as unreliable as `is`
        for this class, and neither is given a way to pass by accident.
        """
        def __init__(self, doc): self._doc = doc
        @property
        def name(self): return self._doc.name
        @property
        def isActive(self): return self._doc.isActive
        def close(self, save): self._doc.close(save)
        @property
        def products(self): return self._doc.products

    class Documents:
        def __init__(self, app): self.app = app
        def add(self, kind): return self.app._add(kind)
        @property
        def count(self): return len(self.app.docs)

    def __init__(self, activates=True, swig_like=False, same_name=False):
        self.activates = activates
        self.swig_like = swig_like
        self.same_name = same_name
        self.docs = [_FakeFusion.Doc(self, "UsersOwnDesign")]
        self.active = self.docs[0]
        self.documents = _FakeFusion.Documents(self)

    def _wrap(self, doc):
        return _FakeFusion._SwigLikeDoc(doc) if self.swig_like else doc

    def _add(self, _kind):
        name = "Untitled" if self.same_name else f"Untitled{len(self.docs)}"
        doc = _FakeFusion.Doc(self, name)
        self.docs.append(doc)
        if self.activates:
            self.active = doc
        return self._wrap(doc)

    @property
    def activeDocument(self): return self._wrap(self.active)

    @property
    def activeProduct(self): return self.active.design


class _DeferredActivationDoc:
    """The one document `FRESH_DOCUMENT_SCRIPT`'s OWN retry loop has to deal
    with: not the two-branch PROBE (`_FakeFusion`, above), but the LEFTOVER
    branch's `app.documents.add()` call in isolation.

    *events_needed* is 0 (activates immediately), a positive int (activates
    once that many `adsk.doEvents()` calls have happened), or None (never).
    Found live: the IDENTICAL call, same machine, activated immediately on
    some runs and needed a moment to catch up on others — a bounded retry
    has to survive both, and giving up has to be REPORTED, not swallowed.
    """
    def __init__(self, events_needed):
        self.events_needed = events_needed
        self._seen = 0
        self._active = events_needed == 0

    @property
    def isActive(self): return self._active

    def do_events(self):
        if self.events_needed is None or self._active:
            return
        self._seen += 1
        if self._seen >= self.events_needed:
            self._active = True


def run_fresh_document_script(leftover_count, events_needed, has_do_events=True):
    """Execute llm.FRESH_DOCUMENT_SCRIPT directly — not the whole probe —
    against a document already holding *leftover_count* user parameters, with
    its own `app.documents.add()` deferred per *events_needed*. Returns
    stdout. *has_do_events* False models an older Fusion with no such member,
    which the retry has to degrade past rather than crash on.
    """
    doc = _DeferredActivationDoc(events_needed)
    core_ns = types.SimpleNamespace(
        DocumentTypes=types.SimpleNamespace(FusionDesignDocumentType=0))
    adsk_kwargs = {"core": core_ns}
    if has_do_events:
        adsk_kwargs["doEvents"] = doc.do_events
    adsk = types.SimpleNamespace(**adsk_kwargs)
    app = types.SimpleNamespace(
        documents=types.SimpleNamespace(add=lambda _kind: doc))
    design = types.SimpleNamespace(
        timeline=types.SimpleNamespace(count=0),
        userParameters=types.SimpleNamespace(count=leftover_count),
        rootComponent=types.SimpleNamespace(
            bRepBodies=types.SimpleNamespace(count=0)))
    env = {"adsk": adsk, "app": app, "design": design,
           "root": design.rootComponent}
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        exec(llm.FRESH_DOCUMENT_SCRIPT, env)   # noqa: S102 — the point is to run it
    return buf.getvalue()


def run_fresh_document_probe(script, activates=True, swig_like=False,
                             same_name=False):
    """Execute the self-test's fresh-document probe. Returns its stdout."""
    fake = _FakeFusion(activates=activates, swig_like=swig_like,
                       same_name=same_name)
    adsk = types.SimpleNamespace(
        core=types.SimpleNamespace(
            DocumentTypes=types.SimpleNamespace(FusionDesignDocumentType=0)),
        fusion=types.SimpleNamespace(
            Design=types.SimpleNamespace(cast=lambda product: product)))
    env = {"adsk": adsk, "app": fake, "val_mm": lambda v: v,
           "design": fake.activeProduct,
           "root": fake.activeProduct.rootComponent}
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            exec(script, env)          # noqa: S102 — the point is to run it
    except Exception as exc:
        return buf.getvalue() + f"\nPROBE RAISED: {exc}"
    return buf.getvalue()


class Bridge:
    """Stands in for the add-in. *flavour* picks which one is installed."""

    def __init__(self, flavour):
        self.flavour = flavour
        self.scripts = []

    def __call__(self, script):
        self.scripts.append(script)
        if "MISSING:" in script:
            missing = "" if self.flavour != "stale" else "poly,profile_of"
            return {"status": "success", "stdout": f"MISSING:{missing}",
                    "state": {}, "error": None}
        if "profile_of(s)" in script and "poly" not in script:
            # the deliberately-open sketch: the add-in should explain itself
            msg = ("Sketch 'SelfTestOpen' has 1 curve(s) but 0 profiles: the "
                   "curves do not form a closed loop"
                   if self.flavour != "stale"
                   else "RuntimeError: 3 : Bad index parameter")
            return {"status": "failure", "stdout": "", "state": {}, "error": msg}
        if "MOVED_IS_ACTIVE" in script:
            # Executed, not mimed — see _FakeFusion. A script that raises comes
            # back as a FAILURE with the exception text, the way the real
            # add-in reports one; returning success would let the self-test
            # read a half-finished run as a completed one.
            out = run_fresh_document_probe(
                script, activates=self.flavour != "no_activate")
            raised = next((ln for ln in out.splitlines()
                           if ln.startswith("PROBE RAISED:")), None)
            if raised:
                return {"status": "failure", "stdout": out, "state": {},
                        "error": "Traceback (most recent call last):\n"
                                 '  File "<fusion_script>", line 1\n'
                                 + raised[len("PROBE RAISED: "):]}
            return {"status": "success", "stdout": out,
                    "state": {}, "error": None}
        if "PROFILES:" in script:
            return {"status": "success", "stdout": "PROFILES:1",
                    "state": {}, "error": None}
        if "LOOP %s profiles" in script:
            # The loop-helper group. The helpers run INSIDE the scratch
            # document and print their own lines, so the fake echoes what a
            # working Fusion would — one LOOP line per helper, and the
            # multi-profile sketch refusing to be guessed at.
            #
            # `split` is the flavour that reports success while building the
            # wrong thing: every helper "runs", and the arc comes out as its
            # own chord. A straight edge closes just as cleanly and reads
            # identically on every count — only the AREA tells them apart,
            # which is why the self-test asserts one.
            area = 1500.0 if self.flavour == "split" else 1995.0
            if self.flavour == "looseends":
                # A helper that drew its curves and left a GAP: the curve
                # count is right, the area is right for what closed, and
                # there is no profile at all. And profile_of picking one of
                # several rather than refusing — the two failures a body
                # count and a curve count both read as healthy.
                # RoundLoop is the OTHER defect and is deliberately healthy
                # on every count but one: it closes into a single profile with
                # no loose ends, from FOUR curves rather than eight — a
                # rounding that came up short and left some corners square,
                # which is exactly what extrude_rectangle's addFillet loop can
                # do. Only the curve count can see it, and scoring it healthy
                # on closure is what makes that assertion the one being
                # tested rather than the previous line's failure bleeding in.
                out = ("LOOP ArcLoop profiles=0 curves=4 open=2 area=0.0\n"
                       "LOOP RoundLoop profiles=1 curves=4 open=0 area=4457.5\n"
                       "LOOP MirrorLoop profiles=0 curves=6 open=2 area=0.0\n"
                       "MULTI picked one anyway\n"
                       "MULTI indexed ok: True\n"
                       "SCRATCH CLOSED\n")
                return {"status": "success", "stdout": out, "error": None,
                        "state": {}}
            out = (f"LOOP ArcLoop profiles=1 curves=4 open=0 area={area:.1f}\n"
                   "LOOP RoundLoop profiles=1 curves=8 open=0 area=4457.5\n"
                   "LOOP MirrorLoop profiles=1 curves=6 open=0 area=2611.0\n"
                   "MULTI refused: Sketch 'TwoRegions' closed into 2 profiles\n"
                   "MULTI indexed ok: True\n"
                   "SCRATCH CLOSED\n")
            return {"status": "success", "stdout": out, "error": None,
                    "state": {}}
        if "spin(" in script:
            # The self-test measures inside the script and prints MEASURED lines,
            # because the bodies live in a scratch document that is closed before
            # the response is written.
            foot_cyl, foot_cone = 2827.4, 0.0
            zmin = 0.00
            if self.flavour == "no_planarity":
                foot_cyl = foot_cone = -1        # unmeasurable, NOT zero
            if self.flavour == "inverted":
                zmin = -100.0                    # half-profile built upside down
                foot_cone = 2827.4               # the rim reads as a healthy base
            out = (f"MEASURED Cylinder zmin={zmin:.2f} zmax={zmin + 100:.2f} "
                   f"fill=0.785 foot={foot_cyl}\n"
                   f"MEASURED Cone zmin={zmin:.2f} zmax={zmin + 100:.2f} "
                   f"fill=0.262 foot={foot_cone}\n"
                   "SCRATCH CLOSED active=Untitled\n")
            return {"status": "success", "stdout": out, "error": None, "state": {}}
        if "RADII:" in script:
            # A healthy bridge reads a known R3 fillet back as 3.0. A stale one
            # predates `fillet_radii_mm` entirely and reads nothing, which is
            # the case that must be reported rather than passed — D7 silently
            # falls back to being judged by eye.
            radii = "" if self.flavour == "stale" else "3.0,3.0"
            # A healthy build's BRep satisfies Euler-Poincare, so a block reads
            # 0 and the same block bored through reads 1. "odd" is what the
            # helper returns when the counts do not add up, which is the case
            # that must be reported rather than silently trusted.
            solid, holed = ("odd", "odd") if self.flavour == "stale" else ("0", "1")
            return {"status": "success",
                    "stdout": f"GENUS_SOLID:{solid}\nGENUS_HOLED:{holed}\n"
                              f"RADII:{radii}",
                    "state": {}, "error": None}
        if "ACTION OK " in script:
            # A catalog group. The real add-in runs each template and the
            # template itself prints the line, so the fake echoes back what a
            # working Fusion would — one result per action, in order, and the
            # scratch document closed afterwards.
            #
            # `broken` fails ONE action rather than the script, which is the
            # case that actually needs covering: the group must carry on and
            # name the action that raised instead of losing the whole run to
            # it. A flavour that failed the script outright would exercise the
            # `not ok` branch and nothing else.
            ids = re.findall(r"print\('ACTION OK ([a-z0-9_]+)'\)", script)
            lines = []
            for i, action_id in enumerate(ids):
                if self.flavour == "broken" and i == 1:
                    lines.append(f"ACTION FAIL {action_id} "
                                 f"RuntimeError: 3 : Bad index parameter")
                else:
                    lines.append(f"ACTION OK {action_id}")
            # THE SHELL BUG, reproduced as the add-in would have reported it:
            # every action succeeds and the body count is wrong. That is the
            # whole point — the defect cleared every bar this file set for
            # thirteen consecutive calls, because "nothing raised" was the bar.
            #
            # Emitted ONLY when the script actually asks for it, which is what
            # makes "the count is never printed" a detectable mutation: a fake
            # that manufactured the line would report a healthy count for a
            # selftest that had stopped measuring anything.
            # The exact line, not `bRepBodies.count` — several TEMPLATES print
            # that themselves, so a loose marker is true even for a script that
            # has stopped asking, and the mutation goes undetected.
            # A HINGE-DIRECTION script is not a catalog GROUP. It builds one
            # side and then DRIVES the joint, so what it reports is a physical
            # direction rather than a body count, and CATALOG_GROUPS has no
            # entry to look it up by.
            #
            # `reversed` is the defect this check exists for and the reason it
            # had to drive something: a hinge whose lid swings into its own
            # box. Every count stays healthy — the parts are the right shapes
            # in the right places — so nothing but the driven direction can
            # see it, which is exactly how it shipped.
            # A GEAR-TRAIN DRIVE is not a catalog group either: it builds the
            # train and then turns it. `gearslip` is a link carrying the wrong
            # ratio, and `gearblind` is the measurement that cannot see a
            # collision — zero overlap even with a link reversed, which is
            # what a copy that ignored the occurrence transform would read.
            if "GEAR_RATIO_ERR" in script:
                lines.append("GEAR_RATIO_ERR %.6f"
                             % (13.5 if self.flavour == "gearslip" else 0.0))
                lines.append("GEAR_OVERLAP 0.0000")
                # `gearfloat` is the reported defect: the frame ungrounded and
                # the first-filed gear pinned, so the whole base moves.
                lines.append("GEAR_FRAME_GROUNDED %d"
                             % (0 if self.flavour == "gearfloat" else 1))
                lines.append("GEAR_PINNED %d"
                             % (1 if self.flavour == "gearfloat" else 0))
                lines.append("GEAR_MIN_GAP %.4f"
                             % (0.0 if self.flavour == "gearwelded" else 0.35))
                lines.append("GEAR_FLIPPED_OVERLAP %.4f"
                             % (0.0 if self.flavour == "gearblind" else 100.58))
                lines.append("SCRATCH CLOSED active=UsersOwnDesign")
                return {"status": "success", "stdout": "\n".join(lines),
                        "state": {}, "error": None}
            if "OPENS_POSITIVE" in script:
                import fusion_actions as _fa
                _edge = next((e for e in _fa.HINGE_EDGES
                              if "edge = '%s'" % e in script), None)
                _opens = _fa.hinge_opens_positive(_edge)
                if self.flavour == "reversed":
                    _opens = not _opens
                lines.append("MOVER LidUnit:1")
                # `unmeasured` is the probe failing rather than the hinge being
                # wrong — a bounding box that read back as zero, which is what
                # the FIRST read after creating the joint actually does on this
                # Fusion. Scoring that as a direction is how this check once
                # reported two good sides as reversed.
                if self.flavour == "unmeasured":
                    lines.append("TOPS 0.00 49.66 rest 0.00")
                    lines.append("HINGE_UNMEASURED a bounding box read back "
                                 "as zero or absent")
                else:
                    lines.append(
                        "TOPS %.2f %.2f rest 47.71"
                        % ((92.37, 49.66) if _opens else (49.66, 92.37)))
                    lines.append("OPENS_POSITIVE " + str(bool(_opens)))
                lines.append("SCRATCH CLOSED active=UsersOwnDesign")
                return {"status": "success", "stdout": "\n".join(lines),
                        "state": {}, "error": None}
            if "print('BODIES '" in script and self.flavour != "nocount":
                group = _group_for(script, ids)
                wanted = group[1]
                lines.append(
                    f"BODIES {wanted + 1 if self.flavour == 'split' else wanted}")
            # The assembly counts, on the same terms as BODIES above: emitted
            # only when the script actually asks, so "the selftest stopped
            # measuring the assembly" stays a detectable mutation rather than
            # being papered over by a fake that manufactures the lines.
            #
            # `unassembled` is the assembly's own version of `split`: every
            # action reports success and the parts were never made. That is
            # what `make_component` looks like when the move silently does
            # nothing — the bodies stay loose in the root, the components are
            # empty or absent, and the joint has nothing to hold.
            if "print('COMPONENTS '" in script and self.flavour != "nocount":
                group = _group_for(script, ids)
                asm = group[3] if len(group) > 3 else {}
                for marker, key in (("COMPONENTS", "components"),
                                    ("COMPBODIES", "component_bodies"),
                                    ("JOINTS", "joints"),
                                    ("LINKS", "motion_links")):
                    want = asm.get(key, 0)
                    lines.append(
                        f"{marker} {0 if self.flavour == 'unassembled' else want}")
            lines.append("SCRATCH CLOSED active=UsersOwnDesign")
            return {"status": "success", "stdout": "\n".join(lines),
                    "state": {}, "error": None}
        return {"status": "success", "stdout": "", "state": {"bodies": []},
                "error": None}


def _group_for(script, ids):
    """The catalog group this script builds. Matched on the action ids, and —
    when two groups share them, as the single-step `gear_train` groups do — on
    the script the self-test would render for that group, so the double-gear
    train is not answered with the three-gear train's counts."""
    same = [g for g in _groups() if [a for a, _ in g[2]] == ids]
    if len(same) > 1:
        import fusion_selftest
        for g in same:
            if fusion_selftest.catalog_script(g[2]) in script:
                return g
    return same[0]


def _groups():
    """The catalog groups, imported lazily so the fake can read their counts."""
    import fusion_selftest
    return fusion_selftest.CATALOG_GROUPS


def _write_stub_render(path):
    """A stand-in render that is a REAL image when Pillow is around.

    Writing arbitrary bytes made this suite pass without Pillow and fail with
    it: the self-test could not composite an unreadable file, and reported it
    as a genuine failure — correctly. The fixture was the problem, so it now
    produces something Pillow can actually open.
    """
    try:
        from PIL import Image
    except ImportError:
        path.write_bytes(b"stub")       # no compositing will be attempted
        return
    Image.new("RGB", (64, 36), (80, 90, 110)).save(path, "PNG")


def run_selftest(flavour):
    """Run the self-test against a fake add-in; return (exit_code, output)."""
    bridge = Bridge(flavour)
    selftest = importlib.import_module("fusion_selftest")
    importlib.reload(selftest)

    original_run, original_ready = llm.run_script_in_fusion, llm.ensure_fusion_ready
    original_views = {p: p.exists() for p in
                      [llm.RENDER_PATH, *llm.RENDER_VIEW_PATHS.values()]}
    llm.run_script_in_fusion = bridge
    llm.ensure_fusion_ready = lambda: None
    selftest.llm = llm
    # Never hit the network from the suite: supply a key and substitute the
    # model lister. The "dead_model" flavour drops the vision model to prove a
    # retired model is reported rather than surfacing later as an opaque
    # mid-run failure; "no_key" proves the missing-key path.
    import os as _os
    live = {llm.MODEL, llm.CODE_MODEL, llm.VISION_MODEL, "other/model"}
    if flavour == "dead_model":
        live.discard(llm.VISION_MODEL)
    key_before = _os.environ.get("NVIDIA_API_KEY")
    if flavour == "no_key":
        _os.environ.pop("NVIDIA_API_KEY", None)
        _os.environ.pop("NVIDIA_API_TOKEN", None)
    else:
        _os.environ["NVIDIA_API_KEY"] = "nvapi-test-key-not-real"
    _orig_provider = selftest.check_provider
    selftest.check_provider = lambda lister=None: _orig_provider(lambda k: live)
    # Booby-trap the real network path: if anything reaches it, the suite fails
    # loudly rather than quietly spending the user's API quota on a unit test.
    def _no_network(_key):
        raise AssertionError("the suite must never call list_models()")
    selftest.list_models = _no_network
    # And never read the DEVELOPER'S OWN generated API surface. Everything
    # else machine-dependent here is faked — the bridge, the provider, the
    # renders, the key — and this one was not, so the outcome depended on
    # whether the person running the suite had ever run `fusion_api_probe.py`.
    # With a table present, `fusion_selftest` asks the bridge for
    # `app.version` to check the table still fits; the fake bridge does not
    # answer that, the section records FAIL, and `main()` returns 1 — so the
    # whole module failed on exactly the machines that had probed their
    # Fusion, and passed on a fresh checkout. Point it at a path that does not
    # exist so the documented no-table branch runs, which is the state a fresh
    # checkout is in and the one every other check here assumes.
    import fusion_api_surface as _surface
    surface_before = _surface.SURFACE_PATH
    _surface.SURFACE_PATH = surface_before.with_name("no_such_surface.json")
    _surface.clear_cache()
    made = []
    try:
        for path, existed in original_views.items():
            if not existed:
                _write_stub_render(path)
                made.append(path)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = selftest.main()
        return code, buf.getvalue()
    finally:
        _surface.SURFACE_PATH = surface_before
        _surface.clear_cache()
        llm.run_script_in_fusion, llm.ensure_fusion_ready = original_run, original_ready
        for path in made:
            path.unlink(missing_ok=True)
        llm.REVIEW_SHEET_PATH.unlink(missing_ok=True)
        if key_before is None:
            _os.environ.pop("NVIDIA_API_KEY", None)
        else:
            _os.environ["NVIDIA_API_KEY"] = key_before


import sys  # noqa: E402
sys.argv = ["fusion_selftest.py"]

section("a correctly installed add-in")
code, out = run_selftest("healthy")
check("reports success", code == 0, f"exit {code}")
check("confirms the helpers are injected", "is injected" in out)
check("confirms poly() closes a profile", "usable profile" in out)
check("confirms the cylinder has a real base", "real flat base" in out)
check("confirms the cone has none", "no flat base" in out)
check("distinguishes the two by fill alone", "distinguishable by fill" in out)
# The two claims that CANNOT be settled from the repo — the Euler arithmetic
# against Fusion's actual BRep, and the fillet radius readback. Asserted by
# name so a probe that silently stops running shows up here rather than in a
# quiet "no FAIL lines" pass.
check("confirms an empty document is left alone", "left alone" in out)
check("confirms a dirty document is moved out of", "moved out of" in out)
check("  ...to a document that is ACTIVE", "the ACTIVE one" in out)
check("  ...and confirms the old one was not emptied", "still holds everything" in out)
check("proves a plain block has no hole through it", "no hole through it" in out)
check("  ...and that boring one through reads as genus 1",
      "bored through, has one" in out)
check("reads a known R3 fillet back", "reads back as R3" in out)
check("no FAIL lines", "FAIL" not in out, out if "FAIL" in out else "")

section("a stale add-in — the failure the user is most likely to hit")
code, out = run_selftest("stale")
check("reports failure", code == 1, f"exit {code}")
check("names the missing helpers", "poly" in out and "profile_of" in out)
# SAYS "RUNNING", AND LEADS WITH STOP/RUN. Both a stale FILE and a stale
# LOADED MODULE produce a missing helper and nothing can tell them apart from
# here, but the reload is the likelier of the two and the reinstall alone does
# not fix it — measured twice now, most recently on 2026-09-03 with all three
# installed copies byte-identical to the checkout (sha verified) and Fusion
# still holding a module without the loop helpers in it. Reinstalling would
# have rewritten correct files and changed nothing; run from a worktree it
# would also have repointed Fusion at that worktree.
check("says it is the RUNNING add-in that is behind", "RUNNING" in out)
check("  ...and leads with the reload, not the reinstall",
      out.index("Stop") < out.index("install_action_runner_addin.py"),
      f"Stop at {out.find('Stop')}, reinstall at "
      f"{out.find('install_action_runner_addin.py')}")
check("gives the exact fix", "install_action_runner_addin.py" in out)
check("catches the opaque index error coming back",
      "index error" in out or "Bad index" in out)

section("planarity detection not working in this Fusion build")
code, out = run_selftest("no_planarity")
check("reports failure rather than passing quietly", code == 1, f"exit {code}")
check("says it could not be measured", "could not be measured" in out)
check("explains the consequence for reviewers",
      "fall back to the render" in out)
check("does NOT claim the cylinder has no base",
      "a cylinder reports a real flat base" not in out.replace(
          "base_footprint_mm2 could not be measured", ""))

section("a retired model is caught before it looks like a broken pipeline")
# NVIDIA retires models outright; this project lost three coder models that way.
# Unchecked, it surfaces mid-run as an opaque error and sends you debugging the
# pipeline instead of the config.
code, out = run_selftest("dead_model")
check("a missing model fails the self-test", code == 1, f"exit {code}")
check("  ...naming the model", llm.VISION_MODEL in out)
check("  ...saying it may be retired",
      "may be retired" in " ".join(out.split()))
check("  ...and where to find a replacement", "build.nvidia.com" in out)
check("  ...while the models that DO exist still pass", "is available" in out)

check("no key configured is reported plainly, not as a model failure",
      "an NVIDIA API key is configured" in run_selftest("no_key")[1])
_, nk = run_selftest("no_key")
check("  ...and it says where to set it", ".env.example" in nk)
check("  ...and skips the model check rather than erroring",
      "skipping the model check" in nk)

section("the probe scripts are valid where the mock cannot see them")
# The mocked bridge matches on a substring and returns canned stdout, so it never
# EXECUTES the probe scripts — and that hid a real bug: dir() was called inside a
# list comprehension, which has its own scope in Python 3, so the helper check
# reported every name missing including adsk and root. It told the user a fresh
# add-in was stale. Executing the scripts here closes that blind spot.
import fusion_selftest as _st  # noqa: E402

probe = _st.HELPER_PROBE
check("the probe captures `present` before the comprehension",
      probe.index("present = set(") < probe.index("for n in"))
check("  ...and does not call dir() inside it",
      "in dir()]" not in probe and "dir()]" not in probe)

# Execute it for real against a namespace that HAS every helper: it must report
# none missing. The old dir()-in-comprehension form printed them all.
NAMES = sorted(llm.FUSION_SCRIPT_GLOBALS)
for label, ns_names, expect in (
        ("every helper present", NAMES, ""),
        ("two helpers absent", [n for n in NAMES if n not in ("poly", "profile_of")],
         "poly,profile_of"),
):
    ns = {n: object() for n in ns_names}
    captured = []
    ns["print"] = captured.append
    exec(probe % (NAMES,), ns)
    line = next((c for c in captured if c.startswith("MISSING:")), "")
    check(f"  {label} -> {expect!r}", line == f"MISSING:{expect}", f"got {line!r}")

section("a half-profile built the wrong way up")
# The bug that evaded every static check and every deterministic state signal:
# a positive-Y half-profile on xZ builds the part hanging below the origin with
# its rim at the bottom, and base_footprint_mm2 then measures the RIM as a
# healthy base — so fill, footprint and envelope all read fine. Only the z range
# gives it away, which is why the self-test asserts it.
code, out = run_selftest("inverted")
check("an inverted build is reported as a failure", code == 1, f"exit {code}")
check("  ...naming the origin plane as the test", "origin plane" in out)
check("  ...showing the negative z range", "-100" in out)
check("  ...and explaining what it means",
      "upside down" in out and "mirrored" in out)
check("  ...while the footprint still looks healthy, which is the trap",
      "real flat base" in out)

section("a Fusion where documents.add() does not activate the new document")
# The failure that would be worst here is a silent one: the run reports a
# clean sheet, and every later bridge request re-casts from app.activeProduct
# and lands back in the dirty document. The probe has to catch that, not the
# absence of an exception.
code, out = run_selftest("no_activate")
check("the self-test fails rather than reporting a clean sheet", code == 1,
      f"exit {code}")
check("  ...naming the wrong document as the consequence, not just an error",
      "WRONG DOCUMENT" in out)

section("the shipped script is executed, not mimed")
# The lesson HELPER_PROBE records: a bridge that matches on a substring and
# returns canned stdout never runs the logic, and that blind spot hid a real
# scoping bug. So this asserts the fake Fusion really drove llm's own constant.
import fusion_selftest as _st  # noqa: E402
probe = _st.FRESH_DOCUMENT_PROBE.format(
    script=_st._indent(llm.FRESH_DOCUMENT_SCRIPT, "    "))
healthy = run_fresh_document_probe(probe)
check("the probe runs to completion against a healthy Fusion",
      "PROBE RAISED" not in healthy, healthy.replace("\n", " | ")[:150])
check("  ...leaving no scratch document behind",
      "SCRATCH CLOSED active=UsersOwnDesign" in healthy)
check("  ...having moved only when there was something to move",
      healthy.count("ALREADY EMPTY") == 1
      and healthy.count("MOVED TO A NEW DOCUMENT") == 1)
# A Fusion whose documents.add() does not bring the new document forward is
# the silent version of this bug: the run would report a clean sheet and then
# build straight back into the dirty document. The probe must stop there.
broken = run_fresh_document_probe(probe, activates=False)
check("a Fusion that does not activate the new document is caught",
      "WRONG DOCUMENT" in broken, broken.replace("\n", " | ")[:150])
check("  ...and the scratch document is still closed on the way out",
      "SCRATCH CLOSED active=UsersOwnDesign" in broken)

section("the action catalog is actually executed, and reported per action")
# `fusion_actions`' docstring has always claimed this file "can EXECUTE each one
# against real Fusion" — and until now fusion_selftest.py did not import
# fusion_actions at all. Thirteen templates shipped having only ever been
# syntax-checked, which is the standard `sweep_handle` met while carrying two
# real geometry defects. So: does the self-test now run them, and does it report
# per action rather than losing a group to its first failure?
import fusion_actions as _fa  # noqa: E402
import fusion_selftest as _cat  # noqa: E402

# Indexed rather than unpacked: a group may carry a FOURTH element, the
# assembly expectation, and every reader here cares only about its steps.
_cat_ids = {a for _g in _cat.CATALOG_GROUPS for a, _ in _g[2]}

# THE FIXTURE MUST NOT ITSELF CARRY THE DEFECT. Every group here is executed
# against real Fusion and judged on its body count, and a body count cannot
# see a join that fused nothing — so a fixture attaching a handle at ONE
# radius on a body that tapers passes while building a mug with the handle
# floating beside it. That is precisely what this fixture used to do: a
# Ø85-rim / Ø72-foot revolve with `attach_dia_mm` 80 for both ends, which is
# 3.2 mm inside the wall at the top and 3.2 mm outside it at the bottom.
_sweeps = [args for _g in _cat.CATALOG_GROUPS
           for action, args in _g[2] if action == "sweep_handle"]
check("the swept-handle fixture states a diameter for EACH attachment height",
      bool(_sweeps)
      and all(a.get("attach_dia_bottom_mm") not in (None, a["attach_dia_mm"])
              for a in _sweeps),
      f"{_sweeps} — one radius cannot land in two different walls")
# And the body it lands on has to be the body those diameters describe, or the
# fixture is only self-consistent. r(z) = foot/2 + (rim - foot)/2 x z / height.
_vessel = next((_g[2] for _g in _cat.CATALOG_GROUPS
                if any(a == "sweep_handle" for a, _ in _g[2])), [])
_rev = next((args for a, args in _vessel if a == "revolve_profile"), None)
_swp = next((args for a, args in _vessel if a == "sweep_handle"), None)


def _wall_r(z):
    lo, hi = _rev["foot_dia_mm"] / 2.0, _rev["rim_dia_mm"] / 2.0
    return lo + (hi - lo) * z / _rev["height_mm"]


check("  ...and each one is the body's OWN diameter at that height",
      _rev is not None and _swp is not None
      and abs(_swp["attach_dia_mm"] / 2 - _wall_r(_swp["top_z_mm"])) < 0.1
      and abs(_swp["attach_dia_bottom_mm"] / 2
              - _wall_r(_swp["bottom_z_mm"])) < 0.1,
      f"wall is at r={_wall_r(_swp['bottom_z_mm']):.2f} and "
      f"r={_wall_r(_swp['top_z_mm']):.2f}" if _rev and _swp else "no fixture")

check("every catalog action has a fixture in the self-test",
      _cat_ids == set(_fa.ids()),
      f"never executed: {sorted(set(_fa.ids()) - _cat_ids)}")

# The generated scripts must be valid Python and survive the SAME preflight a
# real build's script does — otherwise the bridge rejects them before Fusion
# ever sees them, and the whole section reports failures that are the fixture's.
for _group in _cat.CATALOG_GROUPS:
    _label, _steps = _group[0], _group[2]
    _script = _cat.catalog_script(_steps)
    check(f"the {_label[:26]!r} group survives check_script",
          llm.check_script(_script) is None,
          (llm.check_script(_script) or "")[:160])
    check("  ...and rebinds design/root to the scratch document",
          "design = adsk.fusion.Design.cast(app.activeProduct)" in _script
          and "root = design.rootComponent" in _script,
          "the injected globals point at the USER's document — a template "
          "using them would build into the design being protected")
    check("  ...and closes that document in a finally",
          "finally:" in _script and "nd.close(False)" in _script)

healthy_out = run_selftest("healthy")[1]
for _action in sorted(_cat_ids):
    check(f"healthy: {_action} is reported as built",
          f"{_action} built" in healthy_out,
          "an action the report never mentions is silently unverified — and "
          "rich EATS a bracketed id, which is how that happened once already")

# The case that matters: ONE action raises and the rest of the group carries on
# being reported. A group that lost every later action to its first failure
# would hide twelve templates behind one.
broken_out = run_selftest("broken")[1]
check("broken: the failing action is NAMED",
      "raised in Fusion" in broken_out,
      broken_out[-400:] if "raised in Fusion" not in broken_out else "")
check("  ...with Fusion's own message, so it is actionable",
      "Bad index parameter" in broken_out)
check("  ...and the actions after it are still reported",
      broken_out.count(" built") >= len(_cat_ids) - len(_cat.CATALOG_GROUPS),
      "a group must not lose its remaining actions to one failure")

# ── the OUTCOME, not just "nothing raised" ──────────────────────────────────
# The bar this file set until now is exactly the bar the shell bug cleared:
# valid Python, no exception, a printed result line. `shell_body` met it
# thirteen times in 20260813_233134 while splitting the mug into two discs.
# A body count is certain rather than estimated — a join leaves one, a 2x1
# pattern leaves two — so it can be asserted without trusting a measurement.
check("each group declares the body count it must leave",
      all(isinstance(_g[1], int) and _g[1] >= 0 for _g in _cat.CATALOG_GROUPS),
      str([(g[0][:18], g[1]) for g in _cat.CATALOG_GROUPS]))
# The floor here used to be `>= 1`, and an assembly group is what made that
# wrong rather than merely strict: `make_component` moves bodies OUT of the
# root, so a FINISHED assembly correctly leaves zero loose ones. Keeping the
# old floor would have made the one group that exercises the assembly actions
# unexpressible — a fixture forced to state a count it must not have.
check("  ...and a group may legitimately declare ZERO loose bodies",
      any(_g[1] == 0 for _g in _cat.CATALOG_GROUPS),
      "an assembly files every body into a part; nothing is left in the root")
check("  ...and the vessel's is ONE, which is what the shell bug broke",
      next(g[1] for g in _cat.CATALOG_GROUPS if "vessel" in g[0]) == 1)
check("healthy: the count is reported as correct",
      "left 1 body" in healthy_out and "left 2 bodies" in healthy_out,
      healthy_out[-400:])

# The case the whole addition exists for: every action reports success and the
# geometry is still wrong.
split_out = run_selftest("split")[1]
check("split: a group that leaves an extra body FAILS",
      "expected 1" in split_out, split_out[-500:])
check("  ...even though every action reported success",
      "raised in Fusion" not in split_out,
      "if an action had raised, the old check would already have caught it")
check("  ...and the report says the actions lied rather than blaming one",
      "WRONG THING quietly" in split_out, split_out[-400:])

# A count that never arrives must be reported, not read as agreement. Silence
# reading as a pass is how a measurement stops measuring without anyone
# noticing — the failure `design_checks`' D0 rule exists for.
nocount_out = run_selftest("nocount")[1]
check("a group that reports no body count at all FAILS",
      "left no body count" in nocount_out, nocount_out[-400:])
check("  ...rather than passing on the silence",
      "left 1 body" not in nocount_out, nocount_out[-400:])

# ── the hinge opens the way the sign says, DRIVEN ──────────────────────────
# `hinge_opens_positive` and the `hinge` template print the same expression,
# and `test_actions` asserts the two agree — which they do whatever the
# expression says, because it is one rule written twice. A hinge that opened
# backwards therefore passed every check this project had until a person
# watched a lid swing into its own box (2026-09-18). The only thing that can
# see it is turning the joint and measuring where the lid went.
hinge_out = run_selftest("healthy")[1]
check("the selftest DRIVES a hinge on every side",
      all(f"{e}: opens at" in hinge_out for e in _fa.HINGE_EDGES),
      hinge_out[-400:])
check("  ...and reports the direction it measured, not one it computed",
      "lid top at +45/-45" in hinge_out, hinge_out[-400:])

# THE MUTATION THIS EXISTS FOR. Every count stays healthy — the parts are the
# right shapes in the right places — so a reversed hinge is invisible to the
# body, component and joint counts that every other group rests on.
reversed_out = run_selftest("reversed")[1]
check("reversed: a hinge driven the WRONG way FAILS",
      "swings into the box" in reversed_out, reversed_out[-600:])
# Every side, because the sign is stated per side: a fix that corrected one
# and left the other three would otherwise pass. Counted as "each edge is
# named AND the reversal is reported", rather than by totting up the phrase —
# it appears both on the record line and again in the failure summary, so a
# raw count is 2 per side and says nothing about coverage.
check("  ...on every side, since the sign is per-side",
      all(f"{e}: opens at" in reversed_out for e in _fa.HINGE_EDGES)
      and reversed_out.count("swings into the box") >= len(_fa.HINGE_EDGES),
      f"named {[e for e in _fa.HINGE_EDGES if f'{e}: opens at' in reversed_out]}")
check("  ...even though every action reported success",
      "ACTION FAIL" not in reversed_out,
      "the assembly builds perfectly; only the direction is wrong")

# A PROBE THAT COULD NOT READ THE LID BACK SAYS SO. The first bounding-box
# read after the joint is created returns 0.0 on this Fusion, and scoring that
# as a height reported two perfectly good sides as reversed — a measurement
# that could not be taken being read as a verdict, which is the D0 rule broken
# by the check written to enforce it.
unmeasured_out = run_selftest("unmeasured")[1]
check("a hinge that could not be measured FAILS as a probe failure",
      "could not be measured" in unmeasured_out, unmeasured_out[-400:])
check("  ...and does NOT claim the hinge is reversed",
      "swings into the box" not in unmeasured_out,
      "an unreadable box is not evidence about the direction")

# ── a gear train is DRIVEN, and its collision check is seen to fire ─────────
healthy_out = run_selftest("healthy")[1]
check("the gear train is built and driven",
      "driving the first gear turns the second" in healthy_out
      and "teeth never touch" in healthy_out, healthy_out[-400:])
slip_out = run_selftest("gearslip")[1]
check("gearslip: a link carrying the wrong ratio FAILS",
      "driving the first gear turns" in slip_out and "FAIL  composed: driving" in slip_out, slip_out[-400:])
welded_out = run_selftest("gearwelded")[1]
check("gearwelded: a gear touching its frame FAILS",
      "FAIL  composed: every gear runs clear" in welded_out, welded_out[-400:])
check("  ...and a clear one passes",
      "PASS  gear_train: every gear runs clear" in run_selftest("healthy")[1])
check("a healthy train reports its frame grounded and no gear pinned",
      "PASS  composed: the frame is grounded" in healthy_out
      and "PASS  gears filed first, frame ungrounded: the frame is grounded"
      in healthy_out, healthy_out[-600:])
float_out = run_selftest("gearfloat")[1]
check("gearfloat: an ungrounded frame with a pinned gear FAILS",
      "FAIL  composed: the frame is grounded" in float_out, float_out[-600:])
blind_out = run_selftest("gearblind")[1]
check("gearblind: an overlap check that never sees a collision FAILS",
      "overlap measurement is blind" in blind_out, blind_out[-400:])
check("  ...even though every overlap it DID measure read zero",
      "the teeth never touch" in blind_out and "FAIL  composed: the teeth" not in blind_out,
      "the zero is only evidence once the check is seen to say collide")

# ── the ASSEMBLY outcome, which a body count cannot see ─────────────────────
# Zero root bodies is what a finished assembly looks like AND what a group that
# built nothing at all looks like, so the root count alone cannot tell them
# apart. Three more counts do: the parts, the geometry inside them, and the
# joints. `unassembled` is the case that matters — every action reports
# success and no part was ever made, which is `make_component` moving nothing
# while printing a result line, the shell bug's exact shape one level up.
_asm = next((g for g in _cat.CATALOG_GROUPS if len(g) > 3), None)
check("a group can declare what ASSEMBLY it must leave",
      _asm is not None,
      "no group exercises components and joints, so make_component and joint "
      "are executed with nothing asserted about what they produced")
check("  ...and it asks for real parts, geometry inside them, and a joint",
      bool(_asm) and _asm[3].get("components", 0) >= 2
      and _asm[3].get("joints", 0) >= 1
      and _asm[3].get("component_bodies", 0) >= 2,
      str(_asm[3]) if _asm else "")
check("  ...while its ROOT body count is zero, every body having been filed",
      bool(_asm) and _asm[1] == 0, str(_asm[1]) if _asm else "")
check("healthy: the assembly counts are reported as correct",
      "has 2 parts in the assembly" in healthy_out
      and "has 1 stated relationships between parts" in healthy_out,
      healthy_out[-500:])

unassembled_out = run_selftest("unassembled")[1]
check("unassembled: parts that were never made FAIL",
      "has 0 parts in the assembly" in unassembled_out
      and "expected 2" in unassembled_out, unassembled_out[-600:])
check("  ...and so does a joint that never landed",
      "has 0 stated relationships between parts" in unassembled_out,
      unassembled_out[-600:])
check("  ...and geometry that never arrived inside a part",
      "has 0 geometry that ended up inside those parts" in unassembled_out,
      unassembled_out[-600:])
check("  ...even though every action reported success",
      "raised in Fusion" not in unassembled_out,
      "if an action had raised, the per-action check would already catch it")
# The direction that makes the whole thing worth having: a group that says
# nothing about components is asserting there are NONE, so an action that
# quietly created one is caught in a group that never mentions assemblies.
# Asserted on the REPORT rather than on the fixture, because a harness that
# only checked declared keys would pass every one of these silently.
_vessel_group = next(g for g in _cat.CATALOG_GROUPS if "vessel" in g[0])
# Counted by how many groups actually declare an assembly (len(g) == 4)
# rather than assumed to be exactly one — a second assembly group (the
# slider joint case) must not silently change what this asserts.
_no_asm_groups = sum(1 for g in _cat.CATALOG_GROUPS if len(g) == 3)
check("a group that declares no assembly still has it asserted as zero",
      len(_vessel_group) == 3
      and healthy_out.count("has 0 parts in the assembly") >= _no_asm_groups,
      f"{healthy_out.count('has 0 parts in the assembly')} groups reported "
      f"zero parts, of {_no_asm_groups} that build no assembly "
      f"— an undeclared count that is never checked is not a check")


section("document identity is compared by isActive, because `is` and `.name` both failed live")
# Found live against a real Fusion build, in two rounds, not by reasoning.
#
# Round 1: `is`. `doc.isActive` read True and `doc.name` matched
# `app.activeDocument.name`, while `app.activeDocument is doc` stayed False
# before AND after an explicit `doc.activate()`. Fusion's SWIG bindings hand
# back a fresh Python wrapper on every property read, so two references to
# the SAME document compare unequal under `is`.
#
# Round 2: `.name`, which looked like the fix for round 1 and was ALSO wrong.
# Once a real run exercised BOTH branches of the probe (not just a bare
# documents.add() in isolation), the SECOND branch reported no movement even
# though the move demonstrably worked — `dirty.name` and the newly active
# document's name were BOTH the literal string "Untitled". Fusion does not
# auto-number new documents the way file-manager naming does, so a name
# comparison between two GENUINELY DIFFERENT documents reads as "nothing
# changed". Neither round's failure was reachable from a fake that always
# hands out unique names and stable object identity — both had to be added
# to `_FakeFusion` deliberately, after the fact, to reproduce them.
_probe_text = _st.FRESH_DOCUMENT_PROBE.format(
    script=_st._indent(llm.FRESH_DOCUMENT_SCRIPT, "    "))

both_quirks = run_fresh_document_probe(_probe_text, swig_like=True, same_name=True)
check("the probe passes against a Fusion with BOTH quirks at once",
      "WRONG DOCUMENT" not in both_quirks and "PROBE RAISED" not in both_quirks,
      both_quirks.replace("\n", " | ")[:200])
check("  ...and still reports the move correctly",
      "MOVED_IS_ACTIVE True" in both_quirks,
      both_quirks.replace("\n", " | "))
check("  ...and the leftover parameter is still confirmed intact",
      "LEFT_INTACT True" in both_quirks)
check("  ...and both scratch documents are still closed on the way out",
      "SCRATCH CLOSED active=UsersOwnDesign" in both_quirks,
      both_quirks.replace("\n", " | ")[-150:])

# The regressions this guards: the TWO comparisons the fix replaced, each
# proven to fail against the exact fake that reproduces the quirk it missed
# — not asserted in prose, which is exactly how the second one shipped
# looking correct the first time.
# str.replace() is already global, so one call rewrites BOTH occurrences —
# `if not dirty.isActive:` in branch 1 and `moved = not dirty.isActive` in
# branch 2 both contain the substring "not dirty.isActive".
_is_probe = _probe_text.replace("not dirty.isActive", "app.activeDocument is not dirty")
is_style = run_fresh_document_probe(_is_probe, swig_like=True, same_name=True)
check("an `is`-based probe DOES fail against a Fusion whose wrappers are never `is` equal",
      "PROBE RAISED" in is_style and "WRONG DOCUMENT" in is_style,
      "if this does not fail, swig_like proves nothing about the fix")

_name_probe = _probe_text.replace("not dirty.isActive",
                                  "app.activeDocument.name != dirty.name")
name_style = run_fresh_document_probe(_name_probe, same_name=True)
check("a `.name`-based probe DOES miss the move when two documents share a name",
      "MOVED_IS_ACTIVE False" in name_style,
      "if this still reads True, same_name proves nothing about the fix — "
      + name_style.replace("\n", " | "))

section("a Part-intent design is switched to Hybrid, and the switch is read back")
# Fusion 2705 opens its STARTUP document with Part intent, which refuses a second
# component; 20260915_164001 built into it (it was empty, so no fresh document was
# made) and make_component failed "Part Design documents can only contain one
# component". HYBRID, never Assembly: measured live, an Assembly design refuses to
# hold bodies in a component, and every body-maker here builds a body and files it.
# EXECUTED, the lesson HELPER_PROBE records: canned stdout never runs the script.

_PART, _ASSEMBLY, _HYBRID = 0, 1, 2


class _IntentDesign:
    def __init__(self, intent, sticks=True, raises=None):
        self._intent, self._sticks, self._raises = intent, sticks, raises

    @property
    def designIntent(self):
        return self._intent

    @designIntent.setter
    def designIntent(self, value):
        if self._raises:
            raise RuntimeError(self._raises)
        if self._sticks:
            self._intent = value


def run_intent_script(design, with_api=True, script=None):
    fusion_ns = types.SimpleNamespace(
        Design=types.SimpleNamespace(cast=lambda p: p))
    if with_api:
        fusion_ns.DesignIntentTypes = types.SimpleNamespace(
            PartDesignIntentType=_PART, AssemblyDesignIntentType=_ASSEMBLY,
            HybridDesignIntentType=_HYBRID)
    env = {"adsk": types.SimpleNamespace(fusion=fusion_ns),
           "app": types.SimpleNamespace(activeProduct=design)}
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        exec(script or llm.HYBRID_INTENT_SCRIPT, env)   # noqa: S102
    return buf.getvalue()


_d = _IntentDesign(_PART)
_out = run_intent_script(_d)
check("a Part design is switched to Hybrid",
      _d.designIntent == _HYBRID and "DESIGN INTENT: Part -> Hybrid" in _out, _out)
_d = _IntentDesign(_HYBRID)
check("  ...a Hybrid design is left alone, and says nothing",
      _d.designIntent == _HYBRID and _out.strip() == "" if (_out := run_intent_script(_d)) is not None else False, _out)
_d = _IntentDesign(_ASSEMBLY)
check("  ...an Assembly design is left alone too — the user chose it",
      run_intent_script(_d).strip() == "" and _d.designIntent == _ASSEMBLY)
check("  ...it never picks Assembly, which refuses bodies in a component",
      _IntentDesign(_PART).designIntent != _ASSEMBLY
      and "AssemblyDesignIntentType" not in llm.HYBRID_INTENT_SCRIPT.split(
          "_des.designIntent = ")[1].split("\n")[0])
_d = _IntentDesign(_PART, sticks=False)
_out = run_intent_script(_d)
check("a switch that did not take is REPORTED, not assumed",
      "DESIGN INTENT STILL PART" in _out and "Part -> Hybrid" not in _out, _out)
_d = _IntentDesign(_PART, raises="3 : not supported")
_out = run_intent_script(_d)
check("a switch Fusion refuses is reported and does not raise out of the script",
      "DESIGN INTENT NOT CHANGED" in _out and "not supported" in _out, _out)
check("an older Fusion with no design intent API is silent, not a crash",
      run_intent_script(_IntentDesign(_PART), with_api=False).strip() == "")
check("FRESH_DOCUMENT_SCRIPT carries the switch too, exactly once",
      llm.FRESH_DOCUMENT_SCRIPT.count("A PART DESIGN CANNOT HOLD") == 1
      and llm.FRESH_DOCUMENT_SCRIPT.endswith(llm.HYBRID_INTENT_SCRIPT))


section("FRESH_DOCUMENT_SCRIPT retries a slow activation, and reports honestly when it never lands")
# `documents.add()` is not always synchronous — found live, against a real
# Fusion build: the IDENTICAL call activated immediately on some runs and not
# on others, seconds apart, same machine. Two bugs would both look identical
# from the caller's side (silently building into the old document) if this
# were not verified: reporting success too early, and looping forever if
# activation truly never comes. Both are pinned here.
check("no leftovers — takes neither branch, exactly as before",
      "ALREADY EMPTY" in run_fresh_document_script(0, 0))
check("activates immediately — the ordinary case is unaffected",
      "MOVED TO A NEW DOCUMENT" in run_fresh_document_script(1, 0))

mid_retry = run_fresh_document_script(1, 5)
check("activates partway through the retry — the retry catches it",
      "MOVED TO A NEW DOCUMENT" in mid_retry, mid_retry)
check("  ...and does not ALSO claim it failed",
      "COULD NOT ACTIVATE" not in mid_retry, mid_retry)

check("activates on the boundary (the 20th call) — still inside the bound",
      "MOVED TO A NEW DOCUMENT" in run_fresh_document_script(1, 20))

past_bound = run_fresh_document_script(1, 21)
check("needs a 21st call — one past the bound — reported, not swallowed",
      "COULD NOT ACTIVATE THE NEW DOCUMENT" in past_bound, past_bound)
check("  ...and does NOT ALSO claim the move succeeded",
      "MOVED TO A NEW DOCUMENT" not in past_bound, past_bound)

never = run_fresh_document_script(1, None)
check("never activates at all — reported the same way as the bound case",
      "COULD NOT ACTIVATE THE NEW DOCUMENT" in never, never)

no_events_member = run_fresh_document_script(1, None, has_do_events=False)
check("no adsk.doEvents on this Fusion — degrades to the same honest report, "
      "not a crash",
      "COULD NOT ACTIVATE THE NEW DOCUMENT" in no_events_member,
      no_events_member)


# ═══════════════════════════════════════════════════════════════════════════
section("the loop helpers, and the failure a body count cannot see")

# arc_poly, round_poly and mirror_poly are plane geometry and are proved
# against a fake in test_addin_helpers. What only a live Fusion can settle is
# whether the curves they draw CLOSE into the one profile they promise, and
# that is what this group asks.
_loops_out = run_selftest("healthy")[1]
for _name in ("ArcLoop", "RoundLoop", "MirrorLoop"):
    check(f"healthy: {_name} closes into exactly one profile",
          f"{_name} closes into exactly one profile" in _loops_out
          and "FAIL" not in _loops_out.split(_name)[1][:60],
          _loops_out[-500:])
check("healthy: profile_of refuses to guess among several profiles",
      "refuses to guess among several profiles" in _loops_out)
check("  ...and still picks a deliberate one by index",
      "picks a deliberate one by index" in _loops_out)

# THE AREA IS THE ASSERTION A COUNT CANNOT MAKE. An arc that came out as its
# own CHORD closes just as cleanly, from the same number of curves, with the
# same profile count and no loose ends — every count reads healthy and only
# the area tells the two apart. That is the shell bug's shape arriving through
# a sketch, and this is what catches it.
_split_out = run_selftest("split")[1]
check("split: an arc that came out STRAIGHT is caught",
      "really bows out of its chord" in _split_out
      and "FAIL" in _split_out.split("really bows")[0][-200:],
      _split_out[-600:])
check("  ...naming both the area it got and the one an arc gives",
      "1500" in _split_out and "1995.0" in _split_out, _split_out[-400:])
check("  ...while every COUNT in the same group still reads healthy",
      "ArcLoop closes into exactly one profile" in _split_out,
      "the point of this case is that the counts cannot see it")


# A helper that drew its curves and left a GAP is the failure these three exist
# to make impossible, and it reads healthy on every count that is not the
# profile: the curve count is right and nothing raised.
_gap_out = run_selftest("looseends")[1]
check("looseends: a loop that did not close is caught",
      "FAIL" in _gap_out and "closes into exactly one profile" in _gap_out
      and "FAIL" in _gap_out.split("ArcLoop closes")[0][-160:],
      _gap_out[-600:])
check("  ...and so is profile_of picking one of several instead of refusing",
      "FAIL" in _gap_out.split("refuses to guess")[0][-160:], _gap_out[-600:])
check("  ...while ArcLoop's own curve count still reads healthy",
      "from 4 curves" in _gap_out,
      "the point of the gap case is that a curve count cannot see it")
# A DIFFERENT DEFECT, and it needs its own assertion: a rounding that came up
# short leaves some corners square, which is what extrude_rectangle's addFillet
# loop can do. The loop closes, the profile is fine, and only the number of
# curves says the shape is not the one asked for.
check("looseends: a rounding that came up short is caught by its curve count",
      "FAIL" in _gap_out.split("from 8 curves")[0][-160:], _gap_out[-700:])


section("the coverage report answers without Fusion, or it answers nobody")

# Every claim in CLAUDE.md about which actions have run against real Fusion is
# written by hand, and a hand-written list of what the catalog holds has gone
# stale twice already. `--coverage` is the half the code can answer on its own.
# It must be reachable WITHOUT a bridge: the person deciding whether it is
# worth opening Fusion is exactly the person who cannot run the rest yet.
_cov = _st.coverage_report()
check("every catalog action is covered by some group",
      "NOT COVERED" not in _cov,
      "\n".join(ln for ln in _cov.splitlines() if "NOT COVERED" in ln))
check("  ...and it says so with the real counts",
      f"{len(_fa.ids())} of {len(_fa.ids())} catalog"
      in _cov, _cov.splitlines()[-5:])
check("  ...naming every group's own expectation",
      all(g[0] in _cov for g in _st.CATALOG_GROUPS))
check("  ...and every action id, so a gap is visible rather than implied",
      all(a in _cov for a in _fa.ids()))
# The distinction the whole report rests on. Coverage is not verification, and
# a reader who takes "29 of 29 covered" for "29 of 29 verified" has been told
# the opposite of what this project's record says.
check("  ...while refusing to be read as verification",
      "Coverage is not verification" in _cov and "history, not code" in _cov)


section("the declared body counts agree with what the actions actually do")

# `fusion_selftest.py` asserts a body count per group, and those numbers are
# the whole reason the self-test means anything — CLAUDE.md's argument for them
# is that a count is CERTAIN where a volume would be a guess. But they are
# hand-written, and until Fusion is open nothing checks them: a group that
# declares the wrong number either fails on correct code or passes on broken
# code, and both cost the person who finally runs it.
#
# A count is also DERIVABLE, because what each action does to the number of
# loose bodies in the root follows from the feature operation it performs. So
# this is `test_knowledge_consistency`'s idiom one file over — a second,
# independent statement of the same fact, where a disagreement says one of the
# two is wrong WITHOUT saying which. Today they agree on all sixteen groups.
#
# Every action is classified explicitly and the classification is asserted
# COMPLETE, because the dangerous direction is an unclassified one: it would
# contribute 0, and a new body-maker modelled as neutral could make a wrong
# declaration agree. A new action has to be a decision here.
_MAKES_A_BODY = {"revolve_profile", "revolve_curved_profile",
                 "extrude_rectangle", "extrude_polygon", "extrude_ellipse",
                 "extrude_outline", "revolve_outline", "loft",
                 # its knuckles FUSE to the two parts and its bore cuts them,
                 # so the one body it adds is the pin
                 "hinge", "spur_gear",
                 # a macro whose cuts and edge breaks all act on the one body
                 # its first piece makes
                 "fitted_case"}
#: A boolean consumes its tool whichever operation it performs.
_CONSUMES_ONE = {"combine"}
_PATTERNS = {"pattern_rectangular", "pattern_circular"}
_FILES = {"make_component"}
_UNFILES = {"unfile_component"}
#: A body only when its `operation` says `new`; a join or a cut evolves the
#: body it names in place.
_BY_OPERATION = {"rod"}
#: The only action that REMOVES bodies, and it removes exactly the ones named
#: — never "however many it finds", which is the whole reason it exists.
_DELETES = {"delete_bodies"}
#: Everything else evolves a body in place — every cut, every finish, the swept
#: handle (which joins into its target) and the three that state rather than
#: build: `joint`, `joint_limit` and `user_parameters`.
#: The gear macros: `gear_train` builds its bodies and — unless told
#: `assemble no` — files them all; `assemble_gears` files what a train or the
#: plan's own gear steps left loose.
_GEAR_MACROS = {"gear_train", "assemble_gears"}
_NEUTRAL = (set(_fa.ids()) - _MAKES_A_BODY - _CONSUMES_ONE - _PATTERNS
            - _FILES - _UNFILES - _BY_OPERATION - _DELETES - _GEAR_MACROS)

check("every catalog action is classified by the model",
      (_MAKES_A_BODY | _CONSUMES_ONE | _PATTERNS | _FILES | _UNFILES
       | _BY_OPERATION | _DELETES | _GEAR_MACROS | _NEUTRAL)
      == set(_fa.ids()),
      "an unclassified action counts as neutral, which would let a wrong "
      "declared count agree with the model")
check("  ...and the model names no action the catalog lacks",
      not (_MAKES_A_BODY | _CONSUMES_ONE | _PATTERNS | _FILES
           | _UNFILES | _BY_OPERATION | _DELETES | _GEAR_MACROS)
      - set(_fa.ids()),
      str(sorted((_MAKES_A_BODY | _CONSUMES_ONE | _PATTERNS | _FILES
                  | _UNFILES | _BY_OPERATION | _DELETES)
                 - set(_fa.ids()))))


def _loose_bodies(steps) -> int:
    """Bodies left in the ROOT after these steps, from the operations alone."""
    total, filed = 0, {}
    for action_id, args in steps:
        if action_id in _MAKES_A_BODY:
            total += 1
        elif action_id == "enclosure":
            # A macro whose temporaries (the lip ring and its void) are
            # consumed inside it: what is left is the base and the lid.
            total += 2
        elif action_id in _BY_OPERATION:
            total += args.get("operation") == "new"
        elif action_id in _CONSUMES_ONE:
            total -= 1
        elif action_id in _PATTERNS:
            total += (int(args.get("count_x", 1)) * int(args.get("count_y", 1))
                      if action_id == "pattern_rectangular"
                      else int(args.get("count", 1))) - 1
        elif action_id in _FILES:
            moved = [b for b in str(args.get("body_names", "")).split(",")
                     if b.strip()]
            filed[str(args.get("component_name") or "")] = len(moved)
            total -= len(moved)
        elif action_id in _UNFILES:
            total += filed.get(str(args.get("component_name") or ""), 0)
        elif action_id in _DELETES:
            raw = args.get("body_names", "")
            named = (raw if isinstance(raw, list)
                     else [b for b in str(raw).split(",") if b.strip()])
            total -= len(named)
        elif action_id == "gear_train" and args.get("assemble") == "no":
            n = len([t for t in str(args.get("teeth", "")).split(",")
                     if t.strip()])
            total += n + (0 if args.get("frame_body") else 1)
        elif action_id == "assemble_gears":
            total -= (len(_names(args.get("gears"))) + 1
                      + len(_names(args.get("fixed_bodies"))))
    return total


def _names(raw):
    return (list(raw) if isinstance(raw, list)
            else [b for b in str(raw or "").split(",") if b.strip()])


check("the model would SEE a wrong declaration",
      _loose_bodies([("extrude_rectangle", {}), ("combine", {})]) == 0,
      "a body made and a body consumed is zero, not one")

def _assembly(steps) -> dict:
    """Components, joints and filed bodies these steps imply.

    The same derivation one level up. Every group that declares no assembly is
    asserting it makes NONE — an absent key defaults to 0 in the self-test
    itself — so this checks the fifteen silent groups as well as the one that
    speaks, which is where a stray `make_component` would hide.
    """
    components = joints = bodies = links = 0
    filed: dict[str, int] = {}
    for action_id, args in steps:
        if action_id == "make_component":
            moved = len([b for b in str(args.get("body_names", "")).split(",")
                         if b.strip()])
            filed[str(args.get("component_name") or "")] = moved
            components += 1
            bodies += moved
        elif action_id == "unfile_component":
            # The part is DELETED once its bodies are back, so it stops being
            # a component — which is why the group that files and unfiles
            # declares no assembly at all rather than one with zero bodies.
            components -= 1
            bodies -= filed.get(str(args.get("component_name") or ""), 0)
        elif action_id == "joint":
            joints += 1
        elif action_id == "motion_link":
            links += 1
        elif action_id == "assemble_gears":
            # The frame (with its fixed bodies) and every gear become parts,
            # each gear jointed; a CHAIN is assumed for the links, which is
            # what every group that uses it builds — the macro itself links
            # whichever pairs it finds meshing.
            n = len(_names(args.get("gears")))
            components += n + 1
            bodies += n + 1 + len(_names(args.get("fixed_bodies")))
            joints += n
            links += n - 1
        elif action_id == "gear_train" and args.get("assemble") != "no":
            # The macro files every gear AND its plate, joints each gear and
            # links each meshing pair.
            n = len([t for t in str(args.get("teeth", "")).split(",")
                     if t.strip()])
            components += n + 1
            bodies += n + 1
            joints += n
            links += n - 1
    return {"components": components, "joints": joints,
            "component_bodies": bodies, "motion_links": links}


check("the assembly model would SEE a stray part",
      _assembly([("make_component", {"component_name": "P",
                                     "body_names": "A, B"})])
      == {"components": 1, "joints": 0, "component_bodies": 2,
          "motion_links": 0})

_disagree = []
for _group in _st.CATALOG_GROUPS:
    _label, _declared, _steps = _group[0], _group[1], _group[2]
    _modelled = _loose_bodies(_steps)
    if _modelled != _declared:
        _disagree.append(f"{_label[:40]}: declares {_declared}, "
                         f"the actions imply {_modelled}")
    _asm_model = _assembly(_steps)
    _asm_said = {k: (_group[3] if len(_group) > 3 else {}).get(k, 0)
                 for k in _asm_model}
    if _asm_model != _asm_said:
        _disagree.append(f"{_label[:40]}: declares assembly {_asm_said}, "
                         f"the actions imply {_asm_model}")
check(f"all {len(_st.CATALOG_GROUPS)} groups declare what their actions imply",
      not _disagree,
      "; ".join(_disagree) + " — one of the two is wrong, and running "
      "fusion_selftest.py with Fusion open is what says which")


raise SystemExit(report(min_checks=205))
