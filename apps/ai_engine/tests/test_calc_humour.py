"""Exact maths and a sense of humour (anh Sơn, 07/12/2026: "giỏi tính toán, phân tích, có
khiếu hài hước").

The model never does arithmetic itself: calc.py computes what the contact asks (bill split,
percent, interest, instalment, dates...) and the prompt carries the exact results. Humour has
rules in the prompt plus a code-side mood hint (no jokes when the contact is sad or upset)."""

from datetime import date, datetime
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.ai_engine import calc, pipeline, safety
from apps.ai_engine.models import AIReplyLog
from apps.ai_engine.prompt import build_stable_prompt, build_volatile_prompt, humour_hint
from apps.memory.services import get_context

TODAY = date(2026, 12, 7)  # a Monday


def find(text):
    return calc.find([text], TODAY)


# --- numbers -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text,value",
    [
        ("1tr2", 1_200_000),
        ("2 tỷ 3", 2_300_000_000),
        ("500k", 500_000),
        ("1k5", 1_500),
        ("1.200.000đ", 1_200_000),
        ("1,5 triệu", 1_500_000),
        ("300 nghìn đồng", 300_000),
        ("1 triệu 200 nghìn", 1_200_000),
        ("2 củ", 2_000_000),
        ("1tr250", 1_250_000),
    ],
)
def test_vietnamese_money_shorthand(text, value):
    found = calc.amounts(text)
    assert len(found) == 1 and found[0].money and found[0].value == value


@pytest.mark.parametrize(
    "text,value",
    [
        ("1.200", 1200),
        ("1,5", Decimal("1.5")),
        ("2.75", Decimal("2.75")),
        ("1.234,5", Decimal("1234.5")),
    ],
)
def test_parse_number(text, value):
    assert calc.parse_number(text) == value


def test_phone_numbers_dates_and_ranges_are_not_amounts():
    assert calc.amounts("Số em 0912345678 nhé") == []
    assert find("đi 2-3 ngày thôi, 10:30 gặp nhé") == []
    assert find("Số em 0912 345 678 nhé, gọi em") == []


def test_formatting():
    assert calc.fmt_money(Decimal(240000)) == "240.000đ (240k)"
    assert calc.fmt_money(Decimal(1200000)) == "1.200.000đ (1,2 triệu)"
    assert calc.fmt_money(Decimal("333333.33")) == "≈ 333.333đ"
    assert calc.fmt_number(Decimal("1234.5")) == "1.234,5"
    assert calc.fmt_number(Decimal(-5)) == "-5"


def test_evaluate_is_safe():
    assert calc.evaluate('"12" * ("3" + "4")') == 84
    for bad in ('__import__("os")', '"1" / "0"', '"2" ** "3"', "1 +"):
        with pytest.raises(ValueError):
            calc.evaluate(bad)


# --- what the contact asks -----------------------------------------------------------------


def test_bill_split():
    out = find("Tối qua ăn hết 1tr2, chia đều cho 5 người thì mỗi người bao nhiêu?")
    assert out == ["1.200.000đ (1,2 triệu) chia 5 người = 240.000đ (240k) mỗi người"]


def test_arithmetic_with_words_and_symbols():
    assert find("1.250.000 x 3 + 200k là bao nhiêu") == [
        "1.250.000 * 3 + 200k = 3.950.000đ (3,95 triệu)"
    ]
    assert find("500k : 4 bằng mấy") == ["500k / 4 = 125.000đ (125k)"]
    assert find("12*(3+4) = ?") == ["12*(3+4) = 84"]
    assert find("10 triệu chia 3 là bao nhiêu") == ["10 trieu / 3 = ≈ 3.333.333đ (≈ 3,333 triệu)"]


def test_no_calculation_without_a_question():
    assert find("Hôm nay con được 10 điểm toán") == []
    assert find("áo 450k nhé") == []


def test_percentages():
    out = find("áo 450k giảm 30% còn bao nhiêu")
    assert "30% của 450.000đ (450k) = 135.000đ (135k)" in out
    assert "450.000đ (450k) giảm 30% = 315.000đ (315k)" in out
    assert any("tăng 25%" in r for r in find("giá cũ 2tr nay 2tr5 tăng bao nhiêu %"))


def test_interest_and_instalments():
    out = find("gửi tiết kiệm 100 triệu lãi 6%/năm 12 tháng được bao nhiêu")
    assert out[0].startswith("Lãi đơn: 100.000.000đ (100 triệu) × 6%/năm × 12 tháng")
    assert "tiền lãi 6.000.000đ (6 triệu)" in out[0]
    assert "≈ 106.167.781đ" in out[1]
    loan = find("vay 500tr lãi 9%/năm trả góp 5 năm mỗi tháng trả bao nhiêu")
    assert any("≈ 10.379.178đ" in r and "60 tháng" in r for r in loan)


def test_average_and_period_comparison():
    assert find("con được 9 điểm, 8 điểm, 10 điểm, trung bình là mấy") == [
        "Trung bình (9 + 8 + 10) : 3 = 9"
    ]
    out = find("gói A 300k/tháng, gói B 3tr/năm cái nào rẻ hơn")
    assert "3.000.000đ (3 triệu)/năm = 250.000đ (250k)/tháng = 3.000.000đ (3 triệu)/năm" in out


