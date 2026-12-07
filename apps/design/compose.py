"""Lay Vietnamese text over a background picture: the finished card the contact receives.

Image models misspell Vietnamese (dấu), so they only paint the background and the app writes
every word with a font that has Vietnamese glyphs (settings.AI_IMAGE_FONT_*).
"""

from __future__ import annotations

import io
from functools import lru_cache

from django.conf import settings

SIZES = {
    "card": (1080, 1350),
    "poem": (1920, 1080),  # Thơ 68 AI posters: Full HD 16:9
    "illustration": (1080, 1080),
    "banner": (1280, 720),
}
MAX_TEXT_CHARS = 900


@lru_cache(maxsize=32)
def _font(path: str, size: int):
    from PIL import ImageFont

    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default(size)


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
    bold, regular = settings.AI_IMAGE_FONT_BOLD, settings.AI_IMAGE_FONT_TEXT
    while True:
        tf, bf = _font(bold, title_size), _font(regular, text_size)
        t_lines = _wrap(draw, title, tf, box_w) if title else []
        b_lines = _wrap(draw, text, bf, box_w) if text else []
        t_step, b_step = round(title_size * 1.25), round(text_size * 1.45)
        gap = round(text_size * 0.9) if t_lines and b_lines else 0
        height = len(t_lines) * t_step + gap + len(b_lines) * b_step
        broken = keep_lines and len(b_lines) > source_lines
        if (height <= box_h and not broken) or text_size <= 18:
            return tf, bf, t_lines, b_lines, t_step, b_step, gap, height
        title_size, text_size = max(24, round(title_size * 0.92)), max(18, round(text_size * 0.92))


def _contain(image, box_w: int, box_h: int):
    """``image`` scaled to fit inside the box, whole (nobody in the photo is cut off)."""
    from PIL import Image

    scale = min(box_w / image.width, box_h / image.height)
    size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
    return image.resize(size, Image.LANCZOS)


def _framed(photo, box_w: int, box_h: int, border: int):
    """The photo, whole, in a white rounded frame with a soft shadow (RGBA, shadow included)."""
    from PIL import Image, ImageDraw, ImageFilter

    inner = _contain(photo.convert("RGB"), box_w - 2 * border, box_h - 2 * border)
    fw, fh = inner.width + 2 * border, inner.height + 2 * border
    radius = max(6, border * 2)
    shadow_pad = border * 2
    out = Image.new("RGBA", (fw + 2 * shadow_pad, fh + 2 * shadow_pad), (0, 0, 0, 0))
    shadow = Image.new("RGBA", out.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        [shadow_pad, shadow_pad + border // 2, shadow_pad + fw, shadow_pad + fh + border // 2],
        radius=radius,
        fill=(0, 0, 0, 90),
    )
    out = Image.alpha_composite(out, shadow.filter(ImageFilter.GaussianBlur(border)))
    frame = Image.new("RGBA", (fw, fh), (255, 255, 255, 255))
    mask = Image.new("L", (fw, fh), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, fw - 1, fh - 1], radius=radius, fill=255)
    photo_mask = Image.new("L", inner.size, 0)
    ImageDraw.Draw(photo_mask).rounded_rectangle(
        [0, 0, inner.width - 1, inner.height - 1], radius=max(4, radius - border), fill=255
    )
    frame.paste(inner, (border, border), photo_mask)
    out.paste(frame, (shadow_pad, shadow_pad), mask)
    return out, shadow_pad


