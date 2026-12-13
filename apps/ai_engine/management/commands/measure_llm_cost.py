"""Measure what one reply costs, before and after the cost plan (PR #73), on the real API.

    python manage.py measure_llm_cost --tenant <slug> [--compare] [--budget 0.50]

Runs a fixed set of sample Zalo messages (simple chat and harder asks) through the reply
prompt of one tenant and prints, per case and in total: the model the router picked, tokens
and cost. ``--compare`` also runs every case the old way (main model, effort medium,
max_tokens 8000) so the two can be set side by side.

Nothing is sent to Zalo and nothing is stored: the command only builds the prompt and calls
the model. It stops before the next call once the spend reaches ``--budget`` (USD).
The API key is the one already in the server's ``.env`` (ANTHROPIC_API_KEY).
"""

from __future__ import annotations

from dataclasses import dataclass

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.accounts.models import Tenant
from apps.ai_engine import routing
from apps.ai_engine.llm import LLMError, LLMMessage, LLMResult, get_llm_provider
from apps.ai_engine.prompt import REPLY_SCHEMA, build_stable_prompt
from apps.channels.models import Channel

# USD per million tokens: input, output, cache read, cache write (5 minutes).
PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00, 0.10, 2.50),
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
}

# (relationship, message). Most real traffic is the first kind: short everyday chat.
CASES: list[tuple[str, str]] = [
    ("friend", "Chào anh, dạo này khỏe không?"),
    ("friend", "Ok anh nhé"),
    ("friend", "Mai anh rảnh không, đi cà phê nha"),
    ("family", "Con ăn cơm chưa?"),
    ("family", "Tối nay mấy giờ con về?"),
    ("family", "Bố nhớ uống thuốc nha"),
    ("colleague", "Anh ơi file báo cáo em gửi rồi ạ"),
    ("colleague", "Chiều nay họp lúc 3h đúng không anh?"),
    ("colleague", "Dạ em cảm ơn anh"),
    ("acquaintance", "Chúc anh cuối tuần vui vẻ"),
    ("acquaintance", "Hôm qua gặp anh vui quá"),
    ("customer", "Chào anh, em muốn hỏi về khoá học AI"),
    ("customer", "Khoá học học online hay offline vậy anh?"),
    ("customer", "Dạ em cảm ơn, để em suy nghĩ thêm"),
    ("customer", "Lớp gần nhất khai giảng khi nào ạ?"),
    ("partner", "Anh gửi giúp em địa chỉ văn phòng nhé"),
    ("unknown", "Ai vậy ạ?"),
    ("unknown", "Xin chào"),
    ("friend", "Haha chuẩn luôn"),
    ("friend", "Chúc mừng sinh nhật anh nhé!"),
    ("family", "Làm cho bố bài thơ lục bát chúc mừng sinh nhật mẹ"),
    ("customer", "Khoá học này giá bao nhiêu vậy anh?"),
    ("customer", "Em muốn đặt hàng luôn, gọi cho em nhé"),
    ("friend", "Thiết kế giúp mình cái poster khai trương quán"),
    ("colleague", "Hướng dẫn chi tiết từng bước giúp em cách dùng AI viết email"),
    ("partner", "Bên anh có xuất hoá đơn và ký hợp đồng được không?"),
    ("friend", "Sáng tác giúp mình một bài hát ngắn về Hà Nội"),
    (
        "customer",
        "Chào anh, bên em là công ty sản xuất 200 người, đang muốn đào tạo AI cho phòng "
        "kinh doanh và phòng nhân sự, mỗi phòng khoảng 20 người. Bên anh có chương trình "
        "riêng cho doanh nghiệp không, học vào cuối tuần được không, và có cấp chứng nhận "
        "cho học viên không ạ? Em cần gửi đề xuất cho giám đốc trong tuần này.",
    ),
]


@dataclass
class Spend:
    calls: int = 0
    usd: float = 0.0


def cost(result: LLMResult) -> float:
    price = PRICES.get(_family(result.model))
    if price is None:
        return 0.0
    u = result.usage
    return (
        u.input_tokens * price[0]
        + u.output_tokens * price[1]
        + u.cache_read_input_tokens * price[2]
        + u.cache_creation_input_tokens * price[3]
    ) / 1_000_000


def _family(model: str) -> str:
    return next((name for name in PRICES if (model or "").startswith(name)), model or "")


