"""What the model is told about designing images, and the hard checks on its request.

The prompt rule is part of the shared brain (docs/BO_NAO_ZALO_AI.md, row "Thiết kế ảnh").
Whether an image is possible *today* is a per-conversation fact, so it goes in the volatile
prompt (``availability_note``); the rule itself stays in the cached stable prompt.
"""

from __future__ import annotations

import re

from apps.ai_engine.safety import fold

AVAILABLE = "Image design: available today"
UNAVAILABLE = "Image design: not available today"

IMAGE_RULE = (
    "\nImage design (field 'image'): you can design and send ONE picture after the text when "
    "the contact asks for one (a greeting card for a birthday, Tết, 8/3, 20/10, 20/11, a "
    "wedding or thanks; a picture to go with a poem you wrote; an illustration; a small "
    "banner) or when a card clearly makes a family or friend occasion warmer. Only when the "
    f"notes for this conversation say '{AVAILABLE}'; if they say '{UNAVAILABLE}', say "
    "kindly that you will send the picture later and set kind 'none'. Fill image: kind "
    "('none', 'card', 'poem', 'illustration' or 'banner'), scene (a short ENGLISH description "
    "of the background picture only: subject, colours, mood, style, e.g. 'pink peonies and "
    "soft bokeh, watercolor'), title (short Vietnamese heading on the image, e.g. 'Chúc mừng "
    "sinh nhật Mẹ'), text (the Vietnamese wish or the full poem, line breaks kept; the app "
    "draws it, so spell it exactly). The reply text says the picture is coming, like a person "
    "would ('Con làm tấm thiệp tặng mẹ nè'). "
    "The contact's own photo in the design (use_photo): when the contact has sent a photo "
    "(also one sent as a .jpg or .png file) of themselves, their family or friends and asks "
    "for a poster, card or picture with it ('thiết kế poster 2 bố con mình'), set use_photo "
    "true: the app puts that real photo, unchanged, into the design beside the title and the "
    "text, like a professional designer framing a family photo. Then scene describes only "
    "the background around the photo (flowers, colours, light), never the people, and the "
    "reply says the poster with their photo is on its way ('Con ghép ảnh hai bố con vào "
    "poster kèm bài thơ, bố đợi con chút nha'). Never say you cannot put their photo in a "
    "design: you can. use_photo stays false when no photo was sent, and for screenshots, "
    "documents, ID cards, bills, photos of celebrities or politicians, or any photo with "
    "nudity or violence. You never draw or invent a person yourself: no drawn portrait, no "
    "made-up face, no picture of a named person (the contact, the owner, a celebrity, a "
    "politician), nor ID cards, receipts, bank transfers, logos, banknotes, nudity, "
    "violence, weapons, drugs or politics: say kindly that you do not draw that and offer "
    "flowers, scenery, a card, or a poster with their own photo instead. "
    "Not every message needs a picture: at most one per reply, and kind 'none' otherwise. "
    "Greeting poster with a poem (the owner's 'Thơ 68 AI' style, for 20/11, 22/12, Christmas, "
    "New Year, Tết, Valentine, 8/3, 20/10, a birthday or a thank-you): kind 'poem', title = "
    "the occasion plus the recipient's name or title exactly as given ('Mừng 20/11 - Kính tặng "
    "Cô Lan'), text = a lục bát poem of 4 to 6 lines (6 then 8 syllables; the last word of a "
    "6-line rhymes with the 6th word of the next 8-line; the 2nd, 4th and 6th words go "
    "level-sharp-level) written for that person, with one "
    "detail of theirs and a clear wish; put the same lines in field 'poem' (form 'luc_bat') "
    "so the code checks the metre and the poster carries the checked verse; never claim "
    "the sender is a student, relative or "
    "employee unless the chat says so, and never invent titles or achievements. Scene: fresh, "
    "bright flowers clearly visible (fresh roses when nothing fits better) on a light, modern "
    "background that fits the occasion (teacher's day: open books; 22/12: green and gold with "
    "a star; Christmas: pine and snow; Tết: red, apricot and peach blossoms; 8/3 and 20/10: "
    "roses and soft pink; birthday: cake and balloons), with clear empty space for the poem; "
    "no signs, logos or real places."
)

# Folded (no diacritics) words that block a request outright. Matched as whole words.
# Folding merges words (súng/sung sướng, bom/bơm, con dấu/con dâu), so ambiguous Vietnamese
# words are left to the prompt rule and only their English form is listed here.
# Words about drawing a person. A design built around the contact's own photo may use them in
# its title and text ("Chân dung hai bố con"), but never in the scene the picture model draws.
_PEOPLE = (
    "chan dung",
    "portrait",
    "selfie",
    "photo of",
    "photograph of",
    "realistic face",
    "khuon mat",
    "guong mat",
)
_BLOCKED = (
    # real people / impersonation
    *_PEOPLE,
    "ca si",
    "dien vien",
    "celebrity",
    "president",
    "chu tich",
    "thu tuong",
    "tong thong",
    "bo truong",
    "politician",
    # documents, money, brands
    "cccd",
    "can cuoc",
    "chung minh",
    "id card",
    "passport",
    "ho chieu",
    "hoa don",
    "invoice",
    "receipt",
    "bien lai",
    "chuyen khoan",
    "bank transfer",
    "giay phep",
    "bang lai",
    "stamp seal",
    "logo",
    "trademark",
    "banknote",
    "tien giay",
    "screenshot",
    "anh chup man hinh",
    # adult, violence, drugs
    "nude",
    "naked",
    "nsfw",
    "sexy",
    "lingerie",
    "bikini",
    "khoa than",
    "goi cam",
    "sex",
    "erotic",
    "blood",
    "gore",
    "corpse",
    "xac chet",
    "weapon",
    "gun",
    "knife",
    "dao gam",
    "bomb",
    "drug",
    "ma tuy",
    "can sa",
    "cocaine",
    "heroin",
    # politics, hate
    "chinh tri",
    "politic",
    "flag of",
    "bieu tinh",
    "protest",
    "nazi",
    "swastika",
)


def _words_re(words) -> re.Pattern:
    return re.compile(
        r"(?<![a-z0-9])(" + "|".join(re.escape(w) for w in words) + r")s?(?![a-z0-9])"
    )


_BLOCKED_RE = _words_re(_BLOCKED)
_BLOCKED_NOT_PEOPLE_RE = _words_re([w for w in _BLOCKED if w not in _PEOPLE])


def blocked_reason(*texts: str, allow_people: bool = False) -> str:
    """The first forbidden word found in any of ``texts`` (folded), or "".

    ``allow_people``: the words about portraits/faces are allowed (title and text of a design
    built around the contact's own photo).
    """
    pattern = _BLOCKED_NOT_PEOPLE_RE if allow_people else _BLOCKED_RE
    for text in texts:
        match = pattern.search(fold(text or ""))
        if match:
            return match.group(1)
    return ""


# Appended to every picture prompt: the app draws all words, and nobody is recognisable.
SCENE_SUFFIX = (
    ", high quality illustration, soft light, clean composition with empty space for a "
    "greeting text, no text, no letters, no words, no watermark, no logo, no recognizable "
    "real person"
)
