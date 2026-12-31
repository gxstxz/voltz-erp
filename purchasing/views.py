import re

from django.contrib import messages
from django.db.models import Q
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse_lazy
from django.utils.formats import number_format
from django.views.generic import DetailView, View

from accounts.mixins import CapabilityRequiredMixin
from catalog.models import Product
from core.crud import ListPage
from partners.models import Supplier

from . import services
from .forms import ItemFormSet, OrderForm, ReceiveForm
from .models import PurchaseOrder
from .services import PurchaseError


class OrderListView(ListPage):
    model = PurchaseOrder
    capability = "purchases.view"
    manage_capability = "purchases.manage"
    status_filter = False
    search_field = "supplier__search_text"
    page_title = "Compras"
    page_subtitle = "Pedidos feitos aos fornecedores"
    create_label = "Novo pedido"
    create_url = reverse_lazy("purchasing:order_create")
    search_placeholder = "Número do pedido ou fornecedor"
    table_template = "purchasing/_order_table.html"

    def get_queryset(self):
        return super().get_queryset().select_related("supplier").with_total().order_by(
            "-created_at", "-pk"
        )

    def apply_search(self, queryset, term):
        number = re.fullmatch(r"(?:pc-?)?0*([0-9]{1,9})", term, re.IGNORECASE)
        if number:
            return queryset.filter(pk=number[1])
        return super().apply_search(queryset, term)

    def get_choice_filters(self):
        suppliers = [(s.pk, str(s)) for s in Supplier.objects.all()]
        return [
            ("fornecedor", "Fornecedor", suppliers, "supplier_id"),
            ("situacao", "Situação", PurchaseOrder.Status.choices, "status"),
        ]


class OrderDetailView(CapabilityRequiredMixin, DetailView):
    model = PurchaseOrder
    queryset = PurchaseOrder.objects.select_related("supplier", "created_by").prefetch_related(
        "items__product", "receipts__user", "receipts__movements__product", "receipts__entries"
    )
    capability = "purchases.view"
    template_name = "purchasing/order_detail.html"
    context_object_name = "order"


class OrderFormView(CapabilityRequiredMixin, View):
    """Cria um pedido ou edita um rascunho, com os itens na mesma tela."""

    capability = "purchases.manage"

    def dispatch(self, request, *args, **kwargs):
        self.order = PurchaseOrder()
        return super().dispatch(request, *args, **kwargs)

    def load(self):
        if "pk" in self.kwargs:
            self.order = get_object_or_404(PurchaseOrder, pk=self.kwargs["pk"])
        return self.order.pk is None or self.order.is_editable

    def refuse(self):
        messages.error(self.request, "Só é possível alterar pedidos em rascunho.")
        return HttpResponseRedirect(self.order.get_absolute_url())

    def get_products(self):
        in_order = self.order.items.values("product_id") if self.order.pk else []
        return Product.objects.filter(Q(is_active=True) | Q(pk__in=in_order))

    def get(self, request, *args, **kwargs):
        if not self.load():
            return self.refuse()
        initial = []
        if self.order.pk:
            initial = list(self.order.items.values("product", "quantity", "unit_cost"))
        self.products = self.get_products()
        formset = ItemFormSet(
            initial=initial, prefix="items", form_kwargs={"products": self.products}
        )
        # Link "Comprar" do estoque: já abre com o produto escolhido.
        product = None if self.order.pk else self.get_suggested_product()
        if product:
            suggested = {"product": product.pk, "unit_cost": product.cost or None}
            formset = ItemFormSet(
                initial=[suggested], prefix="items", form_kwargs={"products": self.products}
            )
        return self.show(OrderForm(instance=self.order), formset)

    def get_suggested_product(self):
        pk = self.request.GET.get("produto", "")
        return self.products.filter(pk=pk).first() if re.fullmatch(r"[0-9]{1,15}", pk) else None

    def post(self, request, *args, **kwargs):
        if not self.load():
            return self.refuse()
        self.products = self.get_products()
        form = OrderForm(request.POST, instance=self.order)
        formset = ItemFormSet(
            request.POST, prefix="items", form_kwargs={"products": self.products}
        )
        # Valida os dois sempre, para mostrar todos os erros de uma vez.
        if all([form.is_valid(), formset.is_valid()]):
            try:
                order = services.save_order(form.save(commit=False), formset.items(), request.user)
            except PurchaseError as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, f"Pedido {order} salvo.")
                return HttpResponseRedirect(order.get_absolute_url())
        return self.show(form, formset)

    def show(self, form, formset):
        is_new = self.order.pk is None
        return render(
            self.request,
            "purchasing/order_form.html",
            {
                "page_title": "Novo pedido de compra" if is_new else f"Editar {self.order}",
                "cancel_url": reverse_lazy("purchasing:order_list")
                if is_new
                else self.order.get_absolute_url(),
                "form": form,
                "formset": formset,
                "costs": {
                    pk: number_format(cost, 2, use_l10n=True)
                    for pk, cost in self.products.values_list("pk", "cost")
                    if cost
                },
            },
        )


class OrderActionView(CapabilityRequiredMixin, View):
    """Base dos botões que mudam a situação do pedido. Aceita somente POST."""

    http_method_names = ["post"]
    capability = "purchases.manage"
    success_message = ""

    def perform(self, order):
        raise NotImplementedError

    def post(self, request, pk):
        order = get_object_or_404(PurchaseOrder, pk=pk)
        try:
            order = self.perform(order)
        except PurchaseError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f"{order}: {order.get_status_display().lower()}.")
        return HttpResponseRedirect(order.get_absolute_url())


class OrderSendView(OrderActionView):
    def perform(self, order):
        return services.send_order(order, self.request.user)


class OrderCancelView(OrderActionView):
    def perform(self, order):
        return services.cancel_order(order, self.request.user)


class OrderReceiveView(CapabilityRequiredMixin, View):
    capability = "purchases.manage"

    def get(self, request, pk):
        order = get_object_or_404(PurchaseOrder, pk=pk)
        if not order.is_receivable:
            messages.error(request, "Só é possível receber pedidos enviados.")
            return HttpResponseRedirect(order.get_absolute_url())
        return self.show(order, ReceiveForm(order=order))

    def post(self, request, pk):
        order = get_object_or_404(PurchaseOrder, pk=pk)
        form = ReceiveForm(request.POST, order=order)
        if form.is_valid():
            try:
                services.receive_order(
                    order,
                    form.quantities(),
                    request.user,
                    invoice_number=form.cleaned_data["invoice_number"],
                )
            except PurchaseError as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, "Recebimento registrado. O estoque foi atualizado.")
                return HttpResponseRedirect(order.get_absolute_url())
        return self.show(order, form)

    def show(self, order, form):
        return render(self.request, "purchasing/receive.html", {"order": order, "form": form})
