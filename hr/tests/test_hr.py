from datetime import date, datetime, timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from accounts.permissions import Role
from catalog.models import Category, Product
from core.models import AuditLog
from finance.models import Entry
from finance.services import settle
from hr.models import CategoryRate, CommissionClosing, Employee, Goal
from hr.services import (
    CommissionError,
    cancel_closing,
    close_month,
    month_after,
    save_goals,
    statement,
)
from inventory.models import StockMovement
from inventory.services import register_movement
from sales.services import PaymentInput, cancel_sale, create_sale, open_session

D = Decimal
THIS_MONTH = timezone.localdate().replace(day=1)
LAST_MONTH = (THIS_MONTH - timedelta(days=1)).replace(day=1)
OLD_MONTH = (LAST_MONTH - timedelta(days=1)).replace(day=1)


class HrTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_user("gerente", role=Role.MANAGER)
        cls.finance = User.objects.create_user("financeiro", role=Role.FINANCE)
        cls.seller = User.objects.create_user("vendedor", role=Role.SELLER)
        cls.other = User.objects.create_user("outra", role=Role.SELLER)
        cls.cables = Category.objects.create(name="Cabos")
        cls.phones = Category.objects.create(name="Celulares")
        cls.cable = Product.objects.create(
            name="Cabo", sku="CAB", category=cls.cables, price=D("100")
        )
        cls.phone = Product.objects.create(
            name="Celular", sku="CEL", category=cls.phones, price=D("1000")
        )
        for product in (cls.cable, cls.phone):
            register_movement(
                product, StockMovement.Kind.INITIAL, 100, cls.manager, unit_cost=D("10")
            )
        cls.employee = Employee.objects.create(
            name="Bianca",
            position="Vendedora",
            hired_on=date(2020, 1, 1),
            salary=D("2000"),
            user=cls.seller,
            commission_rate=D("2"),
        )
        CategoryRate.objects.create(employee=cls.employee, category=cls.phones, rate=D("1"))

    def setUp(self):
        self.session = open_session(self.seller, D("0"))

    def sell(self, items, month, total, **kwargs):
        when = datetime.combine(month, datetime.min.time(), timezone.get_current_timezone())
        return create_sale(
            self.session, items, [PaymentInput("pix", D(total))], self.seller,
            when=when + timedelta(hours=10), **kwargs,
        )  # fmt: skip


