"""The run ledger, and the two things it must refuse to say.

`ledger.py` exists so a change to this system can be judged by something other
than memory, and the whole of its value is in what it declines to conclude. So
this module is written the way CLAUDE.md says these have to be: every check was
confirmed to FAIL when the mechanism it covers is reverted, because a guard
that passes with the guard deleted is the vacuity this suite keeps recording.

The four that matter, all found by breaking the module rather than by reading
it:

* Filling a missing `config` from `llm.MODEL` at READ time passes any test that
  only builds rows through `ledger.row()` — every row in such a test already
  carries today's config, so the relabelling is invisible. The check here
  writes a row with a DIFFERENT model and asserts the reader leaves it alone.
* Dropping `MIN_RUNS_PER_CONFIG` passes any test whose fixture gives every
  configuration the same number of runs. The fixture here is deliberately
  lopsided.
* `format_table`'s leader line was checked by asserting a name appeared in the
  output — which is satisfied by the name appearing in the table's own rows,
  and passed with the whole leader line deleted. It asserts the sentence.
* The `_write_outcome` call site is not covered by anything that calls
  `ledger.record` directly. The last section drives the real function.
"""

import io
import json
import os
import subprocess
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

from _harness import ROOT, check, report, section

import ledger
import revise


def _rows(tmp):
    return ledger.read(Path(tmp))


def _write_raw(tmp, *lines):
    (Path(tmp) / ledger.LEDGER_NAME).write_text("\n".join(lines) + "\n",
                                                encoding="utf-8")


def _row(model="model-a", *, stage="geometry", reached=4, ended="cancelled",
         seconds=600.0, run="20260101_000000"):
    """A row built directly, so a test can control the config it carries."""
    return ledger.Row(run=run, at="2026-01-01T00:00:00", brief="a mug",
                      ended=ended, stage=stage, reached=reached,
                      seconds=seconds,
                      config={"model": model, "condition": "pipeline"})


# ═══════════════════════════════════════════════════════════════════════════
section("a row survives the round trip, and an unwritable one is not fatal")

with tempfile.TemporaryDirectory() as tmp:
    entry = ledger.row("20260101_120000", brief="a standard coffee mug",
                       ended="budget (wall clock)", stage="geometry",
                       steps=19, scripts=14, failures=8, bodies=2,
                       seconds=3600.0, usage={"geometryAgent":
                                              {"calls": 12, "tokens": 40_000}})
    check("record() reports the write", ledger.record(entry, Path(tmp)) is True)
    back = _rows(tmp)
    check("one row comes back", len(back) == 1)
    check("  ...with the outcome verbatim",
          back[0].ended == "budget (wall clock)", back[0].ended)
    check("  ...and the counts", (back[0].steps, back[0].scripts,
                                  back[0].failures, back[0].bodies)
          == (19, 14, 8, 2))
    check("usage is summed into the row", (back[0].calls, back[0].tokens)
          == (12, 40_000))

check("a missing ledger reads as no rows, not as an error",
      ledger.read(Path("/nonexistent-ledger-dir-xyz")) == [])

with tempfile.TemporaryDirectory() as tmp:
    # A directory where the file should be: every open() raises IsADirectoryError.
    (Path(tmp) / ledger.LEDGER_NAME).mkdir()
    check("an unwritable ledger returns False rather than raising",
          ledger.record(_row(), Path(tmp)) is False)
    check("  ...and reading it back is still not an error", _rows(tmp) == [])

# ═══════════════════════════════════════════════════════════════════════════
section("one bad line costs its own row and no others")

with tempfile.TemporaryDirectory() as tmp:
    _write_raw(tmp,
               _row(run="a").to_json(),
               "{not json at all",
               "",
               '"a bare string, not an object"',
               "[1, 2, 3]",
               json.dumps({"run": "b", "ended": "completed",
                           "a_field_from_the_future": 1}),
               _row(run="c").to_json())
    rows = _rows(tmp)
    check("the three good rows survive four bad ones", len(rows) == 3,
          str([r.run for r in rows]))
    check("  ...in order", [r.run for r in rows] == ["a", "b", "c"])
    check("an unknown field is dropped rather than raising",
          rows[1].ended == "completed")
    check("  ...and the missing ones keep their defaults", rows[1].reached == -1)

# ═══════════════════════════════════════════════════════════════════════════
section("the configuration is recorded at record time, never at read time")
# The dangerous mutation is a reader that fills a blank config from llm.MODEL:
# it silently relabels every historical row with today's setting, and the table
# then reports that the change made no difference — the one conclusion it is
# structurally unable to detect. Both cases here fail if that is added.

with tempfile.TemporaryDirectory() as tmp:
    _write_raw(tmp,
               json.dumps({"run": "old", "ended": "cancelled", "stage": "plan",
                           "reached": 2, "config": {"model": "a-retired-model"}}),
               json.dumps({"run": "older", "ended": "cancelled", "stage": "plan",
                           "reached": 2}))
    rows = _rows(tmp)
    check("a row's own model is read back unchanged",
          rows[0].config.get("model") == "a-retired-model")
    check("  ...and is not the model this process is configured with",
          rows[0].config.get("model") != ledger.config_now()["model"])
    check("a row with no config stays empty rather than borrowing one",
          rows[1].config == {}, str(rows[1].config))
    check("  ...and describes itself as unrecorded",
          ledger.describe(rows[1].config) == "(unrecorded)")
    check("the two do not merge into one configuration",
          len(ledger.compare(rows)) == 2)

