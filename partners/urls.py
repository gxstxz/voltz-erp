from django.urls import path

from . import views

app_name = "partners"

urlpatterns = [
    path("clientes/", views.CustomerListView.as_view(), name="customer_list"),
    path("clientes/novo/", views.CustomerCreateView.as_view(), name="customer_create"),
    path("clientes/<int:pk>/", views.CustomerDetailView.as_view(), name="customer_detail"),
    path("clientes/<int:pk>/editar/", views.CustomerUpdateView.as_view(), name="customer_update"),
    path("clientes/<int:pk>/situacao/", views.CustomerToggleView.as_view(), name="customer_toggle"),
    path("clientes/<int:pk>/exportar/", views.CustomerExportView.as_view(), name="customer_export"),
    path(
        "clientes/<int:pk>/anonimizar/",
        views.CustomerAnonymizeView.as_view(),
        name="customer_anonymize",
    ),
    path("fornecedores/", views.SupplierListView.as_view(), name="supplier_list"),
    path("fornecedores/novo/", views.SupplierCreateView.as_view(), name="supplier_create"),
    path("fornecedores/<int:pk>/", views.SupplierDetailView.as_view(), name="supplier_detail"),
    path("fornecedores/<int:pk>/editar/", views.SupplierUpdateView.as_view(), name="supplier_update"),
    path("fornecedores/<int:pk>/situacao/", views.SupplierToggleView.as_view(), name="supplier_toggle"),
]