class CommissionTests(HrTestCase):
    def test_category_rate_and_discount(self):
        self.sell({self.cable.pk: 1, self.phone.pk: 1}, LAST_MONTH, "1045", discount=D("55"))
        result = statement(self.employee, LAST_MONTH)
        # O desconto de 5% foi rateado: cabo por 95 a 2%, celular por 950 a 1%.
        self.assertEqual((result.sold, result.commission), (D("1045"), D("11.40")))

    def test_month_boundaries_use_local_time(self):
        zone = timezone.get_current_timezone()
        last_minute = datetime.combine(THIS_MONTH, datetime.min.time(), zone) - timedelta(minutes=1)
        create_sale(
            self.session, {self.cable.pk: 1}, [PaymentInput("pix", D("100"))], self.seller,
            when=last_minute,
        )  # fmt: skip
        self.assertEqual(statement(self.employee, LAST_MONTH).sold, D("100"))
        self.assertEqual(statement(self.employee, THIS_MONTH).sold, 0)

    def test_sales_before_hiring_do_not_count(self):
        self.sell({self.cable.pk: 1}, OLD_MONTH, "100")
        self.employee.hired_on = LAST_MONTH
        self.employee.save()
        self.assertTrue(statement(self.employee, OLD_MONTH).is_empty)
        self.sell({self.cable.pk: 1}, LAST_MONTH, "100")
        self.assertEqual(close_month(self.employee, LAST_MONTH, self.manager).total, D("2"))

    def test_canceled_sale_in_open_month_gives_nothing(self):
        sale = self.sell({self.cable.pk: 1}, LAST_MONTH, "100")
        cancel_sale(sale, self.manager, reason="x")
        self.assertTrue(statement(self.employee, LAST_MONTH).is_empty)
        with self.assertRaisesMessage(CommissionError, "Não há comissão"):
            close_month(self.employee, LAST_MONTH, self.manager)

    def test_closing_freezes_values_and_creates_payable(self):
        self.sell({self.cable.pk: 3}, LAST_MONTH, "300")
        closing = close_month(self.employee, LAST_MONTH, self.finance)
        entry = closing.entries.get()
        self.assertEqual((entry.kind, entry.category), ("payable", "commission"))
        self.assertEqual((entry.amount, entry.status), (D("6"), "open"))
        self.assertFalse(entry.is_editable)
        Employee.objects.filter(pk=self.employee.pk).update(commission_rate=50)
        self.employee.refresh_from_db()
        self.assertEqual(statement(self.employee, LAST_MONTH).total, D("6"))
        with self.assertRaisesMessage(CommissionError, "já foi fechada"):
            close_month(self.employee, LAST_MONTH, self.finance)
        self.assertEqual(Entry.objects.filter(category="commission").count(), 1)

    def test_months_close_in_order_and_only_after_they_end(self):
        self.sell({self.cable.pk: 1}, OLD_MONTH, "100")
        self.sell({self.cable.pk: 1}, LAST_MONTH, "100")
        self.sell({self.cable.pk: 1}, THIS_MONTH, "100")
        with self.assertRaisesMessage(CommissionError, "ainda não terminou"):
            close_month(self.employee, THIS_MONTH, self.manager)
        with self.assertRaisesMessage(CommissionError, f"Feche antes o mês {OLD_MONTH:%m/%Y}"):
            close_month(self.employee, LAST_MONTH, self.manager)
        close_month(self.employee, OLD_MONTH, self.manager)
        close_month(self.employee, LAST_MONTH, self.manager)

    def test_sale_canceled_after_closing_is_reversed_once(self):
        sale = self.sell({self.cable.pk: 1}, OLD_MONTH, "100")
        self.sell({self.cable.pk: 3}, LAST_MONTH, "300")
        close_month(self.employee, OLD_MONTH, self.manager)
        cancel_sale(sale, self.manager, reason="x")
        # O mês já fechado não muda; o desconto aparece só no próximo a fechar.
        self.assertEqual(statement(self.employee, OLD_MONTH).total, D("2"))
        self.assertEqual(statement(self.employee, LAST_MONTH).total, D("4"))
        self.assertEqual(statement(self.employee, THIS_MONTH).reversed, 0)
        self.assertEqual(close_month(self.employee, LAST_MONTH, self.manager).total, D("4"))
        self.assertEqual(statement(self.employee, THIS_MONTH).total, 0)

    def test_negative_total_is_carried_without_payable(self):
        sale = self.sell({self.cable.pk: 5}, OLD_MONTH, "500")
        self.sell({self.cable.pk: 1}, LAST_MONTH, "100")
        close_month(self.employee, OLD_MONTH, self.manager)
        cancel_sale(sale, self.manager, reason="x")
        closing = close_month(self.employee, LAST_MONTH, self.manager)
        self.assertEqual((closing.total, closing.entries.count()), (D("-8"), 0))
        self.sell({self.cable.pk: 5}, THIS_MONTH, "500")
        result = statement(self.employee, THIS_MONTH)
        self.assertEqual((result.previous_balance, result.total), (D("-8"), D("2")))

    def test_undo_closing(self):
        self.sell({self.cable.pk: 1}, OLD_MONTH, "100")
        self.sell({self.cable.pk: 1}, LAST_MONTH, "100")
        first = close_month(self.employee, OLD_MONTH, self.manager)
        last = close_month(self.employee, LAST_MONTH, self.manager)
        with self.assertRaisesMessage(CommissionError, "mais recente"):
            cancel_closing(first, self.manager)
        settle(last.entries.get(), self.finance, paid_on=timezone.localdate(), method="pix")
        with self.assertRaisesMessage(CommissionError, "já foi paga"):
            cancel_closing(last, self.manager)
        Entry.objects.filter(category="commission", status="paid").update(
            status="open", paid_on=None, paid_amount=None
        )
        cancel_closing(last, self.manager)
        self.assertEqual(last.entries.get().status, "canceled")
        # Depois de desfeito, o mês pode ser fechado de novo com o percentual corrigido.
        Employee.objects.filter(pk=self.employee.pk).update(commission_rate=3)
        self.assertEqual(close_month(self.employee, LAST_MONTH, self.manager).total, D("3"))