check("config_now reads the four roles, the switch, the provider, the CAD "
      "and the condition",
      set(ledger.config_now()) == {"provider", "model", "code_model",
                                   "review_model", "vision_model", "no_think",
                                   "cad", "condition"})

# Which CAD built the run is part of what a row is a row OF.
import os as _os  # noqa: E402
_on_kernel = ledger.config_now()
# Fusion was removed on 2026-11-11; a Fusion configuration now exists only as
# a row recorded before then, which is what this stands for.
_on_fusion = dict(_on_kernel, cad="fusion")
_os.environ["AI_CAD_BACKEND"] = "fusion"
try:
    _still_kernel = ledger.config_now()
finally:
    _os.environ.pop("AI_CAD_BACKEND")
check("config_now names the CAD in force, whatever .env still says",
      _on_kernel["cad"] == "kernel" and _still_kernel["cad"] == "kernel",
      f"{_on_kernel['cad']} / {_still_kernel['cad']}")
check("the same models on a different CAD are a different configuration",
      ledger.config_key(_on_fusion) != ledger.config_key(_on_kernel))
check("  ...and the two rows do not merge",
      len(ledger.compare([ledger.row("f", config=_on_fusion),
                          ledger.row("k", config=_on_kernel)])) == 2)
check("the label names the kernel, and says nothing for Fusion",
      "cad=kernel" in ledger.describe(_on_kernel)
      and "cad=" not in ledger.describe(_on_fusion),
      f"{ledger.describe(_on_kernel)} | {ledger.describe(_on_fusion)}")
_before_kernel = {k: v for k, v in _on_fusion.items() if k != "cad"}
check("a row from before the kernel existed groups with today's Fusion runs",
      ledger.config_key(_before_kernel) == ledger.config_key(_on_fusion))
_os.environ["AI_CAD_BACKEND"] = "kernel"
try:
    check("  ...and that recovered value does not follow the live switch",
          ledger.normalised(_before_kernel)["cad"] == "fusion")
finally:
    _os.environ.pop("AI_CAD_BACKEND")


# ═══════════════════════════════════════════════════════════════════════════
section("the provider is part of a configuration's identity")
# ═══════════════════════════════════════════════════════════════════════════
# Two hosts can serve the same model NAME. Grouping on the names alone is
# correct only for as long as no two hosts happen to serve a model of one name,
# which is a property of somebody else's catalogue rather than of this code —
# so the host is keyed, not inferred from the names. Only one host ships; the
# synthetic second one below stands in for the next.

import llm            # noqa: E402 — local to this section
import dataclasses    # noqa: E402

_OTHER = dataclasses.replace(llm.CLOUD, name="other", host="Other", model="other-model",
                             code_model="other-model", review_model="other-model",
                             vision_model=None)

_saved = llm.ACTIVE
try:
    # NVIDIA's endpoint, the host every row before 2026-11 was recorded on.
    llm.use_provider(llm.CLOUD)
    cloud_config = ledger.config_now()
    llm.use_provider(_OTHER)
    local_config = ledger.config_now()
finally:
    llm.use_provider(_saved)

check("config_now names the provider in force",
      cloud_config["provider"] == "cloud" and local_config["provider"] == "other",
      f"{cloud_config['provider']} / {local_config['provider']}")
check("  ...and it is stamped at RECORD time, not read back from today's",
      ledger.row("r", config=cloud_config).config["provider"] == "cloud")
check("a provider with no vision model records that, not the word None",
      local_config["vision_model"] == ledger.NO_VISION,
      local_config["vision_model"])

_same_name = dict(cloud_config, provider="other")
check("the same model on two hosts is two configurations",
      ledger.config_key(cloud_config) != ledger.config_key(_same_name))
check("  ...and describe() says which host",
      "@other" in ledger.describe(_same_name)
      and "@" not in ledger.describe(cloud_config),
      f"{ledger.describe(_same_name)} | {ledger.describe(cloud_config)}")

# The recovery, and the reason it is not the read-time inference this module
# forbids. Rows recorded before the provider field existed have no provider field, and
# there was exactly one host they could have used — so filling it from a frozen
# constant recovers a certainty. What is forbidden is filling a field from
# `llm.MODEL`, which tracks TODAY'S setting and would relabel history with it.
_historic = {k: v for k, v in cloud_config.items() if k != "provider"}
check("a row from before the provider field groups with today's cloud runs",
      ledger.config_key(_historic) == ledger.config_key(cloud_config))
check("  ...which is what keeps the model comparison from being halved",
      len(ledger.compare([ledger.row("a", config=_historic),
                          ledger.row("b", config=cloud_config)])) == 1)
check("  ...but a row that RECORDED a provider is never relabelled",
      ledger.config_key(dict(_historic, provider="other"))
      != ledger.config_key(cloud_config))
check("  ...and an empty config is still empty, not a cloud run",
      ledger.normalised({}) == {})
