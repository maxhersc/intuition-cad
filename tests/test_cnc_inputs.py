"""The CNC check's inputs and the `[cnc]` table (CNC_SIM.md), with no kernel: nothing
has a default, a figure with no source is a named guess, an unusable one is left out
with a sentence, and a missing one leaves exactly its own questions NOT MEASURED."""
import tempfile
from pathlib import Path

from _harness import check, report, section

import cnc_settings

inputs = cnc_settings.inputs

END_MILL = {"type": "flat", "diameter_mm": 6, "flute_mm": 20, "source": "datasheet: p.1"}

section("Figures and sources")
got, problems = inputs.parse({"setups": ["z", "-X", "z"], "tools": [END_MILL],
                              "stock_margin_mm": {"z": 1, "+x": 2}, "tolerance_mm": 0.1})
check("setups are normalised and said once", got["setups"] == ["+z", "-x"], got.get("setups"))
tool = got["tools"][0]
check("an unnamed tool is named and keeps its source", tool.name == "T1"
      and tool.figures["diameter_mm"].tag == "datasheet", tool.as_dict())
check("margins fill every side", got["margins"] == {"+x": 2, "-x": 0, "+y": 0, "-y": 0,
                                                    "+z": 1, "-z": 1}, got.get("margins"))
check("an unsourced tolerance and stock are guesses", inputs.guessed(got)
      == ["stock", "tolerance_mm"], inputs.guessed(got))
check("nothing was complained about", problems == [], problems)

section("What cannot be used is said, never refused")
got, problems = inputs.parse({"setups": ["up"], "tools": [
    {"type": "saw", "diameter_mm": 3}, {"type": "flat"},
    {"type": "ball", "diameter_mm": 4, "holder_dia_mm": 2, "flute_mm": -1}],
    "tolerance_mm": -1, "speed": 3})
words = " | ".join(problems)
check("a bad setup is left out", "setups" not in got and "'up'" in words, words)
check("an unknown type and a tool with no diameter are left out",
      [t.type for t in got["tools"]] == ["ball"] and "`type`" in words
      and "no `diameter_mm`" in words, words)
check("a narrow holder, a negative flute and a negative tolerance are left out",
      got["tools"][0].as_dict().keys() == {"name", "type", "diameter_mm"}
      and "narrower than the cutter" in words and "tolerance_mm" not in got, words)
check("a stray key is named", "speed" in words, words)

section("Missing figures, question by question")
gaps = inputs.not_measured({})
check("no setups: everything", set(gaps) == {"unreached", "leftover", "past_flute", "removed"},
      gaps)
gaps = inputs.not_measured(inputs.parse({"setups": ["+z"]})[0])
check("no tools: undercuts are still measured", set(gaps) == {"leftover", "past_flute",
                                                              "removed"}, gaps)
gaps = inputs.not_measured(inputs.parse({"setups": ["+z"], "tools": [
    {"type": "flat", "diameter_mm": 6}]})[0])
check("no flute length and no stock: those two", set(gaps) == {"past_flute", "removed"}
      and "flute_mm" in gaps["past_flute"], gaps)

section("The project's [cnc] table")
folder = Path(tempfile.mkdtemp())
(folder / "project.toml").write_text('''[cnc]
source = "datasheet: catalog"
setups = ["+z"]
stock_margin_mm = 2
[[cnc.tools]]
type = "flat"
diameter_mm = 6
''', encoding="utf-8")
merged = cnc_settings.for_call({"setups": ["-z"], "tolerance_mm": 0.2,
                                "source": "brief: asked"}, folder)
check("the call wins key by key", merged["setups"] == ["-z"]
      and merged["stock_margin_mm"] == 2, merged)
check("each value keeps its own side's source",
      merged["tolerance_source"].startswith("brief")
      and merged["stock_source"] == "datasheet: catalog (project.toml [cnc])"
      and merged["tools"][0]["source"] == "datasheet: catalog (project.toml [cnc])", merged)
check("the merged arguments parse with no guess",
      inputs.guessed(inputs.parse(merged)[0]) == [], merged)
before = cnc_settings.signature(folder)
(folder / "project.toml").write_text("[cnc]\nsetups = ['+x']\n", encoding="utf-8")
check("a changed table changes the signature", cnc_settings.signature(folder) != before)
(folder / "project.toml").write_text("[cnc\n", encoding="utf-8")
notes = cnc_settings.for_call({}, folder).get("settings_notes") or [""]
check("an unreadable file is said", "not valid TOML" in notes[0], notes)

raise SystemExit(report(min_checks=16))
