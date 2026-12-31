from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("", views.DashboardView.as_view(), name="dashboard"),
    path("auditoria/", views.AuditListView.as_view(), name="audit_list"),
    path("loja/", views.StoreSettingsView.as_view(), name="store_settings"),
]