# The mutation that makes the recovery wrong: sourcing it from the live
# provider instead of the constant. Under it a historic row would take
# whatever is switched on now, so the two would stop matching mid-session.
llm.use_provider(_OTHER)
try:
    check("  ...and the recovered value does not follow the live switch",
          ledger.normalised(_historic)["provider"] == "cloud",
          ledger.normalised(_historic)["provider"])
finally:
    llm.use_provider(_saved)

# A group's LABEL has to name the host when it is what differs, and stay quiet
# when it is not — `labels()` renders any field it was not taught about under
# its own key, which is the property that makes a new field self-describing.
_groups = ledger.compare([ledger.row("a", config=cloud_config),
                          ledger.row("b", config=local_config)])
_labels = " | ".join(ledger.labels(_groups))
check("the table labels the two hosts apart", "provider=other" in _labels
      and "provider=cloud" in _labels, _labels)
_one_host = ledger.labels(ledger.compare([ledger.row("a", config=cloud_config)]))
check("  ...and says nothing about the host when only one was used",
      "provider=" not in " ".join(_one_host), str(_one_host))

# ═══════════════════════════════════════════════════════════════════════════
section("describe() says only what differs — and never merges two configs")

check("the ordinary configuration is just the model",
      ledger.describe({"model": "m", "code_model": "m", "review_model": "m",
                       "vision_model": "m", "no_think": "0",
                       "condition": "pipeline"}) == "m")
check("a differing role is named",
      ledger.describe({"model": "m", "code_model": "coder",
                       "condition": "pipeline"}) == "m code=coder")
check("no_think shows",
      ledger.describe({"model": "m", "no_think": "1", "condition": "pipeline"})
      == "m +no_think")
check("a config that displays differently cannot be the same key",
      ledger.config_key({"model": "m"}) != ledger.config_key({"model": "n"}))

# The version of this check that asserted two hand-written configs key
# differently was VACUOUS: it chose two configs whose DISPLAYS also differ, so
# it passed with config_key rewritten to `(describe(config),)`. What the key
# protects is the case the display cannot see — the config dict is expected to
# grow (an endpoint, another switch), and `describe` renders only the five
# fields it knows, so a key computed from the display would silently merge two
# runs that differed in whatever was added last.
grew = [_row("m"), _row("m")]
grew[1].config = {"model": "m", "condition": "pipeline",
                  "endpoint": "some-other-gateway"}
check("two configs describe identically here",
      ledger.describe(grew[0].config) == ledger.describe(grew[1].config) == "m")
check("  ...and are still keyed apart",
      ledger.config_key(grew[0].config) != ledger.config_key(grew[1].config))
check("  ...so a field the display cannot render still splits the group",
      len(ledger.compare(grew)) == 2, str(len(ledger.compare(grew))))

# ═══════════════════════════════════════════════════════════════════════════
section("a configuration with one run is reported, never ranked")
# Lopsided on purpose: an equal-sized fixture passes with MIN_RUNS_PER_CONFIG
# deleted, because every group clears (or fails) the floor together.

thin_and_thick = [
    _row("fast-model", stage="materials", reached=6, seconds=120.0),
    _row("slow-model", stage="plan", reached=2, seconds=3000.0),
    _row("slow-model", stage="geometry", reached=4, seconds=3600.0),
    _row("slow-model", stage="geometry", reached=4, seconds=2400.0),
]
groups = ledger.compare(thin_and_thick)
by_model = {g.config["model"]: g for g in groups}

check("both configurations are grouped", set(by_model) == {"fast-model",
                                                           "slow-model"})
check("the single-run config is counted", by_model["fast-model"].runs == 1)
check("  ...and is NOT comparable", by_model["fast-model"].comparable is False)
check("the three-run config is", by_model["slow-model"].comparable is True)
check("its numbers are still computed", by_model["fast-model"].reached[0] == 6.0)

lines = ledger.format_table(groups)
text = "\n".join(lines)
check("the thin row is printed", "fast-model" in text)
check("  ...marked", any(line.rstrip().endswith("*")
                         for line in lines if "fast-model" in line))
check("  ...and the footnote says why", "not compared" in text and "24x" in text)
# Asserting the SENTENCE, not the name: the name is in the table already, so a
# check for "slow-model" in text passes with the leader line deleted outright.
check("no leader is declared when only one config clears the floor",
      "furthest on median" not in text, text)

# ═══════════════════════════════════════════════════════════════════════════
section("...and with two that clear it, the leader is stated as a measurement")

ranked = ledger.compare(thin_and_thick + [
    _row("fast-model", stage="materials", reached=6, seconds=100.0)])
text = "\n".join(ledger.format_table(ranked))
check("the leader line appears", "furthest on median" in text)
check("  ...naming the further config",
      "furthest on median: fast-model" in text, text)
check("  ...and refusing to call it a verdict",
      "not a verdict on the models" in text)
check("the further configuration sorts first",
      ranked[0].config["model"] == "fast-model")

# A configuration that gets further but takes longer must still sort first:
# reached is the question, seconds only the tie-break.
sorted_pair = ledger.compare([
    _row("further", stage="materials", reached=6, seconds=9999.0),
    _row("further", stage="materials", reached=6, seconds=9999.0),
    _row("quicker", stage="plan", reached=2, seconds=1.0),
    _row("quicker", stage="plan", reached=2, seconds=1.0),
])
check("getting further beats being quick",
      sorted_pair[0].config["model"] == "further")

