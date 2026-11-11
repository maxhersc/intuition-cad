"""What the harness requires of a model, and what it says when a model fails it.

Model choice here has been guesswork three times over: a default retired out
from under the pipeline (410), a documented model the account could not reach
(404), and a model that answers in 2 s and returns `content=None` because it is
a REASONING model. The third is the dangerous one — it looks like an outage,
not a misconfiguration, and the old error said only "NVIDIA API returned an
empty response".

Two things are checked here:
  1. `llm.message_text` names the cause, so the trap is diagnosed in one line;
  2. `model_bench`'s verdict is NOT STRICTER than what the pipeline accepts.
     That second one matters more. A bench that rejects a model the pipeline
     could happily use gives confidently wrong advice, and it already did —
     it used `strip_json_fence` while the pipeline uses `_loads_lenient`, and
     failed a 2.2 s model over a "Here is the JSON:" preamble the harness
     strips without complaint.
"""

import json
import os
import re

from _harness import ROOT, check, report, section

import llm
import model_bench

# This module measures the OpenAI-compatible (NVIDIA) call path, which is no
# longer the default (Claude is): put it in force for the whole module.
llm.use_provider(llm.CLOUD)
import pipeline
from _harness import install_script_builder  # noqa: E402
install_script_builder()  # a test-only builder that writes run_script


class FakeMessage:
    """The shape the OpenAI SDK returns; model_extra carries vendor fields."""

    def __init__(self, content=None, **extra):
        self.content = content
        self.model_extra = extra


class FakeChoice:
    """A `choices[0]` — carries finish_reason, which the verdicts now read."""

    def __init__(self, message, finish_reason="stop"):
        self.message = message
        self.finish_reason = finish_reason


class FakeResponse:
    def __init__(self, message):
        self.choices = [type("C", (), {"message": message})()]


def text_of(message):
    try:
        return llm.message_text(FakeResponse(message), "some/model"), None
    except llm.PipelineError as exc:
        return None, str(exc)


section("message_text — the ordinary case")
value, err = text_of(FakeMessage(content='  {"tool": "done"}  '))
check("content is returned, stripped", value == '{"tool": "done"}', err or "")
check("a reasoning trace ALONGSIDE real content is ignored",
      text_of(FakeMessage(content="answer", reasoning_content="thinking..."))[0]
      == "answer")

section("message_text — the reasoning-model trap")
# nvidia/llama-3.3-nemotron-super-49b-v1.5 does exactly this: 2.2s, empty
# content, the whole answer in reasoning_content. Every agent reads content.
value, err = text_of(FakeMessage(content=None,
                                 reasoning_content="Okay, the user wants JSON."))
check("an empty content with a reasoning trace raises", value is None)
check("  ...naming the model, so the message is actionable",
      "some/model" in (err or ""))
check("  ...saying it is a REASONING model, which is the actual cause",
      "REASONING model" in (err or ""))
check("  ...offering the /no_think escape",
      "/no_think" in (err or ""))
check("  ...and pointing at the tool that settles it",
      "model_bench.py" in (err or ""))
check("  ...quoting what it actually said, so it is verifiable",
      "Okay, the user wants JSON" in (err or ""))

# `reasoning` and `reasoning_content` are both sent by NVIDIA; either alone
# has to be enough, or the diagnosis silently degrades to the generic message.
for field in ("reasoning", "reasoning_content"):
    check(f"`{field}` alone is enough to diagnose it",
          "REASONING model" in (text_of(FakeMessage(**{field: "hm"}))[1] or ""))

section("message_text — empty with no trace at all")
value, err = text_of(FakeMessage(content="   "))
check("still raises rather than returning blank", value is None)
check("  ...but does NOT blame a reasoning model it has no evidence of",
      "REASONING model" not in (err or ""))
check("  ...and still says how to check the model",
      "model_bench.py" in (err or ""))

section("one empty reply is a sample, not the model")
# The default reasoning model answers in `content` on nearly every call, and
# now and then leaves it empty. A live Pi 5 run's builder did that once, at
# its 31st call, and the PipelineError ended a run that was building.


class _FakeCompletions:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), 0

    def create(self, **_kw):
        self.calls += 1
        return FakeResponse(self.replies[min(self.calls, len(self.replies)) - 1])


def _with_replies(replies):
    fake = _FakeCompletions(replies)
    client = type("Client", (), {"chat": type("Chat", (), {"completions": fake})()})()
    return fake, client


_saved_client = llm._get_client
try:
    _fake, _client = _with_replies([FakeMessage(content=None, reasoning_content="hm"),
                                    FakeMessage(content='{"tool": "done"}')])
    llm._get_client = lambda: _client
    try:
        _got = llm.call_text_model("p", model="some/model")
    except llm.PipelineError as exc:
        _got = f"raised: {exc}"
    check("an empty reply is asked once more, and its answer used",
          _got == '{"tool": "done"}' and _fake.calls == 2, (_got[:80], _fake.calls))
    _fake, _client = _with_replies([FakeMessage(content=None, reasoning_content="hm")])
    llm._get_client = lambda: _client
    try:
        llm.call_text_model("p", model="some/model")
        _raised = ""
    except llm.PipelineError as exc:
        _raised = str(exc)
    check("a model that ALWAYS answers empty is still diagnosed, after two",
          "REASONING model" in _raised and _fake.calls == 2, (_raised, _fake.calls))
    _fake, _client = _with_replies([FakeMessage(content="answer")])
    llm._get_client = lambda: _client
    check("a good first reply costs no second call",
          llm.call_text_model("p", model="some/model") == "answer"
          and _fake.calls == 1)
