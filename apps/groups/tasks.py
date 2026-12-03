from __future__ import annotations

from celery import shared_task

from apps.ai_engine.llm import LLMError, LLMMessage, get_llm_provider, record_usage

from .models import GroupMessage, GroupReplyDraft

#: Day-1 prompt: no course knowledge, no persona yet (Day 2+). Deliberately conservative —
#: this text is only ever shown to the owner for approval, never auto-sent (CLAUDE.md rule 3).
_PROMPT = (
    "Bạn là trợ lý của chủ nhóm Zalo, soạn một câu trả lời NGẮN GỌN (1-3 câu, tiếng Việt) cho "
    "câu hỏi dưới đây trong nhóm. Không bịa số liệu, giá cả hay cam kết nào. Nếu không chắc "
    "chắn, hãy nói sẽ hỏi lại chủ nhóm thay vì đoán.\n\nCâu hỏi trong nhóm: {text}"
)


@shared_task(ignore_result=True)
def generate_group_reply_draft(group_message_id: int) -> None:
    message = (
        GroupMessage.objects.select_related("group", "tenant").filter(pk=group_message_id).first()
    )
    if message is None or not message.group.is_active:
        return
    if GroupReplyDraft.objects.filter(trigger_message=message).exists():
        return  # a retry of an already-handled task
    try:
        result = get_llm_provider("main").generate(
            [LLMMessage(role="user", content=_PROMPT.format(text=message.text[:2000]))],
            max_tokens=300,
            effort="low",
        )
    except LLMError:
        return
    record_usage(message.tenant, result, purpose="group_reply")
    if result.refused or not result.text.strip():
        return
    draft = GroupReplyDraft.objects.create(
        tenant=message.tenant,
        group=message.group,
        trigger_message=message,
        draft_text=result.text.strip()[:2000],
        mention_uid=message.from_zalo_uid,
        mention_name=message.from_name,
        data_origin=message.data_origin,
    )
    if message.group.auto_send:
        from .services import SendNotAllowed, send_draft

        try:
            send_draft(draft, text=draft.draft_text, user=None)
        except SendNotAllowed:
            pass  # stays pending for a human to review (e.g. rate limit hit meanwhile)
