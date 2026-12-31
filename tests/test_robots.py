from types import SimpleNamespace

import pytest
from playwright.sync_api import Error

from app.signals import website

NO = "User-agent: *\nDisallow: /"


@pytest.fixture
def ask(monkeypatch):
    monkeypatch.setattr(website, "host_is_public", lambda host: host != "localhost")

    def ask(*answers):
        waiting = list(answers)

        def get(url, **_):
            answer = waiting.pop(0)
            if isinstance(answer, Exception):
                raise answer
            status, text = answer
            return SimpleNamespace(status=status, text=lambda: text, headers={"location": text})

        rules, problem = website._robots(
            SimpleNamespace(request=SimpleNamespace(get=get)), "https://a.com/")
        return not problem and rules.can_fetch("*", "https://a.com/")

    return ask


def test_rules_are_followed_and_a_missing_file_means_no_rules(ask):
    assert ask((200, "User-agent: *\nDisallow: /admin"))
    assert not ask((200, NO))
    assert ask((404, ""))
    assert not ask((301, "https://www.a.com/robots.txt"), (200, NO))
    assert ask(Error("reset"), (404, ""))  # one hiccup is not an answer


@pytest.mark.parametrize("answer", [(403, ""), (429, ""), (503, ""), (302, "http://localhost/x")])
def test_rules_that_cannot_be_read_count_as_no(ask, answer):
    assert not ask(answer)


def test_no_answer_counts_as_no(ask):
    assert not ask(*[Error("Timeout 8000ms exceeded")] * 5)
