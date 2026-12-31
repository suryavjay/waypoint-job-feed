"""Public HTTP client, posting text extraction and internship eligibility filters."""

from __future__ import annotations

import ipaddress
import re
import socket
import time
from datetime import UTC, datetime
from html import unescape
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

DEFAULT_BOARDS = (
    "scaleai",
    "verkada",
    "schonfeld",
    "sage49",
    "waymo",
    "andurilindustries",
    "databricks",
    "figma",
)
COMPANIES = {
    "scaleai": "Scale AI",
    "verkada": "Verkada",
    "schonfeld": "Schonfeld",
    "sage49": "Sage",
    "waymo": "Waymo",
    "andurilindustries": "Anduril",
    "databricks": "Databricks",
    "figma": "Figma",
}
TIMEOUT = 15
MAX_BYTES = 12_000_000
ROLE_PATTERN = re.compile(
    r"software|\bSWE\b|backend|back.end|\bfront[ -]?end\b|full.stack|machine learning|data scien|data analy|data engineer|computer vision|artificial intelligence|\bAI\b|\bML\b|platform engineer|infrastructure engineer|site reliability|FPGA|quantitative|\bquant\b",
    re.IGNORECASE,
)
_CLOSED = re.compile(
    r"\b(?:this (?:job|position|role|opening) (?:is |has been )?(?:closed|filled|no longer available)|(?:we are |is )?no longer accepting applications|job (?:not found|no longer available)|position has been filled)\b",
    re.IGNORECASE,
)


def now_iso():
    return datetime.now(UTC).isoformat()


def validate_public_url(url, *, resolve=True):
    """Reject credentials, non-HTTPS URLs, nonstandard ports and private hosts."""
    parsed = urlparse(str(url))
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        raise ValueError(
            "Only public HTTPS URLs without embedded credentials are allowed"
        )
    if parsed.port not in (None, 443):
        raise ValueError("Only the HTTPS port is allowed")
    host = parsed.hostname.lower().rstrip(".")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise ValueError("Private network addresses are not allowed")
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        if not resolve:
            return url
        addresses = [
            ipaddress.ip_address(item[4][0])
            for item in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        ]
    if not addresses or any(not address.is_global for address in addresses):
        raise ValueError("Private or special-use network addresses are not allowed")
    return url


class _SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_url(url, *, max_bytes=MAX_BYTES):
    validate_public_url(url)
    request = Request(
        url,
        headers={
            "User-Agent": "Waypoint/1.0 (public internship listings)",
            "Accept": "application/json,text/html,text/plain",
        },
    )
    for attempt in range(2):
        try:
            with build_opener(_SafeRedirect()).open(
                request, timeout=TIMEOUT
            ) as response:
                validate_public_url(response.url)
                data = response.read(max_bytes + 1)
                if len(data) > max_bytes:
                    raise ValueError("Response exceeds the bounded download limit")
                return data.decode("utf-8", errors="replace")
        except (HTTPError, URLError, TimeoutError, ConnectionResetError) as error:
            transient = (
                error.code in (502, 503, 504)
                if isinstance(error, HTTPError)
                else isinstance(error, (TimeoutError, ConnectionResetError))
                or isinstance(
                    getattr(error, "reason", None), (TimeoutError, ConnectionResetError)
                )
            )
            if attempt or not transient:
                raise
            time.sleep(1)


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.ignored = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "form"):
            self.ignored += 1
        if tag in ("p", "li", "br", "h1", "h2", "h3", "h4", "div") and not self.ignored:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "form"):
            self.ignored = max(0, self.ignored - 1)
        if tag in ("p", "li", "h1", "h2", "h3", "h4", "div") and not self.ignored:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.ignored:
            self.parts.append(data)


def html_text(value):
    parser = _Text()
    parser.feed(unescape(value or ""))
    return "\n".join(
        re.sub(r"\s+", " ", line).strip()
        for line in "".join(parser.parts).splitlines()
        if line.strip()
    )


def is_summer_2027(title, description):
    """Do not promote 2026, unspecified-year or winter-only index leads."""
    text = f"{title}\n{description}"
    if re.search(
        r"\b(?:winter|spring|fall|autumn)\b", title, re.IGNORECASE
    ) and not re.search(r"\bsummer\b", title, re.IGNORECASE):
        return False
    if re.search(
        r"(?:summer\s*[,/-]?\s*2027|2027\s*[,/-]?\s*summer)", text, re.IGNORECASE
    ):
        return True
    return bool(
        re.search(r"\b2027\b", title)
        and re.search(r"\bsummer\b", description, re.IGNORECASE)
        and not re.search(r"\bsummer\s+202[0-689]\b", description, re.IGNORECASE)
    )


def is_internship(title):
    """Require an internship title, excluding co-mingled permanent/new-grad roles.

    Full-time hours, graduate-student internships and a later return offer do
    not make an internship a full-time graduate vacancy.
    """
    title = str(title or "")
    if not re.search(r"\bintern(?:ship)?s?\b", title, re.IGNORECASE):
        return False
    excluded = r"\b(?:new[ -]?grads?|new[ -]?graduates?|recent graduates?|entry[ -]level|permanent)\b|\binterns?\s*[/&]\s*graduates?\b|(?:/|\bor\b|\band\b|&)\s*full[ -]?time\b|\bfull[ -]?time\s*(?:/|\bor\b|\band\b|&)"
    return not re.search(excluded, title, re.IGNORECASE)


def is_relevant(title):
    return bool(
        is_internship(title)
        and (
            ROLE_PATTERN.search(title)
            or re.search(r"\btrad(?:er|ing)\b", title, re.IGNORECASE)
        )
        and not re.search(
            r"software support|customer care|people & culture|sales|marketing|recruit",
            title,
            re.IGNORECASE,
        )
    )
