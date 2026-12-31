import json
import re
from datetime import timedelta

from django import forms
from django.contrib import messages
from django.db.models import F, Q
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.generic import DetailView, TemplateView, View

from accounts.mixins import CapabilityRequiredMixin
from accounts.models import User
from catalog.models import Product
from core.crud import ListPage
from core.models import StoreSettings
from core.search import filter_by_words
from core.templatetags.ui import brl
from core.text import format_document
from finance.models import PaymentMethod
from partners.models import Customer

from . import services
from .forms import (
    CancelSaleForm,
    CashMovementForm,
    CloseSessionForm,
    OpenSessionForm,
    ReturnForm,
    parse_sale_payload,
)
from .models import CashSession, Sale
from .services import SaleError

SEARCH_LIMIT = 12


# --- PDV -----------------------------------------------------------------


class PosView(CapabilityRequiredMixin, TemplateView):
    capability = "sales.sell"
    template_name = "sales/pos.html"

    def get(self, request, *args, **kwargs):
        self.session = services.get_open_session(request.user)
        if self.session is None:
            messages.info(request, "Abra o caixa para começar a vender.")
            return redirect("sales:session_open")
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        user = self.request.user
        limit = StoreSettings.load().max_seller_discount
        return super().get_context_data(
            session=self.session,
            config={
                "products": reverse("sales:pos_products"),
                "customers": reverse("sales:pos_customers"),
                "checkout": reverse("sales:pos_checkout"),
                "user": user.pk,
                "maxDiscount": None if user.can("sales.discount") else str(limit),
                "maxInstallments": services.MAX_INSTALLMENTS,
            },
            **kwargs,
        )


class PosProductsView(CapabilityRequiredMixin, View):
    capability = "sales.sell"

    def get(self, request):
        term = request.GET.get("q", "").strip()
        products = Product.objects.filter(is_active=True)
        exact = None
        ids = [pk for pk in request.GET.get("ids", "").split(",") if pk.isdecimal()]
        if ids:
            # Atualização dos preços e saldos de um carrinho já montado.
            return self.respond(products.filter(pk__in=ids[:500]))
        if term:
            exact = products.filter(Q(barcode=term) | Q(sku=term.upper())).first()
            products = filter_by_words(products, term)
        # Quem tem saldo aparece primeiro.
        rows = sorted(products[:60], key=lambda p: p.stock == 0)[:SEARCH_LIMIT]
        if exact is not None and exact not in rows:
            rows.insert(0, exact)
        return self.respond(rows, exact)

    @staticmethod
    def respond(rows, exact=None):
        return JsonResponse(
            {
                "exact": exact.pk if exact else None,
                "results": [
                    {
                        "id": product.pk,
                        "name": product.name,
                        "sku": product.sku,
                        "price": str(product.price),
                        "stock": product.stock,
                    }
                    for product in rows
                ],
            }
        )


class PosCustomersView(CapabilityRequiredMixin, View):
    capability = "sales.sell"

    def get(self, request):
        customers = filter_by_words(
            Customer.objects.filter(is_active=True), request.GET.get("q", "")
        )
        return JsonResponse(
            {
                "results": [
                    {"id": c.pk, "name": c.name, "detail": format_document(c.document)}
                    for c in customers[:8]
                ]
            }
        )


class PosCheckoutView(CapabilityRequiredMixin, View):
    http_method_names = ["post"]
    capability = "sales.sell"

    def post(self, request):
        try:
            header, items, payments = parse_sale_payload(json.loads(request.body))
            customer = None
            if header["customer"]:
                customer = Customer.objects.filter(pk=header["customer"], is_active=True).first()
                if customer is None:
                    raise SaleError("O cliente escolhido não está mais ativo.")
            session = services.get_open_session(request.user)
            if session is None:
                raise SaleError("Seu caixa foi fechado. Abra um novo caixa para vender.")
            sale = services.create_sale(
                session,
                items,
                payments,
                request.user,
                customer=customer,
                discount=header["discount"],
                expected_total=header["total"],
                request_id=header["request_id"],
            )
        except ValueError:  # JSON malformado ou texto que não é UTF-8
            return JsonResponse({"error": "Dados da venda inválidos."}, status=400)
        except forms.ValidationError as error:
            return JsonResponse({"error": error.message}, status=400)
        except SaleError as error:
            return JsonResponse({"error": str(error)}, status=409)
        return JsonResponse(
            {
                "number": sale.number,
                "total": str(sale.total),
                "change": str(sale.change),
                "receipt": reverse("sales:sale_receipt", args=[sale.pk]),
            }
        )


# --- Vendas --------------------------------------------------------------


