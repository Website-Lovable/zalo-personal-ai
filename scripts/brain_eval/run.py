"""Run bộ não test conversations through the real reply pipeline. Sends NO Zalo message.

    python run.py --code /path/to/checkout --set checks|situations --out results.json

Uses a throw-away SQLite database with demo data, never the live one. The only outside call is
the Claude API (LLM_PROVIDER=anthropic + ANTHROPIC_API_KEY in the environment; without them the
mock provider answers, which only proves the script runs). Every reply uses the fast model
(Haiku), the one customers get for ordinary chat. Resumable: finished cases are kept.
"""

import argparse
import json
import os
import sys
import tempfile
import time
from datetime import timedelta
from pathlib import Path

args = argparse.ArgumentParser()
args.add_argument("--code", required=True)
args.add_argument("--set", choices=("checks", "situations"), required=True)
args.add_argument("--out", required=True)
args.add_argument("--ids", default="", help="comma-separated case ids; empty runs the set")
args = args.parse_args()

here = Path(__file__).resolve().parent
database = Path(tempfile.mkdtemp()) / "eval.sqlite3"
os.environ["DATABASE_URL"] = f"sqlite:///{database}"
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.test"
os.environ.setdefault("SECRET_KEY", "eval-only")
os.environ["CACHE_BACKEND"] = "locmem"
sys.path[:0] = [str(Path(args.code).resolve()), str(here)]
os.chdir(args.code)

import django  # noqa: E402

django.setup()

from cases import CHECKS, SITUATIONS  # noqa: E402
from django.conf import settings  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.utils import timezone  # noqa: E402

from apps.accounts.models import Tenant  # noqa: E402
from apps.ai_engine import pipeline, routing  # noqa: E402
from apps.ai_engine.models import AIControl, LLMUsage, OwnerProfile  # noqa: E402
from apps.channels.models import Channel  # noqa: E402
from apps.contacts.models import Contact  # noqa: E402
from apps.conversations.models import Conversation, Message  # noqa: E402
from apps.permissions import checker  # noqa: E402
from common.models import DataOrigin  # noqa: E402

try:
    from apps.ai_engine import brain524
except ImportError:  # the checkout that runs today's brain
    brain524 = None

real = os.environ.get("LLM_PROVIDER") == "anthropic"
settings.LLM_PROVIDER = "anthropic" if real else "mock"
settings.ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
settings.LLM_MODEL_MAIN = settings.LLM_MODEL_FAST  # the style/poem re-writes too
settings.LLM_REFUSAL_FALLBACK = False
settings.AI_WEB_SEARCH_ENABLED = False
settings.AI_IMAGE_ENABLED = False
settings.AI_MUSIC_ENABLED = False
routing.pick = lambda *a, **k: routing.fast_route("eval")

call_command("migrate", verbosity=0, interactive=False)

excluded: set[str] = set()
if brain524:
    pick_samples = brain524.samples
    # Fair comparison: never show the model the sample answer of the situation being tested.
    brain524.samples = lambda *a, **k: [s for s in pick_samples(*a, **k) if s not in excluded]

PROFILE = (
    "Học Viện AI (AIVA Group) đào tạo AI cho doanh nghiệp, tư vấn ứng dụng AI và xây ứng dụng "
    "AI. Học tại doanh nghiệp hoặc trực tuyến."
)
DEMO_PRICE = " Giá tham khảo nội bộ (dữ liệu thử): khóa doanh nghiệp 20-30 triệu."
NAME = "AI - Trợ lý Thầy Sơn"