finally:
    llm._get_client = _saved_client

section("the /no_think escape has to EXIST, not just be recommended")
# The diagnosis above was unfollowable for as long as it stood. It told the
# user to send a "/no_think" system turn; call_text_model sent a single user
# message and nothing in the pipeline could send a system turn at all. So the
# one documented route from the measured bottleneck (52-212 s per call on the
# default against 2.2 s on a reasoning model) to a fix ended at a switch that
# did not exist.
_, reasoning_err = text_of(FakeMessage(content=None, reasoning_content="hm"))
check("the diagnosis names the env var, not just the concept",
      "NVIDIA_NO_THINK" in (reasoning_err or ""))
check("  ...and that var is one llm actually reads",
      "NVIDIA_NO_THINK" in (ROOT / "llm.py").read_text())

def messages_with(flag, prompt="p"):
    """`chat_messages` under an explicit NO_THINK, whatever the default is.

    These used to read the ambient default, which made them assertions about
    `.env` rather than about the mechanism — and when the default flipped to on
    (the shipped model is a reasoning model) two of them failed while the code
    they cover was working exactly as intended. A switch has to be tested in
    both positions by SETTING it; the default is a separate fact, pinned below.
    """
    was = llm.NO_THINK
    try:
        llm.NO_THINK = flag
        return llm.chat_messages(prompt)
    finally:
        llm.NO_THINK = was


check("with it off, no system turn is sent",
      messages_with(False) == [{"role": "user", "content": "p"}])

# The shipped default, which is a fact about the CONFIGURATION rather than about
# the mechanism above: NVIDIA_MODEL defaults to a REASONING model, and such a
# model answers in `reasoning_content` with `content` empty unless this turn is
# sent — so the two are one configuration and shipping half of it is a run that
# dies looking like an outage.
#
# Read out of llm.py's SOURCE, not by re-stating the fallback here. Writing
# `os.environ.get("NVIDIA_NO_THINK", "1")` in the test passes whatever llm.py is
# changed to, because the test then implements the default it claims to check —
# the same vacuity CLAUDE.md records for `probe_design`'s defaulted parameter.
# llm.NO_THINK itself cannot be read either: any `.env` in the checkout moves it.
LLM_SRC = (ROOT / "llm.py").read_text()
_no_think_default = re.search(
    r'os\.environ\.get\(\s*"NVIDIA_NO_THINK"\s*,\s*"([^"]*)"\s*\)', LLM_SRC)
check("llm.py's NO_THINK default is readable at all", _no_think_default is not None)
check("the shipped default sends the turn, because the shipped model needs it",
      bool(_no_think_default)
      and _no_think_default.group(1).strip().lower() in {"1", "true", "yes", "on"},
      _no_think_default.group(1) if _no_think_default else "unparseable")

# The model default and the three places it is documented, pinned together.
# Changing it meant hand-editing llm.py, .env.example, README.md and CLAUDE.md,
# and a doc still naming the retired default is precisely the false claim
# `test_contracts` exists to catch — here it is mechanical, because the default
# is a string both sides can be compared against.
_model_default = re.search(
    r'os\.environ\.get\(\s*"NVIDIA_MODEL"\s*,\s*\n?\s*"([^"]+)"\s*\)', LLM_SRC)
check("llm.py's MODEL default is readable at all", _model_default is not None)
if _model_default:
    shipped = _model_default.group(1)
    check("  ...and it is what llm actually resolved", llm.MODEL == shipped
          or "NVIDIA_MODEL" in os.environ, shipped)
    # The NVIDIA history moved from CLAUDE.md to the notes on 2026-11-11.
    for doc in ("README.md", ".env.example", "docs/notes/runtime-and-ui.md"):
        check(f"  ...and {doc} names that model, not a retired one",
              shipped in (ROOT / doc).read_text(), shipped)

turned_on = messages_with(True)
check("with it on, a system turn leads the message list",
      turned_on[0] == {"role": "system", "content": llm.NO_THINK_TURN},
      str(turned_on[0]))
check("  ...and the user's prompt still follows it, unchanged",
      turned_on[1] == {"role": "user", "content": "p"})
check("  ...it is exactly the string the bench measures, so the verdict "
      "transfers", model_bench.NO_THINK == llm.NO_THINK_TURN)
check("  ...and that string is the one the docs name",
      llm.NO_THINK_TURN == "/no_think")

# The vision path is the half most easily forgotten: it builds its own message
# list to attach the render. A reviewer thinking while the builders do not is
# a run whose two halves behave differently for no visible reason.
PIPELINE_SRC = (ROOT / "pipeline.py").read_text()
check("the vision call goes through the same builder",
      "messages = llm.chat_messages(content)" in PIPELINE_SRC)
