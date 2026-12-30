from django.urls import path

from . import views

urlpatterns = [
    path("program/", views.ProgramView.as_view(), name="affiliate-program"),
    path("click/", views.ClickView.as_view(), name="affiliate-click"),
    path("me/", views.MyAffiliateView.as_view(), name="affiliate-me"),
    path("payee/", views.MyPayeeView.as_view(), name="affiliate-payee"),
]
