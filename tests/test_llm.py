from types import SimpleNamespace

import httpx
import pytest

from app import llm

SCHEMA = {"type": "object", "properties": {"ok": {"type": "string"}}}
SETTINGS = SimpleNamespace(groq_api_key="g", groq_url="https://groq", groq_model="m",
                           gemini_api_key="k", gemini_models=("one", "two"))
GROQ_OK = (200, {"model": "m", "choices": [
    {"finish_reason": "stop", "message": {"content": '{"ok": "groq"}'}}],
    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}, {})
GEMINI_OK = (200, {"candidates": [
    {"finishReason": "STOP", "content": {"parts": [{"text": '{"ok": "gemini"}'}]}}]}, {})
LIMITED = (429, {}, {"retry-after": "7"})
DAY_LIMIT = (429, {}, {"retry-after": "4000"})
BUSY = (503, {}, {})


def ask(monkeypatch, *replies):
    queue, urls, waits = list(replies), [], []

    def post(url, headers, body, timeout):
        urls.append(url)
        status, data, extra = queue.pop(0)
        return httpx.Response(status, json=data, headers=extra)

    monkeypatch.setattr(llm, "_post", post)
    client = llm.LLM(SETTINGS, lambda _: None, waits.append)
    messages = [{"content": "s"}, {"content": "u"}]
    try:
        reply = client.ask(messages, SCHEMA, 100, 100)
    except llm.LLMUnavailable:
        reply = None
    return reply, urls, waits


def test_a_short_limit_waits_as_asked_then_retries_groq(monkeypatch):
    reply, urls, waits = ask(monkeypatch, LIMITED, GROQ_OK)
    assert reply.provider == "groq" and waits == [7] and len(urls) == 2


def test_a_daily_limit_goes_straight_to_gemini_without_waiting(monkeypatch):
    reply, urls, waits = ask(monkeypatch, DAY_LIMIT, GEMINI_OK)
    assert reply.provider == "gemini" and waits == [] and "one" in urls[1]


def test_the_second_gemini_model_covers_a_busy_first_one(monkeypatch):
    reply, urls, _ = ask(monkeypatch, DAY_LIMIT, BUSY, GEMINI_OK)
    assert reply.provider == "gemini" and "two" in urls[2]


def test_everything_down_is_reported_so_the_row_can_wait(monkeypatch):
    assert ask(monkeypatch, DAY_LIMIT, BUSY, BUSY)[0] is None


def test_an_answer_with_the_wrong_shape_is_not_accepted():
    with pytest.raises(llm._Problem, match="schema"):
        llm._parse('{"ok": 5}', SCHEMA)
