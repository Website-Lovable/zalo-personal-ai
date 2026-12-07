"""Background pictures for designed images.

``CloudflareGenerator`` calls Cloudflare Workers AI (FLUX text-to-image). ``TemplateGenerator``
needs no service and no key: a soft gradient chosen from the scene's mood, so a card can always
be sent. Neither ever draws text: Vietnamese words are added by ``compose``.
"""

from __future__ import annotations

import base64
import io
import zlib
from dataclasses import dataclass

import httpx
from django.conf import settings

from .rules import SCENE_SUFFIX


class GeneratorError(Exception):
    pass


@dataclass
class Picture:
    image: object  # PIL.Image.Image, RGB
    provider: str
    model: str = ""


class TemplateGenerator:
    """Free background painted by the app (no service, no key). Bộ não V5.3: a layered
    watercolour with flowers added around the content by ``compose`` (painted=True); it used
    to be a plain two-colour gradient. ``PALETTES`` is kept for reference and old tests."""

    name = "template"

    # (keywords in the English scene, top colour, bottom colour)
    PALETTES = (  # occasions first, then moods; first match wins
        (("tet", "lunar", "new year", "apricot", "peach blossom"), "#b3122e", "#f6c453"),
        (("teacher", "book", "school", "graduation"), "#2f6fb2", "#a8d8f0"),
        (("22/12", "army", "military", "green and gold"), "#2f4f2f", "#d4af37"),
        (("christmas", "winter", "snow", "pine"), "#0f5132", "#c8102e"),
        (("birthday", "cake", "balloon", "peony"), "#f7a8c4", "#8e6ad8"),
        (("sad", "condolence", "memorial", "candle", "white lily"), "#5f6b73", "#e8ecef"),
        (("love", "valentine", "heart", "wedding", "8/3", "20/10", "pink"), "#ff7a8a", "#ffd1dc"),
        (("night", "moon", "star", "sleep"), "#1b1f4b", "#5b4b8a"),
        (("sea", "ocean", "beach", "sky", "blue"), "#1e88c7", "#b8f1ff"),
        (("forest", "green", "tea", "nature", "lotus"), "#2e7d32", "#d7f5c8"),
        (("autumn", "sunset", "gold", "orange", "red"), "#d4572a", "#ffd27f"),
    )
    DEFAULT = ("#f6d365", "#fda085")

    def generate(self, scene: str, width: int, height: int) -> Picture:
        """A painted watercolour background for the scene's occasion (``art.background``)."""
        from .art import background

        seed = zlib.crc32((scene or "").encode())
        return Picture(image=background(scene, width, height, seed), provider=self.name)


class CloudflareGenerator:
    """Cloudflare Workers AI REST: POST /accounts/{id}/ai/run/{model}.

    FLUX.1 schnell takes JSON and answers {"result": {"image": "<base64 jpeg>"}}. FLUX.2
    models take multipart form fields and answer the same shape.
    """

    name = "cloudflare"
    URL = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}"

    def __init__(
        self, account_id: str, token: str, model: str, timeout: float = 60.0, transport=None
    ):
        self.account_id, self.token, self.model, self.timeout = account_id, token, model, timeout
        self.transport = transport  # httpx transport, for tests

    def generate(self, scene: str, width: int, height: int) -> Picture:
        from PIL import Image

        prompt = (scene or "soft pastel flowers").strip()[:900] + SCENE_SUFFIX
        url = self.URL.format(account=self.account_id, model=self.model)
        headers = {"Authorization": f"Bearer {self.token}"}
        try:
            with httpx.Client(timeout=self.timeout, transport=self.transport) as client:
                if "flux-2" in self.model:
                    fields = {"prompt": prompt, "width": str(width), "height": str(height)}
                    response = client.post(
                        url, headers=headers, files={k: (None, v) for k, v in fields.items()}
                    )
                else:
                    response = client.post(
                        url, headers=headers, json={"prompt": prompt, "steps": 6}
                    )
        except httpx.HTTPError as exc:
            raise GeneratorError(f"cloudflare unreachable: {exc.__class__.__name__}") from exc
        try:
            data = response.json()
        except ValueError as exc:
            raise GeneratorError(f"cloudflare HTTP {response.status_code}") from exc
        result = data.get("result") if isinstance(data, dict) else None
        encoded = (result or {}).get("image") if isinstance(result, dict) else None
        if response.status_code != 200 or not encoded:
            errors = (data or {}).get("errors") if isinstance(data, dict) else None
            raise GeneratorError(f"cloudflare HTTP {response.status_code}: {str(errors)[:150]}")
        try:
            image = Image.open(io.BytesIO(base64.b64decode(encoded))).convert("RGB")
        except Exception as exc:  # noqa: BLE001 - any decode problem is a failed picture
            raise GeneratorError("cloudflare returned an unreadable image") from exc
        return Picture(image=image, provider=self.name, model=self.model)


def get_generator():
    if settings.CLOUDFLARE_ACCOUNT_ID and settings.CLOUDFLARE_AI_API_TOKEN:
        return CloudflareGenerator(
            settings.CLOUDFLARE_ACCOUNT_ID,
            settings.CLOUDFLARE_AI_API_TOKEN,
            settings.AI_IMAGE_MODEL,
            settings.AI_IMAGE_TIMEOUT_SECONDS,
        )
    return TemplateGenerator()


def _rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))


__all__ = ["CloudflareGenerator", "GeneratorError", "Picture", "TemplateGenerator", "get_generator"]
