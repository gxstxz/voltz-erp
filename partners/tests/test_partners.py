from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from accounts.permissions import Role
from core.models import AuditLog
from partners.models import Customer, Supplier


class PartnerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("gerente", role=Role.MANAGER)

    def setUp(self):
        self.client.force_login(self.user)

    def create_customer(self, **changes):
        data = {"person_type": "PF", "name": "José Araújo", "document": "529.982.247-25", **changes}
        return self.client.post(reverse("partners:customer_create"), data)

    def test_masks_are_removed_before_saving(self):
        response = self.create_customer(phone="(11) 98765-4321", zip_code="01310-100")
        self.assertRedirects(response, reverse("partners:customer_list"))
        customer = Customer.objects.get()
        self.assertEqual(
            (customer.document, customer.phone, customer.zip_code),
            ("52998224725", "11987654321", "01310100"),
        )
        page = self.client.get(customer.get_absolute_url())
        self.assertContains(page, "529.982.247-25")
        self.assertContains(page, "(11) 98765-4321")

    def test_document_must_match_person_type(self):
        self.assertContains(self.create_customer(person_type="PJ"), "CNPJ inválido")
        self.assertContains(self.create_customer(document="11.222.333/0001-81"), "CPF inválido")
        self.create_customer(person_type="PJ", document="11.222.333/0001-81")
        self.assertEqual(Customer.objects.get().document, "11222333000181")

    def test_document_is_unique_but_optional(self):
        self.create_customer()
        self.assertEqual(self.create_customer(name="Outro").status_code, 200)
        self.create_customer(name="Sem documento 1", document="")
        self.create_customer(name="Sem documento 2", document="")
        self.assertEqual(Customer.objects.count(), 3)

    def test_future_birth_date_is_rejected(self):
        self.assertContains(self.create_customer(birth_date="2999-01-01"), "não pode estar no futuro")

    def test_saving_unchanged_form_creates_no_audit(self):
        self.create_customer(phone="1130001000", birth_date="1990-05-20")
        customer = Customer.objects.get()
        url = reverse("partners:customer_update", args=[customer.pk])
        page = self.client.get(url)
        self.assertContains(page, 'value="529.982.247-25"')
        self.assertContains(page, 'value="1990-05-20"')
        self.create_data = {
            "person_type": "PF",
            "name": "José Araújo",
            "document": "529.982.247-25",
            "phone": "(11) 3000-1000",
            "birth_date": "1990-05-20",
        }
        self.assertRedirects(self.client.post(url, self.create_data), customer.get_absolute_url())
        self.assertEqual(AuditLog.objects.count(), 1)

    def test_search_by_name_and_masked_document(self):
        self.create_customer()
        url = reverse("partners:customer_list")
        for term in ("jose", "araujo jose", "52998224725", "529.982.247-25"):
            with self.subTest(term=term):
                self.assertContains(self.client.get(url, {"q": term}), "José Araújo")

    def test_supplier_flow(self):
        data = {"name": "Fábrica Ltda.", "cnpj": "12.ABC.345/01DE-35", "payment_days": "30"}
        self.client.post(reverse("partners:supplier_create"), data)
        supplier = Supplier.objects.get()
        self.assertContains(self.client.get(supplier.get_absolute_url()), "12.ABC.345/01DE-35")
        self.client.post(reverse("partners:supplier_toggle", args=[supplier.pk]))
        supplier.refresh_from_db()
        self.assertFalse(supplier.is_active)

    def test_user_text_is_escaped(self):
        self.create_customer(name="<script>alert(1)</script>")
        self.assertNotContains(
            self.client.get(reverse("partners:customer_list")), "<script>alert(1)"
        )
