from django.db.models import Count, Q
from django.urls import reverse_lazy
from django.views.generic import DetailView

from accounts.mixins import CapabilityRequiredMixin
from core.crud import CreatePage, ListPage, ToggleActiveView, UpdatePage

from .forms import BrandForm, CategoryForm, ProductForm
from .models import Brand, Category, Product


class ProductListView(ListPage):
    model = Product
    capability = "catalog.view"
    manage_capability = "catalog.manage"
    page_title = "Produtos"
    page_subtitle = "Itens vendidos pela loja"
    create_label = "Novo produto"
    create_url = reverse_lazy("catalog:product_create")
    search_placeholder = "Nome, SKU ou código de barras"
    table_template = "catalog/_product_table.html"

    def get_queryset(self):
        return super().get_queryset().select_related("category", "brand")

    def get_choice_filters(self):
        return [
            ("categoria", "Categoria", Category.objects.values_list("pk", "name"), "category_id"),
            ("marca", "Marca", Brand.objects.values_list("pk", "name"), "brand_id"),
        ]


class ProductDetailView(CapabilityRequiredMixin, DetailView):
    model = Product
    queryset = Product.objects.select_related("category", "brand")
    capability = "catalog.view"
    template_name = "catalog/product_detail.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if self.request.user.can("inventory.view"):
            context["movements"] = self.object.movements.select_related(
                "user"
            ).prefetch_related("source")[:10]
        return context


class ProductCreateView(CreatePage):
    model = Product
    form_class = ProductForm
    capability = "catalog.manage"
    page_title = "Novo produto"
    success_url = reverse_lazy("catalog:product_list")


class ProductUpdateView(UpdatePage):
    model = Product
    form_class = ProductForm
    capability = "catalog.manage"

    def get_success_url(self):
        return self.object.get_absolute_url()

    get_cancel_url = get_success_url


class ProductToggleView(ToggleActiveView):
    model = Product
    capability = "catalog.manage"
    success_url = reverse_lazy("catalog:product_list")


class LabelListView(ListPage):
    """Base das listagens de categorias e marcas."""

    capability = "catalog.manage"
    manage_capability = "catalog.manage"
    search_placeholder = "Nome"
    table_template = "catalog/_label_table.html"

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .annotate(total=Count("products", filter=Q(products__is_active=True)))
            .order_by("name")
        )

    def get_context_data(self, **kwargs):
        name = self.model._meta.model_name
        return super().get_context_data(
            update_url_name=f"catalog:{name}_update",
            toggle_url_name=f"catalog:{name}_toggle",
            **kwargs,
        )


class CategoryListView(LabelListView):
    model = Category
    page_title = "Categorias"
    page_subtitle = "Organizam o catálogo e os relatórios"
    create_label = "Nova categoria"
    create_url = reverse_lazy("catalog:category_create")


class CategoryCreateView(CreatePage):
    model = Category
    form_class = CategoryForm
    capability = "catalog.manage"
    page_title = "Nova categoria"
    success_url = reverse_lazy("catalog:category_list")


class CategoryUpdateView(UpdatePage):
    model = Category
    form_class = CategoryForm
    capability = "catalog.manage"
    success_url = reverse_lazy("catalog:category_list")


class CategoryToggleView(ToggleActiveView):
    model = Category
    capability = "catalog.manage"
    success_url = reverse_lazy("catalog:category_list")


class BrandListView(LabelListView):
    model = Brand
    page_title = "Marcas"
    page_subtitle = "Fabricantes dos produtos"
    create_label = "Nova marca"
    create_url = reverse_lazy("catalog:brand_create")


class BrandCreateView(CreatePage):
    model = Brand
    form_class = BrandForm
    capability = "catalog.manage"
    page_title = "Nova marca"
    success_url = reverse_lazy("catalog:brand_list")


class BrandUpdateView(UpdatePage):
    model = Brand
    form_class = BrandForm
    capability = "catalog.manage"
    success_url = reverse_lazy("catalog:brand_list")


class BrandToggleView(ToggleActiveView):
    model = Brand
    capability = "catalog.manage"
    success_url = reverse_lazy("catalog:brand_list")
