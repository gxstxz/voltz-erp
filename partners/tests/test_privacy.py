import json
from decimal import Decimal as D

from django.apps import apps
from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from accounts.permissions import Role
from catalog.models import Category, Product
from core.models import AuditLog
from finance.models import Entry
from inventory.models import StockMovement
from inventory.services import register_movement
from partners import privacy
from partners.models import Customer
from sales.services import PaymentInput, create_sale, open_session

PERSONAL = ["Joana", "52998224725", "11987654321", "Acácias", "acacias", "alergia", "1990"]


class PrivacyTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_user("gerente", role=Role.MANAGER)
        cls.product = Product.objects.create(
            name="Cabo", sku="C1", price=D("20"), category=Category.objects.create(name="Cabos")
        )

    def setUp(self):
        self.client.force_login(self.manager)
        data = {
            "person_type": "PF",
            "name": "Joana Prado",
            "document": "529.982.247-25",
            "birth_date": "1990-05-20",
            "phone": "(11) 98765-4321",
            "email": "joana@cliente.example",
            "street": "Rua das Acácias",
            "notes": "Tem alergia a níquel",
        }
        self.client.post(reverse("partners:customer_create"), data)
        self.customer = Customer.objects.get()
        self.client.post(self.url("update"), {**data, "name": "Joana Prado Lima"})
        self.customer.refresh_from_db()

    def url(self, action):
        return reverse(f"partners:customer_{action}", args=[self.customer.pk])

    def sell(self):
        register_movement(
            self.product, StockMovement.Kind.INITIAL, 5, self.manager, unit_cost=D("10")
        )
        session = open_session(self.manager, D("0"))
        payments = [PaymentInput("cash", D("20"))]
        items = {self.product.pk: 1}
        return create_sale(session, items, payments, self.manager, customer=self.customer)

    def receivable(self):
        data = self.entry_data(self.customer.pk)
        self.client.post(reverse("finance:receivable_create"), data)
        return Entry.objects.get(source_id=None)

    @staticmethod
    def entry_data(customer):
        return {
            "description": "Aluguel de vitrine",
            "category": "other_income",
            "amount": "50,00",
            "due_date": "2026-01-10",
            "customer": customer,
        }

    def anonymize(self, name="joana prado lima"):
        return self.client.post(self.url("anonymize"), {"name": name}, follow=True)

    def test_export_has_the_data_and_is_audited(self):
        sale = self.sell()
        response = self.client.post(self.url("export"))
        self.assertIn("attachment", response.headers["Content-Disposition"])
        data = json.loads(response.content)
        self.assertEqual(data["Cadastro"]["CPF/CNPJ"], "529.982.247-25")
        self.assertEqual(data["Cadastro"]["Data de nascimento"], "20/05/1990")
        self.assertEqual(data["Compras"][0]["Número"], sale.number)
        self.assertEqual(data["Compras"][0]["Itens"][0]["Produto"], "Cabo")
        self.assertEqual(AuditLog.objects.first().action, AuditLog.Action.EXPORT)
        self.assertEqual(self.client.get(self.url("export")).status_code, 405)

    def test_every_customer_field_is_exported_and_erased(self):
        """Um campo novo no cadastro precisa entrar na lista, ou ser dispensado aqui."""
        technical = {
            "id",
            "created_at",
            "updated_at",
            "is_active",
            "search_text",
            "person_type",
            "anonymized_at",
        }
        fields = {field.name for field in Customer._meta.local_fields}
        self.assertEqual(fields - technical, set(privacy.PERSONAL_FIELDS))

    def test_anonymize_leaves_no_trace_in_any_table(self):
        sale = self.sell()
        entry = self.receivable()
        self.client.post(reverse("finance:entry_update", args=[entry.pk]), self.entry_data(""))
        self.assertIn("Joana Prado Lima", str(list(AuditLog.objects.values("changes"))))
        self.assertIn("joana", sale.entries.get().search_text)

        self.assertContains(self.anonymize(), "Dados pessoais apagados")
        for model in apps.get_models():
            if model._meta.app_label != "sessions":
                stored = str(list(model.objects.values())).casefold()
                for text in PERSONAL:
                    self.assertNotIn(text.casefold(), stored, model)
        sale.refresh_from_db()
        self.assertEqual((sale.total, sale.customer_id), (D("20"), self.customer.pk))
        self.assertEqual(AuditLog.objects.first().action, AuditLog.Action.ANONYMIZE)

    def test_anonymized_customer_cannot_be_changed_or_used(self):
        self.anonymize()
        page = self.client.get(self.customer.get_absolute_url())
        self.assertContains(page, "foram apagados")
        for action in ("update", "anonymize"):
            self.assertEqual(self.client.get(self.url(action)).status_code, 404)
        for action in ("toggle", "export"):
            self.assertEqual(self.client.post(self.url(action)).status_code, 404)
        page = self.client.get(reverse("partners:customer_list"), {"situacao": "todos"})
        self.assertContains(page, "Cliente anonimizado")
        self.assertNotContains(page, self.url("update"))
        with self.assertRaises(privacy.PrivacyError):
            privacy.anonymize(self.customer, self.manager)

    def test_name_must_match_and_open_entry_blocks(self):
        self.assertContains(self.client.get(self.url("anonymize")), "não pode ser desfeito")
        self.assertContains(self.anonymize("Outra pessoa"), "não confere")
        self.receivable()
        self.assertContains(self.anonymize(), "conta em aberto")
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.name, "Joana Prado Lima")

    def test_seller_has_no_access(self):
        self.client.force_login(User.objects.create_user("vend", role=Role.SELLER))
        self.assertNotContains(self.client.get(self.customer.get_absolute_url()), "LGPD")
        self.assertEqual(self.client.post(self.url("export")).status_code, 403)
        self.assertEqual(self.client.post(self.url("anonymize"), {"name": "x"}).status_code, 403)
