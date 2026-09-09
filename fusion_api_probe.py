#!/usr/bin/env python3
"""Read the Fusion API surface out of Fusion and write it next to this file.

    python fusion_api_probe.py            # with Fusion open and the add-in running
    python fusion_api_probe.py --dry-run  # print what would be written

`check_script` rejects a script before it costs a Fusion round-trip, and until
now it could only reject the mistakes this repo had written down by hand. This
generates the rest: every class in `adsk`, every member on it, and whether that
member is a property or a function — read from the Fusion that is running, so
it describes YOUR build rather than a guess about it.

Two checks light up once the table exists (see `fusion_api_surface`): a Fusion
property called as though it were a method, and a member that does not exist on
a statically-known `adsk` class. Both stay silent without it, so this is
optional — running it makes the preflight stricter, never different.

Re-run it after updating Fusion. The table records the build it was read from,
and `fusion_selftest.py` reports when that no longer matches.

The probe is READ-ONLY: it inspects attributes and creates no geometry, no
document and no parameter. It is safe to run against an open design.
"""

import argparse
import json
import sys

import fusion_api_surface
import llm


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true",
                        help="probe and summarise, but do not write the table")
    parser.add_argument("--out", default=None,
                        help="write somewhere other than fusion_api_surface.json")
    args = parser.parse_args()

    target = args.out or fusion_api_surface.SURFACE_PATH
    print("Reading the Fusion API surface — this needs Fusion open with the "
          "Athena Action Runner add-in running.")

    # Checked up front so a missing add-in says so immediately, rather than
    # after the full response timeout — the same courtesy fusion_selftest.py
    # extends, and the failure it exists for is by far the likeliest one here.
    try:
        llm.ensure_fusion_ready()
        response = llm.run_script_in_fusion(fusion_api_surface.API_SURFACE_PROBE)
    except llm.PipelineError as exc:
        print(f"\nFAIL  could not reach Fusion: {exc}")
        return 1

    if response.get("status") != "success":
        error = (response.get("error") or "").strip()
        print(f"\nFAIL  the probe did not run:\n{error or 'no error reported'}")
        # A NameError for an injected helper means the RUNNING add-in is older
        # than this checkout, which is the single easiest thing to forget and
        # looks nothing like itself from the error alone.
        helper = llm.missing_injected_helper(error)
        if helper:
            print(llm.stale_addin_note(helper))
        return 1

    try:
        table = fusion_api_surface.parse_probe_output(response.get("stdout", ""))
    except ValueError as exc:
        print(f"\nFAIL  the probe output could not be read: {exc}")
        return 1

    version = table["fusion_version"] or "unknown build"
    print(f"\nFusion {version}")
    print(f"  {table['class_count']} classes")
    print(f"  {len(table['property_only_members'])} property-only members "
          f"(a property somewhere, a method nowhere, not a builtin)")

    # The hand-written list is what the preflight had before this existed;
    # showing the delta is the honest measure of what the probe bought.
    generated = set(table["property_only_members"])
    gained = generated - llm._FUSION_PROPERTIES
    missing = llm._FUSION_PROPERTIES - generated
    print(f"  {len(gained)} beyond the hand-written list")
    if missing:
        # Not an error: the union keeps them, and a hand-written name absent
        # from this build is exactly why the union exists.
        print(f"  {len(missing)} hand-written names not in this build "
              f"(kept anyway): {', '.join(sorted(missing))}")

    if args.dry_run:
        print(f"\n--dry-run: nothing written. Would have written {target}")
        return 0

    payload = json.dumps(table, indent=1, sort_keys=True)
    try:
        with open(target, "w", encoding="utf-8") as handle:
            handle.write(payload)
    except OSError as exc:
        print(f"\nFAIL  could not write {target}: {exc}")
        return 1

    fusion_api_surface.clear_cache()
    print(f"\nWrote {target}  ({len(payload) / 1024:.0f} KB)")
    print("check_script will use it on the next run. It is gitignored — it "
          "describes this machine's Fusion, so it is generated, not shared.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
