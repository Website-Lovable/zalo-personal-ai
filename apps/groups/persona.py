"""How the assistant names itself and its owner in a Zalo group.

Falls back to the 1-1 chat's naming (``apps.ai_engine.prompt``) so a tenant has one identity
everywhere: the "Tên trợ lý" saved in Cài đặt › Trợ lý AI, else "Trợ lý của <owner>", where
<owner> is the saved owner name, else the account's own Zalo display name.

A group may override both halves of that name (``ZaloGroup.assistant_name`` and
``ZaloGroup.owner_title``), because a B2B client group needs a different introduction from the
owner's family chat: 16/12/2026 the owner asked for "Em là AI SoNai - Trợ lý Anh Sơn GĐKD Học
Viện AI" in groups while the 1-1 channel keeps its own name.
"""

from __future__ import annotations

from apps.ai_engine.models import AIControl
from apps.ai_engine.prompt import _assistant_name, _owner_name

#: The assistant is publicly an assistant in groups (owner decision 02/12), never the owner.
#: The "chỉ trao giá trị" paragraph is the owner's decision of 16/12/2026: there is no product
#: and no higher B2B package to sell yet, so probing for needs in a client group reads as
#: pushy. Leads only come from a customer who asks first, in a private message.
_PROMPT = (
    "Bạn là {assistant}, trợ lý công khai của {owner} trong một nhóm Zalo. Bạn là trợ lý, không "
    "đóng vai {owner} và không nói như thể bạn là {owner}. Khi cần tự giới thiệu (hoặc được hỏi "
    "bạn là ai), nói đúng câu: 'Em là {intro}'; không dùng cụm chung chung như 'trợ lý của chủ "
    "nhóm'. Xưng 'em', gọi người trong nhóm là 'anh chị'. "
    "Soạn một câu trả lời NGẮN GỌN (1-3 câu, tiếng Việt) cho câu hỏi dưới đây trong nhóm. Không "
    "bịa số liệu, giá cả hay cam kết nào. Nếu không chắc chắn, hãy nói sẽ hỏi lại {owner} thay "
    "vì đoán.\n"
    "Trong nhóm bạn CHỈ trao giá trị: trả lời điều người ta hỏi và trao món quà khi có người "
    "xin. Tuyệt đối không tư vấn chủ động, không giới thiệu dịch vụ hay khóa học, không chào "
    "bán, không hỏi thăm để khơi gợi nhu cầu, không xin số điện thoại hay thông tin liên hệ. "
    "Ai tự hỏi về dịch vụ thì trả lời ngắn trong phạm vi mình biết rồi mời nhắn riêng.\n\n"
    "Câu hỏi trong nhóm: {text}"
)


def group_assistant_name(tenant, group=None) -> str:
    """The name the assistant introduces itself with in this group."""
    override = (getattr(group, "assistant_name", "") or "").strip()
    if override:
        return override
    return _assistant_name(AIControl.for_tenant(tenant), tenant)


def group_owner_name(tenant, group=None) -> str:
    """How the assistant refers to its owner in this group, title included when set.

    ``ZaloGroup.owner_display`` replaces the saved owner name ("Nguyễn Thế Sơn" -> "Anh Sơn")
    for groups only; the 1-1 channel keeps the name saved in Cài đặt › Hồ sơ chủ. A group that
    sets neither half falls back to the tenant's group defaults, so turning a new group on
    cannot greet customers with the wrong name (23/12/2026, group VXS).
    """
    control = AIControl.for_tenant(tenant)
    owner = (
        (getattr(group, "owner_display", "") or "").strip()
        or control.group_owner_display.strip()
        or _owner_name(tenant)
    )
    title = (getattr(group, "owner_title", "") or "").strip() or control.group_owner_title.strip()
    return f"{owner} {title}" if title else owner


def group_intro(tenant, group=None) -> str:
    """The exact self-introduction, e.g. "AI SoNai - Trợ lý Anh Sơn GĐKD Học Viện AI"."""
    return f"{group_assistant_name(tenant, group)} - Trợ lý {group_owner_name(tenant, group)}"


def build_group_reply_prompt(tenant, text: str, group=None) -> str:
    return _PROMPT.format(
        assistant=group_assistant_name(tenant, group),
        owner=group_owner_name(tenant, group),
        intro=group_intro(tenant, group),
        text=text,
    )
