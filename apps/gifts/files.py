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
import unicodedata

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
    """Tên file khách nhìn thấy trong Zalo: "QUA C-006 Bang ROI ngan sach AI.html".

    Bỏ dấu tiếng Việt: tên file đi qua nhiều tầng (sidecar, Zalo, máy khách) và dấu dễ bị
    hỏng thành ký tự lạ; chữ không dấu vẫn đọc được tên món quà.
    """
    code = (gift.code or "").strip().lstrip("#").replace(" ", "-")
    title = _plain(gift.title or "")
    name = f"QUA {code} {title}".strip()
    return f"{name[:90].strip()}.html"


def _plain(text: str) -> str:
    """Bỏ dấu và bỏ ký tự không hợp lệ trong tên file."""
    stripped = unicodedata.normalize("NFD", text.replace("Đ", "D").replace("đ", "d"))
    plain = "".join(ch for ch in stripped if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9 .,()-]+", " ", plain)).strip()


def drive_file_ids(gift) -> list[str]:
    """Mã file trên Drive để thử, theo thứ tự: mã tách từ chính link quà, rồi cột "Mã file".

    Link quà đáng tin hơn: cột "Mã file Drive" trong bảng của chủ có dòng bị cắt mất đuôi khi
    sao chép, tải về sẽ 404.
    """
    ids: list[str] = []
    for pattern in (r"/d/([A-Za-z0-9_-]{20,})", r"[?&]id=([A-Za-z0-9_-]{20,})"):
        match = re.search(pattern, gift.file_url or "")
        if match:
            ids.append(match.group(1))
    stored = (gift.source_file_id or "").strip()
    if stored and stored not in ids:
        ids.append(stored)
    return ids


def drive_file_id(gift) -> str:
    """Mã file đáng tin nhất (dùng cho log và test)."""
    ids = drive_file_ids(gift)
    return ids[0] if ids else ""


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
    for file_id in drive_file_ids(gift):
        data = _download_one(gift, file_id)
        if data is not None:
            return data
    return None


def _download_one(gift, file_id: str) -> bytes | None:
    # httpx, không phải requests: ``requests`` không nằm trong requirements.txt nên trên máy
    # thật mọi lượt tải đều chết vì ModuleNotFoundError (test không bắt được, vì tests đặt
    # GIFT_FILE_FETCH_FROM_DRIVE=False). Drive chuyển hướng sang googleusercontent nên phải
    # bật follow_redirects.
    import httpx

    url = f"https://drive.google.com/uc?export=download&id={file_id}"
    chunks: list[bytes] = []
    size = 0
    try:
        with httpx.stream("GET", url, timeout=30, follow_redirects=True) as response:
            if response.status_code != 200:
                logger.warning("Gift %s download HTTP %s", gift.pk, response.status_code)
                return None
            for chunk in response.iter_bytes(64 * 1024):
                chunks.append(chunk)
                size += len(chunk)
                if size > MAX_BYTES:
                    logger.warning("Gift %s download over %s bytes", gift.pk, MAX_BYTES)
                    return None
    except httpx.HTTPError as exc:
        logger.warning("Gift %s download failed: %s", gift.pk, exc)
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