def photo_box(kind: str, width: int, height: int) -> tuple[int, int, int, int]:
    """Where the contact's photos go: (left, top, right, bottom)."""
    margin = round(width * 0.07)
    if kind == "poem":  # left of the poem panel
        return (margin // 2, margin // 2, round(width * 0.47) - margin // 3, height - margin // 2)
    if kind == "banner":  # right part, the text is on the left
        return (round(width * 0.58), margin // 2, width - margin // 2, height - margin // 2)
    # card / illustration: upper part, the text panel is below
    return (margin, margin, width - margin, round(height * (0.6 if kind == "card" else 0.6)))


def place_photos(base, photos: list, box: tuple[int, int, int, int]):
    """Paste up to 4 photos, whole and framed, centred in ``box`` of ``base`` (RGBA)."""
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
    gap = max(8, round(min(box_w, box_h) * 0.03))
    cell_w = (box_w - gap * (cols - 1)) // cols
    cell_h = (box_h - gap * (rows - 1)) // rows
    border = max(6, round(min(cell_w, cell_h) * 0.025))
    for i, photo in enumerate(photos):
        row, col = divmod(i, cols)
        framed, pad = _framed(photo, cell_w, cell_h, border)
        fw, fh = framed.width - 2 * pad, framed.height - 2 * pad
        x = left + col * (cell_w + gap) + (cell_w - fw) // 2 - pad
        y = top + row * (cell_h + gap) + (cell_h - fh) // 2 - pad
        base.alpha_composite(framed, (max(0, x), max(0, y)))
    return base


def compose(picture, kind: str, title: str, text: str, photos: list | None = None) -> bytes:
    """The finished JPEG for ``kind`` (card | poem | illustration | banner).

    ``photos``: the contact's own photos (PIL images), placed whole and unchanged in a frame
    next to the text (bộ não V5.3: "ghép ảnh thật vào poster").
    """
    from PIL import Image, ImageDraw

    width, height = SIZES.get(kind, SIZES["card"])
    base = _cover(picture.convert("RGB"), width, height).convert("RGBA")
    title = " ".join((title or "").split())[:120]
    text = (text or "").strip()[:MAX_TEXT_CHARS]
    photos = list(photos or [])[:4]
    if photos:
        base = place_photos(base, photos, photo_box(kind, width, height))
    if kind == "illustration" and not title and not text:
        return _jpeg(base)

    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    margin = round(width * 0.07)
    if kind == "banner":
        # Dark fade on the left, white text: reads well on any picture.
        for x in range(width):
            alpha = max(0, round(190 * (1 - x / (width * 0.75))))
            draw.line([(x, 0), (x, height)], fill=(0, 0, 0, alpha))
        box_w, box_h = round(width * 0.55), height - 2 * margin
        tf, bf, t_lines, b_lines, t_step, b_step, gap, used = _fit(
            draw, title, text, box_w, box_h, 72, 36
        )
        y = (height - used) // 2
        ink, sub = (255, 255, 255, 255), (240, 240, 240, 255)
        x0 = margin
        center_x = width / 2
        align_center = False
    elif kind == "poem":
        # Thơ 68 AI poster: flowers/picture on the left, a light panel with the poem on the
        # right, poem lines centred and airy so it reads well on a phone.
        panel_l, panel_r = round(width * 0.47), width - margin // 2
        pad = round(margin * 0.6)
        box_w, box_h = panel_r - panel_l - 2 * pad, height - 2 * margin - 2 * pad
        tf, bf, t_lines, b_lines, t_step, b_step, gap, used = _fit(
            draw, title, text, box_w, box_h, 64, 44, keep_lines=True
        )
        panel_h = min(height - 2 * margin, used + 2 * pad)
        top = (height - panel_h) // 2
        draw.rounded_rectangle(
            [panel_l, top, panel_r, top + panel_h],
            radius=round(margin * 0.5),
            fill=(255, 255, 255, 215),
        )
        y = top + pad
        ink, sub = (122, 22, 48, 255), (40, 40, 52, 255)
        x0 = panel_l + pad
        center_x = (panel_l + panel_r) / 2
        align_center = True
    else:
        # Soft light panel in the lower part of the card.
        box_w = width - 4 * margin
        max_h = round(height * 0.5)
        if photos:  # only the space under the photos
            max_h = height - photo_box(kind, width, height)[3] - 2 * margin - round(margin * 1.8)
        tf, bf, t_lines, b_lines, t_step, b_step, gap, used = _fit(
            draw, title, text, box_w, max_h, 76, 40
        )
        pad = round(margin * 0.9)
        panel_h = used + 2 * pad
        bottom = height - margin
        top = max(margin, bottom - panel_h)
        draw.rounded_rectangle(
            [margin, top, width - margin, top + panel_h],
            radius=round(margin * 0.6),
            fill=(255, 255, 255, 205),
        )
        y = top + pad
        ink, sub = (122, 22, 48, 255), (45, 45, 55, 255)
        x0 = margin + pad
        center_x = width / 2
        align_center = True

    def line(text_line: str, font, colour, y_pos: int):
        if align_center:
            x = center_x - draw.textlength(text_line, font=font) / 2
        else:
            x = x0
        draw.text((x, y_pos), text_line, font=font, fill=colour)

    for t in t_lines:
        line(t, tf, ink, y)
        y += t_step
    y += gap
    for b in b_lines:
        line(b, bf, sub, y)
        y += b_step
    return _jpeg(Image.alpha_composite(base, overlay))


def _jpeg(image) -> bytes:
    out = io.BytesIO()
    image.convert("RGB").save(out, "JPEG", quality=88, optimize=True)
    return out.getvalue()
