"""Bộ não V5.6 (anh Sơn, 08/12/2026): the owner's own website as owner knowledge.

The question that started V5.5 ("Học viện AI ở đâu, ai là chủ tịch...") is about the owner's own
organisation, which the open web does not answer reliably (many organisations share the name).
So the owner can give their website in Cài đặt > Trợ lý AI; it is read weekly into
``OwnerProfile.knowledge_site_text`` and the AI reads it with the Owner Profile, before any web
search. Reading is free (no LLM call): plain HTTP and HTML to text.

The URL is typed by a tenant admin, so only public http(s) addresses are fetched: hosts that
resolve to private, loopback, link-local or reserved addresses are refused, redirects are
followed by hand and checked the same way, and the body is size-capped.
"""

from __future__ import annotations

import ipaddress
import logging
import re
import socket
from datetime import timedelta
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import httpx
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

MAX_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 3
TIMEOUT_SECONDS = 15.0
_SKIP_TAGS = {"script", "style", "noscript", "svg", "template", "iframe", "head"}
_BLOCK_TAGS = {
    "p", "div", "br", "li", "ul", "ol", "tr", "td", "th", "section", "article", "header",
    "footer", "nav", "h1", "h2", "h3", "h4", "h5", "h6", "title", "address", "table",
}  # fmt: skip
_SPACES = re.compile(r"[ \t\r\f\v]+")
_LINES = re.compile(r"\n\s*\n+")


class FetchError(Exception):
    pass


class _TextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        if tag in _SKIP_TAGS:
            self._skip += 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in _SKIP_TAGS and self._skip:
            self._skip -= 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    """Visible text of a page: no scripts/styles, one paragraph per line, title first."""
    parser = _TextParser()
    parser.feed(html)
    parser.close()
    lines = [_SPACES.sub(" ", line).strip() for line in "".join(parser.parts).split("\n")]
    text = _LINES.sub("\n\n", "\n".join(line for line in lines if line)).strip()
    title = _SPACES.sub(" ", parser.title).strip()
    if title and not text.startswith(title):
        text = f"{title}\n{text}"
    return text


def _check_public(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise FetchError("chỉ nhận địa chỉ http(s)")
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or None, proto=socket.IPPROTO_TCP)
    except OSError as exc:
        raise FetchError("không tìm thấy tên miền") from exc
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if not address.is_global:
            raise FetchError("địa chỉ không công khai")


def fetch_bytes(url: str, max_bytes: int = MAX_BYTES) -> tuple[bytes, str]:
    """The body of a public page and its encoding. Raises FetchError.

    Redirects are followed by hand so every hop is checked against ``_check_public`` again:
    a public address may redirect to a private one, and httpx's own redirect following would
    hide that hop from the check.
    """
    with httpx.Client(timeout=TIMEOUT_SECONDS, follow_redirects=False) as client:
        for _ in range(MAX_REDIRECTS + 1):
            _check_public(url)
            try:
                with client.stream(
                    "GET", url, headers={"User-Agent": "ZaloAI-knowledge/1.0"}
                ) as response:
                    if response.is_redirect and response.headers.get("location"):
                        url = urljoin(url, response.headers["location"])
                        continue
                    if response.status_code >= 400:
                        raise FetchError(f"trang trả lỗi {response.status_code}")
                    body = b""
                    for chunk in response.iter_bytes():
                        body += chunk
                        if len(body) > max_bytes:
                            break
                    return body[:max_bytes], response.encoding or "utf-8"
            except httpx.HTTPError as exc:
                raise FetchError("không tải được trang") from exc
    raise FetchError("chuyển hướng quá nhiều lần")


def fetch_text(url: str) -> str:
    """The page's visible text, capped at AI_KNOWLEDGE_SITE_MAX_CHARS. Raises FetchError."""
    body, encoding = fetch_bytes(url)
    text = html_to_text(body.decode(encoding, errors="replace"))
    if not text:
        raise FetchError("trang không có chữ")
    return text[: settings.AI_KNOWLEDGE_SITE_MAX_CHARS]


def refresh(profile, force: bool = False) -> bool:
    """Read the owner's website into the profile when it is due (or ``force``). True when the
    text was refreshed. A failure keeps the last good text and records the reason."""
    url = (profile.knowledge_url or "").strip()
    if not url:
        if profile.knowledge_site_text or profile.knowledge_site_error:
            profile.knowledge_site_text = ""
            profile.knowledge_site_error = ""
            profile.knowledge_site_fetched_at = None
            profile.save(
                update_fields=[
                    "knowledge_site_text",
                    "knowledge_site_error",
                    "knowledge_site_fetched_at",
                    "updated_at",
                ]
            )
        return False
    due = timezone.now() - timedelta(days=settings.AI_KNOWLEDGE_SITE_REFRESH_DAYS)
    if not force and profile.knowledge_site_fetched_at and profile.knowledge_site_fetched_at > due:
        return False
    try:
        text = fetch_text(url)
    except FetchError as exc:
        logger.info("owner website not read for tenant %s: %s", profile.tenant_id, exc)
        profile.knowledge_site_error = str(exc)[:255]
        profile.knowledge_site_fetched_at = timezone.now()
        profile.save(
            update_fields=["knowledge_site_error", "knowledge_site_fetched_at", "updated_at"]
        )
        return False
    profile.knowledge_site_text = text
    profile.knowledge_site_error = ""
    profile.knowledge_site_fetched_at = timezone.now()
    profile.save(
        update_fields=[
            "knowledge_site_text",
            "knowledge_site_error",
            "knowledge_site_fetched_at",
            "updated_at",
        ]
    )
    return True


def refresh_all() -> int:
    """Refresh every owner website that is due; returns how many were read."""
    from .models import OwnerProfile

    count = 0
    for profile in OwnerProfile.objects.exclude(knowledge_url=""):
        count += refresh(profile)
    return count