tie = ledger.compare([
    _row("slower", stage="plan", reached=2, seconds=900.0),
    _row("slower", stage="plan", reached=2, seconds=900.0),
    _row("faster", stage="plan", reached=2, seconds=60.0),
    _row("faster", stage="plan", reached=2, seconds=60.0),
])
check("  ...and seconds break the tie when they get equally far",
      tie[0].config["model"] == "faster")

# ═══════════════════════════════════════════════════════════════════════════
section("the spread travels with the middle")

spread = ledger.compare([
    _row("m", stage="plan", reached=2, seconds=10.0),
    _row("m", stage="geometry", reached=4, seconds=100.0),
    _row("m", stage="materials", reached=6, seconds=3600.0),
])[0]
check("median, min and max are all reported for reach",
      spread.reached == (4.0, 2.0, 6.0), str(spread.reached))
check("  ...and for seconds", spread.seconds == (100.0, 10.0, 3600.0))
text = "\n".join(ledger.format_table([spread]))
check("the printed row carries the range, not just the middle",
      "plan" in text and "materials" in text and "geometry" in text, text)
check("  ...and the time range too", "60m" in text and "0s" in text, text)

same = ledger.compare([_row("m", seconds=600.0), _row("m", seconds=600.0)])
text = "\n".join(ledger.format_table(same))
check("a config with no spread prints no range",
      "(" not in text.split("\n")[1], text)

check("stage names come from the rows, not from an index into STAGES",
      spread.stage_named(4.0) == "geometry")
check("  ...and an ordinal no row carries is not invented",
      spread.stage_named(99.0) == "?")

# An EVEN number of runs is the case that exposes this: `statistics.median` of
# [6, 7] is 6.5, which is not a stage, so `stage_named` returned "?" and the
# column read `? (materials–finished)` on a real ledger. A stage index is an
# ordinal — the average of two stages is not one — so the median has to be a
# value some run actually reached.
even = ledger.compare([
    _row("m", stage="materials", reached=6),
    _row("m", stage="finished", reached=7),
])[0]
check("an even run count still names a stage some run reached",
      even.stage_named(even.reached[0]) in {"materials", "finished"},
      f"{even.reached[0]} -> {even.stage_named(even.reached[0])}")
check("  ...and it is the lower of the two, not the further",
      even.reached[0] == 6.0, str(even.reached[0]))

# ═══════════════════════════════════════════════════════════════════════════
section("a label names what differs between rows, not what a config contains")
# `describe()` states a configuration completely and is right for one row. In a
# table it printed the 38-character vision model on every line — it differs
# from the base model on EVERY configuration, because it is a vision model —
# and then `code=` and `review=` repeated the model twice more, so the columns
# the table exists for were pushed off the edge. Both were seen on a real
# rendering, not reasoned about.


def _cfg(model, **over):
    base = {"model": model, "code_model": model, "review_model": model,
            "vision_model": "some/vision-model", "no_think": "0"}
    base.update(over)
    return base


varied = ledger.compare([
    _row("a"), _row("a"), _row("b"), _row("b")])
for group, model in zip(varied, ("a", "b")):
    group.config = _cfg(group.config["model"])
varied[0].config["no_think"] = "1"
shown = ledger.labels(varied)

check("a role that equals its own row's model is not printed",
      not any("code=" in s for s in shown), str(shown))
check("a field identical across every row is not printed",
      not any("vision=" in s for s in shown), str(shown))
check("a field that varies IS printed", any("no_think" in s for s in shown),
      str(shown))
check("  ...on both sides of the difference",
      sum("no_think" in s for s in shown) == 2, str(shown))
check("the model is always named, varying or not",
      all(g.config["model"] in s for g, s in zip(varied, shown)), str(shown))

coder = ledger.compare([_row("a"), _row("a"), _row("b"), _row("b")])
coder[0].config = _cfg("a", code_model="a/coder-model")
coder[1].config = _cfg("b")
check("a role that DIFFERS from its row's model is printed",
      "code=a/coder-model" in ledger.labels(coder)[0], str(ledger.labels(coder)))

grown = ledger.compare([_row("a"), _row("a"), _row("b"), _row("b")])
grown[0].config = {"model": "a", "endpoint": "gateway-one"}
grown[1].config = {"model": "b", "endpoint": "gateway-two"}
check("a field no short name knows about still distinguishes the rows",
      all("endpoint=" in s for s in ledger.labels(grown)),
      str(ledger.labels(grown)))

check("one group alone is labelled by its model",
      ledger.labels([varied[0]]) == [varied[0].config["model"]],
      str(ledger.labels([varied[0]])))
check("a row with no config at all is still labelled",
      ledger.labels(ledger.compare([ledger.Row(run="x")]))
      == ["(unrecorded)"])

table = "\n".join(ledger.format_table(varied))
check("the table uses the label rather than the full description",
      "some/vision-model" not in table, table)
check("  ...and so does the leader line",
      "furthest on median" in table and "some/vision-model" not in table)
check("describe() still states a configuration in full, for --rows",
      "vision=some/vision-model" in ledger.describe(varied[0].config),
      ledger.describe(varied[0].config))