class GoalTests(HrTestCase):
    def test_goal_progress_and_closed_month(self):
        self.sell({self.cable.pk: 3}, LAST_MONTH, "300")
        save_goals(LAST_MONTH, {self.employee: D("600")}, self.manager)
        self.assertEqual(statement(self.employee, LAST_MONTH).goal_percent, D("50"))
        close_month(self.employee, LAST_MONTH, self.manager)
        with self.assertRaisesMessage(CommissionError, "já foi fechado"):
            save_goals(LAST_MONTH, {self.employee: D("100")}, self.manager)

    def test_goals_page_sets_and_clears(self):
        self.client.force_login(self.manager)
        url, field = reverse("hr:commission_goals"), f"goal_{self.employee.pk}"
        self.client.post(url, {"mes": f"{THIS_MONTH:%Y-%m}", field: "45.000,50"})
        self.assertEqual(Goal.objects.get().amount, D("45000.50"))
        self.client.post(url, {"mes": f"{THIS_MONTH:%Y-%m}", field: ""})
        self.assertFalse(Goal.objects.exists())


class HrViewTests(HrTestCase):
    def employee_data(self, **changes):
        return {
            "name": "Rafael", "cpf": "529.982.247-25", "position": "Vendedor",
            "hired_on": "2024-05-02", "salary": "1.650,00", "user": self.other.pk,
            "commission_rate": "1,5", f"rate_{self.phones.pk}": "0,75", **changes,
        }  # fmt: skip

    def test_create_and_edit_employee_with_category_rates(self):
        self.client.force_login(self.manager)
        self.client.post(reverse("hr:employee_create"), self.employee_data())
        employee = Employee.objects.get(name="Rafael")
        self.assertEqual((employee.cpf, employee.salary), ("52998224725", D("1650")))
        self.assertEqual(employee.category_rates.get().rate, D("0.75"))
        self.assertContains(self.client.get(employee.get_absolute_url()), "0,75%")
        # Trocar só o percentual da categoria também vai para a auditoria.
        url = reverse("hr:employee_update", args=[employee.pk])
        self.client.post(url, self.employee_data(**{f"rate_{self.phones.pk}": ""}))
        self.assertFalse(employee.category_rates.exists())
        log = AuditLog.objects.filter(entity="funcionário", action="update").get()
        self.assertEqual(log.changes, {"Comissão em Celulares": ["0.75", ""]})

    def test_user_belongs_to_a_single_employee(self):
        self.client.force_login(self.manager)
        data = self.employee_data(user=self.seller.pk)
        response = self.client.post(reverse("hr:employee_create"), data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Employee.objects.count(), 1)

    def test_seller_sees_only_own_commission(self):
        colleague = Employee.objects.create(
            name="Rafael", position="Vendedor", hired_on=date(2024, 1, 1), salary=1, user=self.other
        )
        self.sell({self.cable.pk: 1}, LAST_MONTH, "100")
        self.client.force_login(self.seller)
        own = self.employee.get_commission_url()
        self.assertRedirects(self.client.get(reverse("hr:commission_list")), own)
        self.assertEqual(self.client.get(colleague.get_commission_url()).status_code, 404)
        close = reverse("hr:commission_close", args=[self.employee.pk])
        self.assertEqual(self.client.post(close, {"mes": f"{LAST_MONTH:%Y-%m}"}).status_code, 403)
        self.assertEqual(self.client.get(reverse("hr:employee_list")).status_code, 403)
        self.assertContains(self.client.get(reverse("core:dashboard")), "Minha comissão no mês")

    def test_seller_without_employee_gets_an_explanation(self):
        self.client.force_login(self.other)
        self.assertContains(self.client.get(reverse("hr:commission_list")), "ainda não configurada")

    def test_close_and_undo_through_the_pages(self):
        self.sell({self.cable.pk: 1}, LAST_MONTH, "100")
        self.client.force_login(self.finance)
        month = f"{LAST_MONTH:%Y-%m}"
        page = self.employee.get_commission_url(LAST_MONTH)
        self.assertContains(self.client.get(page), "Fechar mês")
        close = reverse("hr:commission_close", args=[self.employee.pk])
        response = self.client.post(close, {"mes": month}, follow=True)
        self.assertContains(response, "A conta a pagar foi criada.")
        self.assertContains(self.client.get(reverse("hr:commission_list") + f"?mes={month}"), "a pagar")
        self.assertContains(self.client.get(self.employee.get_absolute_url()), "Em aberto")
        entry = Entry.objects.get(category="commission")
        self.assertContains(self.client.get(entry.get_absolute_url()), page)
        closing = CommissionClosing.objects.get()
        self.client.post(reverse("hr:commission_reopen", args=[closing.pk]))
        self.assertContains(self.client.get(page), "A fechar")

    def test_month_after(self):
        self.assertEqual(month_after(date(2026, 12, 1)), date(2027, 1, 1))
        self.assertEqual(month_after(date(2026, 1, 1)), date(2026, 2, 1))