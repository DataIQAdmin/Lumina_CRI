"""The one way Lumina talks to its language model: Ollama's OpenAI-compatible chat API on our own servers.

Every call goes through guard.model_url (internal addresses only) and guard.open_model (no redirects), so no
feature can send a prompt to an outside AI service by mistake. HTTP errors are raised as they come
(urllib.error.HTTPError, URLError, TimeoutError) and guard.OutsideNetwork; each feature turns them into its own
message for the screen.
"""

import json
import urllib.request

from django.conf import settings

from .guard import model_url, open_model

MAX_BYTES = 2 * 1024 * 1024  # one answer; anything bigger is not a chat reply


def post(payload, timeout=None):
    """POST one chat/completions request and return the decoded JSON response. `model` defaults to LLM_MODEL."""
    payload = {"model": settings.LLM_MODEL, **payload}
    headers = {"Content-Type": "application/json", "User-Agent": "Lumina-CRI"}
    if settings.LLM_API_KEY.strip():
        headers["Authorization"] = f"Bearer {settings.LLM_API_KEY.strip()}"
    request = urllib.request.Request(model_url("chat/completions"), data=json.dumps(payload).encode(),
                                     method="POST", headers=headers)
    with open_model(request, timeout=timeout or settings.LLM_TIMEOUT_SECONDS) as response:
        return json.loads(response.read(MAX_BYTES))


def reachable(timeout=2):
    """True when the model server answers its model list in time. Sends nothing but the request itself."""
    if not settings.LLM_ENABLED:
        return False
    headers = {"User-Agent": "Lumina-CRI"}
    if settings.LLM_API_KEY.strip():
        headers["Authorization"] = f"Bearer {settings.LLM_API_KEY.strip()}"
    try:
        with open_model(urllib.request.Request(model_url("models"), headers=headers), timeout=timeout) as response:
            return 200 <= response.status < 300
    except Exception:  # down, slow or refused: all mean "not available now"
        return False


def chat(messages, tools=None, temperature=0.1):
    """The model's next message: {"role": "assistant", "content": "...", "tool_calls": [...]?}."""
    # A cap on the answer's length: on a CPU each word takes time, and answers should be short anyway.
    payload = {"messages": messages, "temperature": temperature, "max_tokens": settings.LLM_MAX_TOKENS}
    if tools:
        payload["tools"] = tools
    return post(payload)["choices"][0]["message"]


def chat_stream(messages, tools=None, temperature=0.1, timeout=None):
    """The model's next message as it is written: yields each delta ({"content": "..."} and/or {"tool_calls":
    [...]}), from the server-sent events of a streamed chat/completions request. Same guard as post()."""
    payload = {"model": settings.LLM_MODEL, "messages": messages, "temperature": temperature, "stream": True,
               "max_tokens": settings.LLM_MAX_TOKENS}
    if tools:
        payload["tools"] = tools
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream", "User-Agent": "Lumina-CRI"}
    if settings.LLM_API_KEY.strip():
        headers["Authorization"] = f"Bearer {settings.LLM_API_KEY.strip()}"
    request = urllib.request.Request(model_url("chat/completions"), data=json.dumps(payload).encode(),
                                     method="POST", headers=headers)
    read = 0
    with open_model(request, timeout=timeout or settings.LLM_TIMEOUT_SECONDS) as response:
        for raw in response:  # one server-sent event line at a time; the timeout applies to each read
            read += len(raw)
            if read > MAX_BYTES:
                raise ValueError("The model's answer is too long.")
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                return
            choices = json.loads(data).get("choices") or []
            if choices and choices[0].get("delta"):
                yield choices[0]["delta"]
