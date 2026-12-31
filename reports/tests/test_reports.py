from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from accounts.permissions import Role
from catalog.models import Category, Product
from core import audit
from core.models import AuditLog
from finance.models import Entry
from inventory.models import StockMovement
from inventory.services import register_movement
from reports import services
from reports.periods import Period, read_period
from sales.services import PaymentInput, cancel_sale, create_sale, open_session

D = Decimal
TODAY = timezone.localdate()


def at(day, hour=10):
    return datetime.combine(day, time(hour), tzinfo=timezone.get_current_timezone())


class PeriodTests(SimpleTestCase):
    today = date(2026, 3, 15)

    def read(self, **params):
        period = read_period(params, self.today)
        return period.start, period.end

    def test_presets(self):
        self.assertEqual(self.read(), (date(2026, 2, 14), self.today))
        self.assertEqual(self.read(periodo="hoje"), (self.today, self.today))
        self.assertEqual(self.read(periodo="7"), (date(2026, 3, 9), self.today))
        self.assertEqual(self.read(periodo="mes"), (date(2026, 3, 1), self.today))
        self.assertEqual(self.read(periodo="mes-passado"), (date(2026, 2, 1), date(2026, 2, 28)))
        self.assertEqual(self.read(periodo="ano"), (date(2026, 1, 1), self.today))

    def test_custom_and_invalid_values(self):
        custom = {"periodo": "personalizado"}
        swapped = self.read(**custom, de="2026-02-10", ate="2026-02-01")
        self.assertEqual(swapped, (date(2026, 2, 1), date(2026, 2, 10)))
        future = self.read(**custom, de="2026-03-01", ate="2099-01-01")
        self.assertEqual(future, (date(2026, 3, 1), self.today))
        for bad in ({**custom, "de": "abc", "ate": "2026-01-01"}, custom, {"periodo": "999"}):
            self.assertEqual(self.read(**bad), self.read())

    def test_previous_period_has_the_same_length(self):
        previous = Period(date(2026, 3, 1), date(2026, 3, 10)).previous
        self.assertEqual((previous.start, previous.end), (date(2026, 2, 19), date(2026, 2, 28)))


class ReportTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user("admin", role=Role.ADMIN)
        cls.manager = User.objects.create_user("gerente", role=Role.MANAGER, first_name="Gil")
        cls.seller = User.objects.create_user("vendedor", role=Role.SELLER, first_name="Bia")
        cls.cables = Category.objects.create(name="Cabos")
        cls.phones = Category.objects.create(name="Celulares")
        cls.cable = Product.objects.create(
            name="=Cabo", sku="CAB", category=cls.cables, price=D("100")
        )
        cls.phone = Product.objects.create(
            name="Celular", sku="CEL", category=cls.phones, price=D("1000")
        )
        cls.start = TODAY - timedelta(days=9)
        for product, cost in ((cls.cable, "40"), (cls.phone, "800")):
            register_movement(
                product, StockMovement.Kind.INITIAL, 20, cls.manager,
                unit_cost=D(cost), when=at(cls.start, 0),
            )  # fmt: skip
        cls.session = open_session(cls.seller, D("0"))
        cls.period = Period(cls.start, TODAY)

    def sell(self, items, total, day=None, hour=10, **kwargs):
        return create_sale(
            self.session, items, [PaymentInput("pix", D(total))], self.seller,
            when=at(day or self.start, hour), **kwargs,
        )  # fmt: skip


