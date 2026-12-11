import socket

import pytest

from ai.guard import OutsideNetwork, model_url
from ai.pii import scrub


def _resolves_to(monkeypatch, *ips):
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, proto=0: [(None, None, None, "", (ip, port)) for ip in ips])


@pytest.mark.parametrize("base", ["http://localhost:11434/v1", "http://10.0.4.20:11434/v1", "http://ollama:11434/v1/"])
def test_model_on_our_network_is_allowed(settings, monkeypatch, base):
    _resolves_to(monkeypatch, "10.0.4.20")
    settings.LLM_BASE_URL = base
    assert model_url("chat/completions") == base.rstrip("/") + "/chat/completions"


def test_hosted_ai_service_is_refused(settings, monkeypatch):
    _resolves_to(monkeypatch, "104.18.2.1")
    settings.LLM_BASE_URL = "https://api.groq.com/openai/v1"
    with pytest.raises(OutsideNetwork, match="outside the company network"):
        model_url("chat/completions")


def test_host_with_any_public_address_is_refused(settings, monkeypatch):
    _resolves_to(monkeypatch, "127.0.0.1", "8.8.8.8")
    settings.LLM_BASE_URL = "http://sneaky.example:11434/v1"
    with pytest.raises(OutsideNetwork):
        model_url("chat/completions")


@pytest.mark.parametrize("base", ["", "ftp://10.0.0.1/v1", "not a url"])
def test_bad_model_address_is_refused(settings, base):
    settings.LLM_BASE_URL = base
    with pytest.raises(OutsideNetwork):
        model_url("chat/completions")


def test_scrub_replaces_personal_values_by_their_shape():
    text, found = scrub("PAN ABCDE1234F, mobile +91 98765 43210, mail ravi.k@bank.in, aadhaar 2345 6789 0123, "
                        "account 123456789012345")
    for real in ["ABCDE1234F", "98765", "ravi.k@bank.in", "2345 6789 0123", "123456789012345"]:
        assert real not in text
    assert "AAAAA9999A" in text and "aaaa.a@aaaa.aa" in text
    assert found["pan"] == 1 and found["email"] == 1 and found["aadhaar"] == 1


def test_scrub_keeps_format_descriptions():
    wish = "Indian mobile with +91, 10 digits starting 6-9, PIN code of 6 digits"
    assert scrub(wish) == (wish, {})


def test_chat_stream_reads_server_sent_events(settings, monkeypatch):
    from contextlib import contextmanager

    from ai import client

    _resolves_to(monkeypatch, "127.0.0.1")
    settings.LLM_BASE_URL = "http://localhost:11434/v1"
    body = [b'data: {"choices": [{"delta": {"role": "assistant"}}]}\n', b"\n",
            b'data: {"choices": [{"delta": {"content": "Hel"}}]}\n', b": keep-alive\n",
            b'data: {"choices": [{"delta": {"content": "lo"}}]}\n', b"data: [DONE]\n",
            b'data: {"choices": [{"delta": {"content": "ignored"}}]}\n']
    sent = []

    @contextmanager
    def fake_open(request, timeout):
        sent.append(request)
        yield iter(body)

    monkeypatch.setattr(client, "open_model", fake_open)
    deltas = list(client.chat_stream([{"role": "user", "content": "hi"}]))
    assert deltas == [{"role": "assistant"}, {"content": "Hel"}, {"content": "lo"}]
    import json

    assert json.loads(sent[0].data)["stream"] is True
