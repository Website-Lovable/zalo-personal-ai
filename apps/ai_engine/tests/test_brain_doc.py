"""docs/BO_NAO_ZALO_AI.md lists every reply rule with a "key phrase" in backticks. The phrases
must still be in the prompt the AI reads, so the brain document cannot drift from the code."""

import re
from pathlib import Path

import pytest
from django.conf import settings

from apps.ai_engine.models import AIControl
from apps.ai_engine.prompt import build_stable_prompt
from apps.memory.services import MEMORY_SYSTEM

pytestmark = pytest.mark.django_db
DOC = Path(settings.BASE_DIR) / "docs" / "BO_NAO_ZALO_AI.md"


def _phrases() -> list[str]:
    phrases = []
    for line in DOC.read_text(encoding="utf-8").splitlines():
        if "Câu khoá" in line and line.startswith("|"):
            continue  # table header
        if line.startswith("|") or "Câu khoá:" in line:
            phrases += [p for p in re.findall(r"`([^`]+)`", line) if " " in p]
    return phrases


def test_every_key_phrase_is_in_the_prompt(tenant_a):
    owner = build_stable_prompt(tenant_a)
    AIControl.objects.update_or_create(tenant=tenant_a, defaults={"speak_as": "assistant"})
    assistant = build_stable_prompt(tenant_a)
    AIControl.objects.filter(tenant=tenant_a).update(speak_as="consultant")
    consultant = build_stable_prompt(tenant_a)
    corpus = owner + assistant + consultant + MEMORY_SYSTEM
    phrases = _phrases()
    assert len(phrases) >= 20
    missing = [p for p in phrases if p not in corpus]
    assert not missing, f"Key phrases in {DOC.name} not found in the prompt: {missing}"
