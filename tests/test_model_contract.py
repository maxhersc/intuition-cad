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

from _harness import check, report, section

import llm
import model_bench
import pipeline


class FakeMessage:
    """The shape the OpenAI SDK returns; model_extra carries vendor fields."""

    def __init__(self, content=None, **extra):
        self.content = content
        self.model_extra = extra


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

raise SystemExit(report(min_checks=26))
