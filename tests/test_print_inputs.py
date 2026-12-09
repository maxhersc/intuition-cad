"""The print check's settings, with no kernel (PRINT_CHECK.md section 3, step 1;
`kernel/athena_kernel/print_inputs.py`, `print_settings.py`).

What is pinned: no setting has a default anywhere (a missing one leaves exactly the
questions that need it NOT MEASURED, naming it); a value with no source, or an
untagged one, is KEPT as a guess; a value that cannot be one is not used and said;
nothing is refused; the call's arguments win over `[print]` in `project.toml`, each
value with its own source; a file that cannot be read is a sentence, never a crash,
and is never written.
"""
import tempfile
from pathlib import Path

from _harness import check, report, section

import print_settings  # noqa: E402

pi = print_settings.inputs

ALL = dict(nozzle_mm=0.4, layer_mm=0.2, line_width_mm=0.45, perimeters=2, overhang_deg=45,
           bridge_mm=8, source="datasheet: the printer's profile")

section("Every setting stated, with a source")
settings, problems = pi.parse(ALL)
check("all six are read, with no problem", set(settings) == set(pi.SETTINGS) and not problems,
      (sorted(settings), problems))
check("a blanket source stands for each", all(s.tag == "datasheet" for s in settings.values()))
check("perimeters is a whole number", settings["perimeters"].value == 2
      and isinstance(settings["perimeters"].value, int))
check("nothing is missing and every question can be answered",
      pi.missing(settings) == [] and pi.not_measured(settings) == {})
settings, _ = pi.parse({**ALL, "layer_source": "measured: calipers", "overhang_source": "guess"})
check("a setting's own source wins over the blanket one",
      settings["layer_mm"].source == "measured: calipers" and settings["overhang_deg"].tag == "guess"
      and settings["line_width_mm"].tag == "datasheet")
check("a guess is found among the settings a question leans on",
      pi.guessed(settings, ("layer_mm", "overhang_deg")) == ["overhang_deg"]
      and pi.guessed(settings, ("layer_mm",)) == [])

section("Nothing stated: nothing invented")
settings, problems = pi.parse({})
check("no setting appears from nowhere", settings == {} and problems == [])
gaps = pi.not_measured(settings)
check("every question is NOT MEASURED naming what it needs", set(gaps) == set(pi.QUESTIONS)
      and all(v.startswith("NOT MEASURED") and "layer_mm" in v for v in gaps.values()), gaps)
check("the words say so", pi.words(settings) == "no print setting stated")

section("Each missing setting costs only the questions that need it")
only = lambda *names: pi.not_measured(pi.parse({k: ALL[k] for k in names})[0])  # noqa: E731
got = only("layer_mm")
check("with a layer height alone: islands and the bed are answered, the rest are not",
      set(got) == {"unprinted", "perimeters", "overhang", "bridges"}, got)
got = only("layer_mm", "line_width_mm")
check("a line width gives what would not print but not the perimeter shortfall",
      "unprinted" not in got and set(got) == {"perimeters", "overhang", "bridges"}
      and "perimeters, which was not stated" in got["perimeters"], got)
got = only("layer_mm", "overhang_deg")
check("an overhang angle gives overhang and bridges", set(got) == {"unprinted", "perimeters"}, got)
got = only("line_width_mm", "perimeters", "overhang_deg", "nozzle_mm", "bridge_mm")
check("without a layer height nothing can be sliced", set(got) == set(pi.QUESTIONS), got)
check("a missing nozzle leaves nothing unanswered",
      pi.not_measured(pi.parse({k: v for k, v in ALL.items() if k != "nozzle_mm"})[0]) == {})
check("missing() lists them in order", pi.missing(pi.parse({"layer_mm": 0.2})[0])
      == ["nozzle_mm", "line_width_mm", "perimeters", "overhang_deg", "bridge_mm"])

section("A source that is not one is a guess, kept")
for label, args in (("no source at all", {"layer_mm": 0.2}),
                    ("an untagged source", {"layer_mm": 0.2, "source": "my printer"}),
                    ("a tag of its own", {"layer_mm": 0.2, "layer_source": "rumour: a forum"})):
    settings, problems = pi.parse(args)
    check(f"{label}: used, and a guess", settings["layer_mm"].value == 0.2
          and settings["layer_mm"].tag == "guess" and settings["layer_mm"].source.startswith("guess")
          and not problems, (settings["layer_mm"].source, problems))
for tag in ("datasheet", "measured", "brief", "calculated", "guess"):
    check(f"{tag} is a source tag", pi.parse({"layer_mm": 0.2, "source": f"{tag}: x"})[0]["layer_mm"].tag == tag)

section("A value that cannot be one is not used, and says why; nothing is refused")
for args, word in (({"layer_mm": 0}, "layer_mm"), ({"layer_mm": -0.2}, "layer_mm"),
                   ({"line_width_mm": "wide"}, "line_width_mm"), ({"perimeters": 1.5}, "perimeters"),
                   ({"perimeters": 0}, "perimeters"), ({"overhang_deg": 90}, "overhang_deg"),
                   ({"overhang_deg": -1}, "overhang_deg"), ({"bridge_mm": float("inf")}, "bridge_mm"),
                   ({"nozzle_mm": True}, "nozzle_mm")):
    settings, problems = pi.parse(args)
    check(f"{args}: not used, said", settings == {} and problems and word in problems[0], (settings, problems))
