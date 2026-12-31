"""Signal 1: the company's own site, read with a real browser (Playwright).

A browser is needed because many company sites build their text with JavaScript, so a
plain HTTP request can return an almost empty page. We respect robots.txt, use no stealth
tricks, and record a bot wall as 'blocked' instead of trying to get around it.
"""

import re
import time
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from playwright.sync_api import Browser, Page, Route
from playwright.sync_api import Error as PlaywrightError

from app.config import redact
from app.http import USER_AGENT
from app.netguard import host_is_public, is_public_ip
from app.progress import Progress
from app.signals import SignalResult, Snippet, github, isolated, jobs

KIND = "website"
MAX_EXTRA_PAGES = 4
NAV_TIMEOUT_MS = 20_000
MAX_SECONDS = 75
SKIP_RESOURCES = {"media"}  # images and fonts are loaded so that the screenshots look right

# At most one page per group, so each visit covers a different question.
PAGE_GROUPS = [
    ("about", r"about|company|who-we-are|our-story"),
    ("offer", r"product|platform|solution|service|what-we-do|technology"),
    ("trust", r"security|trust|privacy|compliance"),
    ("careers", r"career|jobs|join-us|join|work-with-us"),
    ("proof", r"customer|case-stud|industr|research"),
]
BLOCK_RE = re.compile(
    r"just a moment|attention required|access denied|verify you are human|are you a robot"
    r"|challenge validation|checking your browser|unusual traffic|captcha|request blocked",
    re.I,
)

# Reads visible text blocks in page order, each with the heading above it.
EXTRACT_JS = """
() => {
  const out = [], seen = new Set();
  const clean = s => (s || '').replace(/\\s+/g, ' ').trim();
  const meta = document.querySelector('meta[name="description"], meta[property="og:description"]');
  const about = meta ? clean(meta.content) : '';
  if (about.length > 30) out.push({h: 'Page description', t: about});
  const sel = 'h1,h2,h3,h4,p,li,blockquote,td,dd,figcaption,div,span';
  let heading = '';
  for (const el of document.body ? document.body.querySelectorAll(sel) : []) {
    if (el.closest('nav,script,style,noscript,[aria-hidden="true"]')) continue;
    const tag = el.tagName;
    if (tag === 'DIV' || tag === 'SPAN') {
      const texts = [...el.childNodes].filter(n => n.nodeType === 3);
      const own = texts.map(n => n.textContent).join(' ');
      if (clean(own).length < 40) continue;
    }
    const box = el.getBoundingClientRect();
    if (!box.width || !box.height) continue;
    let t = clean(el.innerText);
    if (t.length < 90 && !/\\d/.test(t) && el.parentElement) {
      // Stat tiles keep the number and its label in separate elements; read them together.
      const tile = clean(el.parentElement.innerText);
      if (tile.length <= 160 && /\\d/.test(tile)) t = tile;
    }
    if (/^H[1-4]$/.test(tag)) heading = t.slice(0, 120);
    if (t.length < 25 || t.length > 1500 || seen.has(t)) continue;
    seen.add(t);
    out.push({h: heading === t ? '' : heading, t});
    if (out.length >= 400) break;
  }
  return out;
}
"""


def collect(browser: Browser, domain: str, progress: Progress | None = None) -> SignalResult:
    return isolated(
        KIND, lambda: _collect(browser, domain, time.monotonic(), progress or Progress()))


def _collect(browser: Browser, domain: str, started: float, progress: Progress) -> SignalResult:
    if not (host_is_public(domain) or host_is_public(f"www.{domain}")):
        return SignalResult(KIND, "error", error="domain does not resolve to a public address")

    context = browser.new_context(locale="en-US", service_workers="block", accept_downloads=False)
    try:
        context.set_default_timeout(NAV_TIMEOUT_MS)
        context.route("**/*", _guard)
        page = context.new_page()
        progress.say("page0", f"Opening {domain}", "now")

        status = _open_home(page, domain)
        home_url = page.url
        problem = _page_problem(page, status)
        if problem:
            return SignalResult(KIND, "blocked", error=problem, meta={"http_status": status})
        site_host = (urlsplit(home_url).hostname or domain).removeprefix("www.")
        robots, problem = _robots(context, home_url)
        if problem:
            return SignalResult(KIND, "blocked", error=problem)
        if not robots.can_fetch("*", home_url):
            return SignalResult(KIND, "blocked", error="robots.txt does not allow the homepage")

        progress.say("page0", f"Read {_short(home_url)}")
        _show(page, progress)
        links = _choose_links(page, home_url, site_host, robots)
        snippets, html = _extract(page), page.content()
        visited, failed = [home_url], {}
        for number, url in enumerate(links, start=1):
            if time.monotonic() - started > MAX_SECONDS:
                failed[url] = "time budget used up"
                continue
            topic = f"page{number}"
            progress.say(topic, f"Opening {_short(url)}", "now")
            try:
                status = _goto(page, url)
                problem = _page_problem(page, status)
                if problem:
                    failed[url] = problem
                    progress.say(topic, f"{_short(url)} could not be read", "miss")
                    continue
                progress.say(topic, f"Read {_short(url)}")
                _show(page, progress)
                snippets += _extract(page)
                html += page.content()
                visited.append(page.url)
            except (PlaywrightError, ValueError) as exc:
                failed[url] = redact(exc, 160)
                progress.say(topic, f"{_short(url)} did not open", "miss")
    finally:
        context.close()

    unique = list({s.text: s for s in snippets}.values())
    chars = sum(len(s.text) for s in unique)
    meta = {"pages": visited, "failed_pages": failed, "chars": chars, "final_host": site_host,
            # Leads for the other signals. GitHub is only checked if there is a link to it.
            "job_boards": jobs.find_boards(html), "github_orgs": github.find_orgs(html)}
    if chars < 300:
        return SignalResult(KIND, "empty", unique, "almost no readable text", meta=meta)
    return SignalResult(KIND, "ok", unique, meta=meta)


