from django.urls import path

from . import views

app_name = "purchasing"

urlpatterns = [
    path("", views.OrderListView.as_view(), name="order_list"),
    path("novo/", views.OrderFormView.as_view(), name="order_create"),
    path("<int:pk>/", views.OrderDetailView.as_view(), name="order_detail"),
    path("<int:pk>/editar/", views.OrderFormView.as_view(), name="order_update"),
    path("<int:pk>/enviar/", views.OrderSendView.as_view(), name="order_send"),
    path("<int:pk>/cancelar/", views.OrderCancelView.as_view(), name="order_cancel"),
    path("<int:pk>/receber/", views.OrderReceiveView.as_view(), name="order_receive"),
]