check("  ...so no call site hand-rolls a user-only message list",
      'messages=[{"role": "user"' not in PIPELINE_SRC
      and 'messages=[{"role": "user"' not in (ROOT / "llm.py").read_text())

# Content parts, not a string — the vision path passes a list of parts. Asserted
# on the USER message rather than on the whole list, so it stays a statement
# about the parts surviving and not about whether a system turn precedes them.
parts = [{"type": "text", "text": "p"}, {"type": "image_url", "image_url": {}}]
check("a content-parts list is carried through untouched",
      messages_with(False, parts) == [{"role": "user", "content": parts}])
check("  ...and the system turn does not disturb them either",
      messages_with(True, parts)[-1] == {"role": "user", "content": parts}
      and len(messages_with(True, parts)) == 2)

check("the env var is documented where a user would set it",
      "NVIDIA_NO_THINK" in (ROOT / ".env.example").read_text())

section("the standing instructions are a cacheable system prefix")
# An OpenAI-compatible endpoint (prefix cache) reuses a PREFIX of the
# message list. Sent as one user string, an agent's 30-100 KB of instructions
# sat in front of the state and was a different message every call; split off
# into its own system message it is byte-identical from one call of an agent
# to the next. Driven through the REAL get_agent_decision against a client
# that records what it was sent, so the call site is what is asserted.
SENT = []


class _RecordingClient:
    class chat:
        class completions:
            @staticmethod
            def create(model, messages):
                SENT.append(messages)
                return FakeResponse(FakeMessage(
                    content='{"thought": "t", "tool": "chat", "message": "hi"}'))


_saved_client = llm._get_client
llm._get_client = lambda: _RecordingClient()
_was_nt = llm.NO_THINK
try:
    for flag in (True, False):
        llm.NO_THINK = flag
        SENT.clear()
        standing = pipeline._instructions("leadAgent")
        for state in ("STATE: Box 80 x 60 mm, step 3", "STATE: Lid 2 mm, step 9"):
            pipeline.get_agent_decision(
                "leadAgent", standing + pipeline._hr("STATE") + "\n" + state)
        sys_a = [m for m in SENT[0] if m["role"] == "system"]
        sys_b = [m for m in SENT[1] if m["role"] == "system"]
        check(f"[no_think={flag}] two calls with different state send an "
              "IDENTICAL system prefix", sys_a == sys_b and len(SENT) == 2)
        check(f"[no_think={flag}]   ...and it is the agent's instructions, verbatim",
              sys_a and sys_a[-1]["content"] == standing)
        check(f"[no_think={flag}]   ...the NO_THINK turn is first iff switched on",
              (sys_a[0]["content"] == llm.NO_THINK_TURN) == flag
              and len(sys_a) == (2 if flag else 1))
        users = [m["content"] for msgs in SENT for m in msgs if m["role"] == "user"]
        check(f"[no_think={flag}]   ...the state is in the user message only",
              "Box 80" in users[0] and "Lid 2" in users[1]
              and not any("Box 80" in m["content"] or "Lid 2" in m["content"]
                          for m in sys_a + sys_b))
        check(f"[no_think={flag}]   ...and the instructions are not sent twice",
              all(standing not in u for u in users))
    # The builder's sheet is NOT `_instructions` (the catalog is spliced in),
    # so run_builder holds its own prefix around the call; the outer one wins
    # when the prompt opens with it.
    SENT.clear()
    _sheet = "BUILDER SHEET with a catalog spliced in\n"
    with llm.static_prefix(_sheet):
        pipeline.get_agent_decision("leadAgent", _sheet + "STATE: step 4")
    check("an outer prefix the prompt opens with is the one sent as system",
          SENT and SENT[0][-2] == {"role": "system", "content": _sheet}
          and SENT[0][-1]["content"] == "STATE: step 4")
finally:
    llm._get_client = _saved_client
    llm.NO_THINK = _was_nt

check("a prompt that does not open with the prefix is sent whole",
      llm._split_static("repair this", "INSTRUCTIONS") == (None, "repair this"))
_parts = [{"type": "text", "text": "INSTR\nstate"}, {"type": "image_url"}]
_head, _rest = llm._split_static(_parts, "INSTR")
check("the vision path splits the first text part and keeps the image",
      _head == "INSTR" and _rest[0]["text"] == "state" and _rest[1] == _parts[1])
check("an explicit system= is honoured by chat_messages",
      llm.chat_messages("u", system="S")[-2:]
      == [{"role": "system", "content": "S"}, {"role": "user", "content": "u"}])
check("outside an agent call nothing is split (the prefix is restored)",
      llm.current_static_prefix() == "")

section("two tool calls in one reply — the shape that killed a run")
# Observed: "geometryAgent output was not valid JSON: Extra data: line 1
# column 876", identical on the first attempt and the repair. "Extra data"
# means a value parsed and then MORE followed — the model emitted two objects.
# The old fallback took the first `{` to the LAST `}`, which spans both and
# fails with the same error at the same offset, so the repair could not help
# and the run died on output that contained a perfectly good tool call.
DOUBLE = '{"thought":"a","tool":"get_state"}{"thought":"b","tool":"done"}'
try:
    json.loads(DOUBLE)
    plain_error = ""
