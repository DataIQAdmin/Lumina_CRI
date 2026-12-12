"""Lumina Assistant API (assistant/): questions about customers, answered by a model on our own servers."""

import json
import threading
import time
import logging

from django.conf import settings
from django.db import connection
from django.http import StreamingHttpResponse
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.response import Response

from ai.pii import scrub
from assistant.agent import AssistantError, answer, events, warm
from audit.models import AuditEvent
from audit.services import record

from .permissions import HasRole
from .throttles import AiThrottle

log = logging.getLogger(__name__)


def _context(request):
    """The last answer's context the browser sent back: filter words and customer IDs only. Anything else is
    dropped; customer IDs are only ever looked up as the person asking, so a forged one reveals nothing extra."""
    raw = request.data.get("context")
    if not isinstance(raw, dict):
        return None
    filters = raw.get("filters") if isinstance(raw.get("filters"), dict) else {}
    people = raw.get("people") if isinstance(raw.get("people"), list) else []
    return {"filters": {str(k)[:30]: str(v)[:60] for k, v in list(filters.items())[:15]},
            "people": [str(p)[:40] for p in people[:10]], "person": str(raw.get("person") or "")[:40],
            **{k: str(raw[k])[:6] for k in ("shown", "total") if raw.get(k) is not None},
            **({"insight": str(raw["insight"])[:30]} if raw.get("insight") else {}),
            **({"column": {k: str(raw["column"].get(k, ""))[:60] for k in ("name", "op", "value")}}
               if isinstance(raw.get("column"), dict) else {})}


@api_view(["POST"])
@permission_classes([HasRole])
@throttle_classes([AiThrottle])
def chat(request):
    """POST /api/assistant/chat/  {question, history?: [{role, text}]}  ->  {answer, people}
    Read-only: the assistant looks things up as the person asking and never changes data. Every question is
    audited with the tools used and the customers looked at; identity numbers in the question are masked there."""
    question = str(request.data.get("question") or "")
    history = request.data.get("history")
    org = getattr(getattr(request, "tenant", None), "name", "")
    cleaned, redacted = scrub(question.strip()[:500])
    started = time.monotonic()
    try:
        out = answer(request.user, question, history if isinstance(history, list) else None, org=org,
                     context=_context(request))
    except AssistantError as exc:
        record(request, AuditEvent.AI_REQUEST, target="assistant", feature="assistant", model=settings.LLM_MODEL,
               question=cleaned, redacted=redacted, outcome="error", error=str(exc)[:300], ms=_ms(started))
        return Response({"detail": str(exc)}, status=400)  # not 503: the screen reads 502-504 as "waking up"
    event = record(request, AuditEvent.AI_REQUEST, target=(",".join(out["people"]) or "assistant")[:100],
                   feature="assistant", model="none (quick answer)" if out.get("quick") else settings.LLM_MODEL,
                   question=cleaned, redacted=redacted, tools=out["tools"],
                   people=out["people"], outcome="ok", ms=_ms(started))
    return Response({"answer": out["answer"], "people": out["people"], "context": out.get("context") or {},
                     "event": event.id,  # the screen sends it back with a thumbs up or down
                     **{k: out[k] for k in ("suggestions", "chart", "source") if out.get(k)}})


