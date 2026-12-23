"""Đọc từng loại nguồn. Không mở mạng: mọi lượt tải đều được thay bằng nội dung dựng sẵn."""

from __future__ import annotations

import json

import pytest

from apps.ai_engine.knowledge import FetchError
from apps.knowledge import readers
from apps.knowledge.models import SourceKind

RSS = """<?xml version="1.0"?>
<rss version="2.0"><channel>
  <title>Blog cua khach</title>
  <item>
    <title>Bai 1</title>
    <link>https://khach.example/bai-1</link>
    <guid>bai-1</guid>
    <description>&lt;p&gt;Noi dung bai mot, du dai de lam tom tat.&lt;/p&gt;</description>
  </item>
  <item>
    <title>Bai 2</title>
    <link>https://khach.example/bai-2</link>
    <description>Noi dung bai hai, cung du dai de lam tom tat nhe.</description>
  </item>
</channel></rss>
"""

ATOM = """<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <title>Bai atom</title>
    <link href="https://khach.example/atom-1"/>
    <id>atom-1</id>
    <summary>Tom tat bai atom, viet du dai cho qua hai muoi ky tu.</summary>
  </entry>
</feed>
"""


def _fake_bytes(monkeypatch, payload: str):
    monkeypatch.setattr(readers, "fetch_bytes", lambda url, *a, **k: (payload.encode(), "utf-8"))


def _fake_text(monkeypatch, payload: str):
    monkeypatch.setattr(readers, "fetch_text", lambda url: payload)


def test_read_rss_returns_one_doc_per_item(monkeypatch):
    _fake_bytes(monkeypatch, RSS)
    docs = readers.read_rss("https://khach.example/feed")
    assert [doc.title for doc in docs] == ["Bai 1", "Bai 2"]
    assert docs[0].url == "https://khach.example/bai-1"
    assert docs[0].key == "bai-1"
    # HTML trong <description> được bóc thành chữ thuần.
    assert "<p>" not in docs[0].text
    assert "Noi dung bai mot" in docs[0].text


def test_read_rss_reads_atom_too(monkeypatch):
    _fake_bytes(monkeypatch, ATOM)
    docs = readers.read_rss("https://khach.example/atom")
    assert docs[0].title == "Bai atom"
    assert docs[0].url == "https://khach.example/atom-1"


def test_read_rss_refuses_non_feed(monkeypatch):
    _fake_bytes(monkeypatch, "<html><body>khong phai rss</body></html>")
    with pytest.raises(FetchError):
        readers.read_rss("https://khach.example/")


def test_read_rss_refuses_xml_with_external_entities(monkeypatch):
    """RSS đến từ link khách tự dán: không được để nó đọc trộm file của máy chủ."""
    evil = (
        '<?xml version="1.0"?>'
        '<!DOCTYPE rss [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        "<rss><channel><item><title>&xxe;</title></item></channel></rss>"
    )
    _fake_bytes(monkeypatch, evil)
    with pytest.raises(FetchError):
        readers.read_rss("https://khach.example/feed")


def test_read_web_keeps_page_text(monkeypatch):
    _fake_text(monkeypatch, "Tieu de trang\nNoi dung chinh cua trang nay rat huu ich.")
    docs = readers.read_web("https://khach.example/gioi-thieu")
    assert len(docs) == 1
    assert docs[0].title == "Tieu de trang"
    assert docs[0].key == "https://khach.example/gioi-thieu"


def test_read_notion_refuses_empty_page(monkeypatch):
    """Trang Notion chưa công khai trả về gần như trống: phải báo khách, không tạo kho rỗng."""
    _fake_text(monkeypatch, "Notion")
    with pytest.raises(FetchError, match="Share to web"):
        readers.read_notion("https://abc.notion.site/trang")


def test_read_notion_accepts_published_page(monkeypatch):
    _fake_text(monkeypatch, "Bang bai viet\n" + "Noi dung da cong khai. " * 10)
    docs = readers.read_notion("https://abc.notion.site/trang")
    assert docs[0].title == "Bang bai viet"


def test_read_drive_without_api_key_tells_customer_what_to_do(monkeypatch, settings):
    settings.GOOGLE_API_KEY = ""
    with pytest.raises(FetchError, match="tải file lên"):
        readers.read_drive("https://drive.google.com/drive/folders/ABCDEFGHIJKLMNOPQ")


def test_read_drive_refuses_link_that_is_not_a_folder(settings):
    settings.GOOGLE_API_KEY = "key"
    with pytest.raises(FetchError, match="thư mục Drive"):
        readers.read_drive("https://example.com/khong-phai-drive")


def test_read_drive_lists_files(monkeypatch, settings):
    settings.GOOGLE_API_KEY = "key"
    payload = json.dumps(
        {
            "files": [
                {
                    "id": "file1",
                    "name": "Qua thang 12.html",
                    "mimeType": "text/html",
                    "description": "Bo tai lieu cho phong Kinh doanh",
                    "webViewLink": "https://drive.google.com/file/d/file1/view",
                },
                {"id": "sub", "name": "Thu muc con", "mimeType": "application/vnd.x.folder"},
            ]
        }
    )
    _fake_bytes(monkeypatch, payload)
    docs = readers.read_drive("https://drive.google.com/drive/folders/ABCDEFGHIJKLMNOPQ")
    # Thư mục con bị bỏ qua, chỉ lấy file.
    assert [doc.title for doc in docs] == ["Qua thang 12.html"]
    assert docs[0].extra["drive_file_id"] == "file1"


def test_read_drive_reports_google_error(monkeypatch, settings):
    settings.GOOGLE_API_KEY = "key"
    _fake_bytes(monkeypatch, json.dumps({"error": {"message": "File not found"}}))
    with pytest.raises(FetchError, match="Drive từ chối"):
        readers.read_drive("https://drive.google.com/drive/folders/ABCDEFGHIJKLMNOPQ")


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://drive.google.com/drive/folders/ABCDEFGHIJKLMNOPQ", SourceKind.DRIVE),
        ("https://quiinky.notion.site/bang-bai-viet", SourceKind.NOTION),
        ("https://khach.example/feed/", SourceKind.RSS),
        ("https://khach.example/index.xml", SourceKind.RSS),
        ("https://khach.example/gioi-thieu", SourceKind.WEB),
    ],
)
def test_guess_kind_from_link(url, expected):
    assert readers.guess_kind(url) == expected
