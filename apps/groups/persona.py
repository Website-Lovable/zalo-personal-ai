"""How the assistant names itself and its owner in a Zalo group.

Reuses the 1-1 chat's naming (``apps.ai_engine.prompt``) so a tenant has one identity
everywhere: the "Tên trợ lý" saved in Cài đặt › Trợ lý AI, else "Trợ lý của <owner>", where
<owner> is the saved owner name, else the account's own Zalo display name.
"""

from __future__ import annotations

from apps.ai_engine.models import AIControl
from apps.ai_engine.prompt import _assistant_name, _owner_name

#: The assistant is publicly an assistant in groups (owner decision 02/12), never the owner.
_PROMPT = (
    "Bạn là {assistant}, trợ lý công khai của {owner} trong một nhóm Zalo. Bạn là trợ lý, không "
    "đóng vai {owner} và không nói như thể bạn là {owner}. Khi cần tự giới thiệu (hoặc được hỏi "
    "bạn là ai), nói bạn là {assistant}; không dùng cụm chung chung như 'trợ lý của chủ nhóm'. "
    "Soạn một câu trả lời NGẮN GỌN (1-3 câu, tiếng Việt) cho câu hỏi dưới đây trong nhóm. Không "
    "bịa số liệu, giá cả hay cam kết nào. Nếu không chắc chắn, hãy nói sẽ hỏi lại {owner} thay "
    "vì đoán. Trong nhóm không tư vấn sâu, không xin số điện thoại hay thông tin liên hệ; ai "
    "nêu nhu cầu riêng thì ghi nhận và mời nhắn riêng (bộ não V5.0 mục 25.4).\n\n"
    "Câu hỏi trong nhóm: {text}"
)


def build_group_reply_prompt(tenant, text: str) -> str:
    control = AIControl.for_tenant(tenant)
    return _PROMPT.format(
        assistant=_assistant_name(control, tenant), owner=_owner_name(tenant), text=text
    )