def setup(case, number):
    tenant = Tenant.objects.create(name=f"Eval {number}", slug=f"eval-{number}")
    OwnerProfile.objects.create(
        tenant=tenant,
        owner_name="Sơn",
        owner_gender="male",
        occupation="Chuyên gia AI, Giám đốc Kinh doanh Học Viện AI",
        custom_knowledge=PROFILE + (DEMO_PRICE if case.get("priced") else ""),
        data_origin=DataOrigin.DEMO,
    )
    control = AIControl.for_tenant(tenant)
    role = case["role"]
    control.speak_as = {"assistant": "assistant", "consultant": "consultant"}.get(role, "owner")
    control.disclose_ai_when_asked = role != "owner_no_disclose"
    control.save()
    config = {"speak_as": control.speak_as}
    if control.speak_as == "consultant":
        config["assistant_name"] = NAME
    channel = Channel.objects.create(
        tenant=tenant,
        channel_type="zalo_personal",
        name="Kênh thử",
        config=config,
        data_origin=DataOrigin.DEMO,
    )
    contact = Contact.objects.create(
        tenant=tenant,
        channel=channel,
        zalo_user_id=f"eval-{number}",
        display_name=case["name"],
        relationship_type=case["rel"],
        has_messaged_first=True,
        data_origin=DataOrigin.DEMO,
    )
    conversation = Conversation.objects.create(
        tenant=tenant, channel=channel, contact=contact, data_origin=DataOrigin.DEMO
    )
    if brain524:
        settings.AI_BRAIN_V524_TENANT_IDS = {tenant.pk}
    return tenant, conversation


counter = 0


def add(conversation, direction, text):
    global counter
    counter += 1
    return Message.objects.create(
        tenant=conversation.tenant,
        conversation=conversation,
        direction=direction,
        content=text,
        idempotency_key=f"eval:{counter}",
        zalo_timestamp=timezone.now(),
        data_origin=DataOrigin.DEMO,
    )


def go_back(conversation, hours):
    for message in conversation.messages.all():
        moved = timedelta(hours=hours)
        Message.objects.filter(pk=message.pk).update(
            zalo_timestamp=message.zalo_timestamp - moved, created_at=message.created_at - moved
        )


def usage():
    rows = LLMUsage.objects.values()
    total = {"calls": len(rows)}
    for row in rows:
        for key, value in row.items():
            if "tokens" in key and isinstance(value, int):
                total[key] = total.get(key, 0) + value
    return total


def run(case, number):
    excluded.clear()
    excluded.add(case["id"].split("-")[0])
    tenant, conversation = setup(case, number)
    for item in case["history"]:
        if item[0] == "gap":
            go_back(conversation, item[1])
        else:
            add(conversation, "inbound" if item[0] == "in" else "outbound", item[1])
    turns = []
    for text in case["turns"]:
        if isinstance(text, tuple):
            go_back(conversation, text[1])
            turns.append({"gap_hours": text[1]})
            continue
        add(conversation, "inbound", text)
        conversation = Conversation.objects.select_related("contact", "channel", "tenant").get(
            pk=conversation.pk
        )
        decision = checker.Decision(action=checker.AUTO)
        started = time.time()
        draft = pipeline.generate_draft(conversation, decision)
        turns.append(
            {
                "customer": text,
                "reply": draft.draft,
                "reaction": draft.reaction,
                "action": decision.action,
                "reasons": decision.reasons,
                "model": draft.model,
                "seconds": round(time.time() - started, 1),
            }
        )
        if draft.draft:
            add(conversation, "outbound", draft.draft)
    return {"title": case.get("title", ""), "turns": turns}


cases = CHECKS if args.set == "checks" else SITUATIONS
if args.ids:
    wanted = set(args.ids.split(","))
    cases = [c for c in cases if c["id"] in wanted]
out = Path(args.out)
saved = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
results = saved.get("cases", {})
spent = saved.get("usage", {})
for number, case in enumerate(cases, 1):
    if case["id"] in results:
        continue
    before = usage()
    try:
        results[case["id"]] = run(case, number)
    except Exception as exc:  # noqa: BLE001 - one bad case must not lose the others
        print(case["id"], "ERROR", type(exc).__name__, str(exc)[:200], flush=True)
    else:
        print(case["id"], "OK", flush=True)
    for key, value in usage().items():
        spent[key] = spent.get(key, 0) + value - before.get(key, 0)
    out.write_text(
        json.dumps(
            {"real_ai": real, "model": settings.LLM_MODEL_FAST, "usage": spent, "cases": results},
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
print(f"DONE {len(results)}/{len(cases)} usage={spent}")
