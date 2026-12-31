"""Folha de pagamento e comissão de vendas com devolução."""

from datetime import date
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from finance.models import Entry
from finance.services import settle
from hr import payroll
from hr.models import CommissionItem, Employee, Payroll
from hr.payroll import PayrollError
from hr.services import close_month, month_after, statement
from sales.services import cancel_sale, return_items

from .test_hr import LAST_MONTH, OLD_MONTH, THIS_MONTH, HrTestCase

D = Decimal


class PayrollTests(HrTestCase):
    def hire(self, name, salary, hired_on):
        return Employee.objects.create(
            name=name, position="Caixa", salary=D(salary), hired_on=hired_on
        )

    def test_payroll_freezes_salaries_and_creates_one_payable(self):
        self.hire("Novo", "3000", LAST_MONTH.replace(day=16))
        self.hire("Futuro", "3000", THIS_MONTH)
        inactive = self.hire("Saiu", "3000", OLD_MONTH)
        Employee.objects.filter(pk=inactive.pk).update(is_active=False)
        created = payroll.generate(LAST_MONTH, self.finance)
        self.assertEqual(
            list(created.items.values_list("employee__name", "days", "amount")),
            [("Bianca", 30, D("2000")), ("Novo", 15, D("1500"))],
        )
        entry = created.entries.get()
        self.assertEqual((entry.amount, entry.category), (D("3500"), "payroll"))
        self.assertEqual(entry.due_date, payroll.fifth_business_day(THIS_MONTH))
        Employee.objects.update(salary=D("9999"))
        self.assertEqual(payroll.sheet(LAST_MONTH).total, D("3500"))

    def test_rules(self):
        with self.assertRaisesMessage(PayrollError, "ainda não começou"):
            payroll.generate(month_after(THIS_MONTH), self.finance)
        created = payroll.generate(LAST_MONTH, self.finance)
        with self.assertRaisesMessage(PayrollError, "já foi gerada"):
            payroll.generate(LAST_MONTH, self.finance)
        settle(created.entries.get(), self.finance, paid_on=timezone.localdate(), method="pix")
        with self.assertRaisesMessage(PayrollError, "já foi paga"):
            payroll.cancel(created, self.finance)
        other = payroll.generate(OLD_MONTH, self.finance)
        payroll.cancel(other, self.finance)
        self.assertEqual(other.entries.get().status, "canceled")
        payroll.generate(OLD_MONTH, self.finance)
        Employee.objects.update(is_active=False)
        with self.assertRaisesMessage(PayrollError, "Nenhum funcionário"):
            payroll.generate(THIS_MONTH, self.finance)

    def test_dates(self):
        # Agosto de 2026 começa num sábado: 1, 3, 4, 5 e 6.
        self.assertEqual(payroll.fifth_business_day(date(2026, 8, 1)), date(2026, 8, 6))
        self.employee.hired_on = date(2026, 1, 31)
        self.assertEqual(payroll.worked_days(self.employee, date(2026, 1, 1)), 1)
        self.assertEqual(payroll.worked_days(self.employee, date(2026, 2, 1)), 30)
        self.assertEqual(payroll.worked_days(self.employee, date(2025, 12, 1)), 0)

    def test_pages(self):
        url = reverse("hr:payroll")
        month = {"mes": f"{LAST_MONTH:%Y-%m}"}
        Entry.objects.create(
            kind="payable", category="payroll", description="Folha à mão", amount=D("10"),
            due_date=THIS_MONTH,
        )  # fmt: skip
        self.client.force_login(self.finance)
        self.assertContains(self.client.get(url, month), "Folha à mão")
        self.client.post(reverse("hr:payroll_generate"), month)
        created = Payroll.objects.get()
        self.assertContains(self.client.get(url, month), "Desfazer folha")
        self.client.post(reverse("hr:payroll_cancel", args=[created.pk]))
        self.assertContains(self.client.get(url, month), "Prévia")
        Employee.objects.update(is_active=False)
        self.client.force_login(self.manager)
        self.assertContains(self.client.get(url, month), reverse("hr:employee_create"))
        self.client.force_login(self.seller)
        response = self.client.post(reverse("hr:payroll_generate"), month)
        self.assertEqual(response.status_code, 403)


class ReturnCommissionTests(HrTestCase):
    def give_back(self, sale, product, quantity=1):
        item = sale.items.get(product=product)
        return_items(sale, {item.pk: quantity}, self.manager, method="pix", reason="x")

    def test_open_month_pays_only_for_what_was_kept(self):
        sale = self.sell({self.cable.pk: 1, self.phone.pk: 1}, LAST_MONTH, "1100")
        self.give_back(sale, self.phone)
        result = statement(self.employee, LAST_MONTH)
        self.assertEqual((result.sold, result.commission), (D("100"), D("2")))

    def test_return_after_closing_uses_the_rate_of_each_item(self):
        sale = self.sell({self.cable.pk: 2, self.phone.pk: 1}, OLD_MONTH, "1200")
        self.sell({self.cable.pk: 10}, LAST_MONTH, "1000")
        self.assertEqual(close_month(self.employee, OLD_MONTH, self.manager).total, D("14"))
        Employee.objects.filter(pk=self.employee.pk).update(commission_rate=50)
        self.give_back(sale, self.cable)
        self.employee.refresh_from_db()
        # 2% de R$ 100, o percentual do fechamento, e não o atual.
        result = statement(self.employee, LAST_MONTH)
        self.assertEqual(result.reversed, D("-2"))
        close_month(self.employee, LAST_MONTH, self.manager)
        self.assertEqual(statement(self.employee, THIS_MONTH).reversed, 0)
        # Um cancelamento posterior desconta só o que faltava.
        cancel_sale(sale, self.manager, reason="x")
        self.sell({self.cable.pk: 1}, THIS_MONTH, "100")
        self.assertEqual(statement(self.employee, THIS_MONTH).reversed, D("-12"))

    def test_old_closings_without_rates_are_discounted_in_proportion(self):
        sale = self.sell({self.cable.pk: 4}, OLD_MONTH, "400")
        close_month(self.employee, OLD_MONTH, self.manager)
        CommissionItem.objects.update(rates={})
        self.give_back(sale, self.cable)
        self.assertEqual(statement(self.employee, LAST_MONTH).reversed, D("-2"))
