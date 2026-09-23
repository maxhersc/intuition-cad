"""A transient gateway failure does not kill a run.

`20260917_204626` died 26 minutes in on `503 - Service temporarily overloaded`,
`20260821_121808` on `Connection error.` — each after the `openai` client's own
seconds-long backoff was spent. `llm.call_with_gateway_retry` is one bounded
layer on top: wait tens of seconds, try again, and only for failures that a
minute can plausibly change.

Every case uses the REAL `openai` exception types, built the way the SDK builds
them (an `httpx.Response` carrying the status), because the classifier reads
`status_code` off them and a hand-rolled stand-in would test a different
attribute. The sleep is replaced, so nothing here waits, and no model is ever
called — the client is a fake that raises or answers on a script.

Every check was confirmed to fail with its mechanism reverted; the list is at
the bottom of the module.
"""

import dataclasses
import sys
import types

import openai

# The openai SDK's own httpx — it is what builds these exceptions' responses,
# and reaching it through the SDK keeps this test from adding a dependency
# requirements.txt does not list.
httpx = sys.modules["httpx"]

from _harness import check, report, section

import budget as run_budget
import llm
import pipeline
import providers

#: The hooks as pipeline left them at import — captured BEFORE any case below
#: replaces them, so the wiring check reads what import did and not what this
#: module's own `restore()` put back.
IMPORT_NOTE_HOOK = llm._retry_note_hook
IMPORT_REMAINING_HOOK = llm._retry_remaining_hook

URL = "https://integrate.api.nvidia.com/v1/chat/completions"
REQ = httpx.Request("POST", URL)

#: The cloud provider with the default waits, whatever this machine's env says.
CLOUD = dataclasses.replace(llm.CLOUD,
                            gateway_retry_waits=providers.GATEWAY_RETRY_WAITS)


def status_error(code: int, msg: str = ""):
    """What the SDK raises for *code*, built the way the SDK builds it."""
    resp = httpx.Response(code, request=REQ)
    msg = msg or f"Error code: {code}"
    classes = {429: openai.RateLimitError, 404: openai.NotFoundError,
               400: openai.BadRequestError, 401: openai.AuthenticationError,
               403: openai.PermissionDeniedError,
               422: openai.UnprocessableEntityError}
    cls = classes.get(code)
    if cls is None:
        cls = openai.InternalServerError if code >= 500 else openai.APIStatusError
    return cls(msg, response=resp, body=None)


def ok_response(text="ok", tokens=11):
    return types.SimpleNamespace(
        choices=[types.SimpleNamespace(
            message=types.SimpleNamespace(content=text, model_extra={}))],
        usage=types.SimpleNamespace(total_tokens=tokens))


