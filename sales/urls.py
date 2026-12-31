from django.urls import path

from . import views

app_name = "sales"

urlpatterns = [
    path("pdv/", views.PosView.as_view(), name="pos"),
    path("pdv/produtos/", views.PosProductsView.as_view(), name="pos_products"),
    path("pdv/clientes/", views.PosCustomersView.as_view(), name="pos_customers"),
    path("pdv/concluir/", views.PosCheckoutView.as_view(), name="pos_checkout"),
    path("vendas/", views.SaleListView.as_view(), name="sale_list"),
    path("vendas/<int:pk>/", views.SaleDetailView.as_view(), name="sale_detail"),
    path("vendas/<int:pk>/comprovante/", views.SaleReceiptView.as_view(), name="sale_receipt"),
    path("vendas/<int:pk>/cancelar/", views.SaleCancelView.as_view(), name="sale_cancel"),
    path("vendas/<int:pk>/devolver/", views.SaleReturnView.as_view(), name="sale_return"),
    path("caixa/", views.SessionListView.as_view(), name="session_list"),
    path("caixa/abrir/", views.SessionOpenView.as_view(), name="session_open"),
    path("caixa/movimento/", views.SessionMovementView.as_view(), name="session_movement"),
    path("caixa/fechar/", views.SessionCloseView.as_view(), name="session_close"),
    path("caixa/<int:pk>/", views.SessionDetailView.as_view(), name="session_detail"),
]
