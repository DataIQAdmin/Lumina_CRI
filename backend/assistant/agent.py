"""One question to Lumina Assistant: the model may call tools (tools.py) a few times, then answers.

The model runs on our own servers (ai/client.py refuses anything else). It sees only what the tools return for
the signed-in person. Earlier chat turns come from the browser as plain text; tool results are not kept.
"""

import json
import logging
import threading
import time
import urllib.error
from contextlib import contextmanager

from django.conf import settings

from ai import client
from ai.guard import OutsideNetwork

from . import tools as toolbox
from .followup import context_note, suggestions
from .prompts import system_prompt
from .router import quick_answer, spot_answer

log = logging.getLogger(__name__)

MAX_STEPS = 5  # rounds of tool calls before the model must answer
MAX_CALLS_PER_STEP = 3
MAX_QUESTION = 1000
MAX_TURNS = 8


class AssistantError(Exception):
    """No answer could be given. The message is safe to show on screen."""


def _history(history):
    turns = []
    for item in (history or [])[-MAX_TURNS:]:
        if isinstance(item, dict) and item.get("role") in ("user", "assistant"):
            text = str(item.get("text") or "").strip()[:MAX_QUESTION]
            if text:
                turns.append({"role": item["role"], "content": text})
    return turns


@contextmanager
def _model_errors():
    """Turn the model server's failures into an AssistantError with a message for the screen."""
    try:
        yield
    except OutsideNetwork as exc:
        log.error("Assistant: refused model address: %s", exc)
        raise AssistantError(str(exc)) from exc
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:300].decode("utf-8", "replace")
        log.warning("Assistant: HTTP %s from the model: %s", exc.code, detail)
        if exc.code in (400, 404) and "model" in detail.lower():
            raise AssistantError(f"The AI model {settings.LLM_MODEL!r} is not available on the AI server.") from exc
        raise AssistantError(f"The assistant did not answer (HTTP {exc.code}). Please try again.") from exc
    except (urllib.error.URLError, TimeoutError, KeyError, IndexError, ValueError) as exc:
        log.warning("Assistant: no answer from the model: %r", exc)
        raise AssistantError("The assistant did not answer (no connection to the AI server). Please try "
                             "again.") from exc