check("format_table on nothing says nothing", ledger.format_table([]) == [])
check("compare on nothing is empty", ledger.compare([]) == [])

# ═══════════════════════════════════════════════════════════════════════════
section("the ordinal comes from pipeline.STAGES, and an odd stage is not fatal")

import pipeline  # noqa: E402 — after ledger, deliberately: the import order is the cycle

check("a real stage resolves to its index",
      ledger.stage_ordinal("geometry") == list(pipeline.STAGES).index("geometry"))
check("the first stage is 0", ledger.stage_ordinal(pipeline.STAGES[0]) == 0)
check("a stage that is not one of them is -1, not an exception",
      ledger.stage_ordinal("starting") == -1)
check("  ...and neither is nonsense", ledger.stage_ordinal("") == -1)
check("further down the pipeline is a larger number",
      ledger.stage_ordinal("materials") > ledger.stage_ordinal("plan"))

# ═══════════════════════════════════════════════════════════════════════════
section("AI_CAD_LEDGER=0 stops the write, and nothing else")

with tempfile.TemporaryDirectory() as tmp:
    os.environ["AI_CAD_LEDGER"] = "0"
    try:
        check("disabled: enabled() is False", ledger.enabled() is False)
        check("disabled: record() declines", ledger.record(_row(), Path(tmp)) is False)
        check("  ...and writes no file",
              not (Path(tmp) / ledger.LEDGER_NAME).exists())
    finally:
        os.environ.pop("AI_CAD_LEDGER", None)
    check("enabled again by default", ledger.enabled() is True)
    check("  ...and the write happens", ledger.record(_row(), Path(tmp)) is True)

# ═══════════════════════════════════════════════════════════════════════════
section("the CLI reads the ledger and says so when there is none")

with tempfile.TemporaryDirectory() as tmp:
    out = io.StringIO()
    with redirect_stdout(out):
        code = ledger.main(["--log-dir", tmp])
    check("an empty ledger exits 0", code == 0)
    check("  ...and says nothing has been recorded",
          "No runs recorded yet" in out.getvalue(), out.getvalue()[:120])

    for entry in thin_and_thick:
        ledger.record(entry, Path(tmp))
    out = io.StringIO()
    with redirect_stdout(out):
        code = ledger.main(["--log-dir", tmp])
    text = out.getvalue()
    check("a populated ledger exits 0", code == 0)
    check("  ...reports the run count", "4 run(s) recorded" in text, text[:80])
    check("  ...and prints the comparison", "configuration" in text
          and "slow-model" in text)

    out = io.StringIO()
    with redirect_stdout(out):
        ledger.main(["--log-dir", tmp, "--rows"])
    _row_lines = [line for line in out.getvalue().splitlines() if line.strip()]
    check("--rows prints a header and one line per run",
          len(_row_lines) == 5, str(len(_row_lines)))
    check("  ...and the header names the adoption columns",
          all(name in _row_lines[0] for name in ("marked", "acts", "batch")),
          _row_lines[0])

# ═══════════════════════════════════════════════════════════════════════════
section("adoption is an OUTCOME, so it must not split a configuration")

# The natural mistake is to file `marked` / `actions` / `batches` under
# `config`, since they describe how a run was built. They describe what it DID,
# and `config_key` is the whole config dict — so one field there would put a
# marked run and a prose run of the SAME models in different groups, halve the
# evidence on both sides, and defeat the comparison the file exists for. The
# floor for ranking anything is 2, so splitting a pair is the difference
# between a ranked row and an unranked one.
# Built THROUGH `ledger.row`, not by setting fields on a finished Row: the
# config is stamped inside that call, so a mutation that files adoption under
# it is invisible to any fixture assembled afterwards. That mutation was MISSED
# until these two went through the real constructor.
_marked = ledger.row("m", ended="completed", stage="finished",
                     marked=9, plan_steps=9, actions=17, batches=4,
                     usage={"a": {"tokens": 1, "calls": 1}})
_prose = ledger.row("p", ended="completed", stage="finished",
                    marked=0, plan_steps=9, actions=0, batches=0,
                    usage={"a": {"tokens": 1, "calls": 1}})
_groups = ledger.compare([_marked, _prose])
check("two runs differing only in adoption stay one configuration",
      len(_groups) == 1, f"{len(_groups)} group(s) — adoption reached config")
check("  ...and that group counts both runs",
      _groups[0].runs == 2 if _groups else False,
      str(_groups[0].runs if _groups else "-"))
check("  ...so it is comparable, which one run each would not be",
      _groups[0].comparable if _groups else False)

# ═══════════════════════════════════════════════════════════════════════════
section("the CALL SITE: _write_outcome appends a row, on every exit")
# The unit checks above all pass with the `ledger.record(...)` call deleted from
# `_write_outcome` — the miss CLAUDE.md records for the settled-row chip at
# `_settle` and for `format_history` at `run_builder`. So this drives the real
# function and asserts on the file it leaves behind.

