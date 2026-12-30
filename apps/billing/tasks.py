from celery import shared_task

from . import services


@shared_task
def billing_housekeeping():
    expired_orders = services.expire_stale_orders()
    plans = services.expire_paid_plans()
    ai_limit_notified = services.notify_ai_turn_limit()
    free_notified = services.notify_free_period()
    return {
        "expired_orders": expired_orders,
        "ai_limit_notified": ai_limit_notified,
        "free_notified": free_notified,
        **plans,
    }
