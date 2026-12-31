from datetime import timedelta

from django.contrib import messages
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.generic import DetailView, TemplateView, View

from accounts.mixins import CapabilityRequiredMixin
from core.crud import ListPage

from . import services
from .cashflow import cash_balance, monthly_cashflow, parse_month
from .forms import EntryForm, SettleForm
from .models import Entry
from .services import FinanceError

LIST_URLS = {
    Entry.Kind.PAYABLE: "finance:payable_list",
    Entry.Kind.RECEIVABLE: "finance:receivable_list",
}


class EntryListView(ListPage):
    model = Entry
    kind = None
    capability = "finance.view"
    manage_capability = "finance.manage"
    status_filter = False
    search_placeholder = "Descrição, cliente ou fornecedor"
    table_template = "finance/_entry_table.html"

    SITUATIONS = [
        ("abertas", "Em aberto"),
        ("vencidas", "Vencidas"),
        ("quitadas", "Quitadas"),
        ("canceladas", "Canceladas"),
    ]
    PERIODS = [("0", "Hoje"), ("7", "Próximos 7 dias"), ("30", "Próximos 30 dias")]

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .filter(kind=self.kind)
            .select_related("supplier", "customer")
            .by_urgency()
        )

    def get_choice_filters(self):
        used = Entry.objects.filter(kind=self.kind).order_by().values_list("category", flat=True)
        used = set(used.distinct())
        categories = [choice for choice in Entry.Category.choices if choice[0] in used]
        return [
            ("situacao", "Situação", self.SITUATIONS, self.filter_situation),
            ("vencimento", "Vencimento", self.PERIODS, self.filter_period),
            ("categoria", "Categoria", categories, "category"),
        ]

    @staticmethod
    def filter_situation(queryset, value):
        if value == "vencidas":
            return queryset.overdue()
        status = {
            "abertas": Entry.Status.OPEN,
            "quitadas": Entry.Status.PAID,
            "canceladas": Entry.Status.CANCELED,
        }[value]
        return queryset.filter(status=status)

    @staticmethod
    def filter_period(queryset, value):
        today = timezone.localdate()
        return queryset.filter(due_date__range=(today, today + timedelta(days=int(value))))

    def get_stats(self):
        entries = Entry.objects.filter(kind=self.kind)
        today = timezone.localdate()
        week = entries.open().filter(due_date__range=(today, today + timedelta(days=7)))
        return [
            ("Total em aberto", entries.open().total(), "?situacao=abertas"),
            ("Vencidas", entries.overdue().total(), "?situacao=vencidas"),
            ("Vencem em 7 dias", week.total(), "?situacao=abertas&vencimento=7"),
        ]


class PayableListView(EntryListView):
    kind = Entry.Kind.PAYABLE
    page_title = "Contas a pagar"
    page_subtitle = "Compras de mercadorias e despesas da loja"
    create_label = "Nova despesa"

    @property
    def create_url(self):
        return reverse("finance:payable_create")


class ReceivableListView(EntryListView):
    kind = Entry.Kind.RECEIVABLE
    page_title = "Contas a receber"
    page_subtitle = "Vendas, parcelas de cartão e outras receitas"
    create_label = "Nova receita"

    @property
    def create_url(self):
        return reverse("finance:receivable_create")


class EntryDetailView(CapabilityRequiredMixin, DetailView):
    model = Entry
    queryset = Entry.objects.select_related("supplier", "customer", "created_by")
    capability = "finance.view"
    template_name = "finance/entry_detail.html"
    context_object_name = "entry"

    def get_context_data(self, **kwargs):
        return super().get_context_data(list_url=reverse(LIST_URLS[self.object.kind]), **kwargs)


class EntryFormView(CapabilityRequiredMixin, View):
    capability = "finance.manage"
    kind = None

    def dispatch(self, request, *args, **kwargs):
        self.entry = Entry(kind=self.kind)
        return super().dispatch(request, *args, **kwargs)

    def load(self):
        if "pk" in self.kwargs:
            self.entry = get_object_or_404(Entry, pk=self.kwargs["pk"])
        return self.entry.pk is None or self.entry.is_editable

    def refuse(self):
        messages.error(self.request, "Esta conta não pode ser alterada.")
        return HttpResponseRedirect(self.entry.get_absolute_url())

    def get(self, request, *args, **kwargs):
        if not self.load():
            return self.refuse()
        return self.show(EntryForm(instance=self.entry))

    def post(self, request, *args, **kwargs):
        if not self.load():
            return self.refuse()
        form = EntryForm(request.POST, instance=self.entry)
        if form.is_valid():
            try:
                entry = services.save_entry(form.save(commit=False), request.user)
            except FinanceError as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, f"Conta salva: {entry}.")
                return HttpResponseRedirect(entry.get_absolute_url())
        return self.show(form)

    def show(self, form):
        if self.entry.pk:
            title, cancel_url = "Editar conta", self.entry.get_absolute_url()
        else:
            is_payable = self.entry.kind == Entry.Kind.PAYABLE
            title = "Nova despesa" if is_payable else "Nova receita"
            cancel_url = reverse(LIST_URLS[self.entry.kind])
        context = {"form": form, "page_title": title, "cancel_url": cancel_url}
        return render(self.request, "core/form.html", context)


class EntrySettleView(CapabilityRequiredMixin, View):
    capability = "finance.manage"

    def get(self, request, pk):
        entry = get_object_or_404(Entry, pk=pk)
        if not entry.is_open:
            messages.error(request, "Esta conta não está mais em aberto.")
            return HttpResponseRedirect(entry.get_absolute_url())
        return self.show(entry, SettleForm(entry=entry))

    def post(self, request, pk):
        entry = get_object_or_404(Entry, pk=pk)
        form = SettleForm(request.POST, entry=entry)
        if form.is_valid():
            try:
                services.settle(entry, request.user, **form.cleaned_data)
            except FinanceError as error:
                form.add_error("paid_on", str(error))
            else:
                messages.success(request, f"Conta quitada: {entry}.")
                return HttpResponseRedirect(reverse(LIST_URLS[entry.kind]))
        return self.show(entry, form)

    def show(self, entry, form):
        is_payable = entry.kind == Entry.Kind.PAYABLE
        context = {
            "form": form,
            "page_title": "Registrar pagamento" if is_payable else "Registrar recebimento",
            "page_subtitle": entry.description,
            "cancel_url": entry.get_absolute_url(),
        }
        return render(self.request, "core/form.html", context)


class EntryActionView(CapabilityRequiredMixin, View):
    http_method_names = ["post"]
    capability = "finance.manage"
    service = None
    success_message = ""

    def post(self, request, pk):
        entry = get_object_or_404(Entry, pk=pk)
        try:
            type(self).service(entry, request.user)
        except FinanceError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, self.success_message)
        return HttpResponseRedirect(entry.get_absolute_url())


class EntryReopenView(EntryActionView):
    service = staticmethod(services.reopen)
    success_message = "Quitação desfeita. A conta voltou a ficar em aberto."


class EntryCancelView(EntryActionView):
    service = staticmethod(services.cancel_entry)
    success_message = "Conta cancelada."


class CashFlowView(CapabilityRequiredMixin, TemplateView):
    capability = "finance.view"
    template_name = "finance/cashflow.html"

    def get_context_data(self, **kwargs):
        first_day = parse_month(self.request.GET.get("mes", ""), timezone.localdate())
        return super().get_context_data(
            flow=monthly_cashflow(first_day),
            balance=cash_balance(),
            previous_month=first_day - timedelta(days=1),
            next_month=first_day + timedelta(days=32),
            **kwargs,
        )