def _short(url: str) -> str:
    parts = urlsplit(url)
    return (parts.hostname or "").removeprefix("www.") + parts.path.rstrip("/")


def _show(page: Page, progress: Progress) -> None:
    try:
        progress.page(page.url, page.screenshot(type="jpeg", quality=55, timeout=5_000))
    except PlaywrightError:
        pass  # a missing picture is no reason to lose the text


def _guard(route: Route) -> None:
    """Checks each request a page makes: skip heavy files, refuse private hosts."""
    request = route.request
    parts = urlsplit(request.url)
    if request.resource_type in SKIP_RESOURCES:
        route.abort()
    elif parts.scheme in ("http", "https") and not host_is_public(parts.hostname or ""):
        route.abort("addressunreachable")
    else:
        route.continue_()


def _open_home(page: Page, domain: str) -> int:
    last: Exception | None = None
    for url in (f"https://{domain}/", f"https://www.{domain}/", f"http://{domain}/"):
        if not host_is_public(urlsplit(url).hostname or ""):
            continue
        try:
            return _goto(page, url)
        except PlaywrightError as exc:
            last = exc
    raise last or ValueError("no reachable homepage")


def _goto(page: Page, url: str) -> int:
    response = page.goto(url, wait_until="domcontentloaded")
    if response is None:
        raise ValueError("no response")
    # Redirects skip the request guard, so check where we really ended up.
    address = response.server_addr()
    if address and not is_public_ip(address["ipAddress"]):
        raise ValueError("page was served from a private address")
    if not host_is_public(urlsplit(page.url).hostname or ""):
        raise ValueError("redirected to a private host")
    try:
        page.wait_for_load_state("networkidle", timeout=4_000)
    except PlaywrightError:
        pass  # busy pages never go idle; the text is usually there already
    return response.status


def _page_problem(page: Page, status: int) -> str | None:
    if status >= 400:
        return f"HTTP {status}"
    body = page.evaluate("() => document.body ? document.body.innerText.slice(0, 1500) : ''")
    if len(body) < 1200 and BLOCK_RE.search(f"{page.title()} {body}"):
        return "bot check page"
    return None


def _robots(context, home_url: str) -> tuple[RobotFileParser, str | None]:
    """The site's rules for automated visits, or why we could not learn them.

    We first ask under our own name: Instagram, for example, shows a browser its normal web page
    instead of the rules. A missing file means there are no rules. A file that exists but cannot be
    read means no.
    """
    def as_ourselves(url: str) -> tuple[int, str, str]:
        r = httpx.get(url, timeout=5, headers={"User-Agent": USER_AGENT})
        return r.status_code, r.headers.get("location", ""), r.text

    def as_browser(url: str) -> tuple[int, str, str]:
        r = context.request.get(url, timeout=5_000, max_redirects=0)
        return r.status, r.headers.get("location", ""), r.text()

    parser = RobotFileParser()
    parser.parse([])
    problem = ""
    for ask in (as_ourselves, as_browser):
        url = urljoin(home_url, "/robots.txt")
        for _ in range(4):
            if not host_is_public(urlsplit(url).hostname or ""):  # redirects skip the guard
                return parser, "robots.txt leads to a private address"
            try:
                status, location, text = ask(url)
            except (httpx.HTTPError, PlaywrightError):
                problem = "no answer"
                break
            problem = f"HTTP {status}"
            if status == 200:
                parser.parse(text.splitlines())
                return parser, None
            if status in (301, 302, 303, 307, 308):
                url = urljoin(url, location)
            elif 400 <= status < 500 and status not in (401, 403, 429):
                return parser, None
            else:
                break
    return parser, f"robots.txt could not be read ({problem}), so we did not go further"


def _choose_links(page: Page, home_url: str, site_host: str, robots: RobotFileParser) -> list[str]:
    hrefs = page.evaluate("() => [...document.querySelectorAll('a[href]')].map(a => a.href)")
    candidates = []
    for href in dict.fromkeys(h.split("#")[0] for h in hrefs):
        parts = urlsplit(href)
        host = (parts.hostname or "").removeprefix("www.")
        same_site = host == site_host or host.endswith("." + site_host)
        if parts.scheme in ("http", "https") and same_site and robots.can_fetch("*", href):
            if href.rstrip("/") != home_url.rstrip("/") and len(parts.path) > 1:
                candidates.append((href, parts.path.lower()))
    chosen: list[str] = []
    for _, pattern in PAGE_GROUPS:
        matches = [c for c in candidates if re.search(pattern, c[1]) and c[0] not in chosen]
        if matches:
            # Short, shallow paths are overview pages; long ones are single articles.
            chosen.append(min(matches, key=lambda c: (c[1].count("/"), len(c[1])))[0])
    return chosen[:MAX_EXTRA_PAGES]


def _extract(page: Page) -> list[Snippet]:
    blocks = page.evaluate(EXTRACT_JS)
    return [
        Snippet(f"{b['h']}: {b['t']}" if b["h"] else b["t"], page.url, KIND) for b in blocks
    ]
