"""Hand-made looking backgrounds and an organic photo layout, drawn with Pillow only.

Bộ não V5.3 (anh Sơn 07/12/2026): "nền đơn điệu quá, đóng khung nhìn cứng". Without a picture
service the poster used a plain gradient and white boxes. This module paints a layered
watercolour background per occasion (washes, paper grain, many-petal flowers, leaves, falling
petals, gold flourish, sparkles), and places the contact's photo with soft brush edges and a
glow instead of a frame, so photo, flowers and poem read as one picture.

Everything is deterministic for a given seed, so tests and re-sends give the same card.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

# ---------------------------------------------------------------------------------------------
# Themes: chosen from the English scene the model wrote (first match wins).
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Theme:
    name: str
    paper: tuple  # light base colours (top-left, bottom-right)
    washes: tuple  # watercolour wash colours
    petals: tuple  # flower colours (outer, inner)
    centre: tuple  # flower centre colour
    leaf: tuple  # leaf colours (dark, light)
    gold: tuple  # flourish / sparkle colour
    ink: tuple  # title colour
    text: tuple  # poem colour


THEMES = (
    (
        ("tet", "lunar", "new year", "apricot", "peach blossom"),
        Theme(
            "tet",
            ((255, 246, 232), (255, 226, 214)),
            ((232, 64, 52), (250, 180, 60), (255, 120, 120)),
            (((247, 200, 66), (255, 236, 150)), ((246, 150, 170), (255, 214, 224))),
            (196, 74, 30),
            ((70, 112, 52), (128, 170, 90)),
            (212, 160, 52),
            (176, 22, 32),
            (74, 26, 20),
        ),
    ),
    (
        ("teacher", "book", "school", "graduation"),
        Theme(
            "teacher",
            ((246, 250, 255), (226, 238, 252)),
            ((120, 170, 230), (180, 210, 245), (250, 200, 210)),
            (((238, 120, 150), (255, 210, 222)), ((250, 250, 250), (255, 236, 240))),
            (238, 190, 70),
            ((60, 120, 90), (120, 180, 130)),
            (200, 160, 70),
            (32, 72, 140),
            (30, 40, 70),
        ),
    ),
    (
        ("22/12", "army", "military", "green and gold"),
        Theme(
            "army",
            ((248, 250, 238), (226, 236, 210)),
            ((90, 140, 70), (210, 180, 80), (160, 200, 120)),
            (((214, 40, 50), (255, 150, 150)), ((246, 206, 80), (255, 238, 160))),
            (150, 30, 30),
            ((46, 90, 40), (110, 150, 80)),
            (204, 160, 40),
            (40, 82, 36),
            (36, 44, 28),
        ),
    ),
    (
        ("christmas", "winter", "snow", "pine"),
        Theme(
            "christmas",
            ((250, 252, 255), (232, 242, 246)),
            ((200, 40, 50), (40, 120, 80), (180, 220, 235)),
            (((205, 30, 45), (255, 130, 140)), ((250, 250, 255), (230, 240, 250))),
            (240, 200, 80),
            ((24, 96, 60), (80, 150, 100)),
            (214, 170, 60),
            (170, 20, 36),
            (30, 50, 40),
        ),
    ),
    (
        ("sad", "condolence", "memorial", "candle", "white lily"),
        Theme(
            "memorial",
            ((250, 250, 248), (232, 236, 238)),
            ((170, 180, 190), (210, 214, 220), (200, 205, 190)),
            (((252, 252, 250), (236, 236, 232)), ((236, 238, 242), (250, 250, 252))),
            (220, 200, 140),
            ((80, 110, 90), (140, 170, 150)),
            (170, 160, 130),
            (70, 80, 92),
            (50, 56, 64),
        ),
    ),
    (
        ("father", "dad", "family", "warm", "sunset", "autumn", "gold", "orange"),
        Theme(
            "warm",
            ((255, 249, 238), (255, 232, 218)),
            ((255, 170, 120), (255, 210, 140), (250, 140, 150)),
            (((236, 92, 92), (255, 196, 186)), ((255, 178, 102), (255, 226, 176))),
            (200, 120, 40),
            ((76, 120, 70), (140, 180, 110)),
            (214, 162, 70),
            (168, 40, 50),
            (70, 34, 30),
        ),
    ),
    (
        ("night", "moon", "star", "sleep", "sea", "ocean", "sky", "blue"),
        Theme(
            "blue",
            ((244, 248, 255), (220, 232, 250)),
            ((110, 150, 230), (170, 200, 245), (200, 180, 240)),
            (((150, 130, 230), (226, 214, 255)), ((250, 250, 255), (220, 232, 255))),
            (240, 200, 90),
            ((60, 110, 100), (120, 170, 150)),
            (200, 170, 90),
            (52, 60, 140),
            (30, 36, 70),
        ),
    ),
    (
        ("forest", "green", "tea", "nature", "lotus"),
        Theme(
            "green",
            ((248, 252, 244), (228, 242, 226)),
            ((120, 190, 130), (200, 230, 170), (250, 200, 210)),
            (((246, 150, 180), (255, 220, 232)), ((252, 252, 248), (236, 246, 232))),
            (232, 190, 70),
            ((46, 110, 60), (110, 170, 100)),
            (190, 160, 70),
            (40, 100, 60),
            (28, 50, 34),
        ),
    ),
)
# Default (love, birthday, 8/3, 20/10, thanks, anything else): roses and peonies in pink.
DEFAULT = Theme(
    "rose",
    ((255, 248, 246), (255, 228, 234)),
    ((250, 140, 170), (255, 196, 210), (240, 170, 120)),
    (((232, 76, 120), (255, 190, 208)), ((250, 170, 190), (255, 232, 238))),
    (240, 196, 90),
    ((70, 118, 74), (136, 178, 116)),
    (212, 164, 80),
    (160, 22, 70),
    (66, 26, 46),
)


def theme_for(scene: str) -> Theme:
    text = (scene or "").lower()
    for words, theme in THEMES:
        if any(w in text for w in words):
            return theme
    return DEFAULT


# ---------------------------------------------------------------------------------------------
# Painting helpers
# ---------------------------------------------------------------------------------------------


def _lerp(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b, strict=False))


def _gradient(width, height, top_left, bottom_right):
    from PIL import Image

    small = Image.new("RGB", (64, 36))
    px = small.load()
    for y in range(36):
        for x in range(64):
            px[x, y] = _lerp(top_left, bottom_right, (x / 63 + y / 35) / 2)
    return small.resize((width, height), Image.BICUBIC)


def _blob(rng, cx, cy, radius, points=28, wobble=0.28):
    pts = []
    phase = rng.random() * math.tau
    for i in range(points):
        a = i / points * math.tau
        r = radius * (1 + wobble * math.sin(3 * a + phase) * 0.5 + wobble * (rng.random() - 0.5))
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a) * 0.8))
    return pts


def _washes(base, theme: Theme, rng, behind=None):
    """Watercolour washes: overlapping blurred stains with darker rims, painted at a quarter
    of the size (they are soft anyway) and scaled up. ``behind``: a box that gets its own
    coloured stain, so a photo placed there sits on paint rather than on blank paper."""
    from PIL import Image, ImageDraw, ImageFilter

    w, h = base.size
    q = 4
    sw, sh = max(8, w // q), max(8, h // q)
    layer = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    spots = [(0.0, 0.0), (1.0, 0.0), (0.0, 1.0), (1.0, 1.0), (0.5, 1.05), (0.3, -0.05)]
    for i in range(11):
        colour = theme.washes[i % len(theme.washes)]
        stain = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
        d = ImageDraw.Draw(stain)
        if i < len(spots):
            fx, fy = spots[i]
            cx, cy = (fx + rng.uniform(-0.12, 0.12)) * sw, (fy + rng.uniform(-0.12, 0.12)) * sh
            radius = rng.uniform(0.24, 0.38) * sw
        else:
            cx, cy = rng.uniform(0.1, 0.9) * sw, rng.uniform(0.1, 0.9) * sh
            radius = rng.uniform(0.1, 0.2) * sw
        for k in range(3):  # three passes: a darker rim like real watercolour
            d.polygon(
                _blob(rng, cx, cy, radius * (1 - 0.14 * k)), fill=(*colour, rng.randint(48, 78))
            )
        layer = Image.alpha_composite(
            layer, stain.filter(ImageFilter.GaussianBlur(sw * rng.uniform(0.012, 0.03)))
        )
    if behind:
        left, top, right, bottom = (v / q for v in behind)
        stain = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
        ImageDraw.Draw(stain).polygon(
            _blob(rng, (left + right) / 2, (top + bottom) / 2, (right - left) * 0.62, wobble=0.2),
            fill=(*theme.washes[0], 70),
        )
        layer = Image.alpha_composite(layer, stain.filter(ImageFilter.GaussianBlur(sw * 0.03)))
    return Image.alpha_composite(base, layer.resize((w, h), Image.BICUBIC))


def _grain(base, rng, strength=14):
    from PIL import Image

    noise = Image.effect_noise(base.size, 48).convert("L")
    tint = Image.merge("RGBA", (noise, noise, noise, Image.new("L", base.size, strength)))
    return Image.alpha_composite(base, tint)


def _petal(length, width, outer, inner):
    """One petal pointing up, base at the bottom centre; lighter at the tip."""
    from PIL import Image, ImageDraw, ImageFilter

    w, h = max(4, int(width)), max(6, int(length))
    petal = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, w - 1, h - 1], fill=255)
    shade = Image.new("RGBA", (w, h))
    sd = ImageDraw.Draw(shade)
    for y in range(h):
        sd.line([(0, y), (w, y)], fill=(*_lerp(inner, outer, y / h), 255))
    petal.paste(shade, (0, 0), mask)
    # a soft vein down the middle and a light rim, like a real petal
    vein = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    vd = ImageDraw.Draw(vein)
    vd.line([(w / 2, h * 0.35), (w / 2, h)], fill=(*_lerp(outer, (90, 20, 40), 0.25), 60), width=2)
    vd.ellipse([1, 1, w - 2, h - 2], outline=(255, 255, 255, 90), width=max(1, w // 22))
    petal = Image.alpha_composite(petal, vein.filter(ImageFilter.GaussianBlur(1)))
    return petal


def flower(radius: int, colours, centre, rng, ss: int = 2):
    """A many-petal blossom (peony/rose look) as an RGBA image, about 2.2x radius wide."""
    from PIL import Image, ImageDraw, ImageFilter

    outer, inner = colours
    r = radius * ss
    size = int(r * 2.3)
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    c = size / 2
    layers = 4
    for layer in range(layers):
        scale = 1 - layer * 0.21
        count = 9 - layer
        length, width = r * 0.95 * scale, r * 0.62 * scale
        tone_o = _lerp(outer, inner, layer * 0.18)
        tone_i = _lerp(inner, (255, 255, 255), 0.25 + layer * 0.1)
        base_petal = _petal(length, width, tone_o, tone_i)
        offset = rng.random() * 360
        for i in range(count):
            angle = offset + i * 360 / count + rng.uniform(-8, 8)
            p = base_petal.resize(
                (
                    max(4, int(base_petal.width * rng.uniform(0.85, 1.1))),
                    max(6, int(base_petal.height * rng.uniform(0.9, 1.08))),
                )
            )
            # the petal's base sits at the centre; rotate the petal alone around its base
            holder = Image.new("RGBA", (p.width, p.height * 2), (0, 0, 0, 0))
            holder.paste(p, (0, 0), p)
            turned = holder.rotate(angle, resample=Image.BICUBIC, expand=True)
            img.alpha_composite(turned, (int(c - turned.width / 2), int(c - turned.height / 2)))
        # soft shadow ring between layers gives depth
        ring = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        rr = r * 0.32 * scale
        ImageDraw.Draw(ring).ellipse([c - rr, c - rr, c + rr, c + rr], fill=(60, 10, 30, 40))
        img = Image.alpha_composite(img, ring.filter(ImageFilter.GaussianBlur(r * 0.08)))
    d = ImageDraw.Draw(img)
    cr = r * 0.14
    d.ellipse([c - cr, c - cr, c + cr, c + cr], fill=(*centre, 255))
    for _ in range(14):  # stamens
        a, dist = rng.random() * math.tau, rng.uniform(0.4, 1.3) * cr
        x, y = c + dist * math.cos(a), c + dist * math.sin(a)
        dot = max(2, int(r * 0.025))
        d.ellipse(
            [x - dot, y - dot, x + dot, y + dot], fill=(*_lerp(centre, (255, 240, 160), 0.6), 255)
        )
    return img.resize((size // ss, size // ss), Image.LANCZOS)


def leaf(length: int, colours, ss: int = 2):
    from PIL import Image, ImageDraw

    dark, light = colours
    w, h = int(length * 0.42 * ss), int(length * ss)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    mask = Image.new("L", (w, h), 0)
    md = ImageDraw.Draw(mask)
    md.polygon([(w / 2, 0), (w * 0.95, h * 0.45), (w / 2, h), (w * 0.05, h * 0.45)], fill=255)
    md.ellipse([w * 0.05, h * 0.1, w * 0.95, h * 0.85], fill=255)
    shade = Image.new("RGBA", (w, h))
    sd = ImageDraw.Draw(shade)
    for x in range(w):
        sd.line([(x, 0), (x, h)], fill=(*_lerp(dark, light, x / w), 255))
    img.paste(shade, (0, 0), mask)
    ImageDraw.Draw(img).line(
        [(w / 2, h * 0.05), (w / 2, h)],
        fill=(*_lerp(light, (255, 255, 255), 0.4), 150),
        width=max(2, ss * 2),
    )
    return img.resize((w // ss, h // ss), Image.LANCZOS)


def _paste_rotated(base, item, cx, cy, angle):
    from PIL import Image

    turned = item.rotate(angle, resample=Image.BICUBIC, expand=True)
    base.alpha_composite(turned, (int(cx - turned.width / 2), int(cy - turned.height / 2)))


def bouquet(base, theme: Theme, rng, cx, cy, radius, count=5, spread=1.0, aim=0.0):
    """A cluster of leaves and blossoms around (cx, cy), opening towards ``aim`` radians.

    Painted on a local canvas (not the whole card) so it stays fast."""
    from PIL import Image

    half = int(radius * 3.2)
    size = (half * 2, half * 2)
    leaves = Image.new("RGBA", size, (0, 0, 0, 0))
    for _ in range(count + 3):
        a = aim + rng.uniform(-1.3, 1.3) * spread
        dist = radius * rng.uniform(0.9, 1.8)
        lf = leaf(int(radius * rng.uniform(0.9, 1.4)), theme.leaf)
        _paste_rotated(
            leaves,
            lf,
            half + dist * math.cos(a) * 0.6,
            half + dist * math.sin(a) * 0.6,
            -math.degrees(a) - 90 + rng.uniform(-15, 15),
        )
    blossoms = Image.new("RGBA", size, (0, 0, 0, 0))
    for i in range(count):
        a = aim + rng.uniform(-1.0, 1.0) * spread
        dist = radius * (0 if i == 0 else rng.uniform(0.6, 1.25))
        r = int(radius * (1.0 if i == 0 else rng.uniform(0.5, 0.82)))
        fl = flower(r, theme.petals[i % len(theme.petals)], theme.centre, rng)
        _paste_rotated(
            blossoms, fl, half + dist * math.cos(a), half + dist * math.sin(a), rng.uniform(0, 360)
        )
    local = Image.new("RGBA", size, (0, 0, 0, 0))
    for layer in (leaves, blossoms):
        local.alpha_composite(_shadow(layer, radius * 0.09))
        local.alpha_composite(layer)
    x, y = int(cx - half), int(cy - half)
    crop = (max(0, -x), max(0, -y), min(size[0], base.width - x), min(size[1], base.height - y))
    if crop[2] > crop[0] and crop[3] > crop[1]:
        base.alpha_composite(local.crop(crop), (max(0, x), max(0, y)))
    return base


def vine(base, theme: Theme, rng, start, end, sag: float, blossoms: int = 6):
    """A curved stem from ``start`` to ``end`` with small leaves and blossoms along it."""
    from PIL import Image, ImageDraw

    (x0, y0), (x1, y1) = start, end
    w = base.width
    pts = []
    for i in range(80):
        t = i / 79
        x = x0 + (x1 - x0) * t
        y = y0 + (y1 - y0) * t + sag * math.sin(t * math.pi)
        pts.append((x, y))
    stem = Image.new("RGBA", base.size, (0, 0, 0, 0))
    ImageDraw.Draw(stem).line(
        pts, fill=(*theme.leaf[0], 220), width=max(2, w // 640), joint="curve"
    )
    base.alpha_composite(stem)
    for i in range(1, 15):
        x, y = pts[min(79, i * 5 + 3)]
        lf = leaf(int(w * rng.uniform(0.018, 0.028)), theme.leaf)
        _paste_rotated(
            base, lf, x, y, rng.choice((-1, 1)) * rng.uniform(40, 80) + rng.uniform(-10, 10)
        )
    for i in range(blossoms):
        x, y = pts[int((i + 0.6) / blossoms * 79)]
        fl = flower(
            int(w * rng.uniform(0.013, 0.022)),
            theme.petals[i % len(theme.petals)],
            theme.centre,
            rng,
        )
        _paste_rotated(base, fl, x, y, rng.uniform(0, 360))
    _ = Image
    return base


def _shadow(layer, blur):
    from PIL import Image, ImageFilter

    alpha = layer.getchannel("A").point(lambda v: v * 0.35)
    shadow = Image.new("RGBA", layer.size, (60, 20, 30, 0))
    shadow.putalpha(alpha)
    shadow = shadow.filter(ImageFilter.GaussianBlur(blur))
    out = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    out.alpha_composite(shadow, (int(blur * 0.4), int(blur * 0.8)))
    return out


def falling_petals(base, theme: Theme, rng, count=14, avoid=None):
    w, h = base.size
    for _ in range(count):
        x, y = rng.uniform(0, w), rng.uniform(0, h)
        if avoid and avoid[0] < x < avoid[2] and avoid[1] < y < avoid[3]:
            continue
        size = rng.uniform(0.008, 0.016) * w
        outer, inner = theme.petals[rng.randrange(len(theme.petals))]
        p = _petal(size * 1.15, size, inner, outer)  # curled petal: light base, coloured tip
        p.putalpha(p.getchannel("A").point(lambda v: int(v * 0.75)))
        _paste_rotated(base, p, x, y, rng.uniform(0, 360))
    return base


def flourish(base, theme: Theme, rng, box, sparkles=10, swirl=True):
    """A smooth gold swirl (drawn at 3x, then scaled down) and four-point sparkles in ``box``."""
    from PIL import Image, ImageDraw, ImageFilter

    w, _ = base.size
    left, top, right, bottom = (int(v) for v in box)
    bw, bh = max(8, right - left), max(8, bottom - top)
    ss = 3
    layer = Image.new("RGBA", (bw * ss, bh * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    if swirl:
        pts = []
        for i in range(240):
            t = i / 239
            x = bw * ss * (0.08 + 0.84 * t)
            y = bh * ss * (0.5 + 0.28 * math.sin(t * math.tau * 1.0) * math.sin(t * math.pi))
            pts.append((x, y))
        d.line(pts, fill=(*theme.gold, 210), width=max(3, w // 520) * ss, joint="curve")
        for t in (0.25, 0.75):  # two small curls
            x = bw * ss * (0.08 + 0.84 * t)
            y = bh * ss * (0.5 + 0.28 * math.sin(t * math.tau) * math.sin(t * math.pi))
            r = bh * ss * 0.16
            d.arc(
                [x - r, y - r, x + r, y + r],
                200 if t < 0.5 else 20,
                520 if t < 0.5 else 340,
                fill=(*theme.gold, 190),
                width=max(2, w // 700) * ss,
            )
    for _ in range(sparkles):
        x, y = rng.uniform(0, bw * ss), rng.uniform(0, bh * ss)
        s = rng.uniform(0.004, 0.01) * w * ss
        col = (*_lerp(theme.gold, (255, 255, 255), 0.35), rng.randint(170, 240))
        d.polygon([(x, y - s), (x + s * 0.2, y), (x, y + s), (x - s * 0.2, y)], fill=col)
        d.polygon([(x - s, y), (x, y + s * 0.2), (x + s, y), (x, y - s * 0.2)], fill=col)
    layer = layer.resize((bw, bh), Image.LANCZOS)
    glow = layer.filter(ImageFilter.GaussianBlur(max(1, w / 500)))
    base.alpha_composite(glow, (left, top))
    base.alpha_composite(layer, (left, top))
    return base


def bokeh(base, rng, count=14):
    from PIL import Image, ImageDraw, ImageFilter

    w, h = base.size
    sw, sh = w // 4, h // 4
    layer = Image.new("RGBA", (sw, sh), (255, 255, 255, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(count):
        r = rng.uniform(0.006, 0.03) * sw
        x, y = rng.uniform(0, sw), rng.uniform(0, sh)
        d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, rng.randint(50, 120)))
    layer = layer.filter(ImageFilter.GaussianBlur(sw / 260)).resize((w, h), Image.BICUBIC)
    return Image.alpha_composite(base, layer)


# ---------------------------------------------------------------------------------------------
# The background
# ---------------------------------------------------------------------------------------------


def background(scene: str, width: int, height: int, seed: int | None = None, behind=None):
    """The full painted background (RGB) for ``scene``: paper, washes, bokeh, grain.

    Flowers are added by ``decorate`` once the layout (photo, text) is known, so they frame
    the content instead of hiding it.
    """
    from PIL import Image

    rng = random.Random(  # noqa: S311 - layout only
        seed if seed is not None else hash(scene) & 0xFFFF
    )
    theme = theme_for(scene)
    base = _gradient(width, height, *theme.paper).convert("RGBA")
    base = _washes(base, theme, rng, behind)
    base = bokeh(base, rng)
    base = _grain(base, rng)
    return base.convert("RGB") if isinstance(base, Image.Image) else base


def decorate(
    base,
    scene: str,
    text_box,
    photo_box=None,
    seed: int = 0,
    front: bool = False,
    corner: str = "bottom_left",
):
    """Flowers, leaves, falling petals and a gold flourish around the content.

    ``front`` False paints the layer under the photo; True paints the blossoms that overlap
    the photo's corner (drawn last, so the photo sits *in* the bouquet, not on top of it).
    """
    rng = random.Random(  # noqa: S311 - layout only
        seed * 7 + (1 if front else 0)
    )
    theme = theme_for(scene)
    w, h = base.size
    if not front:
        base = falling_petals(base, theme, rng, avoid=text_box)
        base = flourish(base, theme, rng, (0, 0, w, int(h * 0.14)), sparkles=12, swirl=False)
        # a vine of small blossoms along the top, from the top-right bouquet into the card
        vine(base, theme, rng, (w * 0.95, h * 0.05), (w * 0.38, h * 0.03), h * 0.07, blossoms=5)
        # a bouquet in the top-right corner, opening into the picture
        bouquet(base, theme, rng, w * 0.97, h * 0.05, int(h * 0.15), count=5, aim=math.radians(135))
        # a small sprig in the bottom-right corner balances the top-right bouquet
        bouquet(
            base, theme, rng, w * 0.99, h * 0.99, int(h * 0.08), count=2, aim=math.radians(-135)
        )
        if photo_box is None:
            bouquet(
                base, theme, rng, w * 0.06, h * 0.9, int(h * 0.16), count=5, aim=math.radians(-45)
            )
        return base
    if photo_box is not None:
        # The blossoms overlap one corner of the photo only a little (never a face in the
        # middle), on the side away from the text.
        left, top, right, bottom = photo_box
        size = min(right - left, bottom - top)
        if corner == "top_left":
            cx, cy, aim = left + size * 0.02, top + size * 0.04, math.radians(45)
        elif corner == "bottom_right":
            cx, cy, aim = right - size * 0.02, bottom - size * 0.02, math.radians(-135)
        else:
            cx, cy, aim = left + size * 0.02, bottom - size * 0.02, math.radians(-45)
        bouquet(base, theme, rng, cx, cy, int(size * 0.14), count=4, aim=aim, spread=0.7)
    return base


# ---------------------------------------------------------------------------------------------
# Photo without a frame
# ---------------------------------------------------------------------------------------------


def brush_mask(size, feather: int, seed: int = 0):
    """An L mask: solid inside, soft irregular brush-stroke edge of about ``feather`` px."""
    from PIL import Image, ImageChops, ImageDraw, ImageFilter

    w, h = size
    rect = Image.new("L", size, 0)
    ImageDraw.Draw(rect).rounded_rectangle(
        [feather, feather, w - feather, h - feather], radius=feather * 2, fill=255
    )
    soft = rect.filter(ImageFilter.GaussianBlur(feather * 0.6))
    rng = random.Random(  # noqa: S311 - layout only
        seed
    )
    noise = Image.effect_noise((max(8, w // 6), max(8, h // 6)), 90).convert("L")
    noise = noise.resize(size, Image.BICUBIC).filter(ImageFilter.GaussianBlur(feather * 0.3))
    edge = ImageChops.add(soft, noise, scale=1.0, offset=-118 + rng.randint(-4, 4))
    # keep the middle untouched: max with an inner solid area
    inner = Image.new("L", size, 0)
    ImageDraw.Draw(inner).rounded_rectangle(
        [feather * 1.8, feather * 1.8, w - feather * 1.8, h - feather * 1.8],
        radius=feather * 2,
        fill=255,
    )
    mask = ImageChops.lighter(
        edge.point(lambda v: 0 if v < 40 else min(255, int((v - 40) * 1.6))), inner
    )
    return mask.filter(ImageFilter.GaussianBlur(max(1, feather * 0.12)))


def soft_photo(photo, box_w: int, box_h: int, angle: float = 0.0, seed: int = 0):
    """(RGBA image, glow RGBA) of the photo, whole, with brush edges and a light halo."""
    from PIL import Image, ImageFilter

    scale = min(box_w / photo.width, box_h / photo.height)
    pw, ph = max(2, round(photo.width * scale)), max(2, round(photo.height * scale))
    picture = photo.convert("RGB").resize((pw, ph), Image.LANCZOS)
    feather = max(6, round(min(pw, ph) * 0.045))
    mask = brush_mask((pw, ph), feather, seed)
    out = picture.convert("RGBA")
    out.putalpha(mask)
    glow = Image.new("RGBA", (pw, ph), (255, 255, 255, 0))
    glow.putalpha(mask.point(lambda v: int(v * 0.55)))
    pad = feather * 3
    padded = Image.new("RGBA", (pw + 2 * pad, ph + 2 * pad), (255, 255, 255, 0))
    padded.alpha_composite(glow, (pad, pad))
    glow = padded.filter(ImageFilter.GaussianBlur(feather * 1.6))
    photo_padded = Image.new("RGBA", glow.size, (0, 0, 0, 0))
    photo_padded.alpha_composite(out, (pad, pad))
    if angle:
        glow = glow.rotate(angle, resample=Image.BICUBIC, expand=True)
        photo_padded = photo_padded.rotate(angle, resample=Image.BICUBIC, expand=True)
    return photo_padded, glow


def mist(base, box, strength: int = 205):
    """A soft cloud of light behind text: no edges, no box (painted at a quarter size)."""
    from PIL import Image, ImageDraw, ImageFilter

    w, h = base.size
    q = 4
    left, top, right, bottom = (v / q for v in box)
    layer = Image.new("RGBA", (w // q, h // q), (255, 252, 250, 0))
    d = ImageDraw.Draw(layer)
    pad_x, pad_y = (right - left) * 0.06, (bottom - top) * 0.08
    fill = (255, 252, 250, strength)
    d.ellipse([left - pad_x, top - pad_y, right + pad_x, bottom + pad_y], fill=fill)
    d.rounded_rectangle([left, top, right, bottom], radius=int((bottom - top) // 3), fill=fill)
    layer = layer.filter(ImageFilter.GaussianBlur(min(w, h) / q * 0.045))
    return Image.alpha_composite(base, layer.resize((w, h), Image.BICUBIC))


def stain(base, scene: str, box, seed: int = 0):
    """A coloured watercolour stain behind ``box`` (where the photo goes)."""
    from PIL import Image, ImageDraw, ImageFilter

    rng = random.Random(seed + 11)  # noqa: S311 - layout only
    theme = theme_for(scene)
    w, h = base.size
    q = 4
    left, top, right, bottom = (v / q for v in box)
    layer = Image.new("RGBA", (w // q, h // q), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for k, colour in enumerate(theme.washes[:2]):
        d.polygon(
            _blob(
                rng,
                (left + right) / 2 + (right - left) * 0.08 * (k - 0.5),
                (top + bottom) / 2,
                (right - left) * (0.6 - 0.08 * k),
                wobble=0.22,
            ),
            fill=(*colour, 95),
        )
    layer = layer.filter(ImageFilter.GaussianBlur(w / q * 0.02))
    return Image.alpha_composite(base, layer.resize((w, h), Image.BICUBIC))