with tempfile.TemporaryDirectory() as tmp:
    logs = Path(tmp)
    ctx = pipeline.PipelineContext(brief="a standard coffee mug")
    ctx.stage = "geometry"
    ctx.state = {"bodies": [{"name": "MugBody"}, {"name": "Handle"}]}
    ctx.plan = {"steps": ["1. [revolve_outline] the body",
                          "2. [shell_body] hollow it",
                          "3. Fillet the rim by hand"]}
    ctx.attempts = [
        pipeline.BuildOutcome(phase="geometry", ended="stalled", steps_used=19,
                              scripts_run=14, failures=8, actions_run=6,
                              batched_turns=2, labelled_scripts=5,
                              stall_reason="5 consecutive failures"),
        pipeline.BuildOutcome(phase="geometry", ended="cap", steps_used=40,
                              scripts_run=30, failures=2, actions_run=11,
                              batched_turns=3, labelled_scripts=7),
    ]

    for run_id, ended in (("20260101_000001", "completed"),
                          ("20260101_000002", "cancelled"),
                          ("20260101_000003", "budget (wall clock)"),
                          ("20260101_000004", "failed (PipelineError)")):
        run_dir = logs / run_id
        run_dir.mkdir()
        pipeline._write_outcome(run_dir, ctx, ended)

    rows = ledger.read(logs)
    check("every exit path appended a row", len(rows) == 4, str(len(rows)))
    check("  ...including the ones that did not finish",
          [r.ended for r in rows] == ["completed", "cancelled",
                                      "budget (wall clock)",
                                      "failed (PipelineError)"])
    check("a budget stop is NOT filed as a failure",
          rows[2].ended.startswith("budget"), rows[2].ended)
    check("the row names the run directory it came from",
          rows[0].run == "20260101_000001")
    check("  ...and the stage it stopped in", rows[0].stage == "geometry")
    check("  ...as an ordinal that sorts",
          rows[0].reached == list(pipeline.STAGES).index("geometry"))
    check("attempts are summed across every build, not just the last",
          (rows[0].steps, rows[0].scripts, rows[0].failures) == (59, 44, 10),
          str((rows[0].steps, rows[0].scripts, rows[0].failures)))
    check("bodies at exit are recorded", rows[0].bodies == 2)
    # The tick-list adoption pair, summed across attempts like the others. Every
    # unit check on `labelled` passes with this call site dropped.
    check("  ...and so is tick-list adoption, summed across every attempt",
          (rows[0].labelled, rows[0].scripts) == (12, 44),
          str((rows[0].labelled, rows[0].scripts)))

    # ADOPTION, which nothing could answer before. Both savings this system has
    # arrive only with marked plans, and CLAUDE.md asks for "a second marked
    # run" in several places while having no column to read one from.
    check("the planner's half is read off the plan the run held",
          (rows[0].marked, rows[0].plan_steps) == (2, 3),
          str((rows[0].marked, rows[0].plan_steps)))
    check("  ...and the builder's half is summed over every attempt",
          (rows[0].actions, rows[0].batches) == (17, 5),
          str((rows[0].actions, rows[0].batches)))
    # Driven, not asserted: a run that died before the planner has no plan at
    # all, and `_write_outcome` fires on that exit like any other.
    _noplan = pipeline.PipelineContext(brief="a mug")
    _noplan.stage = "requirements"
    _noplan.attempts = []
    _noplan_dir = logs / "20260101_000008"
    _noplan_dir.mkdir()
    pipeline._write_outcome(_noplan_dir, _noplan, "failed (PipelineError)")
    _last = ledger.read(logs)[-1]
    check("  ...and a run that never planned records 0 of 0, not a crash",
          (_last.marked, _last.plan_steps, _last.actions, _last.batches)
          == (0, 0, 0, 0),
          str((_last.marked, _last.plan_steps, _last.actions, _last.batches)))
    check("the brief is carried", rows[0].brief == "a standard coffee mug")
    check("the config is stamped on the row",
          rows[0].config.get("model") == ledger.config_now()["model"])
    check("summary.txt is still written beside it",
          (logs / "20260101_000001" / "summary.txt").exists())

    # A ledger that cannot be written must not take a run's epitaph with it.
    (logs / ledger.LEDGER_NAME).unlink()
    (logs / ledger.LEDGER_NAME).mkdir()
    run_dir = logs / "20260101_000005"
    run_dir.mkdir()
    try:
        pipeline._write_outcome(run_dir, ctx, "completed")
        raised = False
    except Exception as exc:          # noqa: BLE001 — that is the failure
        raised = repr(exc)
    check("an unwritable ledger does not raise out of _write_outcome",
          raised is False, raised)
    check("  ...and summary.txt is written anyway",
          (run_dir / "summary.txt").exists())

# A parametric edit gets its own log and NO ledger row, deliberately: it makes
# no agent call and traverses no stage, so its row would carry reached=-1 and
# about a second, and every one of them would drag its configuration's medians
# toward zero. A run that never called a model is not evidence about a model.
with tempfile.TemporaryDirectory() as tmp:
    logs = Path(tmp)
    run_dir = logs / "20260101_000009"
    edit = revise.Edit(name="height", old="95 mm", new="115 mm",
                       why="20 mm taller")
    pipeline._write_edit_log(run_dir, "make it 20 mm taller", edit,
                             "applied", "volume moved")
    check("a fast edit writes its own log", (run_dir / "summary.txt").exists())
    check("  ...and no ledger row", ledger.read(logs) == [],
          str(ledger.read(logs)))

