"""Lay Vietnamese text (and the contact's own photos) over a background: the finished card.

Image models misspell Vietnamese (dấu), so they only paint the background and the app writes
every word with fonts that have every Vietnamese glyph (settings.AI_IMAGE_FONT_TITLE/POEM).

Bộ não V5.3 look (anh Sơn 07/12/2026: "nền đơn điệu, đóng khung nhìn cứng"): no boxes and no
frames. The text sits on a soft cloud of light, the photo has brush-soft edges and a glow, and
on the app's own painted background (``art``) flowers grow around the photo and overlap its
corner, so the card reads as one picture.
"""

from __future__ import annotations

import io
from functools import lru_cache

from django.conf import settings

from . import art

SIZES = {
    "card": (1080, 1350),
    "poem": (1920, 1080),  # Thơ 68 AI posters: Full HD 16:9
    "illustration": (1080, 1080),
    "banner": (1280, 720),
}
MAX_TEXT_CHARS = 900


@lru_cache(maxsize=48)
def _font(path: str, size: int, fallback: str = ""):
    from PIL import ImageFont

    for candidate in (path, fallback):
        if not candidate:
            continue
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _title_font(size: int):
    return _font(settings.AI_IMAGE_FONT_TITLE, size, settings.AI_IMAGE_FONT_BOLD)


def _text_font(size: int):
    return _font(settings.AI_IMAGE_FONT_POEM, size, settings.AI_IMAGE_FONT_TEXT)


def _cover(image, width: int, height: int):
    from PIL import Image

    scale = max(width / image.width, height / image.height)
    resized = image.resize(
        (max(width, round(image.width * scale)), max(height, round(image.height * scale))),
        Image.LANCZOS,
    )
    left = (resized.width - width) // 2
    top = (resized.height - height) // 2
    return resized.crop((left, top, left + width, top + height))


def _wrap(draw, text: str, font, max_width: int) -> list[str]:
    """Wrap each paragraph to ``max_width``; the poem's own line breaks are kept."""
    lines: list[str] = []
    for paragraph in (text or "").splitlines():
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        line = words[0]
        for word in words[1:]:
            candidate = f"{line} {word}"
            if draw.textlength(candidate, font=font) <= max_width:
                line = candidate
            else:
                lines.append(line)
                line = word
        lines.append(line)
    while lines and not lines[-1]:
        lines.pop()
    return lines


def _fit(draw, title, text, box_w, box_h, title_size, text_size, keep_lines=False):
    """Largest font sizes (down to a floor) for which title + text fit in the box.

    ``keep_lines``: a poem line is never broken in two; the font shrinks instead.
    """
    source_lines = len((text or "").splitlines()) if text else 0
    while True:
        tf, bf = _title_font(title_size), _text_font(text_size)
        t_lines = _wrap(draw, title, tf, box_w) if title else []
        b_lines = _wrap(draw, text, bf, box_w) if text else []
        t_step, b_step = round(title_size * 1.2), round(text_size * 1.62)
        gap = round(text_size * 1.5) if t_lines and b_lines else 0  # room for the ornament
        height = len(t_lines) * t_step + gap + len(b_lines) * b_step
        broken = keep_lines and len(b_lines) > source_lines
        if (height <= box_h and not broken) or text_size <= 18:
            return tf, bf, t_lines, b_lines, t_step, b_step, gap, height
        title_size, text_size = max(24, round(title_size * 0.93)), max(18, round(text_size * 0.93))


# ---------------------------------------------------------------------------------------------
# Layout per kind: where the photos go and where the text goes, as (left, top, right, bottom).
# ---------------------------------------------------------------------------------------------


def photo_box(kind: str, width: int, height: int) -> tuple[int, int, int, int]:
    """Where the contact's photos go."""
    if kind == "poem":  # left half, the poem is on the right
        return (round(width * 0.04), round(height * 0.1), round(width * 0.5), round(height * 0.9))
    if kind == "banner":  # right part, the text is on the left
        return (
            round(width * 0.56),
            round(height * 0.08),
            round(width * 0.97),
            round(height * 0.92),
        )
    # card / illustration: upper part, the text is below
    return (round(width * 0.07), round(height * 0.06), round(width * 0.93), round(height * 0.56))