except json.JSONDecodeError as exc:
    plain_error = str(exc)
check("the fixture really is the reported shape", "Extra data" in plain_error,
      plain_error or "(json.loads accepted it — wrong fixture)")

def tool_of(raw, agent="geometryAgent"):
    """The parsed tool, or the error text. Never raises.

    Breaking the object-selection makes parse_agent_output raise here, and an
    uncaught raise kills the module and takes every later assertion with it —
    which is the silent-vacuity failure the per-module floor exists to catch.
    A break has to produce a clean FAIL, not a crash.
    """
    try:
        return pipeline.parse_agent_output(raw, agent)["tool"]
    except Exception as exc:
        return f"<raised {type(exc).__name__}: {str(exc)[:60]}>"


check("the run now recovers instead of dying", tool_of(DOUBLE) == "get_state",
      f"got {tool_of(DOUBLE)} — want the FIRST call the agent made")
for label, raw, want in [
    ("a chatty object before the real call is skipped",
     '{"note":"here is my plan"}{"thought":"b","tool":"done"}', "done"),
    ("an object with an invalid tool is skipped for one that fits",
     '{"thought":"x","tool":"nonsense"}{"thought":"y","tool":"done"}', "done"),
    ("a call missing its required field is skipped too",
     '{"thought":"x","tool":"run_script"}{"thought":"y","tool":"done"}', "done"),
]:
    got = tool_of(raw)
    check(label, got == want, f"got {got}")

# The splitter counts braces, and a run_script call carries a whole Python
# program — braces, quotes and escapes included. Splitting inside it would
# hand Fusion a truncated script, which is worse than the error it replaces.
SCRIPT_WITH_BRACES = json.dumps({
    "thought": "t", "tool": "run_script",
    "script": 'd = {"a": 1}\nif d:\n    print(f"{d} }} not a brace")\n',
})
WANT_SCRIPT = json.loads(SCRIPT_WITH_BRACES)["script"]


def script_of(raw):
    try:
        return pipeline.parse_agent_output(raw, "scriptBuilderAgent").get("script")
    except Exception as exc:
        return f"<raised {type(exc).__name__}>"


check("a script full of braces and quotes survives intact",
      script_of(SCRIPT_WITH_BRACES) == WANT_SCRIPT,
      repr(script_of(SCRIPT_WITH_BRACES))[:70])

# ...and again where the SPLITTER actually has to run. Above, the whole string
# is valid JSON, so _candidate_objects returns before it ever counts a brace —
# the check passed with string-awareness deliberately disabled, which made it
# vacuous for the thing it was written to protect. Appending a second object
# forces the split, and now the braces inside the script must not fool it.
SPLIT_WITH_BRACES = SCRIPT_WITH_BRACES + '{"thought":"b","tool":"done"}'
check("  ...even when a second object forces the splitter to run",
      script_of(SPLIT_WITH_BRACES) == WANT_SCRIPT,
      repr(script_of(SPLIT_WITH_BRACES))[:70])

# Recovering from extra objects must not become "accept anything". Output with
# no object in it at all still has to fail, and say why.
for label, junk in [("prose only", "I am unable to help with that."),
                    ("an unclosed object", '{"thought":"t","tool":"done"'),
                    ("empty", "   ")]:
    try:
        pipeline.parse_agent_output(junk, "geometryAgent")
        raised = ""
    except Exception as exc:
        raised = str(exc)
    check(f"{label} still raises", bool(raised), raised[:70] or "(accepted!)")

section("the bench must not be stricter than the pipeline")
# Every string here is something a real model has emitted. If parse_agent_output
# accepts it, model_bench must call it OK — otherwise the bench recommends
# against models this system can actually use.
ACCEPTED_BY_PIPELINE = [
    ('bare object', '{"thought":"t","tool":"done","summary":"s"}'),
    ('fenced', '```json\n{"thought":"t","tool":"done","summary":"s"}\n```'),
    ('preamble then fence',
     'Here is the JSON object as requested:\n\n```\n'
     '{"thought":"t","tool":"done","summary":"s"}\n```'),
    ('trailing prose',
     '{"thought":"t","tool":"done","summary":"s"}\n\nLet me know if that helps.'),
]
for label, raw in ACCEPTED_BY_PIPELINE:
    try:
        pipeline.parse_agent_output(raw, "geometryAgent")
        pipeline_ok = True
    except Exception:
        pipeline_ok = False
    bench_ok, note = model_bench._verdict(FakeMessage(content=raw))
    check(f"pipeline accepts {label}", pipeline_ok)
    check(f"  ...and so does the bench, for {label}", bench_ok, note)

section("...but it must still reject what the pipeline cannot use")
for label, raw in [
    ("prose with no object", "I cannot help with that."),
    ("a JSON array", '[{"tool":"done"}]'),
    ("an object missing required keys", '{"thought":"t"}'),
]:
    ok, note = model_bench._verdict(FakeMessage(content=raw))
    check(f"the bench rejects {label}", not ok, note)

