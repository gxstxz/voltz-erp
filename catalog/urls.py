from django.urls import path

from . import views

app_name = "catalog"

urlpatterns = [
    path("produtos/", views.ProductListView.as_view(), name="product_list"),
    path("produtos/novo/", views.ProductCreateView.as_view(), name="product_create"),
    path("produtos/<int:pk>/", views.ProductDetailView.as_view(), name="product_detail"),
    path("produtos/<int:pk>/editar/", views.ProductUpdateView.as_view(), name="product_update"),
    path("produtos/<int:pk>/situacao/", views.ProductToggleView.as_view(), name="product_toggle"),
    path("categorias/", views.CategoryListView.as_view(), name="category_list"),
    path("categorias/nova/", views.CategoryCreateView.as_view(), name="category_create"),
    path("categorias/<int:pk>/editar/", views.CategoryUpdateView.as_view(), name="category_update"),
    path("categorias/<int:pk>/situacao/", views.CategoryToggleView.as_view(), name="category_toggle"),
    path("marcas/", views.BrandListView.as_view(), name="brand_list"),
    path("marcas/nova/", views.BrandCreateView.as_view(), name="brand_create"),
    path("marcas/<int:pk>/editar/", views.BrandUpdateView.as_view(), name="brand_update"),
    path("marcas/<int:pk>/situacao/", views.BrandToggleView.as_view(), name="brand_toggle"),
]
