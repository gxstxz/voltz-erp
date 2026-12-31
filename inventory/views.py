from django.contrib import messages
from django.shortcuts import get_object_or_404
from django.utils.functional import cached_property
from django.views.generic import FormView

from accounts.mixins import CapabilityRequiredMixin
from catalog.models import Category, Product
from core.crud import ListPage

from .forms import MovementForm
from .models import StockMovement
from .services import StockError


class StockListView(ListPage):
    model = Product
    queryset = Product.objects.select_related("category")
    capability = "inventory.view"
    manage_capability = "inventory.manage"
    page_title = "Estoque"
    page_subtitle = "Saldo atual e valor pelo custo médio"
    search_placeholder = "Nome, SKU ou código de barras"
    table_template = "inventory/_stock_table.html"

    LEVELS = [("baixo", "Abaixo do mínimo"), ("zerado", "Sem saldo"), ("disponivel", "Com saldo")]

    def get_choice_filters(self):
        return [
            ("categoria", "Categoria", Category.objects.values_list("pk", "name"), "category_id"),
            ("nivel", "Nível", self.LEVELS, self.filter_level),
        ]

    @staticmethod
    def filter_level(queryset, level):
        if level == "baixo":
            return queryset.low_stock()
        return queryset.filter(stock=0) if level == "zerado" else queryset.filter(stock__gt=0)


class MovementListView(ListPage):
    model = StockMovement
    queryset = StockMovement.objects.select_related("product", "user").prefetch_related("source")
    capability = "inventory.view"
    status_filter = False
    search_field = "product__search_text"
    page_title = "Movimentações"
    page_subtitle = "Tudo o que entrou e saiu do estoque"
    search_placeholder = "Nome, SKU ou código de barras do produto"
    table_template = "inventory/_movement_table.html"

    def get_choice_filters(self):
        return [("tipo", "Tipo", StockMovement.Kind.choices, "kind")]


class MovementCreateView(CapabilityRequiredMixin, FormView):
    form_class = MovementForm
    capability = "inventory.manage"
    template_name = "core/form.html"

    @cached_property
    def product(self):
        return get_object_or_404(Product, pk=self.kwargs["pk"])

    def form_valid(self, form):
        try:
            movement = form.save(self.product, self.request.user)
        except StockError as error:
            form.add_error("quantity", str(error))
            return self.form_invalid(form)
        if movement is None:
            messages.info(self.request, "A contagem confere com o saldo. Nada foi alterado.")
        else:
            messages.success(
                self.request, f"Estoque de {self.product} atualizado: {self.product.stock}."
            )
        return super().form_valid(form)

    def get_success_url(self):
        return self.product.get_absolute_url()

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            page_title=f"Movimentar {self.product}",
            page_subtitle=f"Saldo atual: {self.product.stock}",
            cancel_url=self.product.get_absolute_url(),
            **kwargs,
        )
