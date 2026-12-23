"""Per-tenant display preferences of the admin UI (stored in ``tenant.settings["ui"]``).

``show_demo`` (default off): demo records (data_origin=demo) are hidden from the numbers and the
lists of "Hôm nay", "Hội thoại" and "Việc cần làm", so the figures only describe real customers.
Every list that is counted on "Hôm nay" uses :func:`hide_demo`, so a number and the list it links to
always agree.
"""

from __future__ import annotations

from common.models import DataOrigin


def show_demo(tenant) -> bool:
    return bool(((getattr(tenant, "settings", None) or {}).get("ui") or {}).get("show_demo"))


def set_show_demo(tenant, value: bool) -> None:
    settings = dict(tenant.settings or {})
    settings["ui"] = {**(settings.get("ui") or {}), "show_demo": bool(value)}
    tenant.settings = settings
    tenant.save(update_fields=["settings", "updated_at"])


def hide_demo(qs, tenant, field: str = "data_origin"):
    """Drop demo rows unless the tenant asked to see them."""
    return qs if show_demo(tenant) else qs.filter(**{field: DataOrigin.REAL})


def hide_demo_in_lists(view, qs, tenant):
    """Same as :func:`hide_demo`, but only for list/count requests of a viewset: a single demo item
    opened by link (or approved from a notification) must still be reachable."""
    return hide_demo(qs, tenant) if getattr(view, "action", None) in ("list", "counts") else qs
