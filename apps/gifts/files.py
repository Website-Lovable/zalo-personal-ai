"""Lấy chính FILE quà (.html) để gửi kèm vào tin nhắn riêng.

Anh Sơn 16/12/2026: "quà gửi cho khách hiện tại đang ở dạng link, phải bấm vào để xem, điều
này gây tâm lý lo sợ bị lừa đảo... anh yêu cầu em gửi tin nhắn riêng cho khách kèm cả file quà
tặng (file .html)". Nên mỗi món quà phải có bản sao nằm trong ứng dụng.

Hai đường lấy file, theo thứ tự:
1. ``GiftItem.file`` - bản đã nạp sẵn vào ứng dụng (lệnh ``manage.py import_gift_files`` chép
   từ thư mục Drive đã đồng bộ trên máy, hoặc Claude nạp lên khi chuẩn bị quà hằng tuần).
2. Tải một lần từ chính link quà trên Drive rồi LƯU LẠI vào ``GiftItem.file`` (chỉ chạy được
   trên máy có mạng ra Drive; sandbox trên mây bị chặn). Lần sau dùng bản đã lưu.

Nếu không lấy được file thì vẫn gửi link như cũ - thà khách phải bấm link còn hơn không
nhận được quà.
"""

from __future__ import annotations

import logging
import re

from django.conf import settings
from django.core.files.base import ContentFile

logger = logging.getLogger(__name__)

#: Quà nặng nhất hiện nay ~1,4 MB. Chặn ở 8 MB: sidecar chỉ nhận thân tin 12 MB mà bản
#: base64 phồng lên ~1,34 lần, nên file to hơn sẽ bị chính sidecar từ chối.
MAX_BYTES = 8 * 1024 * 1024

#: Dấu hiệu Drive trả về trang đăng nhập / trang chặn thay vì chính file quà.
_DRIVE_BLOCK_MARKS = (
    b"accounts.google.com",
    b"Google Drive - Virus scan warning",
    b"ServiceLogin",
)


def file_name_for(gift) -> str:
    """Tên file khách nhìn thấy trong Zalo: "QUA C-006 Bang ROI ngan sach AI.html"."""
    code = (gift.code or "").strip().lstrip("#").replace(" ", "-")
    title = re.sub(r"[\\/:*?\"<>|\r\n]+", " ", (gift.title or "").strip())
    name = f"QUA {code} {title}".strip()
    return f"{name[:90].strip()}.html"


def drive_file_id(gift) -> str:
    """Mã file trên Drive, lấy từ cột đã nhập hoặc tách ra từ chính link quà."""
    if (gift.source_file_id or "").strip():
        return gift.source_file_id.strip()
    match = re.search(r"/d/([A-Za-z0-9_-]{20,})", gift.file_url or "")
    if match:
        return match.group(1)
    match = re.search(r"[?&]id=([A-Za-z0-9_-]{20,})", gift.file_url or "")
    return match.group(1) if match else ""


def gift_bytes(gift) -> tuple[bytes, str] | None:
    """Nội dung file quà + tên file, hoặc None khi chưa lấy được."""
    stored = getattr(gift, "file", None)
    if stored:
        try:
            with stored.open("rb") as handle:
                data = handle.read(MAX_BYTES + 1)
            if data and len(data) <= MAX_BYTES:
                return data, file_name_for(gift)
            logger.warning("Gift %s file too big (%s bytes)", gift.pk, len(data))
        except (OSError, ValueError) as exc:  # bản lưu bị xoá khỏi ổ đĩa
            logger.warning("Gift %s stored file unreadable: %s", gift.pk, exc)
    if not getattr(settings, "GIFT_FILE_FETCH_FROM_DRIVE", True):
        return None
    data = _download_from_drive(gift)
    if data is None:
        return None
    name = file_name_for(gift)
    try:
        gift.file.save(name, ContentFile(data), save=True)
    except (OSError, ValueError) as exc:  # không ghi được thì vẫn gửi được lần này
        logger.warning("Gift %s file not cached: %s", gift.pk, exc)
    return data, name


def _download_from_drive(gift) -> bytes | None:
    file_id = drive_file_id(gift)
    if not file_id:
        return None
    import requests

    url = f"https://drive.google.com/uc?export=download&id={file_id}"
    try:
        response = requests.get(url, timeout=30, stream=True)
    except requests.RequestException as exc:
        logger.warning("Gift %s download failed: %s", gift.pk, exc)
        return None
    if response.status_code != 200:
        logger.warning("Gift %s download HTTP %s", gift.pk, response.status_code)
        return None
    chunks: list[bytes] = []
    size = 0
    for chunk in response.iter_content(64 * 1024):
        chunks.append(chunk)
        size += len(chunk)
        if size > MAX_BYTES:
            logger.warning("Gift %s download over %s bytes", gift.pk, MAX_BYTES)
            response.close()
            return None
    data = b"".join(chunks)
    if not data:
        return None
    head = data[:4000]
    if any(mark in head for mark in _DRIVE_BLOCK_MARKS):
        # Drive trả trang đăng nhập: file chưa được chia sẻ "ai có link cũng xem được".
        logger.warning("Gift %s is not shared with anyone-with-link", gift.pk)
        return None
    return data
