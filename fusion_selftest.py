#!/usr/bin/env python3
"""Check that the installed add-in actually works — run this after installing it.

    python fusion_selftest.py

The repo's tests cover everything that can be checked without Fusion. They
cannot check the part that matters most: whether the add-in's calls behave as
expected *inside* Fusion. Those depend on the Fusion build's own API surface,
and no amount of source analysis reaches them.

So this drives the real bridge and asserts what the prompts promise:

  * the helpers the agents are told they have are actually injected;
  * poly() closes a profile, and profile_of() explains an empty one;
  * a cylinder reports a real base_footprint_mm2 and a cone reports ~0 —
    the check that distinguishes a mug from the cone this system once built;
  * bbox_fill separates a solid from a shelled vessel;
  * the orthographic renders that make up the review contact sheet get written.

It builds its test bodies in the ACTIVE document and deletes them afterwards,
so run it on a scratch design, not on work you care about.

Exit code is 0 if everything passed.
"""

import argparse
import sys
import time

import llm

PASS, FAIL, INFO = "PASS", "FAIL", "····"
_results: list[tuple[str, str, str]] = []


def record(status, label, detail=""):
    _results.append((status, label, detail))
    colour = {PASS: llm.STYLE_SUCCESS, FAIL: llm.STYLE_FAILURE}.get(status, llm.STYLE_DIM)
    llm.console.print(f"  [{colour}]{status}[/]  {label}"
                      + (f"  [{llm.STYLE_DIM}]{detail}[/]" if detail else ""))
    return status == PASS


def run(script, label):
    """Send *script* through the real bridge. Returns (ok, response)."""
    response = llm.run_script_in_fusion(script)
    if response.get("status") != "success":
        error = (response.get("error") or "").strip().splitlines()
        record(FAIL, label, error[-1][:140] if error else "failed with no error text")
        return False, response
    return True, response