section("the bench diagnoses the reasoning model too")
ok, note = model_bench._verdict(FakeMessage(reasoning_content="thinking"))
check("a reasoning-only reply fails the bench", not ok)
check("  ...and is labelled as such, not as bad JSON", "REASONING MODEL" in note)

section("--design grades a plan with the checks the gate actually uses")
# CLAUDE.md's condition for changing the model default is "a real run, not the
# bench table", and it has never been met — so the default has stayed at
# 52-212 s a call and no logged run has reached the inspector. The half of
# "design judgement" that lives before the build is pure text, though: the real
# planner prompt in, design_checks.check_plan out. This tests the GRADER, which
# is the part that needs no API key.
from agents.designPlannerAgent import EXAMPLE_PLAN  # noqa: E402

GOOD = {
    "design_intent": {
        "archetype": "Desk mug with a rolled rim and a two-finger handle.",
        "stance": "Stands on XY, H95 x Ø85, 4 deg taper to a Ø72 foot.",
        "key_move": "The rim rolls outward and the handle answers its curve.",
        # Named by step 3, so the signature checks stay silent: this fixture's
        # whole job is to be a plan with NO blocking finding in it.
        "signature": "The handle's top is flattened over 20 mm as a thumb rest.",
        "function": {"mode": "none", "holds": "none"},
        "finishing": "R2 rim, R1.5 handle junction, 0.5 chamfer at the base.",
        "envelope_mm": {"width": 120, "depth": 85, "height": 95}},
    "parameters": [{"name": "wall", "value_mm": 3.5}],
    "steps": ["1. revolve the tapered half-profile", "2. shell, top face out",
              "3. sweep the handle, joined", "4. fillet R2 and chamfer R0.5"],
}
score, note = model_bench.grade_plan(GOOD, {"part": "mug"})
check("a clean plan scores zero blocking findings", score == 0, note)

score, note = model_bench.grade_plan(EXAMPLE_PLAN, {"part": "mug"})
check("the prompt's own example scores as a transcription", score > 0, note)
check("  ...and the note names the code, not just a count", "D2" in note)

score, note = model_bench.grade_plan(
    dict(GOOD, design_intent=dict(GOOD["design_intent"],
                                  envelope_mm={"width": 85, "depth": 85,
                                               "height": 240})),
    {"part": "mug"})
check("a mug at H/Ø 2.8 scores a proportion failure", score > 0, note)
check("  ...named as D9", "D9" in note)

for junk, why in [("not a dict", "a bare string"), (None, "nothing at all"),
                  ([1, 2], "a list")]:
    score, note = model_bench.grade_plan(junk, {"part": "mug"})
    check(f"{why} is scored as unusable rather than raising", score == 99, note)

check("the briefs cover more than one object family",
      len({spec.get("part") for _, spec in model_bench.DESIGN_BRIEFS}) >= 3)

section("a truncated answer is not a contract failure")
# Observed 2026-07-29. probe_design capped completions at max_tokens=2000 while
# `llm.py` caps nothing, so the cap measured the BENCH. On the real planner
# prompt `nvidia/nemotron-3-super-120b-a12b` reasons in prose inside `content`
# before emitting the object: the mug stopped at finish_reason='length' after
# exactly 2000 tokens, mid-word, and was reported as "not JSON" — while the
# short cube brief finished and passed. The tool that exists to settle the model
# decision was therefore condemning the fastest candidate for its own budget.
# Both verdicts now read finish_reason, so the two can never merge again.
TRUNCATED_PROSE = ("Let's compute some numbers for parameters:\n\n"
                   "body_dia: 80\nbody_height: 95\nwall: 3\nhandle_depth")
ok, note = model_bench._verdict_plan(
    FakeChoice(FakeMessage(content=TRUNCATED_PROSE), finish_reason="length"))
check("a truncated plan reply fails", not ok)
check("  ...and is named as truncation, not as bad JSON",
      "TRUNCATED" in note and "not a contract failure" in note)
ok, note = model_bench._verdict(
    FakeChoice(FakeMessage(content=TRUNCATED_PROSE), finish_reason="length"))
check("the contract probe says the same", not ok and "TRUNCATED" in note, note)
ok, note = model_bench._verdict(
    FakeChoice(FakeMessage(content=None), finish_reason="length"))
check("truncated before any content is distinguished from an empty reply",
      not ok and "TRUNCATED before any content" in note, note)

# The distinction has to cut BOTH ways: unparseable output from a model that
# ran to completion is still a real failure, and must not be excused as budget.
ok, note = model_bench._verdict_plan(
    FakeChoice(FakeMessage(content="I cannot help with that."),
               finish_reason="stop"))
check("prose from a model that FINISHED is still a contract failure",
      not ok and "TRUNCATED" not in note, note)
check("a complete plan still passes with the choice wrapper",
      model_bench._verdict_plan(
          FakeChoice(FakeMessage(content=json.dumps(GOOD)),
                     finish_reason="stop"))[0] is True)
check("a reply with no design_intent is rejected before grading",
      model_bench._verdict_plan(FakeMessage(content='{"thought":"t"}'))[0] is False)
