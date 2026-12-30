"""Small helper for the public JSON APIs (job boards, news, GitHub)."""

import time

import httpx

USER_AGENT = "company-intel-pipeline/0.1"
MAX_BYTES = 8_000_000


class FetchError(RuntimeError):
    pass


def get_json(url: str, *, params: dict | None = None, headers: dict | None = None,
             timeout: float = 20) -> dict | list | None:
    """Returns None for 404. Retries once on a timeout or server error."""
    for attempt in (1, 2):
        try:
            response = httpx.get(
                url, params=params, timeout=timeout,
                headers={"User-Agent": USER_AGENT, **(headers or {})},
            )
        except httpx.HTTPError as exc:
            problem = type(exc).__name__
        else:
            if response.status_code == 404:
                return None
            if response.status_code == 200:
                if len(response.content) > MAX_BYTES:
                    raise FetchError("response too large")
                try:
                    return response.json()
                except ValueError as exc:
                    raise FetchError("response was not JSON") from exc
            problem = f"HTTP {response.status_code}"
            if response.status_code < 500:
                raise FetchError(problem)
        if attempt == 1:
            time.sleep(2)
    raise FetchError(problem)
