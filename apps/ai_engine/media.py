"""Fetch images a contact sent so the model can look at them (and read text in them).

Only links on Zalo's own media hosts are fetched (``AI_VISION_HOST_SUFFIXES``), only image
content types, and at most ``AI_VISION_MAX_BYTES``. Any failure returns ``None``: the reply
then says it could not see the picture and asks, instead of guessing.
"""

from __future__ import annotations

import base64
import logging
from urllib.parse import urlsplit

import httpx
from django.conf import settings

from .llm import LLMImage

logger = logging.getLogger(__name__)

# Types the Anthropic API accepts.
_IMAGE_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}


def allowed_url(url: str) -> bool:
    parts = urlsplit(url or "")
    if parts.scheme != "https" or not parts.hostname:
        return False
    host = parts.hostname.lower()
    return any(host == s or host.endswith("." + s) for s in settings.AI_VISION_HOST_SUFFIXES)


def fetch_image(url: str) -> LLMImage | None:
    if not allowed_url(url):
        logger.info("vision: host not allowed: %s", urlsplit(url or "").hostname)
        return None
    limit = settings.AI_VISION_MAX_BYTES
    try:
        with httpx.Client(timeout=10, follow_redirects=False) as client:
            with client.stream("GET", url) as response:
                if response.status_code != 200:
                    logger.info("vision: HTTP %s", response.status_code)
                    return None
                media_type = response.headers.get("content-type", "").split(";")[0].strip()
                if media_type == "image/jpg":
                    media_type = "image/jpeg"
                if media_type not in _IMAGE_TYPES:
                    logger.info("vision: not an image (%s)", media_type)
                    return None
                body = b""
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) > limit:
                        logger.info("vision: image over %s bytes", limit)
                        return None
    except httpx.HTTPError as exc:
        logger.info("vision: fetch failed: %s", exc.__class__.__name__)
        return None
    if not body:
        return None
    return LLMImage(media_type=media_type, data=base64.b64encode(body).decode("ascii"))
