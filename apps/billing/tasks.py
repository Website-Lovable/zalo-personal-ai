from celery import shared_task

from . import services


@shared_task
def billing_housekeeping():
    expired_orders = services.expire_stale_orders()
    plans = services.expire_paid_plans()
    return {"expired_orders": expired_orders, **plans}