check("  ...and a plan-shaped one is accepted",
      model_bench._verdict_plan(
          FakeMessage(content=json.dumps(GOOD)))[0] is True)

# ═══════════════════════════════════════════════════════════════════════════
section("the held-out briefs are never graded unless they are asked for")
# Meta-Harness's evolution loop is validation-only and reaches its test set
# exactly once, at an explicit finalisation, and its own test suite asserts
# that by checking `--test` never appears in the calls an ordinary run makes.
# The same risk is live here rather than hypothetical: CLAUDE.md records that
# `EXAMPLE_PLAN` was rewritten in response to what these very briefs returned,
# so the search set has been optimised against and a clean score on it can mean
# the tuning landed rather than that the planner improved.
#
# Driving `run_design_bench` with `probe_design` replaced, which is the only
# place a brief becomes a model call — asserting on DESIGN_BRIEFS alone would
# pass with the held-out set wired into the default path.

_probed: list[list] = []


def _fake_probe(client, model, no_think, briefs=None):
    _probed.append(list(model_bench.DESIGN_BRIEFS if briefs is None else briefs))
    return [(brief, 0, 1.0, "clean") for brief, _ in _probed[-1]]


_real_probe = model_bench.probe_design
model_bench.probe_design = _fake_probe
try:
    import io
    from contextlib import redirect_stdout

    held_out_texts = {brief for brief, _ in model_bench.HELD_OUT_BRIEFS}
    search_texts = {brief for brief, _ in model_bench.DESIGN_BRIEFS}

    check("the two sets are disjoint", not (held_out_texts & search_texts),
          str(held_out_texts & search_texts))
    check("  ...and the held-out set is not empty",
          len(model_bench.HELD_OUT_BRIEFS) >= 3)
    check("  ...and every held-out entry carries a spec dict",
          all(isinstance(spec, dict) and spec.get("part")
              for _, spec in model_bench.HELD_OUT_BRIEFS))

    _probed.clear()
    out = io.StringIO()
    with redirect_stdout(out):
        model_bench.run_design_bench(None, ["m"], {"m"}, False)
    ordinary = {b for batch in _probed for b, _ in batch}
    check("an ordinary --design run grades the search set",
          ordinary == search_texts, str(ordinary))
    check("  ...and touches NO held-out brief", not (ordinary & held_out_texts),
          str(ordinary & held_out_texts))
    check("  ...and says the score it just printed was tuned against",
          "SEARCH SET" in out.getvalue() and "--design --final" in out.getvalue())

    _probed.clear()
    out = io.StringIO()
    with redirect_stdout(out):
        model_bench.run_design_bench(None, ["m"], {"m"}, False, True)
    final = {b for batch in _probed for b, _ in batch}
    check("--final grades the held-out briefs", held_out_texts <= final,
          str(held_out_texts - final))
    check("  ...as well as the search set, not instead of it",
          search_texts <= final)
    check("  ...reported under their own heading",
          "HELD OUT" in out.getvalue())
    check("  ...and still refusing to call a graded plan a good part",
          "still run the thing" in out.getvalue())
finally:
    model_bench.probe_design = _real_probe

# Asserting `probe_design.__defaults__[-1] is None` is NOT this check: the
# parameter defaulting to None says nothing about which list None resolves to,
# and it passed with the default rewritten to `DESIGN_BRIEFS + HELD_OUT_BRIEFS`
# — the fake above reimplements that resolution, so the real function was never
# asked. This drives the real one with a client that refuses to answer, which
# is enough to see which briefs it walked.


class RefusingClient:
    """Every call raises, so no key is needed and no model is reached. The brief
    still appears in the row `probe_design` records for the failure."""

    class _Completions:
        def create(self, **kwargs):
            raise RuntimeError("no endpoint in a test")

    class _Chat:
        completions = None

    def __init__(self):
        self.chat = self._Chat()
        self.chat.completions = self._Completions()


walked = {brief for brief, *_ in model_bench.probe_design(
    RefusingClient(), "some/model", False)}
check("the real probe_design walks the search set by default",
      walked == search_texts, str(walked))
check("  ...and no held-out brief is in its default set",
      not (walked & held_out_texts), str(walked & held_out_texts))

# 36 = 2 + 8 + 3 + 10 + 8 + 3 + 2, counted per section against the
# source; +11 for the --design grader (1+2+2+3+1+1+1); +6 for the truncation
# section; +11 for the /no_think escape; +11 for the held-out split. Set from
# the verified count, not
# estimated down from a tripped floor — if this trips, something stopped
# running.
section("--vision probes the model the way the REVIEWERS actually call it")
# NVIDIA_VISION_MODEL was never benchmarked here — a grep for "vision" in
# model_bench.py returned nothing until this flag existed — while every model
# fix was scoped to NVIDIA_MODEL / NVIDIA_CODE_MODEL. The 2026-08-13 run is
# what made the gap concrete: analysisAgent and critiqueAgent cost 27 and 26
# MINUTES for ONE call each, both logging "Vision model unavailable", which is
# the signature of a call exhausting llm.py's retry budget (then max_retries=4,
# timeout=300.0) before degrading to the text path. Half that run's wall clock.