class Command(BaseCommand):
    help = "Measure reply cost per message on the real model (nothing sent, nothing stored)."

    def add_arguments(self, parser):
        parser.add_argument("--tenant", help="Tenant slug (default: the first tenant)")
        parser.add_argument("--compare", action="store_true", help="Also run the old way")
        parser.add_argument("--budget", type=float, default=0.50, help="Stop at this USD spend")
        parser.add_argument("--limit", type=int, default=0, help="Only the first N cases")

    def handle(self, *args, **opts):
        qs = Tenant.objects.order_by("id")
        tenant = qs.filter(slug=opts["tenant"]).first() if opts["tenant"] else qs.first()
        if tenant is None:
            raise CommandError("Tenant not found")
        channel = Channel.objects.filter(tenant=tenant).order_by("id").first()
        stable = build_stable_prompt(tenant, channel)
        cases = CASES[: opts["limit"]] if opts["limit"] else CASES
        self.budget, self.spend = opts["budget"], Spend()
        self.provider = get_llm_provider("main")
        self.stdout.write(f"Tenant {tenant.slug}, {len(cases)} cases, budget ${self.budget:.2f}")

        new = self._run("new", cases, stable, self._new_route)
        old = self._run("old", cases, stable, self._old_route) if opts["compare"] else None

        fast = sum(1 for r in new if r and r[0] == "fast")
        done = [r for r in new if r]
        self.stdout.write("")
        self.stdout.write(f"Routing: {fast}/{len(done)} cases on the fast model")
        self._total("new", done)
        if old is not None:
            self._total("old", [r for r in old if r])
        self.stdout.write(f"Spent ${self.spend.usd:.4f} in {self.spend.calls} calls")

    @staticmethod
    def _new_route(relationship: str, text: str):
        reason = routing.needs_main(text, relationship=relationship, has_media=False)
        return routing.main_route(reason) if reason else routing.fast_route()

    @staticmethod
    def _old_route(relationship: str, text: str):
        return routing.Route("main", settings.LLM_MODEL_MAIN, "medium", 8000, None, "old")

    def _call(self, route, stable, volatile, text) -> LLMResult | None:
        if self.spend.usd >= self.budget:
            return None
        result = self.provider.generate(
            [LLMMessage("user", text)],
            system=volatile,
            cacheable_system=stable,
            max_tokens=route.max_tokens,
            model=route.model,
            json_schema=REPLY_SCHEMA,
            effort=route.effort,
            thinking=route.thinking,
        )
        self.spend.calls += 1
        self.spend.usd += cost(result)
        return result

    def _run(self, label, cases, stable, pick):
        self.stdout.write(f"\n== {label} ==")
        rows = []
        now = timezone.localtime().strftime("%Y-%m-%d %H:%M")
        for i, (relationship, text) in enumerate(cases, 1):
            route = pick(relationship, text)
            volatile = f"## Relationship\nThe contact is your {relationship}.\nNow: {now}."
            extra = 0.0
            try:
                result = self._call(route, stable, volatile, text)
                if (
                    result is not None
                    and route.kind == "fast"
                    and (result.refused or result.stop_reason == "max_tokens")
                ):
                    extra = cost(result)
                    route = routing.main_route("fast_retry")
                    result = self._call(route, stable, volatile, text)
            except LLMError as exc:
                self.stdout.write(f"{i:>2} {label} error: {exc}")
                rows.append(None)
                continue
            if result is None:
                self.stdout.write(f"Budget reached, stopping before case {i}.")
                break
            usd = cost(result) + extra
            u = result.usage
            self.stdout.write(
                f"{i:>2} {route.kind:<4} {_family(result.model):<18} in={u.input_tokens} "
                f"cr={u.cache_read_input_tokens} cw={u.cache_creation_input_tokens} "
                f"out={u.output_tokens} ${usd:.5f}  {text[:40]}"
            )
            rows.append((route.kind, usd, u.output_tokens))
        return rows

    def _total(self, label, rows):
        if not rows:
            self.stdout.write(f"{label}: no results")
            return
        usd = sum(r[1] for r in rows)
        out = sum(r[2] for r in rows) / len(rows)
        self.stdout.write(
            f"{label}: ${usd:.4f} for {len(rows)} replies, ${usd / len(rows):.5f} per reply, "
            f"{out:.0f} output tokens per reply"
        )
