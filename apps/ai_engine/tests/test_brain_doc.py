"""docs/BO_NAO_ZALO_AI.md is bộ não Zalo AI V5.0 (owner, 07/12/2026), kept verbatim, plus
Phụ lục A that maps each V5.0 rule to a "key phrase" in backticks. The phrases must still be in
the prompt the AI reads, so the brain document cannot drift from the code; and the document
must keep every part (Phần 0-32) of V5.0."""

import re
from pathlib import Path

import pytest
from django.conf import settings

from apps.ai_engine import brain
from apps.ai_engine.models import AIControl
from apps.ai_engine.prompt import build_stable_prompt
from apps.memory.services import MEMORY_SYSTEM

pytestmark = pytest.mark.django_db
DOC = Path(settings.BASE_DIR) / "docs" / "BO_NAO_ZALO_AI.md"


def _appendix() -> list[str]:
    text = DOC.read_text(encoding="utf-8")
    start = text.index("## Phụ lục A")
    end = text.index("## Phụ lục B")
    return text[start:end].splitlines()


def _phrases() -> list[str]:
    phrases = []
    for line in _appendix():
        if not line.startswith("|") or "Câu khoá" in line:
            continue  # prose or table header
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 3:
            continue
        phrases += [p for p in re.findall(r"`([^`]+)`", cells[2]) if " " in p]
    return phrases


def test_doc_is_brain_v5_with_every_part():
    text = DOC.read_text(encoding="utf-8")
    assert "BỘ NÃO ZALO AI - BẢN V5.0" in text
    assert brain.BRAIN_VERSION == "V5.21"
    for version in (
        "V5.3",
        "V5.4",
        "V5.5",
        "V5.6",
        "V5.7",
        "V5.8",
        "V5.9",
        "V5.10",
        "V5.12",
        "V5.13",
        "V5.14",
        "V5.15",
        "V5.16",
        "V5.17",
        "V5.18",
        "V5.19",
        "V5.20",
        "V5.21",
        "V5.24",
        "V5.25",
    ):
        assert f"## Bổ sung {version}" in text
    for number in range(33):
        assert re.search(rf"^## PHẦN {number}\. ", text, re.M), f"Phần {number} missing"
    assert "HẾT TÀI LIỆU" in text


def test_every_key_phrase_is_in_the_prompt(tenant_a, settings):
    owner = build_stable_prompt(tenant_a)
    AIControl.objects.update_or_create(tenant=tenant_a, defaults={"speak_as": "assistant"})
    assistant = build_stable_prompt(tenant_a)
    AIControl.objects.filter(tenant=tenant_a).update(speak_as="consultant")
    consultant = build_stable_prompt(tenant_a)
    AIControl.objects.filter(tenant=tenant_a).update(speak_as="owner", disclose_ai_when_asked=False)
    owner_no_disclose = build_stable_prompt(tenant_a)
    settings.AI_BRAIN_V524_TENANT_IDS = {tenant_a.pk}
    layered = build_stable_prompt(tenant_a, group="customer") + build_stable_prompt(
        tenant_a, group="family"
    )
    corpus = owner + assistant + consultant + owner_no_disclose + layered + MEMORY_SYSTEM
    phrases = _phrases()
    assert len(phrases) >= 100
    missing = [p for p in phrases if p not in corpus]
    assert not missing, f"Key phrases in {DOC.name} not found in the prompt: {missing}"


def test_prompt_names_the_brain_version(tenant_a):
    assert f"bộ não Zalo AI {brain.BRAIN_VERSION}" in build_stable_prompt(tenant_a)
