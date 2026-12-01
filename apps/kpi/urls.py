from django.urls import path

from . import views

urlpatterns = [
    path("", views.KPIView.as_view(), name="kpi"),
    path("report/", views.KPIReportView.as_view(), name="kpi-report"),
]
