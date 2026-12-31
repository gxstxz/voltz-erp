from django.urls import path

from . import views

app_name = "inventory"

urlpatterns = [
    path("", views.StockListView.as_view(), name="stock_list"),
    path("movimentacoes/", views.MovementListView.as_view(), name="movement_list"),
    path(
        "produtos/<int:pk>/movimentar/", views.MovementCreateView.as_view(), name="movement_create"
    ),
]
