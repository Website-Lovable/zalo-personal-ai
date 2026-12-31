"""Pluggable CRS adapters.

Every adapter answers three questions: is this phone already a customer, create a lead, add
a note to an existing customer. The base class answers the first one from leads this app
already pushed (``CRSLead``); it only decides the wording of the owner's notification, the
CRS itself still de-duplicates by phone.

- ``mock``: test run without any CRS.
- ``webhook``: signed JSON POST to any URL.
- ``external_leads``: the owner's CRS at aitangtoc.com (``POST /api/public/external-leads``).
  One call both creates and de-duplicates: an existing phone gets a note + a task on the old
  customer. The key comes from ``CRS_EXTERNAL_LEADS_KEY`` in .env, never from the repo.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time

import httpx
from django.conf import settings
from django.utils import timezone

from apps.ai_engine.knowledge import FetchError, check_public

from .models import CRSLead, CRSSettings

SIGNATURE_HEADER = "X-ZaloAI-Signature"
TIMESTAMP_HEADER = "X-ZaloAI-Timestamp"
HTTP_TIMEOUT_SECONDS = 15
RATE_LIMIT_RETRY_SECONDS = 10 * 60  # CRS: same phone more than 3 times in 10 minutes
# Field limits of the CRS endpoint (zod schema in the CRS repo); longer values are a 400.
PROBLEM_MAX_CHARS = 2000
FIELD_LIMITS = {"name": 120, "company": 160, "role": 80, "need_group": 40, "utm_campaign": 200}


class CRSError(Exception):
    """The CRS refused or could not be reached. ``retry`` says whether trying later helps."""

    def __init__(self, message: str, *, retry: bool = True, retry_after: int | None = None):
        super().__init__(message)
        self.retry = retry
        self.retry_after = retry_after


def payload(lead: CRSLead) -> dict:
    """Generic lead document (mock and webhook)."""
    return {
        "full_name": lead.full_name,
        "phone": lead.phone,
        "company": lead.company,
        "role": lead.role,
        "need": {
            "group": lead.need_group,
            "field": lead.field,
            "scale": lead.scale,
            "problem": lead.problem,
            "summary": lead.summary,
            "call_now": lead.call_now,
        },
        "source": lead.source,
        "captured_at": timezone.localtime(lead.captured_at).isoformat(),
        "transcript": lead.transcript,
        "consent": "Khách tự để lại số điện thoại để được tư vấn qua Zalo",
        "data_origin": lead.data_origin,
        "zalo": {
            "channel_type": lead.channel.channel_type if lead.channel else "",
            "contact_id": lead.contact_id,
            "conversation_id": lead.conversation_id,
        },
        "ref": external_id(lead),
    }


def external_id(lead: CRSLead) -> str:
    """One id per push: resending the same push is ignored by the CRS, a new push is not."""
    return f"zalo-ai-lead-{lead.pk}"


def check_webhook_url(url: str) -> None:
    """A customer types this address: it must be a public one (no calls into our network)."""
    if getattr(settings, "CRS_WEBHOOK_ALLOW_PRIVATE", False):
        return
    try:
        check_public(url)
    except FetchError as exc:
        raise CRSError(f"webhook_url: {exc}", retry=False) from exc


class CRSAdapter:
    name = "base"

    def __init__(self, config: CRSSettings, transport: httpx.BaseTransport | None = None):
        self.config = config
        self.transport = transport

    def find_by_phone(self, phone: str) -> str | None:
        """CRS id of an earlier push for this phone ('' if no id came back), else None."""
        earlier = (
            CRSLead.objects.for_tenant(self.config.tenant)
            .filter(phone=phone, status=CRSLead.Status.SENT, adapter=self.name)
            .order_by("id")
            .first()
        )
        return None if earlier is None else earlier.crs_lead_id

    def create_lead(self, lead: CRSLead) -> str:
        raise NotImplementedError

    def add_note(self, crs_id: str, lead: CRSLead) -> str | None:
        """Add the new need to an existing customer; may return the CRS id of the new note."""
        raise NotImplementedError

    def _post(self, url: str, body: bytes, headers: dict) -> httpx.Response:
        try:
            with httpx.Client(timeout=HTTP_TIMEOUT_SECONDS, transport=self.transport) as c:
                response = c.post(url, content=body, headers=headers)
        except httpx.HTTPError as exc:
            raise CRSError(f"network: {exc}") from exc
        if response.status_code == 429:
            raise CRSError("http 429: rate_limited", retry_after=RATE_LIMIT_RETRY_SECONDS)
        if response.status_code >= 400:
            # 4xx = our data or key is wrong: retrying will not help. 5xx: try again later.
            raise CRSError(
                f"http {response.status_code}: {response.text[:200]}",
                retry=response.status_code >= 500,
            )
        return response


def _json(response: httpx.Response) -> dict:
    try:
        data = response.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


class MockAdapter(CRSAdapter):
    """Test run without any CRS: records the push here only."""

    name = "mock"

    def create_lead(self, lead: CRSLead) -> str:
        return f"MOCK-{lead.phone}"

    def add_note(self, crs_id: str, lead: CRSLead) -> str | None:
        return None


class WebhookAdapter(CRSAdapter):
    """POST a signed JSON event: ``lead.create`` or ``lead.update`` (same phone seen before).

    Signature: ``X-ZaloAI-Signature: sha256=HMAC_SHA256(secret, f"{timestamp}.{body}")``.
    """

    name = "webhook"

    def _send(self, event: str, data: dict) -> dict:
        if not self.config.webhook_url:
            raise CRSError("webhook_url is empty", retry=False)
        check_webhook_url(self.config.webhook_url)
        body = json.dumps({"event": event, "lead": data}, ensure_ascii=False).encode()
        headers = {"Content-Type": "application/json; charset=utf-8"}
        if self.config.webhook_secret:
            ts = str(int(time.time()))
            digest = hmac.new(
                self.config.webhook_secret.encode(), ts.encode() + b"." + body, hashlib.sha256
            ).hexdigest()
            headers |= {SIGNATURE_HEADER: f"sha256={digest}", TIMESTAMP_HEADER: ts}
        return _json(self._post(self.config.webhook_url, body, headers))

    def create_lead(self, lead: CRSLead) -> str:
        data = self._send("lead.create", payload(lead))
        return str(data.get("id") or data.get("lead_id") or "")[:100]

    def add_note(self, crs_id: str, lead: CRSLead) -> str | None:
        self._send("lead.update", {**payload(lead), "crs_id": crs_id})
        return None


class ExternalLeadsAdapter(CRSAdapter):
    """aitangtoc.com CRS: one POST creates the lead or attaches it to the existing phone."""

    name = "external_leads"
    SEGMENTS = {"b2b": "B2B", "b2c": "B2C"}

    def body(self, lead: CRSLead) -> dict:
        lines = [
            f"{label}: {value}"
            for label, value in (
                ("Tóm tắt", lead.summary),
                ("Vấn đề muốn giải quyết", lead.problem),
                ("Lĩnh vực", lead.field),
                ("Quy mô", lead.scale),
                ("Muốn được gọi ngay", "Có" if lead.call_now else ""),
                ("Thời gian", f"{timezone.localtime(lead.captured_at):%H:%M %d/%m/%Y}"),
            )
            if value
        ]
        if lead.transcript:
            lines += ["", "Đoạn chat gốc:", lead.transcript]
        problem = "\n".join(lines)
        if len(problem) > PROBLEM_MAX_CHARS:
            problem = problem[: PROBLEM_MAX_CHARS - 1] + "…"
        segment = lead.contact.segment if lead.contact else ""
        data = {
            "name": lead.full_name or "Khách Zalo",
            "phone": lead.phone,
            "source": "zalo",
            "level": "lead_nong" if lead.call_now else "lead_moi",
            "problem": problem,
            "utm_campaign": lead.source,
            "segment": self.SEGMENTS.get(segment, "unknown"),
            "company": lead.company,
            "role": lead.role,
            "need_group": lead.need_group,
            "external_id": external_id(lead),
        }
        data["consent_at"] = timezone.localtime(lead.captured_at).isoformat()
        for field, limit in FIELD_LIMITS.items():
            data[field] = (data.get(field) or "")[:limit].strip()
        return {k: v for k, v in data.items() if v}

    def create_lead(self, lead: CRSLead) -> str:
        url = getattr(settings, "CRS_EXTERNAL_LEADS_URL", "")
        key = getattr(settings, "CRS_EXTERNAL_LEADS_KEY", "")
        if not url or not key:
            raise CRSError("CRS_EXTERNAL_LEADS_URL/KEY chưa có trong .env", retry=False)
        body = json.dumps(self.body(lead), ensure_ascii=False).encode()
        headers = {
            "Content-Type": "application/json; charset=utf-8",
            "x-api-key": key,
            "Authorization": f"Bearer {key}",  # the CRS accepts either header
        }
        data = _json(self._post(url, body, headers))
        if data.get("ok") is False:
            raise CRSError(
                f"crs refused: {json.dumps(data, ensure_ascii=False)[:200]}", retry=False
            )
        return str(data.get("lead_id") or data.get("contact_id") or "")[:100]

    def add_note(self, crs_id: str, lead: CRSLead) -> str | None:
        return self.create_lead(lead)  # the CRS attaches it to the existing customer by phone


def conversation_ref(lead: CRSLead) -> str:
    """One CRS lead per Zalo conversation: retries and later details land on the same lead."""
    return f"zl-t{lead.tenant_id}-ch{lead.channel_id or 0}-cv{lead.conversation_id or 0}"


class ZalobotAdapter(CRSAdapter):
    """Zalobot pilot on aitangtoc.com (``/api/public/zalobot``): lead, handoff, booking.

    Every write is read back from the CRS before it counts as sent: an HTTP 2xx alone is not
    proof that the lead exists (handoff brief 16/12/2026). Demo leads travel as test runs
    (tagged in the CRS, left out of its stats and sales e-mails).
    """

    name = "zalobot"

    def _headers(self) -> dict:
        key = getattr(settings, "ZALOBOT_CRS_KEY", "")
        if not getattr(settings, "ZALOBOT_CRS_URL", "") or not key:
            raise CRSError("ZALOBOT_CRS_URL/KEY chưa có trong .env", retry=False)
        return {"Content-Type": "application/json; charset=utf-8", "x-zalobot-key": key}

    def _send(self, data: dict) -> dict:
        headers = self._headers()
        body = json.dumps(data, ensure_ascii=False).encode()
        out = _json(self._post(settings.ZALOBOT_CRS_URL, body, headers))
        if out.get("ok") is not True:
            raise CRSError(f"crs refused: {json.dumps(out, ensure_ascii=False)[:200]}", retry=False)
        return out

    def read_back(self, lead: CRSLead) -> dict:
        headers = self._headers()
        try:
            with httpx.Client(timeout=HTTP_TIMEOUT_SECONDS, transport=self.transport) as c:
                response = c.get(
                    settings.ZALOBOT_CRS_URL,
                    params={"ref": conversation_ref(lead)},
                    headers=headers,
                )
        except httpx.HTTPError as exc:
            raise CRSError(f"readback network: {exc}") from exc
        if response.status_code >= 400:
            raise CRSError(f"readback http {response.status_code}", retry=True)
        return _json(response)

    def lead_body(self, lead: CRSLead) -> dict:
        problem = "\n".join(
            f"{label}: {value}"
            for label, value in (
                ("Vấn đề", lead.problem),
                ("Lĩnh vực", lead.field),
                ("Quy mô", lead.scale),
            )
            if value
        )
        data = {
            "event": "lead.upsert",
            "event_id": external_id(lead),
            "conversation_ref": conversation_ref(lead),
            "name": (lead.full_name or "Khách Zalobot")[:120],
            "phone": lead.phone,
            "company": lead.company[:160],
            "role": lead.role[:80],
            "department": (lead.department or lead.need_group)[:40],
            "headcount": lead.headcount[:40],
            "timeline": lead.timeline[:60],
            "problem": problem[:1500],
            "summary": lead.summary[:400],
            "hot": lead.call_now,
            "consent_at": timezone.localtime(lead.captured_at).isoformat(),
        }
        if lead.data_origin == "demo":
            data["test_run"] = f"zalo-ai-demo-{lead.pk}"
        return {k: v for k, v in data.items() if v not in ("", None)}

    def create_lead(self, lead: CRSLead) -> str:
        out = self._send(self.lead_body(lead))
        crs_id = str(out.get("lead_id") or "")
        back = self.read_back(lead)
        found = (back.get("lead") or {}) if back.get("ok") else {}
        if not crs_id or found.get("id") != crs_id or found.get("source") != "zalobot":
            # Answered OK but the lead is not there (yet): keep it pending and try again.
            raise CRSError(f"readback_mismatch: sent {crs_id!r}, read {found.get('id')!r}")
        return crs_id[:100]

    def add_note(self, crs_id: str, lead: CRSLead) -> str | None:
        return self.create_lead(lead)  # same conversation = same CRS lead, new note

    def handoff(self, lead: CRSLead, reason: str, docs_sent: list[str]) -> str:
        out = self._send(
            {
                "event": "handoff.create",
                "event_id": f"zalo-ai-handoff-{lead.pk}",
                "conversation_ref": conversation_ref(lead),
                "reason": reason,
                "docs_sent": docs_sent[:10],
            }
        )
        return str(out.get("task_id") or "")[:100]

    def booking_requested(self, lead: CRSLead) -> str:
        out = self._send(
            {
                "event": "booking.update",
                "event_id": f"zalo-ai-booking-req-{lead.pk}",
                "conversation_ref": conversation_ref(lead),
                "status": "requested",
                "note": "Khách muốn đặt lịch tư vấn B2B 20 phút qua Zalobot",
            }
        )
        return str(out.get("task_id") or "")[:100]


ADAPTERS = {a.name: a for a in (MockAdapter, WebhookAdapter, ExternalLeadsAdapter, ZalobotAdapter)}


def is_pilot(lead: CRSLead | None) -> bool:
    """A lead from a channel that answers the website's Zalobot button."""
    return lead is not None and lead.channel_id in getattr(settings, "ZALOBOT_CHANNEL_IDS", [])


def get_adapter(config: CRSSettings, lead: CRSLead | None = None) -> CRSAdapter:
    """The tenant's adapter, except that a Zalobot-channel lead always takes the pilot route.

    Per channel, not per tenant: the pilot must not change where the tenant's other channels
    send their leads (16/12/2026 — switching the tenant to "zalobot" would have rerouted the
    OA channel's real leads too).
    """
    if is_pilot(lead):
        return ZalobotAdapter(config)
    return ADAPTERS.get(config.adapter, MockAdapter)(config)