# 5+3 round trip, 4 bad lines, 6+1 config-at-record, 6 describe, 9 thin,
# 6 leader, 10 spread, 12 labels, 5 ordinal, 5 flag, 6 CLI, 15 call site —
# counted against the source, not estimated down from a tripped floor. If this
# trips, find what stopped running.

# ── adoption of the tick list, beside the marker adoption above ────────────
# `labelled` is the builder's half of a mechanism no run has yet used, and the
# rule this file already applies to markers is that a mechanism with no run
# behind it must be answerable for whether it is being used at all.
_lab = ledger.row(run_id="r-lbl", brief="b", ended="completed", stage="finished",
                  scripts=9, labelled=4)
check("a row records how many scripts said which plan step they built",
      (_lab.labelled, _lab.scripts) == (4, 9), f"{_lab.labelled}/{_lab.scripts}")
check("  ...and it defaults to none, so an older row reads as unadopted",
      ledger.row(run_id="r-old", brief="b", ended="completed",
                 stage="finished").labelled == 0)


# ── the acceptance list (MAX-44): how many items, how many were not met ────
_acc = ledger.row(run_id="r-acc", brief="b", ended="not done (2 acceptance items not met)",
                  stage="finished", items=5, items_passed=3, items_given_up=2)
check("a row records the acceptance list's size, passes and unmet items",
      (_acc.items, _acc.items_passed, _acc.items_given_up) == (5, 3, 2))
check("  ...and defaults to none, so the pipeline and old rows read as 'no list'",
      (lambda r: (r.items, r.items_passed, r.items_given_up))(
          ledger.row(run_id="r-none", brief="b", ended="completed",
                     stage="finished")) == (0, 0, 0))
with tempfile.TemporaryDirectory() as _d:
    ledger.record(_acc, log_dir=Path(_d))
    _back = ledger.read(Path(_d))
check("  ...and survives the file",
      len(_back) == 1 and (_back[0].items, _back[0].items_given_up) == (5, 2)
      and _back[0].ended.startswith("not done"))
check("  and a not-done run is not counted as completed",
      sum(1 for r in _back if r.ended == "completed") == 0)


# ── where a run STARTED, which the grouped table must see through ─────────
# The lead agent can start a run part-way. A run entered at geometry that
# "reached geometry" did not die at geometry, so the comparison groups only
# FULL runs — and an old row with no entry field is one, since it was.
section("a part-way run is recorded, and kept out of the comparison")
_cfg = {"model": "m", "provider": "cloud"}
_full = ledger.row("full", ended="completed", stage="finished",
                   config=_cfg, entry="research")
_old = ledger.Row(run="old", ended="cancelled", stage="plan",
                  reached=ledger.stage_ordinal("plan"), config=_cfg)
_part = ledger.row("part", ended="completed", stage="finished", config=_cfg,
                   entry="geometry", instruction="make the handle 12 mm")
check("a row carries its entry and instruction",
      (_part.entry, _part.instruction) == ("geometry", "make the handle 12 mm"))
check("  and both survive the JSON round trip",
      ledger.Row(**json.loads(_part.to_json())).entry == "geometry")
check("an old row with no entry reads as a full run",
      ledger.full_runs([_old]) == [_old])
check("a part-way row is left out of full_runs", ledger.full_runs([_part]) == [])
_g = ledger.compare([_full, _old, _part])
check("compare groups only the full runs",
      len(_g) == 1 and _g[0].runs == 2, [g.runs for g in _g])
check("  so a part-way run cannot pull a median toward its entry",
      all(r.run != "part" for r in _g[0].rows))
check("an instruction is bounded like a brief",
      len(ledger.row("x", instruction="y" * 10_000).instruction)
      == ledger.MAX_BRIEF_CHARS)


# ═══════════════════════════════════════════════════════════════════════════
section("reasoning tokens are recorded, because NO_THINK cannot say")

# The default model reasons whatever `/no_think` says: measured 2026-10-08, a
# real planner call with the turn sent spent 10,487 of 11,875 completion
# tokens reasoning. So whether a run reasoned is read from the API's own
# count, and "not reported" stays distinct from zero.
from types import SimpleNamespace as _NS  # noqa: E402

import llm  # noqa: E402


def _reply(total, reasoning=None, details=True):
    usage = _NS(total_tokens=total,
                completion_tokens_details=(_NS(reasoning_tokens=reasoning)
                                           if details else None))
    return _NS(usage=usage, choices=[_NS(message=_NS(content="{}"))])


llm.reset_tokens()
with llm.usage_scope("designPlannerAgent"):
    llm.note_usage(_reply(48_011, 10_487))
    llm.note_usage(_reply(30_000, 2_000))
with llm.usage_scope("geometryAgent"):
    llm.note_usage(_reply(20_000, details=False))
_usage = llm.usage_by_agent()
check("an agent's reasoning tokens are summed from what the API reported",
      _usage["designPlannerAgent"].get("reasoning") == 12_487, _usage)
check("an agent no call reported reasoning for has NO count, not zero",
      "reasoning" not in _usage["geometryAgent"], _usage["geometryAgent"])
check("the run's reasoning total counts only what was reported",
      llm.total_reasoning(_usage) == 12_487)
check("and is None when nothing reported any",
      llm.total_reasoning({"a": {"calls": 1, "tokens": 5}}) is None)