def text_box(kind: str, width: int, height: int, with_photos: bool) -> tuple[int, int, int, int]:
    if kind == "poem":
        left, right = (0.54, 0.92) if with_photos else (0.2, 0.8)
        return (
            round(width * left),
            round(height * 0.16),
            round(width * right),
            round(height * 0.86),
        )
    if kind == "banner":
        return (
            round(width * 0.05),
            round(height * 0.12),
            round(width * 0.53),
            round(height * 0.88),
        )
    top = 0.6 if with_photos else 0.46
    return (round(width * 0.1), round(height * top), round(width * 0.9), round(height * 0.93))


def place_photos(base, photos: list, box: tuple[int, int, int, int], seed: int = 0):
    """Paste up to 4 photos, whole, with soft brush edges and a glow (no frame), into ``box``.

    Several photos overlap a little and lean slightly left and right, like prints laid on a
    table. Returns ``base`` (RGBA).
    """
    photos = photos[:4]
    if not photos:
        return base
    left, top, right, bottom = box
    box_w, box_h = right - left, bottom - top
    n = len(photos)
    cols = 1 if n == 1 else 2 if n in (2, 4) else 3
    if n == 2 and box_h > box_w * 1.2:
        cols = 1  # tall area: one above the other
    rows = (n + cols - 1) // cols
    overlap = 0.1 if n > 1 else 0.0
    cell_w = box_w / (cols - overlap * (cols - 1))
    cell_h = box_h / (rows - overlap * (rows - 1))
    angles = (-2.5, 2.0, -1.5, 2.5) if n > 1 else (-1.8,)
    for i, photo in enumerate(photos):
        row, col = divmod(i, cols)
        picture, glow = art.soft_photo(
            photo, round(cell_w * 0.96), round(cell_h * 0.96), angles[i % len(angles)], seed + i
        )
        cx = left + cell_w * (1 - overlap) * col + cell_w / 2
        cy = top + cell_h * (1 - overlap) * row + cell_h / 2
        x, y = round(cx - picture.width / 2), round(cy - picture.height / 2)
        base.alpha_composite(glow, (max(0, x), max(0, y)))
        base.alpha_composite(picture, (max(0, x), max(0, y)))
    return base


def _ornament(draw, cx: float, y: float, width: float, colour):
    """A thin gold rule with a small diamond in the middle, between title and poem."""
    half = width / 2
    s = max(4, width / 28)
    line_w = max(2, round(width / 200))
    draw.line([(cx - half, y), (cx - s * 1.8, y)], fill=(*colour, 200), width=line_w)
    draw.line([(cx + s * 1.8, y), (cx + half, y)], fill=(*colour, 200), width=line_w)
    draw.polygon([(cx, y - s), (cx + s, y), (cx, y + s), (cx - s, y)], fill=(*colour, 230))


def _layout(kind: str, title: str, text: str, box, width: int) -> dict:
    """Fonts, lines and the rectangle the text really takes inside ``box``."""
    from PIL import Image, ImageDraw

    left, top, right, bottom = box
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    title_size, text_size = (96, 50) if kind == "poem" else (84, 44)
    tf, bf, t_lines, b_lines, t_step, b_step, gap, used = _fit(
        probe, title, text, right - left, bottom - top, title_size, text_size, kind == "poem"
    )
    widths = [probe.textlength(t, font=tf) for t in t_lines]
    widths += [probe.textlength(b, font=bf) for b in b_lines]
    widest = max(widths or [right - left])
    y = top + (bottom - top - used) // 2
    cx = (left + right) / 2
    area = (cx - widest / 2, y, cx + widest / 2, y + used)
    return {
        "tf": tf,
        "bf": bf,
        "t_lines": t_lines,
        "b_lines": b_lines,
        "t_step": t_step,
        "b_step": b_step,
        "gap": gap,
        "y": y,
        "cx": cx,
        "widest": widest,
        "area": area,
        "width": width,
    }


