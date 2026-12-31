from django.urls import path

from . import views

app_name = "reports"

urlpatterns = [
    path("vendas/", views.SalesReportView.as_view(), name="sales"),
    path("margem/", views.MarginReportView.as_view(), name="margin"),
    path("estoque/", views.StockReportView.as_view(), name="stock"),
    path("resultado/", views.IncomeReportView.as_view(), name="income"),
    path("vendedores/", views.SellersReportView.as_view(), name="sellers"),
]
