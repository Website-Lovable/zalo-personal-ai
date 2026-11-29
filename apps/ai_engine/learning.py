"""Feedback loop (Quy chế Zalo AI v3 #10): learn from the owner's edits to AI drafts.

When the owner changes a draft before sending, that edit is a free style lesson. We keep a
rolling list of the most recent lessons in ``CommunicationStyle.sample_messages`` (already used
by the prompt builder), newest first, capped so the list never grows without bound.
"""

from __future__ import annotations

MAX_SAMPLES = 15


def record_owner_edit(tenant, original_draft: str, final_text: str) -> None:
    from .models import CommunicationStyle

    original = (original_draft or "").strip()
    final = (final_text or "").strip()
    if not final or original == final:
        return  # nothing to learn: empty, or the owner sent the draft unchanged

    if original:
        lesson = f'Khi AI soạn "{original[:80]}", chủ thường sửa lại thành: "{final[:200]}"'
    else:
        # AI could not draft anything (escalation): the owner wrote this from scratch — a
        # direct example of their own voice.
        lesson = f'Chủ tự viết (AI không soạn được): "{final[:200]}"'
    style, _ = CommunicationStyle.objects.get_or_create(tenant=tenant)
    samples = [s for s in (style.sample_messages or []) if s != lesson]
    samples.insert(0, lesson)
    style.sample_messages = samples[:MAX_SAMPLES]
    style.save(update_fields=["sample_messages", "updated_at"])