def _reply(messages, offered, stream):
    """Yields ("delta", text) while the model writes (stream only), then ("message", the whole message)."""
    tools = [t.schema() for t in offered] or None
    with _model_errors():
        if not stream:
            yield "message", client.chat(messages, tools=tools)
            return
        content, calls = [], {}
        for delta in client.chat_stream(messages, tools=tools):
            if delta.get("content"):
                content.append(delta["content"])
                yield "delta", delta["content"]
            for part in delta.get("tool_calls") or []:
                # Tool calls arrive in pieces: the name once, the JSON arguments in chunks, keyed by index.
                call = calls.setdefault(part.get("index", len(calls)),
                                        {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                call["id"] = part.get("id") or call["id"]
                function = part.get("function") or {}
                call["function"]["name"] = function.get("name") or call["function"]["name"]
                arguments = function.get("arguments")
                if isinstance(arguments, dict):  # some servers send the whole object at once
                    arguments = json.dumps(arguments)
                call["function"]["arguments"] += arguments or ""
    message = {"role": "assistant", "content": "".join(content)}
    if calls:
        message["tool_calls"] = [calls[i] for i in sorted(calls)]
    yield "message", message


STATUS = {
    "find_customer": "Searching customers", "get_customer": "Reading the customer record",
    "get_briefing": "Preparing the briefing", "count_customers": "Counting customers",
    "data_quality_summary": "Checking data quality", "open_work": "Checking open work",
    "list_sources": "Checking source systems", "customers_with_several": "Counting customers with several accounts",
    "customer_totals": "Counting customers", "customers_by_activity": "Counting active customers", "find_customers": "Filtering customers", "search_source_data": "Searching the source data", "customer_interactions": "Reading conversations",
    "explain_trust": "Checking the trust score", "compare_customers": "Comparing customers",
    "customer_trends": "Checking dates", "column_search": "Reading the source data", "customers_by_place": "Finding customers by place", "describe_table": "Reading the table profile",
}


def events(user, question, history=None, org="", stream=True, context=None):
    """The answer as events, for the streaming endpoint:
      {"type": "status", "text": "Searching customers"}   a tool is being run
      {"type": "delta", "text": "..."}                     more of the answer
      {"type": "reset"}                                    drop the text shown so far (the model chose a tool)
      {"type": "done", "answer", "tools", "people", "quick"?}
    Raises AssistantError (before or between events) when no answer can be given."""
    question = str(question or "").strip()[:MAX_QUESTION]
    if not question:
        raise AssistantError("Type a question.")
    quick = quick_answer(user, question, context)  # common questions and follow-ups: straight from the data
    if quick is None and not settings.LLM_ENABLED:
        quick = spot_answer(user, question, context)  # no model: any wording that names one customer
    if quick is not None:
        yield {"type": "delta", "text": quick["answer"]}
        yield {"type": "done", **quick}
        return
    if not settings.LLM_ENABLED:
        raise AssistantError("That question needs the AI model, which is not set up yet. Quick questions work: "
                             "\"brief me on <name>\", \"KYC status of <name>\", \"trust score of <name>\", "
                             "\"find <name>\", \"what is waiting\", \"data quality\".")
    offered = toolbox.tools_for(user)
    note = context_note(context)  # what "them" or "the first one" refers to
    messages = [{"role": "system", "content": system_prompt(org)}, *_history(history),
                *([{"role": "system", "content": note}] if note else []), {"role": "user", "content": question}]
    called, people = [], []

    def finish(reply):
        found = sorted(set(people))
        done = {"type": "done", "answer": str(reply.get("content") or "").strip() or "I could not find an answer.",
                "tools": called, "people": found,
                "context": {"people": found[:10], **({"person": found[0]} if len(found) == 1 else {})}
                if found else (context or {})}
        done["suggestions"] = suggestions(done)
        from .rawview import source_line

        done["source"] = source_line(called)
        return done

    for _ in range(MAX_STEPS):
        shown = False
        for kind, value in _reply(messages, offered, stream):
            if kind == "delta":
                shown = True
                yield {"type": "delta", "text": value}
            else:
                reply = value
        calls = reply.get("tool_calls") or []
        if not calls:
            yield finish(reply)
            return
        if shown:
            yield {"type": "reset"}
        messages.append({"role": "assistant", "content": reply.get("content") or "", "tool_calls": calls})
        for call in calls[:MAX_CALLS_PER_STEP]:
            function = call.get("function") or {}
            name = str(function.get("name") or "")
            yield {"type": "status", "text": STATUS.get(name, "Looking it up")}
            text, about = toolbox.run(user, name, function.get("arguments"), offered)
            called.append(name)
            people += about
            messages.append({"role": "tool", "tool_call_id": call.get("id") or f"call_{len(called)}",
                             "name": name, "content": text})
    # Out of steps: ask for an answer from what was found, with no more tools.
    messages.append({"role": "user", "content": "Answer now with what you found, without calling tools."})
    for kind, value in _reply(messages, [], stream):
        if kind == "delta":
            yield {"type": "delta", "text": value}
        else:
            reply = value
    yield finish(reply)


def answer(user, question, history=None, org="", context=None):
    """{answer, tools: [names called], people: [customer IDs looked at], quick?: True when no model was used,
    context: what a follow-up may refer to}."""
    for event in events(user, question, history, org, stream=False, context=context):
        if event["type"] == "done":
            return {k: v for k, v in event.items() if k != "type"}
    raise AssistantError("I could not find an answer.")


# The model reads the instructions and tool list (about 2,000 tokens) before every answer. On a CPU that takes a
# minute, but the model server keeps what it read last, so the same start costs almost nothing the next time.
# warm() has it read them while the person is still typing. Once per few minutes per tool set is enough.
WARM_EVERY = 240  # seconds; the model server forgets after about 5 idle minutes
_warmed = {}
_warm_lock = threading.Lock()


def warm(user, org=""):
    """Start reading the instructions and tools this person's questions will use, in the background. Returns
    False if they were read recently or the model is off."""
    if not settings.LLM_ENABLED:
        return False
    offered = toolbox.tools_for(user)
    key = (org, tuple(t.name for t in offered))
    now = time.monotonic()
    with _warm_lock:
        if now - _warmed.get(key, -WARM_EVERY) < WARM_EVERY:
            return False
        _warmed[key] = now
    messages = [{"role": "system", "content": system_prompt(org)}, {"role": "user", "content": "hi"}]
    tools = [t.schema() for t in offered]

    def read():
        try:
            client.post({"messages": messages, "tools": tools, "max_tokens": 1, "temperature": 0})
        except Exception as exc:  # warming is only a speed-up; a failure must never reach the user
            log.info("Assistant warm-up failed: %r", exc)
            with _warm_lock:
                _warmed.pop(key, None)

    threading.Thread(target=read, name="assistant-warm", daemon=True).start()
    return True
