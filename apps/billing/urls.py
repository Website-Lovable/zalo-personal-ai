from django.urls import path

from . import views

urlpatterns = [
    path("status/", views.BillingStatusView.as_view(), name="billing-status"),
    path("trial/", views.StartTrialView.as_view(), name="billing-trial"),
    path("checkout/", views.CheckoutView.as_view(), name="billing-checkout"),
    path("orders/", views.OrderListView.as_view(), name="billing-orders"),
    path("orders/<str:order_code>/", views.OrderDetailView.as_view(), name="billing-order"),
    path("onepay/return/", views.OnePayReturnView.as_view(), name="billing-onepay-return"),
    path("onepay/ipn/", views.OnePayIPNView.as_view(), name="billing-onepay-ipn"),
    path("sepay/webhook/", views.SePayWebhookView.as_view(), name="billing-sepay-webhook"),
]