class CalculationTests(ReportTestCase):
    def test_totals_margin_and_roi(self):
        self.sell({self.cable.pk: 2, self.phone.pk: 1}, "1140", discount=D("60"))
        self.sell({self.cable.pk: 1}, "100")
        canceled = self.sell({self.phone.pk: 1}, "1000")
        cancel_sale(canceled, self.manager, reason="x")
        total = services.totals(self.period)
        self.assertEqual((total.sales, total.quantity, total.discount), (2, 4, D("60")))
        self.assertEqual((total.revenue, total.cost, total.profit), (D("1240"), D("920"), D("320")))
        self.assertEqual(round(total.margin, 2), D("25.81"))
        self.assertEqual(round(total.roi, 2), D("34.78"))
        self.assertEqual(total.average_ticket, D("620"))

    def test_groups_add_up_to_the_total(self):
        self.sell({self.cable.pk: 3, self.phone.pk: 2}, "2185.05", discount=D("114.95"))
        self.sell({self.cable.pk: 1}, "100", day=TODAY)
        total = services.totals(self.period)
        for group in (
            services.by_product, services.by_category, services.by_seller, services.timeline,
        ):  # fmt: skip
            with self.subTest(group=group.__name__):
                rows = group(self.period)
                for name in ("revenue", "cost", "discount", "quantity"):
                    self.assertEqual(sum(getattr(r, name) for r in rows), getattr(total, name))
        methods = services.by_payment_method(self.period)
        self.assertEqual(methods, [("Pix", total.revenue)])

    def test_cost_change_does_not_rewrite_history(self):
        self.sell({self.cable.pk: 1}, "100")
        register_movement(
            self.cable, StockMovement.Kind.PURCHASE, 100, self.manager, unit_cost=D("90")
        )
        self.assertEqual(services.totals(self.period).roi, D("150"))

    def test_day_limits_use_local_time(self):
        self.sell({self.cable.pk: 1}, "100", day=TODAY - timedelta(days=1), hour=23)
        yesterday = Period(TODAY - timedelta(days=1), TODAY - timedelta(days=1))
        self.assertEqual(services.totals(yesterday).revenue, D("100"))
        self.assertEqual(services.totals(Period(TODAY, TODAY)).revenue, 0)
        rows = {row.key: row.revenue for row in services.timeline(self.period)}
        self.assertEqual(rows[yesterday.start], D("100"))

    def test_no_sales_has_no_ratios(self):
        total = services.totals(self.period)
        self.assertEqual((total.revenue, total.margin, total.roi), (0, None, None))
        self.assertIsNone(total.average_ticket)

    def test_timeline_changes_from_days_to_weeks_to_months(self):
        def labels(start, end):
            return [row.label for row in services.timeline(Period(start, end))]

        self.assertEqual(labels(date(2026, 1, 1), date(2026, 1, 3)), ["01/01", "02/01", "03/01"])
        weeks = labels(date(2026, 1, 1), date(2026, 3, 31))
        self.assertEqual((weeks[0], weeks[1]), ("01/01 a 04/01", "05/01 a 11/01"))
        self.assertEqual(weeks[-1], "30/03 a 31/03")
        self.assertEqual(len(labels(date(2025, 1, 1), date(2025, 12, 31))), 12)


class StockReportTests(ReportTestCase):
    def rows(self, period):
        return {row.product.pk: row for row in services.stock_report(period).rows}

    def test_average_turnover_and_return(self):
        # 4 dias completos: 20 unidades nos dois primeiros, 10 nos dois últimos.
        period = Period(self.start, self.start + timedelta(days=3))
        self.sell({self.cable.pk: 10}, "1000", day=self.start + timedelta(days=2), hour=0)
        rows = self.rows(period)
        cable, phone = rows[self.cable.pk], rows[self.phone.pk]
        self.assertEqual((cable.average_units, cable.average_value), (D("15"), D("600")))
        self.assertEqual(round(cable.turnover, 3), D("0.667"))
        self.assertEqual(cable.stock_return, D("100"))  # lucro 600 sobre 600 parados
        self.assertEqual(cable.days_left, 4)  # 10 em estoque, 2,5 por dia
        self.assertTrue(phone.is_stale)
        self.assertEqual((phone.turnover, phone.days_left, phone.stock_return), (0, None, 0))
        report = services.stock_report(period)
        self.assertEqual(report.stale_value, D("16000"))
        self.assertEqual(report.stock_value, D("16400"))

    def test_movements_after_the_period_are_undone(self):
        self.sell({self.cable.pk: 10}, "1000", day=self.start + timedelta(days=5))
        early = self.rows(Period(self.start, self.start + timedelta(days=1)))
        self.assertEqual(early[self.cable.pk].average_units, D("20"))
        self.assertEqual(early[self.cable.pk].sold, 0)

    def test_days_before_the_first_movement_are_ignored(self):
        longer = Period(self.start - timedelta(days=300), self.start + timedelta(days=1))
        self.assertEqual(self.rows(longer)[self.cable.pk].average_units, D("20"))
        before = Period(self.start - timedelta(days=300), self.start - timedelta(days=200))
        self.assertIsNone(self.rows(before)[self.cable.pk].turnover)


class IncomeTests(ReportTestCase):
    def entry(self, category, amount, kind="payable", day=None, **kwargs):
        return Entry.objects.create(
            kind=kind, category=category, amount=D(amount), description="x",
            due_date=day or self.start, **kwargs,
        )  # fmt: skip

    def test_result_uses_accrual_and_ignores_purchases_and_capital(self):
        self.sell({self.cable.pk: 10}, "1000")
        self.entry("rent", "300")
        self.entry("tax", "50", status="paid", paid_on=TODAY, paid_amount=D("55"))
        self.entry("other_income", "20", kind="receivable")
        self.entry("purchase", "9999")
        self.entry("refund", "9999")
        self.entry("capital", "9999", kind="receivable")
        self.entry("rent", "9999", status="canceled")
        self.entry("rent", "9999", day=TODAY + timedelta(days=1))
        register_movement(self.cable, StockMovement.Kind.EXIT, -1, self.manager, when=at(TODAY, 0))
        result = services.income_statement(self.period)
        self.assertEqual(result.expenses, [("Aluguel", D("300")), ("Impostos e taxas", D("55"))])
        self.assertEqual((result.losses, result.other_income), (D("40"), D("20")))
        self.assertEqual(result.net, D("600") - 40 + 20 - 355)


