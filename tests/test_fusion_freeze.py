"""Fusion is frozen: nothing new gets a Fusion template (MAX-57).

`CAD_BACKEND.md` section 11, step 2. Fusion is being removed as a backend, so
an action added to the catalog from now on exists only as a kernel operation
(`kernel/athena_kernel/ops.py`) and is marked `Action.kernel_only`. Prose in
`CLAUDE.md` does not stop a session extending the catalog by habit; this does.

Three things are held here:

* the set of actions that have a Fusion template or expansion is exactly
  `FROZEN`, so a new id in the catalog without `kernel_only=True` fails by
  name, and so does one that quietly lost its template;
* the invariants of a kernel-only action, driven on a synthetic one because
  the real catalog has none yet and a loop over none would run zero times;
* what `kernel_only` does: Fusion neither lists, fetches nor renders it, and
  the kernel does.

Removing an action from `FROZEN` is deleting it (step 5 of the order), and is
the one edit to this list that is expected.
"""
import os
from dataclasses import replace

from _harness import check, report, section

import backend
import fusion_actions
from fusion_actions import Action, ActionError, Slot

SAVED = os.environ.pop("AI_CAD_BACKEND", None)

#: Every action that has a Fusion template or expansion, as of 2026-10-27.
#: This list does not grow. (`fitted_case` left it when OBJECT_TOOLS.md step 2
#: deleted it: 43 became 42; `sweep_handle` left with step 5: 41; `enclosure`
#: left with step 3: 40; `revolve_profile`, `revolve_curved_profile` and
#: `clear_void` left with step 4: 37.)
FROZEN = frozenset({
    "angled_cut", "assemble_gears", "chamfer_edges", "combine",
    "counterbore", "cut_pocket", "delete_bodies", "emboss_text",
    "extrude_ellipse", "extrude_outline", "extrude_polygon",
    "extrude_rectangle", "face_pocket", "fillet_edges",
    "flute_band", "gear_train", "groove", "hinge", "hole", "joint",
    "joint_limit", "loft", "make_component", "motion_link",
    "pattern_circular", "pattern_rectangular", "perforate_surface",
    "pin_socket", "radial_ribs", "revolve_outline",
    "rod", "shell_body", "slot_cut", "spur_gear",
    "stack_gear", "unfile_component", "user_parameters",
})

# ═════════════════════════════════════════════════════════════════════════════
section("The set of actions with a Fusion template is pinned")

catalog = fusion_actions.ACTIONS
ids = [a.id for a in catalog]
check("the frozen list is the 37 actions that have a Fusion template",
      len(FROZEN) == 37)
check("every catalog id is unique", len(ids) == len(set(ids)))

templated = {a.id for a in catalog if not a.kernel_only}
added = sorted(templated - FROZEN)
check("no action outside the frozen set has a Fusion template", not added,
      f"new Fusion action(s) {added}: mark them kernel_only=True and add them "
      f"to KERNEL_PORTED, a Fusion template is not allowed (CAD_BACKEND.md 11)")
missing = sorted(FROZEN - {a.id for a in catalog})
check("every frozen action is still in the catalog (or was deleted on "
      "purpose, with this list)", not missing, missing)
check("every frozen action still has a template or an expansion",
      all(a.template.strip() or a.expand is not None
          for a in catalog if a.id in FROZEN),
      [a.id for a in catalog if a.id in FROZEN
       and not (a.template.strip() or a.expand is not None)])

kernel_only = [a for a in catalog if a.kernel_only]
check("a kernel-only action has no template and no expansion",
      all(not a.template and a.expand is None for a in kernel_only),
      [a.id for a in kernel_only if a.template or a.expand is not None])
check("a kernel-only action is one the kernel can perform",
      all(a.id in fusion_actions.KERNEL_PORTED for a in kernel_only),
      [a.id for a in kernel_only if a.id not in fusion_actions.KERNEL_PORTED])
check("an action with no template is not hiding by being unmarked",
      all(a.template.strip() or a.expand is not None or a.kernel_only
          for a in catalog))

# ═════════════════════════════════════════════════════════════════════════════
section("What kernel_only does: Fusion refuses it, the kernel runs it")

PROBE = Action(
    id="freeze_probe", purpose="probe", template="", kernel_only=True,
    slots=(Slot("body_name", "name", "the body"),))
probe_args = {"body_name": "Block"}

REAL_PORTED = fusion_actions.KERNEL_PORTED
REAL_ACTIONS = fusion_actions.ACTIONS
fusion_actions.ACTIONS = REAL_ACTIONS + (PROBE,)
fusion_actions._BY_ID["freeze_probe"] = PROBE
fusion_actions.KERNEL_PORTED = REAL_PORTED | {"freeze_probe"}
try:
    check("on Fusion the probe is not in the catalog",
          "freeze_probe" not in fusion_actions.ids()
          and PROBE not in fusion_actions.available())
    check("on Fusion the probe cannot be fetched by id",
          fusion_actions.get("freeze_probe") is None)
    check("on Fusion the real catalog is untouched by the probe",
          set(fusion_actions.ids()) == FROZEN, len(fusion_actions.ids()))
    try:
        fusion_actions.render(PROBE, probe_args)
        refusal = ""
    except ActionError as exc:
        refusal = str(exc)
    check("on Fusion rendering it is refused, in words for the builder",
          "only on Athena's own CAD kernel" in refusal and "frozen" in refusal
          and "freeze_probe" in refusal, refusal)
    try:
        fusion_actions.render(PROBE, {})
        early = ""
    except ActionError as exc:
        early = str(exc)
    check("  and refused before its slots are checked, not as a missing slot",
          "only on Athena's own CAD kernel" in early, early)

    os.environ["AI_CAD_BACKEND"] = "kernel"
    check("on the kernel the probe is in the catalog",
          "freeze_probe" in fusion_actions.ids()
          and fusion_actions.get("freeze_probe") is PROBE)
    check("on the kernel it renders to one call of the operation",
          fusion_actions.render(PROBE, probe_args)
          == "ops.freeze_probe(body_name='Block')")
    os.environ.pop("AI_CAD_BACKEND", None)

    check("a frozen action still renders its Fusion template on Fusion",
          "root." in fusion_actions.render(
              fusion_actions.get("shell_body"),
              {"body_name": "Mug", "wall_mm": 3.5, "open_face": "top"}))
    check("the default backend is still the one these checks ran on",
          backend.name() == "fusion")
    check("an Action is a plain frozen dataclass, kernel_only defaults off",
          replace(PROBE, kernel_only=False).kernel_only is False
          and fusion_actions.get("hole").kernel_only is False)
finally:
    fusion_actions.ACTIONS = REAL_ACTIONS
    fusion_actions._BY_ID.pop("freeze_probe", None)
    fusion_actions.KERNEL_PORTED = REAL_PORTED
    os.environ.pop("AI_CAD_BACKEND", None)
    if SAVED is not None:
        os.environ["AI_CAD_BACKEND"] = SAVED

check("the probe left nothing behind in the catalog",
      "freeze_probe" not in fusion_actions._BY_ID
      and fusion_actions.ACTIONS is REAL_ACTIONS)

raise SystemExit(report(min_checks=19))
