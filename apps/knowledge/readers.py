"""Đọc kho tri thức của khách về thành tài liệu, theo từng loại nguồn.

Chỉ đọc địa chỉ CÔNG KHAI, qua ``apps.ai_engine.knowledge`` (đã chặn địa chỉ nội bộ, giới hạn
dung lượng và tự kiểm mọi bước chuyển hướng). Máy không đăng nhập hộ khách và không giữ mật
khẩu của khách: khách chia sẻ link "ai có link đều xem được" thì máy đọc, không thì báo lỗi
bằng tiếng Việt để khách sửa.

Mỗi hàm trả về một danh sách ``RawDoc`` và KHÔNG chạm vào cơ sở dữ liệu, để test được mà
không cần mạng.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from xml.etree.ElementTree import ParseError

# RSS đến từ link KHÁCH tự dán, nên là dữ liệu không tin được: dùng defusedxml để chặn các
# đòn XML cổ điển (thực thể ngoài đọc trộm file máy chủ, "billion laughs" làm treo máy).
from defusedxml.ElementTree import fromstring as xml_fromstring
from django.conf import settings

from apps.ai_engine.knowledge import FetchError, fetch_bytes, fetch_text, html_to_text

#: Nhiều nhất bấy nhiêu tài liệu một lần đọc, để một blog lớn không làm nghẽn máy.
MAX_DOCS = 50
#: Chữ của một tài liệu, cắt bớt cho vừa cửa sổ của AI.
MAX_TEXT_CHARS = 20_000


@dataclass
class RawDoc:
    """Một tài liệu vừa đọc về, chưa lưu."""

    title: str
    url: str = ""
    summary: str = ""
    text: str = ""
    #: Khóa nhận ra tài liệu này ở lần đọc sau (link, hoặc mã file trên Drive).
    key: str = ""
    extra: dict = field(default_factory=dict)

    def __post_init__(self):
        self.title = (self.title or "").strip()[:300] or "(không có tiêu đề)"
        self.summary = (self.summary or "").strip()[:500]
        self.text = (self.text or "").strip()[:MAX_TEXT_CHARS]
        self.key = (self.key or self.url or "").strip()[:300]


def _first_line(text: str, limit: int = 500) -> str:
    for line in text.splitlines():
        line = line.strip()
        if len(line) > 20:
            return line[:limit]
    return text.strip()[:limit]


def read_web(url: str) -> list[RawDoc]:
    """Một trang web / bài blog: lấy chữ nhìn thấy được của chính trang đó."""
    text = fetch_text(url)
    title = text.splitlines()[0].strip() if text else ""
    return [RawDoc(title=title or url, url=url, summary=_first_line(text), text=text, key=url)]


def read_notion(url: str) -> list[RawDoc]:
    """Một trang Notion đã công khai (notion.site hoặc link "Share to web").

    Notion dựng phần lớn nội dung bằng JavaScript, nhưng trang công khai vẫn kèm sẵn chữ cho
    máy tìm kiếm đọc. Lấy được chữ thì dùng; trang trả về gần như trống thì nói thẳng cho
    khách biết phải bật "Share to web", chứ không im lặng tạo một kho rỗng.
    """
    text = fetch_text(url)
    if len(text) < 80:
        raise FetchError(
            "trang Notion này chưa công khai hoặc không có chữ đọc được - "
            'hãy bật "Share to web" rồi dán lại link'
        )
    title = text.splitlines()[0].strip() if text else ""
    return [RawDoc(title=title or url, url=url, summary=_first_line(text), text=text, key=url)]


def read_rss(url: str) -> list[RawDoc]:
    """RSS/Atom của một blog: mỗi bài một tài liệu."""
    body, encoding = fetch_bytes(url)
    try:
        root = xml_fromstring(body.decode(encoding, errors="replace"))
    except (ParseError, ValueError) as exc:
        raise FetchError("địa chỉ này không phải RSS đọc được") from exc

    docs: list[RawDoc] = []
    # RSS 2.0 dùng <item>, Atom dùng <entry> (có namespace), nên tìm theo tên thẻ cuối.
    for node in root.iter():
        tag = node.tag.rsplit("}", 1)[-1]
        if tag not in ("item", "entry"):
            continue
        values: dict[str, str] = {}
        for child in node:
            name = child.tag.rsplit("}", 1)[-1]
            if name == "link" and not (child.text or "").strip():
                values.setdefault("link", child.attrib.get("href", ""))
            elif (child.text or "").strip():
                values.setdefault(name, child.text.strip())
        link = values.get("link", "")
        body_html = values.get("content") or values.get("description") or values.get("summary", "")
        text = html_to_text(body_html) if "<" in body_html else body_html
        docs.append(
            RawDoc(
                title=values.get("title", "") or link,
                url=link,
                summary=_first_line(text),
                text=text,
                key=values.get("guid") or values.get("id") or link,
            )
        )
        if len(docs) >= MAX_DOCS:
            break
    if not docs:
        raise FetchError("không thấy bài nào trong RSS này")
    return docs


#: Mã thư mục trong link Drive: .../folders/<id> hoặc ...?id=<id>
_DRIVE_FOLDER_RE = (r"/folders/([A-Za-z0-9_-]{15,})", r"[?&]id=([A-Za-z0-9_-]{15,})")


def drive_folder_id(url: str) -> str:
    for pattern in _DRIVE_FOLDER_RE:
        match = re.search(pattern, url or "")
        if match:
            return match.group(1)
    return ""


def read_drive(url: str) -> list[RawDoc]:
    """Các file trong một thư mục Google Drive đã chia sẻ "ai có link đều xem được".

    Dùng Google Drive API với khóa chỉ-đọc đặt trong ``GOOGLE_API_KEY``: khóa này chỉ mở được
    thứ vốn đã công khai, không chạm tới Drive riêng của ai. Chưa đặt khóa thì báo rõ cho
    người vận hành, không đoán bừa danh sách file.
    """
    folder = drive_folder_id(url)
    if not folder:
        raise FetchError("link này không phải thư mục Drive (cần dạng .../folders/<mã>)")
    api_key = (getattr(settings, "GOOGLE_API_KEY", "") or "").strip()
    if not api_key:
        raise FetchError(
            "máy chưa có khóa Google API để đọc thư mục Drive - "
            "hãy tải file lên trực tiếp, hoặc nhờ người vận hành đặt GOOGLE_API_KEY"
        )
    query = f"'{folder}' in parents and trashed = false"
    api = (
        "https://www.googleapis.com/drive/v3/files"
        f"?q={_quote(query)}&key={_quote(api_key)}"
        "&fields=files(id,name,mimeType,description,webViewLink)&pageSize=100"
    )
    body, encoding = fetch_bytes(api)
    try:
        payload = json.loads(body.decode(encoding, errors="replace"))
    except ValueError as exc:
        raise FetchError("Drive trả về dữ liệu không đọc được") from exc
    if "error" in payload:
        reason = str(payload["error"].get("message", ""))[:160]
        raise FetchError(f"Drive từ chối: {reason}")

    docs: list[RawDoc] = []
    for item in payload.get("files", [])[:MAX_DOCS]:
        if str(item.get("mimeType", "")).endswith(".folder"):
            continue
        docs.append(
            RawDoc(
                title=item.get("name", ""),
                url=item.get("webViewLink", "") or _drive_view_url(item.get("id", "")),
                summary=item.get("description", ""),
                key=item.get("id", ""),
                extra={"drive_file_id": item.get("id", ""), "mime": item.get("mimeType", "")},
            )
        )
    if not docs:
        raise FetchError("thư mục Drive này trống, hoặc chưa chia sẻ cho người có link")
    return docs


def _drive_view_url(file_id: str) -> str:
    return f"https://drive.google.com/file/d/{file_id}/view" if file_id else ""


def _quote(value: str) -> str:
    from urllib.parse import quote

    return quote(value, safe="")


def guess_kind(url: str) -> str:
    """Đoán loại nguồn từ chính link, để khách dán link là xong, không phải chọn tay."""
    from .models import SourceKind

    host = (urlsplit(url or "").hostname or "").lower()
    path = (urlsplit(url or "").path or "").lower()
    if "drive.google.com" in host or "docs.google.com" in host:
        return SourceKind.DRIVE
    if "notion.site" in host or "notion.so" in host:
        return SourceKind.NOTION
    if path.endswith((".xml", ".rss", ".atom")) or "/feed" in path or "/rss" in path:
        return SourceKind.RSS
    return SourceKind.WEB


#: Hàm đọc của từng loại nguồn.
READERS = {"web": read_web, "rss": read_rss, "notion": read_notion, "drive": read_drive}


def read_source(kind: str, url: str) -> list[RawDoc]:
    reader = READERS.get(kind)
    if reader is None:
        raise FetchError(f"chưa đọc được loại nguồn {kind}")
    return reader(url)
