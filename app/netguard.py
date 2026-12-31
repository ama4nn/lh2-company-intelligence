"""Anyone can edit the Sheet, so a 'website' is untrusted input.

Only public internet hosts are allowed. This stops a row such as 'localhost' or
'169.254.169.254' from making our server read its own private network.
"""

import ipaddress
import re
import socket
from functools import lru_cache
from urllib.parse import urlsplit

HOST_RE = re.compile(
    r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}$"
)


# Pages here describe a company but are not its website. Judging them would judge LinkedIn.
PROFILE_SITES = (
    "linkedin.com", "facebook.com", "instagram.com", "x.com", "twitter.com", "youtube.com",
    "github.com", "wikipedia.org", "crunchbase.com", "glassdoor.com", "indeed.com", "medium.com",
    "google.com", "apple.com", "linktr.ee", "tracxn.com", "ycombinator.com",
)


class UnsafeTarget(ValueError):
    pass


def normalize_domain(raw: str) -> str:
    """'https://www.Example.com/about' -> 'example.com'. This is the unique company key."""
    text = (raw or "").strip().lower()
    if "://" not in text:
        text = "https://" + text
    try:
        parts = urlsplit(text)
        host, port = (parts.hostname or "").rstrip("."), parts.port
        host = host.encode("idna").decode()
    except ValueError as exc:  # also covers UnicodeError
        raise UnsafeTarget("not a valid website address") from exc
    if parts.scheme not in ("http", "https") or port not in (None, 80, 443):
        raise UnsafeTarget("only normal http(s) websites are allowed")
    host = host.removeprefix("www.")
    if not HOST_RE.match(host):
        raise UnsafeTarget("not a public website domain")
    if parts.path.strip("/") and any(host == s or host.endswith("." + s) for s in PROFILE_SITES):
        raise UnsafeTarget(f"it is a page on {host}, not the company's own website")
    return host


def is_public_ip(value: str) -> bool:
    try:
        # A browser reports IPv6 addresses in brackets.
        ip = ipaddress.ip_address(value.strip("[]").split("%")[0])
    except ValueError:
        return False
    return ip.is_global and not ip.is_multicast


@lru_cache(maxsize=2048)
def host_is_public(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return False
    return bool(infos) and all(is_public_ip(info[4][0]) for info in infos)