# The contract is the SAME one the text probe grades, because a review's output
# goes through `parse_agent_output` exactly like a builder's — a vision model
# that answers in prose fails a run, so it must fail here.
check("the vision probe requires the same JSON contract as the text probe",
      model_bench.REQUIRED_KEYS <= {"thought", "tool", "summary"}
      and "one JSON object" in model_bench.VISION_USER)
check("  ...and asks the model to describe what it SEES, so a model ignoring "
      "the image is visible in the answer",
      "in the image" in model_bench.VISION_USER)

# An image must actually be ATTACHED. A vision probe that sent text only would
# measure the fast path and report a model as healthy that stalls on every
# real review — the exact failure it exists to catch.
class _CapturingClient:
    """Records the messages it was handed, then refuses. No key, no endpoint."""

    def __init__(self):
        self.sent = []
        completions = type("C", (), {"create": self._create})()
        self.chat = type("Chat", (), {"completions": completions})()

    def _create(self, **kwargs):
        self.sent.append(kwargs)
        raise RuntimeError("no endpoint in a test")


_cap = _CapturingClient()
# Caught, never left to propagate: `probe_vision` re-raising instead of
# reporting ABORTS this module — zero FAIL lines, every check below silently
# skipped, caught only by the exit code. That is the same trap CLAUDE.md
# records for test_contracts' two-candidate check and for _safe_render in
# test_actions, and a mutation of exactly this line reproduced it here.
try:
    _ok, _seconds, _note = model_bench.probe_vision(
        _cap, "some/vision-model", "data:image/png;base64,AAAA", no_think=False)
except Exception as _exc:                                       # noqa: BLE001
    _ok, _seconds, _note = None, None, f"{type(_exc).__name__}: {_exc}"
check("a refused vision call is reported, not raised",
      _ok is False and "RuntimeError" in (_note or ""),
      _note if _ok is not None else f"it RAISED instead: {_note}")
check("  ...and it still times the attempt, since TIME is the failure here",
      isinstance(_seconds, float), f"got {type(_seconds).__name__}")
_content = _cap.sent[0]["messages"][-1]["content"] if _cap.sent else None
check("the probe sends a content-PARTS list, like call_vision_model does",
      isinstance(_content, list), str(_content)[:80])
check("  ...with the image actually attached",
      any(part.get("type") == "image_url" for part in (_content or [])),
      "a text-only probe would measure the fast path and prove nothing")
check("  ...and the text part alongside it",
      any(part.get("type") == "text" for part in (_content or [])))

# ONE sample, never --samples. A failing vision call is 25 minutes; repeating
# it turns characterising one bad candidate into most of an hour.
check("the vision probe takes no samples parameter",
      "samples" not in model_bench.probe_vision.__code__.co_varnames,
      "repeating a 25-minute failure is the cost this flag exists to avoid")

# Degradation, both directions. Pillow is optional everywhere else in this
# project and must be optional here; and a real render must be PREFERRED over
# a synthesized one, because latency scales with payload size and a 5 KB
# stand-in would flatter every candidate.
_saved_sheet, _saved_render = llm.REVIEW_SHEET_PATH, llm.RENDER_PATH
try:
    import tempfile
    from pathlib import Path as _Path
    _tmp = _Path(tempfile.mkdtemp(prefix="bench_vision_"))

    # POINT THE PATHS AT AN EMPTY DIRECTORY FIRST. This pair used to call
    # `_vision_image()` against the real ones, so "with no render on disk"
    # was never the state under test: on any machine that has run the
    # pipeline once there IS a render on disk, the function correctly
    # returned it, and the flatters assertion failed on a working checkout
    # while its sibling passed for the wrong reason. Establish the condition
    # rather than assuming a machine that has never built anything.
    llm.RENDER_PATH = _tmp / "no_iso.png"
    llm.REVIEW_SHEET_PATH = _tmp / "no_sheet.png"
    _url, _note = model_bench._vision_image()
    check("with no render on disk it synthesizes one rather than skipping",
          _url is not None and _url.startswith("data:image/"), _note)
    check("  ...and SAYS the timing flatters, so the number is not over-trusted",
          "flatters" in _note, _note)

    try:
        from PIL import Image as _Image
        _Image.new("RGB", (64, 64), (10, 20, 30)).save(_tmp / "iso.png", "PNG")
        _Image.new("RGB", (96, 96), (40, 50, 60)).save(_tmp / "sheet.png", "PNG")
        llm.RENDER_PATH = _tmp / "iso.png"
        llm.REVIEW_SHEET_PATH = _tmp / "missing.png"
        _u, _n = model_bench._vision_image()
        check("a real ISO render on disk is preferred over a synthesized one",
              "previous run" in _n and "SYNTHESIZED" not in _n, _n)
        llm.REVIEW_SHEET_PATH = _tmp / "sheet.png"
        _u, _n = model_bench._vision_image()
        check("  ...and the four-view review sheet outranks the ISO render",
              "review sheet" in _n,
              "the sheet is what the reviewers actually send — " + _n)
    except ImportError:
        check("Pillow absent — the real-render preference cannot be checked "
              "here, which is itself the documented degradation", True)
