"""For rows with only a company name: find the website, but only when the answer is clear.

Judging the wrong company is worse than asking. So if the lookup finds nothing, or finds two
possible companies, the row is marked NEEDS_WEBSITE and lists what was found.
"""

import re
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from urllib.parse import urljoin, urlsplit

import httpx

from app.http import USER_AGENT
from app.netguard import UnsafeTarget, host_is_public, normalize_domain
from app.signals import core_name

ENDINGS = ("com", "ai", "io", "co", "in", "app")
PARKED_RE = re.compile(r"for sale|buy this domain|domain (is )?parked|coming soon", re.I)


def find(name: str) -> tuple[str | None, str]:
    """Returns (domain, how it was found), or (None, a note for the person)."""
    if re.fullmatch(r"\S+\.[A-Za-z]{2,}", name.strip()):  # the name is itself an address: Qure.ai
        try:
            domain = normalize_domain(name)
            if host_is_public(domain):
                return domain, "the company name is a web address"
        except UnsafeTarget:
            pass

    named, unclear = _guess(name)
    if len(named) == 1 and not unclear:
        return named[0], "its homepage names the company and no other likely address does"
    options = list(dict.fromkeys(named + unclear))
    if options:
        return None, f"Not sure which website is right ({', '.join(options[:4])}?). Please add it"
    return None, "Could not find the website. Please add it"


def _guess(name: str) -> tuple[list[str], list[str]]:
    """Try the obvious addresses. Returns (pages that name the company, ones we cannot rule out)."""
    base = core_name(name)
    if len(base) < 3:
        return [], []
    addresses = [f"{base}.{end}" for end in ENDINGS]
    if re.search(r"\sAI$", name.strip(), re.I):  # 'Sarvam AI' is likely to be sarvam.ai
        addresses.append(f"{base[:-2]}.ai")
    with ThreadPoolExecutor(max_workers=len(addresses)) as pool:
        results = list(pool.map(lambda a: _check(a, name), addresses))
    named = [domain for domain, status in results if status == "named"]
    # The .com is the likeliest owner of a name. If it exists but we could not confirm or rule it
    # out, picking another address would be a gamble.
    likeliest = results[:1] + results[len(ENDINGS):]
    unclear = [domain for domain, status in likeliest if status == "unclear"]
    parents = [d for d in dict.fromkeys(named)
               if not any(d != other and d.endswith("." + other) for other in named)]
    return parents, unclear


def _check(domain: str, name: str) -> tuple[str, str]:
    """Follow redirects by hand, checking each stop. Status: named, unclear or none."""
    url = f"https://{domain}/"
    try:
        with httpx.Client(timeout=8, headers={"User-Agent": USER_AGENT}) as client:
            for _ in range(5):
                if not host_is_public(urlsplit(url).hostname or ""):
                    return domain, "none"
                with client.stream("GET", url) as response:
                    if response.is_redirect:
                        url = urljoin(url, response.headers["location"])
                        continue
                    if response.status_code != 200:
                        return domain, "unclear"
                    page = b""
                    for chunk in response.iter_bytes():
                        page += chunk
                        if len(page) > 1_000_000:
                            break
                break
            else:
                return domain, "unclear"
        final = normalize_domain(url)
    except httpx.ConnectError:
        return domain, "none"
    except (httpx.HTTPError, httpx.InvalidURL, UnsafeTarget, ValueError):
        return domain, "unclear"
    html = page.decode("utf-8", "ignore")
    title = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    title = unescape(title.group(1)) if title else ""
    if PARKED_RE.search(title):
        return domain, "none"
    pattern = rf"(?<![a-z0-9@./-]){re.escape(name.strip())}(?![a-z0-9-])"
    if re.search(pattern, title, re.I):
        return final, "named"
    # No name in the title: accept it only if the page's text uses the name repeatedly.
    text = unescape(re.sub(r"(?is)<(script|style)\b.*?</\1>|<[^>]+>", " ", html))
    return final, "named" if len(re.findall(pattern, text)) >= 3 else "unclear"