class SaleListView(ListPage):
    model = Sale
    capability = "sales.view"
    status_filter = False
    search_field = "customer__search_text"
    page_title = "Vendas"
    search_placeholder = "Número da venda ou cliente"
    table_template = "sales/_sale_table.html"

    PERIODS = [("0", "Hoje"), ("7", "Últimos 7 dias"), ("30", "Últimos 30 dias")]

    @property
    def page_subtitle(self):
        sees_all = self.request.user.can("sales.view_all")
        return "Todas as vendas da loja" if sees_all else "Suas vendas"

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .visible_to(self.request.user)
            .select_related("customer", "seller")
            .prefetch_related("payments")
        )

    def apply_search(self, queryset, term):
        number = re.fullmatch(r"(?:v-?)?0*([0-9]{1,9})", term, re.IGNORECASE)
        if number:
            return queryset.filter(pk=number[1])
        return super().apply_search(queryset, term)

    def get_choice_filters(self):
        filters = [("periodo", "Período", self.PERIODS, self.filter_period)]
        if self.request.user.can("sales.view_all"):
            sellers = User.objects.filter(sales__isnull=False).distinct()
            options = [(user.pk, str(user)) for user in sellers]
            filters.append(("vendedor", "Vendedor", options, "seller_id"))
        filters.append(("situacao", "Situação", Sale.Status.choices, "status"))
        return filters

    @staticmethod
    def filter_period(queryset, days):
        start = timezone.localdate() - timedelta(days=int(days))
        return queryset.filter(created_at__date__gte=start)

    def get_stats(self):
        today = Sale.objects.visible_to(self.request.user).completed()
        today = today.filter(created_at__date=timezone.localdate())
        total, count = today.net_total(), today.count()
        average = total / count if count else None
        return [
            ("Vendido hoje", total, "?periodo=0"),
            ("Ticket médio hoje", average, None),
        ]


class SaleDetailView(CapabilityRequiredMixin, DetailView):
    capability = "sales.view"
    template_name = "sales/sale_detail.html"
    context_object_name = "sale"

    def get_queryset(self):
        return (
            Sale.objects.visible_to(self.request.user)
            .select_related("customer", "seller", "session", "canceled_by")
            .prefetch_related("items__product", "payments", "returns__items__item__product", "returns__user")
        )


class SaleReceiptView(SaleDetailView):
    template_name = "sales/receipt.html"


class SaleCancelView(CapabilityRequiredMixin, View):
    capability = "sales.cancel"

    def get(self, request, pk):
        sale = get_object_or_404(Sale, pk=pk)
        if sale.is_canceled:
            messages.error(request, "Esta venda já foi cancelada.")
            return HttpResponseRedirect(sale.get_absolute_url())
        return self.show(sale, CancelSaleForm())

    def post(self, request, pk):
        sale = get_object_or_404(Sale, pk=pk)
        form = CancelSaleForm(request.POST)
        if form.is_valid():
            try:
                services.cancel_sale(sale, request.user, reason=form.cleaned_data["reason"])
            except SaleError as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, f"{sale} cancelada. Estoque e financeiro estornados.")
                return HttpResponseRedirect(sale.get_absolute_url())
        return self.show(sale, form)

    def show(self, sale, form):
        context = {
            "form": form,
            "page_title": f"Cancelar {sale}",
            "page_subtitle": "Os produtos voltam ao estoque e o valor recebido é estornado.",
            "cancel_url": sale.get_absolute_url(),
            "submit_label": "Cancelar venda",
            "back_label": "Voltar",
        }
        return render(self.request, "core/form.html", context)


class SaleReturnView(CapabilityRequiredMixin, View):
    capability = "sales.cancel"

    def dispatch(self, request, *args, **kwargs):
        self.sale = None
        return super().dispatch(request, *args, **kwargs)

    def load(self):
        sales = Sale.objects.prefetch_related("items__product", "payments")
        self.sale = get_object_or_404(sales, pk=self.kwargs["pk"])

    def get(self, request, pk):
        self.load()
        if self.sale.is_canceled:
            messages.error(request, "Esta venda foi cancelada.")
            return HttpResponseRedirect(self.sale.get_absolute_url())
        return self.show(ReturnForm(sale=self.sale))

    def post(self, request, pk):
        self.load()
        form = ReturnForm(request.POST, sale=self.sale)
        if form.is_valid():
            data = form.cleaned_data
            try:
                done = services.return_items(
                    self.sale,
                    form.quantities(),
                    request.user,
                    method=data["method"],
                    reason=data["reason"],
                    expected_returned=data["seen"],
                )
            except SaleError as error:
                form.add_error(None, str(error))
            else:
                text = f"Devolução registrada: {brl(done.total)}. O estoque foi atualizado."
                messages.success(request, text)
                return HttpResponseRedirect(self.sale.get_absolute_url())
        return self.show(form)

    def show(self, form):
        return render(self.request, "sales/sale_return.html", {"sale": self.sale, "form": form})


# --- Caixa ---------------------------------------------------------------


def visible_sessions(user):
    sessions = CashSession.objects.select_related("user")
    return sessions if user.can("cash.view_all") else sessions.filter(user=user)


