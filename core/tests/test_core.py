from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.db.models import Sum
from django.test import SimpleTestCase, TestCase, override_settings

from catalog.models import Product
from core import text
from core.models import StoreSettings
from core.templatetags.ui import brl, percent
from finance.models import Entry
from inventory.models import StockMovement
from partners.models import Customer, Supplier
from purchasing.models import PurchaseOrder
from sales.models import CashSession, Sale


class DocumentTests(SimpleTestCase):
    def test_valid_documents(self):
        text.validate_cpf("52998224725")
        text.validate_cnpj("11222333000181")
        # Exemplo oficial da Receita Federal para o formato alfanumérico.
        text.validate_cnpj("12ABC34501DE35")
        text.validate_gtin("7891234567895")

    def test_invalid_documents(self):
        cases = [
            (text.validate_cpf, ["52998224724", "11111111111", "5299822472", "٥٢٩٩٨٢٢٤٧٢٥"]),
            (text.validate_cnpj, ["11222333000180", "00000000000000", "12ABC34501DE36"]),
            (text.validate_gtin, ["7891234567890", "123", "abcdefgh"]),
            (text.validate_phone, ["999", "0199999999"]),
        ]
        for validator, values in cases:
            for value in values:
                with self.subTest(value=value), self.assertRaises(ValidationError):
                    validator(value)

    def test_formatting(self):
        self.assertEqual(text.format_document("52998224725"), "529.982.247-25")
        self.assertEqual(text.format_document("12ABC34501DE35"), "12.ABC.345/01DE-35")
        self.assertEqual(text.format_phone("11987654321"), "(11) 98765-4321")
        self.assertEqual(brl(Decimal("1234567.895")), "R$ 1.234.567,90")
        self.assertEqual(brl(Decimal("-3")), "-R$ 3,00")
        self.assertEqual(percent(Decimal("44.26")), "44,3%")


class SeedTests(TestCase):
    def test_seed_is_repeatable_and_valid(self):
        call_command("seed_demo", dias=25, stdout=_Null())
        counts = [m.objects.count() for m in (Product, Customer, Supplier)]
        self.assertEqual(counts, [60, 40, 8])
        call_command("seed_demo", dias=25, stdout=_Null())
        self.assertEqual(counts, [m.objects.count() for m in (Product, Customer, Supplier)])
        statuses = set(PurchaseOrder.objects.values_list("status", flat=True))
        self.assertLessEqual({"draft", "partial", "canceled", "received"}, statuses)
        self.assertGreater(Sale.objects.count(), 40)
        for sale in Sale.objects.prefetch_related("items", "payments", "entries"):
            self.assertEqual(sum(item.total for item in sale.items.all()), sale.total)
            self.assertEqual(sum(payment.amount for payment in sale.payments.all()), sale.total)
            sold = [e.amount for e in sale.entries.all() if e.kind == Entry.Kind.RECEIVABLE]
            self.assertEqual(sum(sold), sale.total)
        self.assertFalse(CashSession.objects.filter(closed_at=None).exists())
        for product in Product.objects.annotate(moved=Sum("movements__quantity")):
            self.assertEqual(product.stock, product.moved or 0, product)
            last = StockMovement.objects.filter(product=product).first()
            self.assertEqual(product.stock, last.balance_after if last else 0)
        for model in (Product, Customer, Supplier, StoreSettings):
            for obj in model.objects.all():
                obj.full_clean()

    @override_settings(DEBUG=False, TESTING=False)
    def test_seed_refuses_production(self):
        with self.assertRaises(CommandError):
            call_command("seed_demo")


class _Null:
    def write(self, *args):
        pass

    def flush(self):
        pass
