from datetime import timedelta

from django.db.models import Count, F, Q, Sum
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views.generic import TemplateView

from accounts.models import User
from catalog.models import Category, Product
from finance.models import Entry
from hr.services import current_commission
from partners.models import Customer, Supplier
from reports import charts
from reports import services as reports
from reports.periods import PRESETS, read_period
from sales.models import Sale

from .crud import ListPage, UpdatePage
from .forms import StoreSettingsForm
from .models import AuditLog, StoreSettings
from .templatetags.ui import brl, percent


class DashboardView(TemplateView):
    """Início. Indicadores e gráficos só aparecem para quem vê relatórios."""

    template_name = "core/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        sees_results = user.can("reports.view")
        if sees_results:
            context.update(self.get_results())
        cards = [("Produtos ativos", Product, "catalog:product_list", "catalog.view")]
        cards.append(("Clientes ativos", Customer, "partners:customer_list", "customers.view"))
        cards.append(("Fornecedores ativos", Supplier, "partners:supplier_list", "suppliers.view"))
        context["cards"] = [
            {"label": label, "value": model.objects.filter(is_active=True).count(), "url": reverse(url)}
            for label, model, url, capability in cards
            if user.can(capability) and not sees_results
        ]
        context["money_cards"] = self.get_money_cards(user)
        if user.can("inventory.view"):
            low_stock = Product.objects.filter(is_active=True).low_stock()
            context["low_stock"] = low_stock.order_by(F("stock") - F("min_stock"), "name")[:8]
            context["show_low_stock"] = True
            context["cards"].append(
                {
                    "label": "Abaixo do estoque mínimo",
                    "value": low_stock.count(),
                    "url": reverse("inventory:stock_list") + "?nivel=baixo",
                }
            )
        if not sees_results:
            context["categories"] = (
                Category.objects.filter(is_active=True)
                .annotate(total=Count("products", filter=Q(products__is_active=True)))
                .order_by("-total", "name")[:8]
            )
            active = Product.objects.filter(is_active=True).select_related("category")
            context["recent_products"] = active.order_by("-created_at", "-pk")[:6]
        if user.can("audit.view"):
            activity = AuditLog.objects.exclude(action__in=AuditLog.ACCESS_ACTIONS)
            context["activity"] = activity.select_related("user")[:8]
        return context

    def get_results(self):
        """Indicadores do período escolhido, comparados com o período anterior."""
        period = read_period(self.request.GET)
        now, before = reports.totals(period), reports.totals(period.previous)

        def growth(name):
            if name is None:
                return None
            current, previous = getattr(now, name), getattr(before, name)
            if not previous or previous < 0 or current is None:
                return None
            return (current / previous - 1) * 100

        # O link leva o mesmo período para o relatório.
        query = f"?{self.request.GET.urlencode()}" if self.request.GET else ""
        indicators = [
            {
                "label": label,
                "value": text,
                "delta": growth(name),
                "note": note,
                "url": reverse(f"reports:{report}") + query,
            }
            for label, name, text, note, report in (
                ("Faturamento", "revenue", brl(now.revenue), "", "sales"),
                ("Lucro bruto", "profit", brl(now.profit), "", "margin"),
                ("Ticket médio", "average_ticket", brl(now.average_ticket), "", "sales"),
                ("ROI", None, percent(now.roi), "Lucro sobre o custo do que foi vendido", "margin"),
            )
        ]
        for item in indicators:
            if item["delta"] is not None:
                item["delta_text"] = percent(abs(item["delta"]))

        evolution = reports.timeline(period)
        categories, products = reports.by_category(period), reports.by_product(period)
        figures = [
            charts.revenue_ranking("Vendas por categoria", "Faturamento", categories),
            charts.best_sellers(products),
        ]
        if len(evolution) > 1:
            figures.insert(0, charts.revenue_over_time(period, evolution))
        return {
            "period": period,
            "presets": PRESETS,
            "indicators": indicators,
            "has_deltas": any(item["delta"] is not None for item in indicators),
            "charts": figures,
        }

    @staticmethod
    def get_money_cards(user):
        cards = []
        if user.can("sales.view"):
            sales = Sale.objects.visible_to(user).completed()
            today = sales.filter(created_at__date=timezone.localdate())
            total = today.aggregate(total=Sum("total"))["total"] or 0
            label = "Vendido hoje" if user.can("sales.view_all") else "Minhas vendas hoje"
            cards.append((label, total, reverse("sales:sale_list") + "?periodo=0"))
        commission = current_commission(user) if user.can("commissions.view") else None
        if commission is not None:
            url = commission.employee.get_commission_url()
            cards.append(("Minha comissão no mês", commission.total, url))
        if user.can("finance.view"):
            overdue = Entry.objects.overdue()
            for label, entries, name in (
                ("A pagar vencido", overdue.payable(), "payable_list"),
                ("A receber vencido", overdue.receivable(), "receivable_list"),
            ):
                url = reverse(f"finance:{name}") + "?situacao=vencidas"
                cards.append((label, entries.total(), url))
        return cards


class AuditListView(ListPage):
    model = AuditLog
    queryset = AuditLog.objects.select_related("user")
    capability = "audit.view"
    status_filter = False
    page_title = "Auditoria"
    page_subtitle = "Quem fez o quê, e quando"
    search_placeholder = "Nome do registro"
    table_template = "core/_audit_table.html"

    PERIODS = [("0", "Hoje"), ("7", "Últimos 7 dias"), ("30", "Últimos 30 dias")]

    def apply_search(self, queryset, term):
        for word in term.split():
            queryset = queryset.filter(object_label__icontains=word)
        return queryset

    def get_choice_filters(self):
        users = User.objects.filter(pk__in=AuditLog.objects.order_by().values("user"))
        entities = AuditLog.objects.order_by("entity").values_list("entity", flat=True).distinct()
        return [
            ("periodo", "Período", self.PERIODS, self.filter_period),
            ("usuario", "Usuário", [(user.pk, str(user)) for user in users], "user_id"),
            ("acao", "Ação", AuditLog.Action.choices, "action"),
            ("tipo", "Tipo", [(e, e.capitalize()) for e in entities], "entity"),
        ]

    @staticmethod
    def filter_period(queryset, days):
        start = timezone.localdate() - timedelta(days=int(days))
        return queryset.filter(created_at__date__gte=start)


class StoreSettingsView(UpdatePage):
    form_class = StoreSettingsForm
    capability = "settings.manage"
    page_title = "Dados da loja"
    success_url = reverse_lazy("core:store_settings")
    success_message = "Dados da loja atualizados."

    def get_object(self, queryset=None):
        return StoreSettings.load()

    def get_cancel_url(self):
        return reverse_lazy("core:dashboard")