def test_dates():
    assert find("còn bao nhiêu ngày nữa đến 25/12") == [
        "Hôm nay Thứ Hai, 07/12/2026; 25/12 là Thứ Sáu, 25/12/2026: còn 18 ngày"
    ]
    assert "còn 61 ngày" in find("bao lâu nữa tới Tết vậy")[0]
    assert find("từ 1/12 đến 15/1 là bao nhiêu ngày")[0].endswith(
        "45 ngày (tính cả hai đầu là 46 ngày)"
    )
    assert find("45 ngày nữa là ngày nào")[0].endswith("là Thứ Năm, 21/01/2027")
    assert find("2 tháng nữa")[0].endswith("là Chủ nhật, 07/02/2027")
    assert find("25/12 là thứ mấy") == ["25/12 là Thứ Sáu, 25/12/2026"]
    assert find("31/2 là thứ mấy") == []


def test_money_values_match_any_spelling():
    assert calc.money_values("mỗi người 240k, tổng 1tr2") == {Decimal(240000), Decimal(1200000)}
    assert safety.unknown_amounts("mỗi người 240.000đ", "1tr2 chia 5 = 240k") == []
    assert safety.unknown_amounts("giá 300k", "khung giá 200k-250k") == ["300k"]


# --- prompt --------------------------------------------------------------------------------


@pytest.mark.django_db
def test_stable_prompt_has_the_maths_and_humour_rules(tenant_a):
    text = build_stable_prompt(tenant_a)
    assert "never do arithmetic, percentages, interest or date counting in your head" in text
    assert "Never invent figures" in text
    assert "conclusion first in one line" in text
    assert "Sense of humour (khiếu hài hước)" in text
    assert "Never reuse a joke, pun or funny phrase" in text
    assert "playful teasing only with family, close friends" in text


@pytest.mark.django_db
def test_volatile_prompt_carries_exact_results_and_weekday(inbound, conversation):
    inbound("Tối qua ăn hết 1tr2, chia đều cho 5 người thì mỗi người bao nhiêu?")
    now = timezone.make_aware(datetime(2026, 12, 7, 9, 0))
    text = build_volatile_prompt(conversation, get_context(conversation), now=now)
    assert "## Calculations (exact, computed by code; use as written)" in text
    assert "- 1.200.000đ (1,2 triệu) chia 5 người = 240.000đ (240k) mỗi người" in text
    assert "2026-12-07 09:00" in text and "Thứ Hai" in text


@pytest.mark.django_db
def test_no_calculation_section_for_small_talk(inbound, conversation):
    inbound("Dạo này khỏe không anh")
    text = build_volatile_prompt(conversation, get_context(conversation))
    assert "Calculations" not in text


@pytest.mark.parametrize(
    "texts,relationship,expect",
    [
        (["Con buồn quá mẹ ơi"], "family", "no jokes"),
        (["huhu em bị mất ví"], "friend", "no jokes"),
        (["Em cần gấp lắm"], "customer", "no jokes"),
        (["Haha anh hài thật"], "friend", "play along"),
        (["kkk chuẩn luôn =))"], "customer", "(no teasing)"),
        (["Mai đi buôn bán ở chợ"], "friend", ""),
        (["Gấp đôi số lượng nhé"], "friend", ""),
        ([""], "friend", ""),
    ],
)
def test_humour_hint(texts, relationship, expect):
    hint = humour_hint(texts, relationship)
    assert (expect in hint) if expect else hint == ""


@pytest.mark.django_db
def test_volatile_prompt_carries_the_mood(inbound, conversation):
    inbound("Con mệt quá, sốt từ tối qua")
    text = build_volatile_prompt(conversation, get_context(conversation))
    assert "Mood: the contact's latest message is sad" in text


# --- safety check after the model ----------------------------------------------------------


@pytest.mark.django_db
def test_friend_bill_split_answer_is_sent(llm, inbound, conversation):
    llm.reply("1tr2 chia 5 là 240k mỗi người nha 😆", confidence=0.9)
    run = pipeline.process_inbound_message(
        inbound("Tối qua ăn hết 1tr2, chia đều 5 người mỗi người bao nhiêu").pk
    )
    assert "output:money_amount" not in run.reasons


@pytest.mark.django_db
def test_invented_amount_still_held(llm, inbound, conversation):
    llm.reply("Mỗi người 300k nha", confidence=0.9)
    run = pipeline.process_inbound_message(
        inbound("Tối qua ăn hết 1tr2, chia đều 5 người mỗi người bao nhiêu").pk
    )
    assert "output:money_amount" in run.reasons


@pytest.mark.django_db
def test_customer_computed_amount_waits_for_owner(llm, inbound, conversation):
    conversation.contact.relationship_type = "customer"
    conversation.contact.save()
    llm.reply("3 gói là 1tr5 anh nhé", confidence=0.9)
    run = pipeline.process_inbound_message(inbound("Gói 500k thì 3 gói là bao nhiêu?").pk)
    assert run.outcome != AIReplyLog.Outcome.SENT
