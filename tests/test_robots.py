from types import SimpleNamespace

import httpx
import pytest

from app.signals import website

NO = "User-agent: *\nDisallow: /"


@pytest.fixture
def ask(monkeypatch):
    """Takes the answers to our own requests, and the answer that a browser would get."""
    monkeypatch.setattr(website, "host_is_public", lambda host: host != "localhost")

    def ask(*answers, browser=(200, "<html>a normal page</html>")):
        waiting = list(answers)

        def get(url, **_):
            answer = waiting.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return SimpleNamespace(status_code=answer[0], text=answer[1],
                                   headers={"location": answer[1]})

        monkeypatch.setattr(website.httpx, "get", get)
        page = SimpleNamespace(status=browser[0], text=lambda: browser[1], headers={})
        rules, problem = website._robots(
            SimpleNamespace(request=SimpleNamespace(get=lambda url, **_: page)), "https://a.com/")
        return not problem and rules.can_fetch("*", "https://a.com/")

    return ask


def test_rules_are_followed_and_a_missing_file_means_no_rules(ask):
    assert ask((200, "User-agent: *\nDisallow: /admin"))
    assert not ask((200, NO))  # although a browser would only see a normal page
    assert ask((404, ""))
    assert not ask((301, "https://www.a.com/robots.txt"), (200, NO))


@pytest.mark.parametrize("refused", [(403, ""), (429, ""), (503, ""), httpx.ConnectError("x")])
def test_when_we_are_refused_the_browser_asks_and_silence_means_no(ask, refused):
    assert ask(refused, browser=(404, ""))
    assert not ask(refused, browser=(200, NO))
    assert not ask(refused, browser=(403, ""))


def test_a_redirect_to_a_private_address_is_not_followed(ask):
    assert not ask((302, "http://localhost/x"))