_table = "\n".join(llm.format_usage_table(_usage))
check("the cost table has a reasoning column", " reasoning " in _table, _table)
check("  ...showing the count where it is known",
      any("designPlannerAgent" in ln and "12,487" in ln
             for ln in _table.splitlines()), _table)
check("  ...and a dash, not a zero, where it is not",
      any("geometryAgent" in ln and "—" in ln and " 0 " not in ln
          for ln in _table.splitlines()), _table)
_entry = ledger.row("20261008_000000", usage=_usage)
check("a ledger row carries the run's reasoning tokens",
      _entry.reasoning_tokens == 12_487, _entry.reasoning_tokens)
check("  ...and None when no call reported any",
      ledger.row("r", usage={"a": {"calls": 1, "tokens": 9}}).reasoning_tokens
      is None)
with tempfile.TemporaryDirectory() as _tmp:
    ledger.path(Path(_tmp)).write_text(json.dumps(
        {"run": "old", "tokens": 5, "config": {"model": "m"}}) + "\n")
    _old = ledger.read(Path(_tmp))
check("a row written before the field existed reads as unknown, not zero",
      _old and _old[0].reasoning_tokens is None, _old)
llm.reset_tokens()

# ═══════════════════════════════════════════════════════════════════════════
section("the benchmark condition, and the commit that ran it")
# ═══════════════════════════════════════════════════════════════════════════
# FRONTIER.md §4.5 asks for `condition` and `model` columns so benchmark rows
# stay comparable, and MAX-40 asks that an old row read as unknown, never as
# any condition. The removal of the object-specific tools (MAX-23) scores the
# same briefs before and after each step: `commit` is what tells them apart.

_saved = _os.environ.pop("AI_CAD_CONDITION", None)
try:
    check("an unset condition is the one agent's, B (the pipeline was removed)",
          ledger.config_now()["condition"] == "B")
    for _c in ("A", "K", "B", "B2", "D"):
        _os.environ["AI_CAD_CONDITION"] = _c
        check(f"AI_CAD_CONDITION={_c} is recorded as {_c}",
              ledger.config_now()["condition"] == _c)
    _os.environ["AI_CAD_CONDITION"] = "C"
    check("a condition outside the set is recorded as unknown, not refused",
          ledger.config_now()["condition"] == "unknown")
finally:
    _os.environ.pop("AI_CAD_CONDITION", None)
    if _saved is not None:
        _os.environ["AI_CAD_CONDITION"] = _saved

_old = {"model": "m", "provider": "cloud", "cad": "fusion"}
check("a row from before the column reads as unknown",
      ledger.condition_of(_old) == "unknown")
check("  ...never as the pipeline, though every such row was one",
      ledger.normalised(_old).get("condition") is None)
check("  ...and it groups apart from today's pipeline rows",
      ledger.config_key(_old) != ledger.config_key(dict(_old, condition="pipeline")))
check("  ...and says so when described", ledger.describe(_old) == "m [?]",
      ledger.describe(_old))
check("a benchmark condition is named", ledger.describe(dict(
    _old, condition="K")) == "m [K]")
check("the pipeline goes unsaid, as the default", ledger.describe(dict(
    _old, condition="pipeline")) == "m")
_conds = [ledger.Row(run=f"r{k}", stage="finished", reached=9, seconds=60.0,
                     config={"model": "m", "condition": c})
          for k, c in enumerate(("A", "A", "K", "K"))]
_groups = ledger.compare(_conds)
check("A and K on the same model are two configurations", len(_groups) == 2)
check("  ...labelled by condition", sorted(ledger.labels(_groups))
      == ["m [A]", "m [K]"], ledger.labels(_groups))
check("the model is recorded per run, beside the condition",
      _conds[0].config["model"] == "m" and "model" in ledger.config_now())

_head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                       capture_output=True, text=True).stdout.strip()
_now = ledger.commit_now()
check("a row records the commit that ran it",
      bool(_head) and _now.split("+")[0] == _head, f"{_now} vs {_head}")
check("  ...marked dirty exactly when the tree has changes",
      _now.endswith("+dirty") == bool(subprocess.run(
          ["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT,
          capture_output=True, text=True).stdout.strip()))
check("row() fills it in", ledger.row("c1", usage={}).commit == _now)
check("  ...or takes the one a benchmark runner passes",
      ledger.row("c2", usage={}, commit="abc1234").commit == "abc1234")
check("a row from before the column reads as no commit",
      ledger.Row().commit == "")
check("the commit is an outcome: two commits on one configuration still group",
      len(ledger.compare([
          ledger.Row(run="x", config={"model": "m", "condition": "pipeline"},
                     commit="aaa", stage="finished", reached=9),
          ledger.Row(run="y", config={"model": "m", "condition": "pipeline"},
                     commit="bbb", stage="finished", reached=9)])) == 1)
_dir = Path(tempfile.mkdtemp())
ledger.record(ledger.row("rt", usage={}, commit="abc1234",
                         config={"model": "m", "condition": "B2"}), _dir)
_back = ledger.read(_dir)[0]
check("both survive the round trip",
      (_back.commit, _back.config["condition"]) == ("abc1234", "B2"))

raise SystemExit(report(min_checks=166))