def _write(base, layout: dict, theme):
    """Mist behind the text, then the calligraphy title, the ornament and the poem."""
    from PIL import Image, ImageDraw, ImageFilter

    width = layout["width"]
    tf, bf, cx, widest = layout["tf"], layout["bf"], layout["cx"], layout["widest"]
    t_step, b_step, gap = layout["t_step"], layout["b_step"], layout["gap"]
    left, top, right, bottom = layout["area"]
    base = art.mist(
        base,
        (left - width * 0.02, top - t_step * 0.25, right + width * 0.02, bottom + b_step * 0.1),
    )
    # a soft white halo under the title keeps it crisp on any colour
    halo = Image.new("RGBA", base.size, (255, 255, 255, 0))
    hd = ImageDraw.Draw(halo)
    y = top
    for t in layout["t_lines"]:
        hd.text((cx - hd.textlength(t, font=tf) / 2, y), t, font=tf, fill=(255, 255, 255, 230))
        y += t_step
    base = Image.alpha_composite(base, halo.filter(ImageFilter.GaussianBlur(max(2, width / 300))))
    draw = ImageDraw.Draw(base)
    y = top
    for t in layout["t_lines"]:
        draw.text((cx - draw.textlength(t, font=tf) / 2, y), t, font=tf, fill=(*theme.ink, 255))
        y += t_step
    if layout["t_lines"] and layout["b_lines"]:
        _ornament(draw, cx, y + gap * 0.4, min(widest, (right - left) * 0.5), theme.gold)
    y += gap
    for b in layout["b_lines"]:
        draw.text((cx - draw.textlength(b, font=bf) / 2, y), b, font=bf, fill=(*theme.text, 255))
        y += b_step
    if layout["b_lines"]:
        # a gold swirl under the last line closes the poem
        span = min(widest, right - left) * 0.55
        swirl_h = max(24, round(b_step * 0.9))
        base = art.flourish(
            base,
            theme,
            art.random.Random(7),  # noqa: S311 - layout only
            (cx - span / 2, y, cx + span / 2, y + swirl_h),
            sparkles=3,
        )
    return base


def compose(
    picture,
    kind: str,
    title: str,
    text: str,
    photos: list | None = None,
    scene: str = "",
    painted: bool = False,
    seed: int = 0,
) -> bytes:
    """The finished JPEG for ``kind`` (card | poem | illustration | banner).

    ``photos``: the contact's own photos (PIL images), placed whole with soft edges.
    ``painted``: ``picture`` is the app's own painted background (``art.background``), so
    flowers, falling petals and gold flourishes are added around the content.
    """
    width, height = SIZES.get(kind, SIZES["card"])
    base = _cover(picture.convert("RGB"), width, height).convert("RGBA")
    title = " ".join((title or "").split())[:120]
    text = (text or "").strip()[:MAX_TEXT_CHARS]
    photos = list(photos or [])[:4]
    theme = art.theme_for(scene)
    p_box = photo_box(kind, width, height) if photos else None
    t_box = text_box(kind, width, height, bool(photos))
    layout = _layout(kind, title, text, t_box, width)
    if painted:
        base = art.decorate(base, scene, layout["area"], p_box, seed=seed)
    if photos:
        if painted:
            base = art.stain(base, scene, p_box, seed=seed)
        base = place_photos(base, photos, p_box, seed=seed)
        if painted:
            corner = {"card": "top_left", "illustration": "top_left", "banner": "bottom_right"}
            base = art.decorate(
                base,
                scene,
                layout["area"],
                p_box,
                seed=seed,
                front=True,
                corner=corner.get(kind, "bottom_left"),
            )
    if kind == "illustration" and not title and not text:
        return _jpeg(base)
    base = _write(base, layout, theme)
    return _jpeg(base)


def _jpeg(image) -> bytes:
    out = io.BytesIO()
    image.convert("RGB").save(out, "JPEG", quality=88, optimize=True)
    return out.getvalue()