class ScriptedClient:
    """Raises or answers in the order it was given; counts every attempt."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.attempts = 0
        self.chat = types.SimpleNamespace(
            completions=types.SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.attempts += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


slept: list[float] = []
notes: list[str] = []


def fake_sleep(seconds):
    slept.append(seconds)


def install(outcomes, provider=CLOUD, remaining=None):
    """Point llm at *provider* with a scripted client; return the client."""
    slept.clear()
    notes.clear()
    llm.use_provider(provider)
    client = ScriptedClient(outcomes)
    llm._client = client
    llm._retry_sleep = fake_sleep
    llm.set_gateway_retry_hooks(note=notes.append,
                                remaining=(lambda: remaining))
    llm.reset_cancel()
    return client


def restore():
    llm.use_provider(llm.CLOUD)
    llm._retry_sleep = llm.time.sleep
    llm.set_gateway_retry_hooks(note=IMPORT_NOTE_HOOK,
                                remaining=IMPORT_REMAINING_HOOK)
    llm.reset_cancel()


def call():
    """call_text_model, returning (text, exception)."""
    try:
        return llm.call_text_model("hi"), None
    except BaseException as exc:  # noqa: BLE001 — the test inspects it
        return None, exc


# ═══════════════════════════════════════════════════════════════════════════
section("what counts as transient is a whitelist")
# ═══════════════════════════════════════════════════════════════════════════

for code in (429, 502, 503, 504):
    check(f"HTTP {code} is transient — the gateway saying 'not now'",
          llm.is_transient_gateway_error(status_error(code)))
for code in (400, 401, 403, 404, 410, 422, 500):
    check(f"HTTP {code} is not — a request, key or MODEL problem",
          not llm.is_transient_gateway_error(status_error(code)))
check("a connection error is transient",
      llm.is_transient_gateway_error(openai.APIConnectionError(request=REQ)))
check("a TIMEOUT is not, although it subclasses APIConnectionError",
      isinstance(openai.APITimeoutError(request=REQ), openai.APIConnectionError)
      and not llm.is_transient_gateway_error(openai.APITimeoutError(request=REQ)))
check("an ordinary Python error is not",
      not llm.is_transient_gateway_error(ValueError("boom")))


# ═══════════════════════════════════════════════════════════════════════════
section("the waits belong to the provider, and the env can move them")
# ═══════════════════════════════════════════════════════════════════════════

check("the default is two waits, 30 s then 90 s",
      providers.GATEWAY_RETRY_WAITS == (30.0, 90.0))
check("the cloud provider carries the env-resolved waits",
      llm.CLOUD.gateway_retry_waits == providers.gateway_retry_waits())
check("the local provider carries none — a local failure is real",
      providers.local().gateway_retry_waits == ())
check("'30,90' parses", providers.gateway_retry_waits("30,90") == (30.0, 90.0))
check("'5' is one retry", providers.gateway_retry_waits("5") == (5.0,))
for off in ("0", "off", "none", "0,0"):
    check(f"{off!r} turns the layer off", providers.gateway_retry_waits(off) == ())
check("an unreadable value keeps the default rather than silently dropping it",
      providers.gateway_retry_waits("thirty") == providers.GATEWAY_RETRY_WAITS)
check("a negative entry is a typo, and keeps the default rather than going off",
      providers.gateway_retry_waits("-30,-90") == providers.GATEWAY_RETRY_WAITS)
check("a zero inside a list is dropped",
      providers.gateway_retry_waits("0,10") == (10.0,))
check("a runaway list is capped at four",
      len(providers.gateway_retry_waits("1,1,1,1,1,1,1")) == 4)
check("unset means the default",
      providers.gateway_retry_waits("") == providers.GATEWAY_RETRY_WAITS)


# ═══════════════════════════════════════════════════════════════════════════
section("a 503 is waited out, and the call succeeds")
# ═══════════════════════════════════════════════════════════════════════════

try:
    client = install([status_error(503, "Service temporarily overloaded"),
                      ok_response("fine")])
    llm.reset_tokens()
    with llm.usage_scope("geometryAgent"):
        text, exc = call()
    row = llm.usage_by_agent().get("geometryAgent", {})
    check("the second attempt's answer comes back", text == "fine", repr(exc))
    check("  ...after exactly two attempts", client.attempts == 2, client.attempts)
    check("  ...having waited the first wait, 30 s", sum(slept) == 30.0, sum(slept))
    check("  ...in short slices, so /stop is never more than a poll away",
          max(slept) <= llm._RETRY_POLL_SECONDS, max(slept))
    check("  ...and the user was told why the run went quiet",
          len(notes) == 1 and "30 s" in notes[0] and "503" in notes[0], notes)
    check("a retried call is still ONE agent call in the cost table",
          row.get("calls") == 1, row)
    check("  ...with its tokens counted once", row.get("tokens") == 11, row)
    check("  ...and its seconds filed under the agent that made it",
          row.get("seconds", -1) >= 0.0, row)

    client = install([openai.APIConnectionError(request=REQ),
                      status_error(429), ok_response("third")])
    text, exc = call()
    check("a connection error then a 429 are both waited out",
          text == "third" and client.attempts == 3, (client.attempts, exc))
    check("  ...the second wait is the longer one: 30 + 90",
          sum(slept) == 120.0, sum(slept))
finally:
    restore()


# ═══════════════════════════════════════════════════════════════════════════
section("a permanent failure is raised at once")
# ═══════════════════════════════════════════════════════════════════════════

try:
    for code in (404, 410, 400):
        client = install([status_error(code, f"code {code} here"),
                          ok_response()])
        text, exc = call()
        check(f"HTTP {code} fails on the first attempt with no wait",
              isinstance(exc, llm.PipelineError) and client.attempts == 1
              and not slept, (client.attempts, slept, exc))
        check(f"  ...naming what the gateway said ({code})",
              exc is not None and f"code {code} here" in str(exc), exc)

    client = install([openai.APITimeoutError(request=REQ), ok_response()])
    text, exc = call()
    check("a TIMEOUT is not retried — it has already cost up to 25 minutes",
          isinstance(exc, llm.PipelineError) and client.attempts == 1
          and not slept, (client.attempts, slept))
    check("  ...and the cause is the SDK's own timeout error",
          isinstance(getattr(exc, "__cause__", None), openai.APITimeoutError))
finally:
    restore()


# ═══════════════════════════════════════════════════════════════════════════
section("exhausted means the original error")
# ═══════════════════════════════════════════════════════════════════════════

try:
    errors = [status_error(503, "Service temporarily overloaded")
              for _ in range(3)]
    client = install(list(errors) + [ok_response()])
    text, exc = call()
    check("three 503s in a row: 1 attempt + 2 retries, then it stops",
          client.attempts == 3, client.attempts)
    check("  ...having waited 30 then 90", sum(slept) == 120.0, sum(slept))
    check("  ...raising the same PipelineError the caller always saw",
          isinstance(exc, llm.PipelineError)
          and "NVIDIA API request failed" in str(exc)
          and "Service temporarily overloaded" in str(exc), exc)
    check("  ...caused by the gateway's own error, not a wrapper of ours",
          getattr(exc, "__cause__", None) is errors[2])
    check("  ...with one notice per retry, no more",
          len(notes) == 2 and "retry 1 of 2" in notes[0]
          and "retry 2 of 2" in notes[1], notes)
finally:
    restore()


# ═══════════════════════════════════════════════════════════════════════════
section("the local provider does not retry at the harness level")
# ═══════════════════════════════════════════════════════════════════════════

try:
    client = install([openai.APIConnectionError(request=REQ), ok_response()],
                     provider=providers.local())
    text, exc = call()
    check("a refused localhost socket fails at once — the daemon is down",
          isinstance(exc, llm.PipelineError) and client.attempts == 1
          and not slept and not notes, (client.attempts, slept, notes))
finally:
    restore()


# ═══════════════════════════════════════════════════════════════════════════
section("a stop request ends the wait")
# ═══════════════════════════════════════════════════════════════════════════

try:
    client = install([status_error(503), ok_response()])

    def cancelling_sleep(seconds):
        slept.append(seconds)
        if len(slept) == 3:
            llm.request_cancel()

    llm._retry_sleep = cancelling_sleep
    text, exc = call()
    check("/stop during a 30 s wait raises PipelineCancelled",
          isinstance(exc, llm.PipelineCancelled), repr(exc))
    check("  ...within a poll of the request, not after the wait",
          len(slept) == 3 and sum(slept) < 1.0, slept)
    check("  ...and the call is not retried", client.attempts == 1,
          client.attempts)
finally:
    restore()


# ═══════════════════════════════════════════════════════════════════════════
section("a retry the run budget cannot afford is not started")
# ═══════════════════════════════════════════════════════════════════════════

try:
    client = install([status_error(503), ok_response()], remaining=20.0)
    text, exc = call()
    check("20 s left and a 30 s wait: the original error, no wait",
          isinstance(exc, llm.PipelineError) and client.attempts == 1
          and not slept, (client.attempts, slept))
    check("  ...and the user is told why it did not retry",
          len(notes) == 1 and "not retrying" in notes[0], notes)

    client = install([status_error(503), ok_response("fine")], remaining=600.0)
    text, exc = call()
    check("600 s left: the same failure IS retried", text == "fine", repr(exc))

    client = install([status_error(503), status_error(503), ok_response()],
                     remaining=None)
    text, exc = call()
    check("an unbounded run holds nothing back", client.attempts == 3, exc)
finally:
    restore()


# ═══════════════════════════════════════════════════════════════════════════
section("pipeline wires the budget and the notice")
# ═══════════════════════════════════════════════════════════════════════════

check("pipeline registers its remaining-clock reader at import",
      IMPORT_REMAINING_HOOK is pipeline._gateway_retry_remaining)
check("  ...and its notice", IMPORT_NOTE_HOOK is pipeline._gateway_retry_note)

pipeline.set_event_sink(None)
check("with no front end listening, pipeline declines the notice so llm prints it",
      pipeline._gateway_retry_note("x") is False)
printed = []
saved_print = llm.console.print
try:
    llm.console.print = lambda *a, **k: printed.append(a)
    llm.set_gateway_retry_hooks(note=IMPORT_NOTE_HOOK,
                                remaining=IMPORT_REMAINING_HOOK)
    llm._retry_note("gateway busy")
    check("  ...and llm does print it rather than dropping it",
          any("gateway busy" in str(a) for a in printed), printed)
finally:
    llm.console.print = saved_print

saved_budget, saved_spend = pipeline.BUDGET, pipeline._spend
try:
    pipeline.clear_budget()
    check("unmetered, the reader says 'no ceiling'",
          pipeline._gateway_retry_remaining() is None)
    pipeline.BUDGET = run_budget.Budget(seconds=100.0)
    spend = pipeline.start_budget()
    spend.started -= 90.0          # 90 s of a 100 s budget already gone
    left = pipeline._gateway_retry_remaining()
    check("metered, it reads the run's own remaining wall clock",
          left is not None and 9.0 <= left <= 10.5, left)

    # End to end: the REAL hooks, the real budget — a run with 10 s left must
    # not start a 30 s wait, and the notice reaches the front end.
    events = []
    pipeline.set_event_sink(events.append)
    slept.clear()
    llm.use_provider(CLOUD)
    client = ScriptedClient([status_error(503), ok_response()])
    llm._client = client
    llm._retry_sleep = fake_sleep
    try:
        pipeline.call_vision_model("review this", None)
        raised = None
    except llm.PipelineError as exc:
        raised = exc
    check("through pipeline, a retry past the budget is refused",
          raised is not None and client.attempts == 1 and not slept,
          (client.attempts, slept))
    check("  ...and the refusal reaches the event stream as a note",
          any(e.get("kind") == "note" and "not retrying" in e.get("text", "")
              for e in events), events)

    spend.started += 90.0          # plenty of budget again
    events.clear()
    client = ScriptedClient([status_error(502), ok_response("reviewed")])
    llm._client = client
    text = pipeline.call_vision_model("review this", None)
    check("with budget left, the same path waits and succeeds",
          text == "reviewed" and client.attempts == 2, client.attempts)
    check("  ...announcing the wait to the front end",
          any(e.get("kind") == "note" and "waiting 30 s" in e.get("text", "")
              for e in events), events)
finally:
    pipeline.BUDGET, pipeline._spend = saved_budget, saved_spend
    pipeline.set_event_sink(None)
    restore()

# Mutations confirmed to fail this module:
#   * 503 dropped from _TRANSIENT_STATUS
#   * the APITimeoutError exclusion removed (timeouts retried)
#   * APIStatusError treated as transient whatever the code
#   * the budget comparison removed (retry started past the budget)
#   * _wait_cancellably not calling raise_if_cancelled inside the loop
#   * call_text_model back on call_interruptibly (no retry layer at all)
#   * the local provider given the cloud waits
#   * the pipeline hook registration removed
#   * the retry counter not advancing (unbounded retries)

raise SystemExit(report(min_checks=64))
