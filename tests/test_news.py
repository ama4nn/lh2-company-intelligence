import time

from app.http import FetchError
from app.signals import news


def test_a_slow_source_is_cut_off_and_the_other_one_still_counts(monkeypatch):
    item = {"date": "2026-12-01", "title": "Acme raises money", "source": "x", "url": "https://x"}
    monkeypatch.setattr(news, "MAX_SECONDS", 0.2)
    monkeypatch.setattr(news, "_gdelt", lambda *a: time.sleep(1) or [])
    monkeypatch.setattr(news, "_hacker_news", lambda *a: [item])
    started = time.monotonic()
    result = news.collect("Acme", "acme.com")
    assert time.monotonic() - started < 0.8
    assert result.status == "ok" and "no answer within" in result.error


def test_running_out_of_time_is_unavailable_and_not_no_news(monkeypatch):
    def refuse(*args):
        raise FetchError("HTTP 429")

    monkeypatch.setattr(news, "_gdelt", refuse)
    monkeypatch.setattr(news, "_hacker_news", lambda *a: [])
    result = news.collect("Acme", "acme.com")
    assert result.status == "error" and result.error == "GDELT: HTTP 429"