@api_view(["POST"])
@permission_classes([HasRole])
@throttle_classes([AiThrottle])
def chat_stream(request):
    """POST /api/assistant/stream/  {question, history?}  ->  the answer as it is written, one JSON event per line
    (application/x-ndjson): {"type": "status"|"delta"|"reset", "text"?}, then {"type": "done", "people"} or
    {"type": "error", "detail"}. Same rules and audit as /api/assistant/chat/."""
    question = str(request.data.get("question") or "")
    history = request.data.get("history")
    history = history if isinstance(history, list) else None
    org = getattr(getattr(request, "tenant", None), "name", "")
    cleaned, redacted = scrub(question.strip()[:500])
    started = time.monotonic()

    def lines():
        def line(event):
            return json.dumps(event, ensure_ascii=False) + "\n"

        try:
            for event in events(request.user, question, history, org=org, stream=True, context=_context(request)):
                if event["type"] != "done":
                    yield line(event)
                    continue
                saved = record(request, AuditEvent.AI_REQUEST, target=(",".join(event["people"]) or "assistant")[:100],
                               feature="assistant",
                               model="none (quick answer)" if event.get("quick") else settings.LLM_MODEL,
                               question=cleaned, redacted=redacted, tools=event["tools"], people=event["people"],
                               outcome="ok", streamed=True, ms=_ms(started))
                yield line({"type": "done", "people": event["people"], "context": event.get("context") or {},
                            "event": saved.id,
                            **{k: event[k] for k in ("suggestions", "chart", "source") if event.get(k)}})
        except AssistantError as exc:
            record(request, AuditEvent.AI_REQUEST, target="assistant", feature="assistant", model=settings.LLM_MODEL,
                   question=cleaned, redacted=redacted, outcome="error", error=str(exc)[:300], streamed=True,
                   ms=_ms(started))
            yield line({"type": "error", "detail": str(exc)})
        except Exception:  # the response has started: report the failure in the stream, not as a 500
            log.exception("Assistant stream failed")
            yield line({"type": "error", "detail": "The assistant stopped unexpectedly. Please try again."})

    response = StreamingHttpResponse(lines(), content_type="application/x-ndjson")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"  # tell nginx-style proxies not to hold the answer back
    return response


def _ms(started):
    return round((time.monotonic() - started) * 1000)


RATINGS = ("up", "down")


@api_view(["POST"])
@permission_classes([HasRole])
def feedback(request):
    """POST /api/assistant/feedback/  {event, rating: "up" | "down", note?}  A thumbs up or down on one AI answer.
    Only the person who asked can rate it; rating again replaces the earlier rating (the newest one counts).
    Saved as its own audit event, since audit events are never edited."""
    try:
        event_id = int(request.data.get("event"))
    except (TypeError, ValueError):
        return Response({"detail": "Say which answer you are rating."}, status=400)
    rating = str(request.data.get("rating") or "")
    if rating not in RATINGS:
        return Response({"detail": "Rate the answer up or down."}, status=400)
    asked = AuditEvent.objects.filter(id=event_id, action=AuditEvent.AI_REQUEST, actor=request.user).first()
    if asked is None:
        return Response({"detail": "No such answer of yours."}, status=404)
    note, _ = scrub(str(request.data.get("note") or "").strip()[:300])  # identity numbers masked, as in questions
    record(request, AuditEvent.AI_FEEDBACK, target=f"ai_request {asked.id}", event=asked.id, rating=rating,
           note=note, feature=asked.detail.get("feature", ""))
    return Response({"event": asked.id, "rating": rating})


@api_view(["POST"])
@permission_classes([HasRole])
def warm_up(request):
    """POST /api/assistant/warm/  Sent when the Lumina AI panel opens: the model starts reading its instructions
    in the background, so the first question is answered sooner. Sends no customer data and returns at once."""
    from django_tenants.utils import schema_context

    from assistant.rawview import preload

    schema = connection.schema_name

    def read():  # the customer data, before matching has run: read once now so the first answer is quick
        with schema_context(schema):
            preload()
        connection.close()

    threading.Thread(target=read, name="assistant-preload", daemon=True).start()
    return Response({"warming": warm(request.user, getattr(request.tenant, "name", ""))})



@api_view(["GET"])
@permission_classes([HasRole])
def status(request):
    """GET /api/assistant/status/  ->  {model: bool}  Whether the AI model answers now, for the panel's status line.
    Quick questions work either way. Checked at most once every 30 seconds."""
    from django.core.cache import cache

    from ai.client import reachable

    up = cache.get("assistant-model-up")
    if up is None:
        up = reachable()
        cache.set("assistant-model-up", up, 30)
    return Response({"model": up})
