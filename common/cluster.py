"""Two machines, one active (cold standby, owner's choice 03/12/2026).

Each machine runs the full stack with its OWN database. A local lease row (``ClusterLease``
"primary", held by this machine's name) records that this machine is the active one; it is
renewed by ``manage.py cluster_guard`` and lapses by itself if the guard stops. Only the
active machine:

- runs the Celery worker and beat (``manage.py run_when_leader``), so no job runs twice;
- lets its personal-Zalo sidecar hold the Zalo session (the sidecar asks ``/cluster/status/``
  and drops its sessions otherwise), so two machines never fight over one Zalo login;
- serves the Cloudflare tunnel (``deploy/tunnel``) and takes the backups.

``cluster_guard`` decides by looking at the public site through Cloudflare: HTTP 530 means no
machine serves it, so after a wait this machine restores the newest backup made by the other
machine and becomes active; an active machine that stops seeing itself there steps down.
See docs/VAN_HANH_2_MAY.md.

With ``CLUSTER_ENABLED=false`` (the default, one machine) every machine is the leader and
nothing here touches the database.
"""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import DateTimeField, ExpressionWrapper, Q
from django.db.models.functions import Now
from django.utils import timezone

logger = logging.getLogger(__name__)

PRIMARY = "primary"
_LONG_AGO = timedelta(days=3650)


def enabled() -> bool:
    return bool(settings.CLUSTER_ENABLED)


def node_name() -> str:
    return settings.CLUSTER_NODE_NAME


def _db_now_plus(seconds: float):
    return ExpressionWrapper(Now() + timedelta(seconds=seconds), output_field=DateTimeField())


def try_acquire(name: str, holder: str, ttl_seconds: float, grace_seconds: float = 0) -> bool:
    """Take or renew lease ``name`` for ``holder``. True when ``holder`` now holds it.

    The holder renews at any time. Anyone else gets it only once it has been expired for
    ``grace_seconds``: that gap lets the old holder notice and stop its work first.
    """
    from .models import ClusterLease

    try:
        with transaction.atomic():
            ClusterLease.objects.get_or_create(
                name=name, defaults={"holder": "", "expires_at": timezone.now() - _LONG_AGO}
            )
    except IntegrityError:
        pass  # another machine created the row at the same moment
    expired = Q(
        expires_at__lt=ExpressionWrapper(
            Now() - timedelta(seconds=grace_seconds), output_field=DateTimeField()
        )
    )
    with transaction.atomic():
        renewed = ClusterLease.objects.filter(name=name, holder=holder).update(
            expires_at=_db_now_plus(ttl_seconds)
        )
        if renewed:
            return True
        return bool(
            ClusterLease.objects.filter(expired, name=name).update(
                holder=holder, acquired_at=Now(), expires_at=_db_now_plus(ttl_seconds)
            )
        )


def release(name: str, holder: str) -> bool:
    """Give the lease up now (clean shutdown) so the other machine need not wait."""
    from .models import ClusterLease

    return bool(
        ClusterLease.objects.filter(name=name, holder=holder).update(
            expires_at=timezone.now() - _LONG_AGO
        )
    )


def holds(name: str, holder: str) -> bool:
    from .models import ClusterLease

    return ClusterLease.objects.filter(name=name, holder=holder, expires_at__gt=Now()).exists()


def is_leader() -> bool:
    """Is this machine the active one? Always True when clustering is off.

    A database error counts as "no": a machine that cannot see the shared database must not
    act on its own.
    """
    if not enabled():
        return True
    try:
        return holds(PRIMARY, node_name())
    except Exception:  # noqa: BLE001 - any DB failure means "not safe to act"
        logger.warning("cluster: cannot read the leader lease", exc_info=True)
        return False


def current_leader() -> dict:
    """``{"holder": ..., "seconds_left": ...}`` of the primary lease (for the status page)."""
    from .models import ClusterLease

    lease = ClusterLease.objects.filter(name=PRIMARY).first()
    if lease is None or not lease.holder:
        return {"holder": "", "seconds_left": 0}
    left = (lease.expires_at - timezone.now()).total_seconds()
    return {"holder": lease.holder, "seconds_left": max(0, int(left))}


def claim_once(key: str, ttl_seconds: float = 24 * 3600) -> bool:
    """True the first time ``key`` is claimed (within ``ttl_seconds``), False after that.

    Used so a delayed send cannot go out twice even if two copies of its job exist (one left
    behind on a machine that lost the lease, one re-queued by the new leader).
    """
    if not enabled():
        return True
    return try_acquire(f"once:{key}", uuid.uuid4().hex, ttl_seconds)


def purge_expired_claims() -> int:
    from .models import ClusterLease

    deleted, _ = ClusterLease.objects.filter(
        name__startswith="once:", expires_at__lt=Now()
    ).delete()
    return deleted


def force_acquire(name: str, holder: str, ttl_seconds: float) -> None:
    """Take the lease whatever it says (the guard decided this machine takes over; after a
    restore the row may still name the other machine, copied from its backup)."""
    from .models import ClusterLease

    ClusterLease.objects.filter(name=name).exclude(holder=holder).delete()
    if not try_acquire(name, holder, ttl_seconds):  # pragma: no cover - defensive
        raise RuntimeError("could not take the lease")
