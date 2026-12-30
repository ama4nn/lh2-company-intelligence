"""One place decides where the browser runs, so hosting stays swappable.

Default: Chromium inside this container (Cloud Run, or any machine with enough memory).
If BROWSER_CDP_URL is set: a remote browser (small hosts such as Render's free tier).
"""

from collections.abc import Iterator
from contextlib import contextmanager

from playwright.sync_api import Browser, sync_playwright

from app.config import Settings


@contextmanager
def open_browser(settings: Settings) -> Iterator[Browser]:
    with sync_playwright() as p:
        if settings.browser_cdp_url:
            token = settings.browser_cdp_token
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            browser = p.chromium.connect_over_cdp(settings.browser_cdp_url, headers=headers)
        else:
            browser = p.chromium.launch(args=["--disable-dev-shm-usage"])
        try:
            yield browser
        finally:
            browser.close()