class ReportPageTests(ReportTestCase):
    PAGES = ["sales", "margin", "stock", "income", "sellers"]

    def setUp(self):
        self.client.force_login(self.manager)

    def test_pages_and_csv_with_and_without_data(self):
        for with_sales in (False, True):
            if with_sales:
                self.sell({self.cable.pk: 2, self.phone.pk: 1}, "1200")
                self.sell({self.cable.pk: 1}, "100", day=TODAY)
            for name in self.PAGES:
                for query in ("", "?periodo=365", "?periodo=hoje", "?ordem=zzz&agrupar=categoria"):
                    with self.subTest(page=name, query=query, with_sales=with_sales):
                        url = reverse(f"reports:{name}") + query
                        self.assertEqual(self.client.get(url).status_code, 200)
                        sep = "&" if query else "?"
                        response = self.client.get(f"{url}{sep}formato=csv")
                        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")

    def test_every_order_works(self):
        self.sell({self.cable.pk: 1}, "100")
        for name in ("lucro", "roi", "faturamento", "quantidade"):
            self.assertContains(self.client.get(reverse("reports:margin"), {"ordem": name}), "150,0%")
        for name in ("valor", "parados", "giro", "retorno"):
            response = self.client.get(reverse("reports:stock"), {"ordem": name})
            self.assertContains(response, "Celular")

    def test_csv_opens_in_brazilian_excel_and_neutralizes_formulas(self):
        self.sell({self.cable.pk: 1, self.phone.pk: 2}, "2100")
        response = self.client.get(reverse("reports:margin"), {"formato": "csv"})
        self.assertIn("margem-roi-", response["Content-Disposition"])
        lines = response.content.decode("utf-8").splitlines()
        self.assertEqual(
            lines[0], "\ufeffProduto;Itens;Faturamento;Custo;Lucro bruto;Margem (%);ROI (%)"
        )
        self.assertIn("Celular;2;2000,00;1600,00;400,00;20,00;25,00", lines)
        self.assertIn("'=Cabo;1;100,00;40,00;60,00;60,00;150,00", lines)

    def test_product_link_and_tabs_keep_the_period(self):
        self.sell({self.cable.pk: 1}, "100")
        response = self.client.get(reverse("reports:margin"), {"periodo": "90", "ordem": "roi"})
        self.assertContains(response, f'href="{self.cable.get_absolute_url()}"')
        self.assertContains(response, f'href="{reverse("reports:sellers")}?periodo=90"')


class DashboardTests(ReportTestCase):
    def test_indicators_and_comparison(self):
        self.sell({self.cable.pk: 1}, "100", day=TODAY - timedelta(days=8))
        self.sell({self.cable.pk: 3}, "300", day=TODAY)
        self.client.force_login(self.manager)
        response = self.client.get("/", {"periodo": "7"})
        indicators = {item["label"]: item for item in response.context["indicators"]}
        self.assertEqual(indicators["Faturamento"]["value"], "R$ 300,00")
        self.assertEqual(indicators["Faturamento"]["delta"], 200)
        self.assertEqual(indicators["ROI"]["value"], "150,0%")
        self.assertContains(response, "Subiu 200,0%")
        self.assertEqual(len(response.context["charts"]), 3)

    def test_seller_and_stock_never_receive_results(self):
        self.sell({self.cable.pk: 1}, "100", day=TODAY)
        stock = User.objects.create_user("estoque", role=Role.STOCK)
        for user in (self.seller, stock):
            self.client.force_login(user)
            response = self.client.get("/")
            self.assertNotIn("indicators", response.context)
            self.assertNotContains(response, "Lucro bruto")


class AuditPageTests(ReportTestCase):
    def test_shows_before_and_after_and_filters(self):
        audit.record(
            self.manager, AuditLog.Action.UPDATE, self.phone, {"preço": ["1000.00", "<b>900</b>"]}
        )
        audit.record(self.seller, AuditLog.Action.CREATE, self.cable)
        self.client.force_login(self.admin)
        url = reverse("core:audit_list")
        response = self.client.get(url)
        self.assertContains(response, "1000.00")
        self.assertContains(response, "&lt;b&gt;900&lt;/b&gt;")
        for query in (
            {"q": "celul"}, {"acao": "update"}, {"usuario": self.manager.pk},
            {"tipo": "produto", "periodo": "0", "acao": "update"},
        ):  # fmt: skip
            with self.subTest(query=query):
                rows = list(self.client.get(url, query).context["object_list"])
                self.assertEqual([row.object_label for row in rows], ["Celular"])