def body_named(state, name):
    for body in state.get("bodies", []):
        if body.get("name") == name:
            return body
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", action="store_true",
                        help="leave the test bodies in the design")
    args = parser.parse_args()

    llm.console.print("\n[bold]ai_CAD Fusion self-test[/]")
    llm.console.print(f"[{llm.STYLE_DIM}]Builds two throwaway bodies in the active "
                      f"design, then removes them.[/]\n")
    try:
        llm.ensure_fusion_ready()
    except llm.PipelineError as exc:
        llm.console.print(f"[{llm.STYLE_FAILURE}]{exc}[/]")
        return 1

    # ── 1. the injected namespace the agents are promised ────────────────
    llm.console.print("[bold]Injected helpers[/]")
    names = sorted(llm.FUSION_SCRIPT_GLOBALS)
    ok, response = run(
        "missing = [n for n in %r if n not in dir()]\n"
        "print('MISSING:' + ','.join(missing))" % (names,),
        "helpers are available to scripts")
    if ok:
        line = next((ln for ln in response.get("stdout", "").splitlines()
                     if ln.startswith("MISSING:")), "MISSING:")
        missing = [n for n in line[len("MISSING:"):].split(",") if n]
        record(PASS if not missing else FAIL,
               "every name in llm.FUSION_SCRIPT_GLOBALS is injected",
               f"missing: {missing}" if missing else ", ".join(names))
        if missing:
            record(INFO, "→ the installed add-in is out of date",
                   "run: python install_action_runner_addin.py")

    # ── 2. poly() closes a profile; profile_of() explains an open one ────
    llm.console.print("\n[bold]Sketch helpers[/]")
    ok, response = run(
        "s = root.sketches.add(root.xZConstructionPlane)\n"
        "s.name = 'SelfTestClosed'\n"
        "poly(s, [(0, 0), (30, 0), (30, 100), (0, 100)])\n"
        "print('PROFILES:%d' % s.profiles.count)",
        "poly() draws a closed loop")
    if ok:
        count = next((ln.split(":")[1] for ln in response.get("stdout", "").splitlines()
                      if ln.startswith("PROFILES:")), "0")
        record(PASS if int(count) > 0 else FAIL,
               "poly() produces a usable profile", f"profiles = {count}")

    response = llm.run_script_in_fusion(
        "s = root.sketches.add(root.xZConstructionPlane)\n"
        "s.name = 'SelfTestOpen'\n"
        "s.sketchCurves.sketchLines.addByTwoPoints(p3d(0, 0), p3d(30, 0))\n"
        "profile_of(s)")
    error = (response.get("error") or "")
    record(PASS if "closed loop" in error else FAIL,
           "profile_of() explains an open loop rather than an index error",
           error.strip().splitlines()[-1][:100] if error else "no error raised")

    # ── 3. the state fields the reviewers rely on ────────────────────────
    llm.console.print("\n[bold]State: can it stand, and is it the right shape?[/]")
    ok, response = run(
        # A cylinder (flat base) and a cone on its apex (no base), same envelope.
        "s1 = root.sketches.add(root.xZConstructionPlane)\n"
        "s1.name = 'SelfTestCylinderProfile'\n"
        "poly(s1, [(0, 0), (30, 0), (30, 100), (0, 100)])\n"
        "rev = root.features.revolveFeatures\n"
        "ri = rev.createInput(profile_of(s1), root.zConstructionAxis,\n"
        "                     adsk.fusion.FeatureOperations.NewBodyFeatureOperation)\n"
        "ri.setAngleExtent(False, val_deg(360))\n"
        "rev.add(ri).bodies.item(0).name = 'SelfTestCylinder'\n"
        "s2 = root.sketches.add(root.xZConstructionPlane)\n"
        "s2.name = 'SelfTestConeProfile'\n"
        "poly(s2, [(0, 0), (30, 100), (0, 100)])\n"
        "ri2 = rev.createInput(profile_of(s2), root.zConstructionAxis,\n"
        "                      adsk.fusion.FeatureOperations.NewBodyFeatureOperation)\n"
        "ri2.setAngleExtent(False, val_deg(360))\n"
        "rev.add(ri2).bodies.item(0).name = 'SelfTestCone'",
        "revolve builds a cylinder and a cone")

    if ok:
        state = response.get("state", {})
        cylinder = body_named(state, "SelfTestCylinder")
        cone = body_named(state, "SelfTestCone")

        if record(PASS if cylinder and cone else FAIL,
                  "both test bodies exist",
                  f"{[b.get('name') for b in state.get('bodies', [])]}"):
            foot_cyl = cylinder.get("base_footprint_mm2")
            foot_cone = cone.get("base_footprint_mm2")

            if foot_cyl is None:
                record(FAIL, "base_footprint_mm2 could not be measured",
                       "planarity detection is not working in this Fusion build; "
                       "reviewers will fall back to the render for stance")
            else:
                # A Ø60 disc is ~2827 mm². Allow slack; only the order matters.
                record(PASS if foot_cyl > 1000 else FAIL,
                       "a cylinder reports a real flat base",
                       f"{foot_cyl} mm² (expect ~2827)")
            if foot_cone is None:
                record(INFO, "cone footprint unmeasurable", "see above")
            else:
                record(PASS if foot_cone < 1.0 else FAIL,
                       "a cone on its apex reports no flat base",
                       f"{foot_cone} mm² (expect ~0)")

            fill_cyl = cylinder.get("bbox_fill")
            fill_cone = cone.get("bbox_fill")
            if fill_cyl is not None and fill_cone is not None:
                record(PASS if 0.6 < fill_cyl < 0.9 else FAIL,
                       "cylinder bbox_fill is cylinder-shaped",
                       f"{fill_cyl} (expect ~0.79)")
                record(PASS if 0.15 < fill_cone < 0.4 else FAIL,
                       "cone bbox_fill is cone-shaped",
                       f"{fill_cone} (expect ~0.26)")
                record(PASS if fill_cone < fill_cyl else FAIL,
                       "the two are distinguishable by fill alone")
            else:
                record(FAIL, "bbox_fill missing from the state",
                       "the installed add-in predates it")

    # ── 4. the renders behind the review contact sheet ───────────────────
    llm.console.print("\n[bold]Review imagery[/]")
    time.sleep(0.5)                       # renders are written just after the response
    record(PASS if llm.RENDER_PATH.exists() else FAIL,
           "the ISO render was written", llm.RENDER_PATH.name)
    for label, path in llm.RENDER_VIEW_PATHS.items():
        record(PASS if path.exists() else FAIL,
               f"the {label} view was written", path.name)
    sheet = llm.build_review_sheet()
    if sheet is not None:
        record(PASS, "the four-view contact sheet assembled", sheet.name)
    else:
        try:
            import PIL  # noqa: F401
        except ImportError:
            record(INFO, "contact sheet skipped — Pillow not installed",
                   "reviewers will use the single ISO render")
        else:
            # Don't guess at the cause: build_review_sheet returns None for
            # missing/stale views AND for any compositing failure, so ask which.
            fresh = llm._fresh_views()
            if not fresh:
                record(FAIL, "the contact sheet did not assemble",
                       "no ortho view is fresh alongside the ISO render — the "
                       "add-in did not write them, or wrote them long before it")
            else:
                record(FAIL, "the contact sheet did not assemble",
                       f"{len(fresh)} fresh view(s) present but compositing "
                       "failed — the render files are likely unreadable")

    # ── cleanup ──────────────────────────────────────────────────────────
    if not args.keep:
        llm.console.print("\n[bold]Cleanup[/]")
        ok, _ = run(
            "for name in ('SelfTestCylinder', 'SelfTestCone'):\n"
            "    b = root.bRepBodies.itemByName(name)\n"
            "    if b: b.deleteMe()\n"
            "for s in list(root.sketches):\n"
            "    if s.name.startswith('SelfTest'): s.deleteMe()",
            "test bodies and sketches removed")
        if ok:
            record(PASS, "test bodies and sketches removed")

    failed = [r for r in _results if r[0] == FAIL]
    llm.console.print(f"\n{'─' * 60}")
    if failed:
        llm.console.print(f"[{llm.STYLE_FAILURE}]{len(failed)} check(s) failed:[/]")
        for _, label, detail in failed:
            llm.console.print(f"  • {label}" + (f" — {detail}" if detail else ""))
        llm.console.print(
            f"\n[{llm.STYLE_DIM}]If the helpers or state fields are missing, the "
            f"installed add-in is stale:\n  python install_action_runner_addin.py\n"
            f"then stop and re-run ai_CAD_action_runner in Fusion.[/]")
        return 1
    llm.console.print(f"[{llm.STYLE_SUCCESS}]All checks passed — the add-in is "
                      f"working as the agents are told it does.[/]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