finally:
    llm.REVIEW_SHEET_PATH, llm.RENDER_PATH = _saved_sheet, _saved_render

section("a slip in the JSON with one reading is mended, not sent back to the model")
# 2026-10-10: the builder's output needed the repair pass — a whole model call
# — twice in one build, both times for a mechanical slip.
_MISSING_BRACE = """{
  "thought": "lip, join, notch",
  "tool": "run_actions",
  "actions": [
    {
      "action": "extrude_rectangle",
      "plan_step": 5,
      "args": {"body_name": "Lip", "length_mm": 47, "width_mm": 10,
               "height_mm": 0.8}
      ,
      {
        "action": "combine",
        "args": {"target_body": "Base", "tool_body": "Lip",
                 "operation": "join"},
      },
      {"action": "fillet_edges", "args": {"body_name": "Base",
                                          "radius_mm": 2}}
    ]
  }
}"""
_COMMENT = """{"thought": "notch", "tool": "run_actions", "actions": [
  {"action": "extrude_rectangle", "args": {"body_name": "N",
    "base_z_mm": "(0 - notch_depth)",  // outer face at Z=0
    "length_mm": 10, "width_mm": 6, "height_mm": 2, "operation": "cut"}}
  /* then the fillets */
]}"""
_mb = pipeline.parse_agent_output(_MISSING_BRACE, "geometryAgent")
check("a missing closing brace, typed at the end instead, is mended",
      [a["action"] for a in _mb["actions"]]
      == ["extrude_rectangle", "combine", "fillet_edges"]
      and _mb["actions"][0]["args"]["height_mm"] == 0.8, _mb)
_cm = pipeline.parse_agent_output(_COMMENT, "geometryAgent")
check("comments are dropped and the value before one is kept",
      _cm["actions"][0]["args"]["base_z_mm"] == "(0 - notch_depth)", _cm)
_url = pipeline._try_loads('{"a": "https://example.com/x", "b": [1, 2,],}')
check("  ...a // INSIDE a string is content, not a comment; trailing commas go",
      _url == {"a": "https://example.com/x", "b": [1, 2]}, _url)
for _bad in ('{"thought": "t", "tool": "run_actions", "actions": [ {"action" }',
             'not json at all', '{"thought": "t" "tool": "done"}'):
    try:
        pipeline.parse_agent_output(_bad, "geometryAgent")
        _ok = False
    except llm.PipelineError:
        _ok = True
    check(f"output with no certain reading still fails: {_bad[:40]!r}", _ok)
try:
    pipeline.parse_agent_output('{"thought": "t" "tool": "done"}', "geometryAgent")
    _reported = ""
except llm.PipelineError as _exc:
    _reported = str(_exc)
check("the original decoder error is what is reported, not the mend's",
      "Expecting ',' delimiter" in _reported, _reported)

section("arithmetic where a number belongs is evaluated; a run is not lost "
        "to one unreadable answer")
# 2026-10-10: a Pi 5 run lost its first plan, and the run with it, to an
# unreadable answer that its repair pass reproduced.
_ar = pipeline._try_loads('{"parameters": [{"name": "outer", "value_mm": 85 + 2*2.5}, '
                          '{"name": "h", "value_mm": (17+3)/2}, {"name": "n", "value_mm": -4}]}')
check("numbers-only arithmetic in a value is evaluated",
      [q["value_mm"] for q in _ar["parameters"]] == [90, 10, -4], _ar)
try:
    pipeline._try_loads('{"value_mm": board_length + 4}')
    _named_ok = False
except json.JSONDecodeError:
    _named_ok = True
check("  ...but an expression with a NAME in it is not guessed at", _named_ok)
_answers = iter(['{"thought": "t", "tool": "verdict", "pass": ', 'still not json',
                 '{"thought": "t", "tool": "verdict", "pass": true, "issues": []}'])
_saved_v, _saved_t = pipeline.call_vision_model, llm.call_text_model
pipeline.call_vision_model = lambda *a, **k: next(_answers)
llm.call_text_model = lambda *a, **k: next(_answers)
try:
    _fresh = pipeline.get_agent_decision("designReviewAgent", "review this")
finally:
    pipeline.call_vision_model, llm.call_text_model = _saved_v, _saved_t
check("an answer AND its repair both unreadable: one fresh answer is asked for",
      _fresh.get("pass") is True, _fresh)
_bad3 = iter(['{"a": 1 "b"}', '{"a": 2 "b"}', '{"a": 3 "b"}'])
pipeline.call_vision_model = lambda *a, **k: next(_bad3)
llm.call_text_model = lambda *a, **k: next(_bad3)
try:
    pipeline.get_agent_decision("designReviewAgent", "review this")
    _msg = ""
except llm.PipelineError as _e:
    _msg = str(_e)
finally:
    pipeline.call_vision_model, llm.call_text_model = _saved_v, _saved_t
check("  ...and if that fails too, the error QUOTES the line it choked on",
      "a fresh answer" in _msg and "near: '{\"a\": 1 \"b\"}'" in _msg, _msg)


raise SystemExit(report(min_checks=114))