check("an overhang of 0 degrees is a real setting", pi.parse({"overhang_deg": 0})[0]["overhang_deg"].value == 0)
check("a number written as text is read", pi.parse({"layer_mm": "0.2"})[0]["layer_mm"].value == 0.2)
settings, problems = pi.parse({"layer": 0.2, "layer_source": "guess"})
check("an unknown key and a source with no value are each named",
      settings == {} and any("not a print setting" in p and "layer" in p for p in problems)
      and any("`layer_source` is given with no `layer_mm`" in p for p in problems), problems)

section("[print] in project.toml, under the call's own arguments")
root = Path(tempfile.mkdtemp(prefix="athena-print-"))
check("no file is no settings and no complaint", print_settings.load(root) == ({}, []))
check("no folder at all is the same", print_settings.load(None) == ({}, []))
TOML = """name = "box"

[print]
source = "datasheet: profile"
nozzle_mm = 0.4
layer_mm = 0.2
line_width_mm = 0.45
line_width_source = "measured: a cube"
perimeters = 2
overhang_deg = 45
overhang_source = "guess"
speed = 100

[[requirement]]
id = "x"
"""
(root / "project.toml").write_text(TOML, encoding="utf-8")
table, problems = print_settings.load(root)
check("the table is read", table["layer_mm"] == 0.2 and not problems, (table, problems))
args = print_settings.for_call({"body": "Box"}, root)
settings, bad = pi.parse({k: v for k, v in args.items() if k in pi.KEYS})
check("every table setting reaches the call with its own source and where it came from",
      settings["layer_mm"].tag == "datasheet" and "project.toml [print]" in settings["layer_mm"].source
      and settings["line_width_mm"].tag == "measured" and settings["overhang_deg"].tag == "guess"
      and not bad, (settings and pi.describe(settings), bad))
check("the call's other arguments stay", args["body"] == "Box")
check("an unknown table key is named in the notes",
      any("speed" in n and "ignored" in n for n in args.get("settings_notes", [])), args.get("settings_notes"))
args = print_settings.for_call({"layer_mm": 0.1}, root)
settings = pi.parse({k: v for k, v in args.items() if k in pi.KEYS})[0]
check("the call's value wins, and does NOT borrow the table's source",
      settings["layer_mm"].value == 0.1 and settings["layer_mm"].tag == "guess"
      and "project.toml" not in settings["layer_mm"].source and settings["line_width_mm"].value == 0.45,
      pi.describe(settings))
args = print_settings.for_call({"layer_mm": 0.1, "source": "brief: the person"}, root)
settings = pi.parse({k: v for k, v in args.items() if k in pi.KEYS})[0]
check("the call's blanket source is the call's value's, never the table's values'",
      settings["layer_mm"].tag == "brief" and settings["line_width_mm"].tag == "measured"
      and settings["nozzle_mm"].tag == "datasheet", pi.describe(settings))
args = print_settings.for_call({"overhang_source": "measured: my test"}, root)
settings = pi.parse({k: v for k, v in args.items() if k in pi.KEYS})[0]
check("a source with no value of its own does not retag the table's value",
      settings["overhang_deg"].tag == "guess"
      and any("overhang_source" in n for n in args.get("settings_notes", [])), args)
check("a merged call carries no blanket `source`", "source" not in print_settings.for_call({"source": "guess"}, root))

section("A file that cannot be read is a sentence, and is never written")
(root / "project.toml").write_text("[print\nlayer_mm = 0.2", encoding="utf-8")
before = (root / "project.toml").read_bytes()
args = print_settings.for_call({"body": "Box"}, root)
check("bad TOML: no settings, a sentence", "layer_mm" not in args
      and any("not valid TOML" in n for n in args["settings_notes"]), args)
check("  ...and the file is untouched", (root / "project.toml").read_bytes() == before)
(root / "project.toml").write_text("print = 3\n", encoding="utf-8")
check("`print` that is no table is said", any("must be a table" in n
      for n in print_settings.for_call({}, root)["settings_notes"]))

section("The signature follows the printer")
(root / "project.toml").write_text(TOML, encoding="utf-8")
one = print_settings.signature(root)
check("unchanged file, same signature", print_settings.signature(root) == one)
(root / "project.toml").write_text(TOML.replace("layer_mm = 0.2", "layer_mm = 0.28"), encoding="utf-8")
check("a changed layer height changes it", print_settings.signature(root) != one)
(root / "project.toml").write_text(TOML.replace('name = "box"', 'name = "other"'), encoding="utf-8")
check("a change outside [print] does not", print_settings.signature(root) == one)

section("The project of the current turn")
import runtime  # noqa: E402

runtime.use_project(str(root))
try:
    args = print_settings.for_call({"body": "Box"})
    check("with no folder given, the turn's project is read", args["layer_mm"] == 0.2, args)
finally:
    runtime.use_project(None)
check("with no project, nothing is added", print_settings.for_call({"body": "Box"}) == {"body": "Box"})

raise SystemExit(report(min_checks=40))
