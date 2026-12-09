"""A scripted run of the one agent's tools, for the tests.

The one agent's model loop (`one_agent.turn`) went with the Mac app and the
terminal UI (MCP_ONLY.md): over MCP the CLIENT is the model, and the server
opens a run (`begin_turn`, `_metered_run`, `_Run`, `start_stage`), hands each
tool call to `_Run.dispatch` and closes it (`conclude`). The tests that drove
`_Run` through that loop with a scripted model drive it here, the same way:
`turn` opens the run as `athena_mcp._open` does, asks the scripted client
(`_scripted_model.FakeClient`) for the next message, dispatches every tool call
in it in order, and hands the results back as `tool_result` blocks, so
`client.requests` still records what each "call" was sent. Nothing here is
product code; it is the shape of a client, scripted.
"""

from __future__ import annotations

import json

import agent_tools
import llm
import one_agent
import runtime

#: The scripted calls a run may make before it is stopped.
MAX_CALLS = 80


def _picture_block(path):
    """A picture a tool left, as an image block, or None."""
    if not path:
        return None
    try:
        raw = open(path, "rb").read()
    except OSError:
        return None
    mime = llm.image_mime(raw[:32])
    if mime is None:
        return None
    import base64
    return {"type": "image", "source": {"type": "base64", "media_type": mime,
                                        "data": base64.b64encode(raw).decode("ascii")}}


def _result(call_id, text, bad, picture=None):
    content = [picture, {"type": "text", "text": text}] if picture else text
    block = {"type": "tool_result", "tool_use_id": call_id, "content": content}
    if bad:
        block["is_error"] = True
    return block


def turn(pl, user_input: str, history: list, sess, client, reference_image=None,
         tools=None):
    """One scripted run: `(LeadResult, state)`. *client* answers each call."""
    ctx, new_design = one_agent.begin_turn(pl, user_input, sess, reference_image)
    with runtime._metered_run(ctx.brief, reference_image, session=sess, ctx=ctx,
                              clean_document=new_design) as run:
        state = one_agent._Run(pl, ctx, run, sess)
        state.history = list(history or [])
        one_agent.start_stage(pl, ctx)
        said = _loop(state, user_input, client, tools)
        one_agent.conclude(pl, state, ctx)
        run.summary = state.summary or said
    if not state.actions and not state.finished:
        return runtime.LeadResult("chat", run.summary, tool="chat"), state
    return runtime.LeadResult("run", run.summary, tool="one_agent"), state


def _loop(state, user_input, client, tools=None) -> str:
    messages: list = [{"role": "user", "content": [{"type": "text",
                                                     "text": "USER:\n" + user_input}]}]
    tool_list = tools if tools is not None else one_agent.tools()
    said = ""
    while state.calls < MAX_CALLS and not state.finished:
        llm.raise_if_cancelled()
        # As the removed loop did: a spent run budget stops the run BEFORE the
        # next call is bought (`runtime._check_budget`; test_budget relies on it).
        runtime._check_budget("one_agent")
        state.calls += 1
        with client.messages.stream(model="scripted", system=one_agent.system_text(),
                                    tools=tool_list, messages=messages) as stream:
            message = stream.get_final_message()
        texts = [b.text for b in message.content if getattr(b, "type", "") == "text"]
        calls = [b for b in message.content if getattr(b, "type", "") == "tool_use"]
        state.run.log(one_agent.AGENT, {"call": state.calls},
                      {"stop_reason": message.stop_reason,
                       "content": json.loads(json.dumps(
                           message.content, default=lambda o: dict(vars(o))))})
        if texts:
            said = "\n".join(texts)
            runtime.emit("thought", text=said)
        messages.append({"role": "assistant", "content": message.content})
        if not calls:
            return said
        results = []
        for call in calls:
            text, bad = state.dispatch(call)
            limit = agent_tools.RESULT_CHARS.get(call.name, one_agent.RESULT_CHARS)
            picture = (_picture_block(state.take_picture())
                       if call.name in ("look", "photo") else None)
            # sized as a client with a limit would: a `Sized` answer's own
            # shorter form (its summary kept), else clipped (FULL_ANSWERS.md §1)
            shorter = None
            if call.name == "simulate" and isinstance(call.input, dict):
                shorter = (one_agent.PRINT_CHARS if call.input.get("query") == "print"
                           else one_agent.SIMULATE_CHARS)
            results.append(_result(call.id, one_agent.fit(text, limit, shorter), bad, picture))
        messages.append({"role": "user", "content": results})
    if not state.finished:
        state.summary = (f"Stopped after {state.calls} call(s) without `done`; "
                         f"the part is as it stands.")
    return said