class SessionListView(ListPage):
    model = CashSession
    capability = "cash.view"
    status_filter = False
    page_title = "Caixa"
    search_placeholder = "Nome do operador"
    table_template = "sales/_session_table.html"
    template_name = "sales/session_list.html"

    SITUATIONS = [("abertos", "Abertos"), ("fechados", "Fechados"), ("diferenca", "Com diferença")]

    @property
    def page_subtitle(self):
        sees_all = self.request.user.can("cash.view_all")
        return "Turnos de todos os operadores" if sees_all else "Seus turnos de caixa"

    def get_queryset(self):
        allowed = visible_sessions(self.request.user)
        return super().get_queryset().filter(pk__in=allowed.values("pk")).select_related("user")

    def apply_search(self, queryset, term):
        return queryset.filter(
            Q(user__first_name__icontains=term)
            | Q(user__last_name__icontains=term)
            | Q(user__username__icontains=term)
        )

    def get_choice_filters(self):
        return [("situacao", "Situação", self.SITUATIONS, self.filter_situation)]

    @staticmethod
    def filter_situation(queryset, value):
        if value == "abertos":
            return queryset.filter(closed_at=None)
        queryset = queryset.exclude(closed_at=None)
        if value == "diferenca":
            queryset = queryset.exclude(counted_amount=F("expected_amount"))
        return queryset

    def get_context_data(self, **kwargs):
        user = self.request.user
        return super().get_context_data(
            can_sell=user.can("sales.sell"),
            open_session=services.get_open_session(user),
            **kwargs,
        )


class SessionDetailView(CapabilityRequiredMixin, DetailView):
    capability = "cash.view"
    template_name = "sales/session_detail.html"
    context_object_name = "session"

    def get_queryset(self):
        return visible_sessions(self.request.user)

    def get_context_data(self, **kwargs):
        session = self.object
        totals = session.payments_by_method()
        return super().get_context_data(
            totals=[(PaymentMethod(method).label, total) for method, total in totals.items()],
            sales_total=sum(totals.values()),
            drawer=session.cash_in_drawer(),
            movements=session.movements.select_related("user"),
            sales=session.sales.select_related("customer", "seller").prefetch_related("payments"),
            can_operate=session.is_open and session.user == self.request.user,
            **kwargs,
        )


class SessionFormView(CapabilityRequiredMixin, View):
    """Base dos formulários que operam o caixa aberto do próprio usuário."""

    capability = "sales.sell"
    form_class = None
    page_title = ""

    def dispatch(self, request, *args, **kwargs):
        self.session = None
        return super().dispatch(request, *args, **kwargs)

    def find_session(self):
        self.session = services.get_open_session(self.request.user)
        if self.session is None:
            messages.error(self.request, "Você não tem um caixa aberto.")
            return False
        return True

    def get(self, request):
        if not self.find_session():
            return redirect("sales:session_list")
        return self.show(self.form_class())

    def post(self, request):
        if not self.find_session():
            return redirect("sales:session_list")
        form = self.form_class(request.POST)
        if form.is_valid():
            try:
                return self.perform(form.cleaned_data)
            except SaleError as error:
                form.add_error(None, str(error))
        return self.show(form)

    def show(self, form):
        cancel_url = (
            self.session.get_absolute_url() if self.session else reverse("sales:session_list")
        )
        context = {"form": form, "page_title": self.page_title, "cancel_url": cancel_url}
        return render(self.request, "core/form.html", context)


class SessionOpenView(SessionFormView):
    form_class = OpenSessionForm
    page_title = "Abrir caixa"

    def find_session(self):
        return True

    def get(self, request):
        session = services.get_open_session(request.user)
        return HttpResponseRedirect(session.get_absolute_url()) if session else super().get(request)

    def perform(self, data):
        services.open_session(self.request.user, data["opening_amount"])
        messages.success(self.request, "Caixa aberto. Boas vendas!")
        return redirect("sales:pos")


class SessionMovementView(SessionFormView):
    form_class = CashMovementForm
    page_title = "Sangria ou suprimento"

    def perform(self, data):
        services.move_cash(
            self.session, data["kind"], data["amount"], self.request.user, reason=data["reason"]
        )
        messages.success(self.request, "Movimento de caixa registrado.")
        return HttpResponseRedirect(self.session.get_absolute_url())


class SessionCloseView(SessionFormView):
    form_class = CloseSessionForm
    page_title = "Fechar caixa"

    def perform(self, data):
        session = services.close_session(
            self.session, data["counted_amount"], self.request.user, notes=data["notes"]
        )
        if session.difference:
            messages.warning(self.request, "Caixa fechado com diferença, já lançada no financeiro. Confira o resumo.")
        else:
            messages.success(self.request, "Caixa fechado. Os valores conferem.")
        return HttpResponseRedirect(session.get_absolute_url())
