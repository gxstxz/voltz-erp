from django import forms
from django.utils import timezone

from core.forms import DateInput, DocumentField, PhoneField, SectionedFormMixin, ZipCodeField

from .models import Customer, Supplier

ADDRESS_FIELDS = ["zip_code", "street", "number", "complement", "district", "city", "state"]


class CustomerForm(SectionedFormMixin, forms.ModelForm):
    document = DocumentField(label="CPF/CNPJ", required=False, empty_value=None)
    phone = PhoneField(label="Telefone", required=False)
    zip_code = ZipCodeField(label="CEP", required=False)

    fieldsets = [
        ("Identificação", ["person_type", "name", "document", "birth_date"]),
        ("Contato", ["phone", "email"]),
        ("Endereço", ADDRESS_FIELDS),
        ("Outros", ["notes"]),
    ]

    class Meta:
        model = Customer
        fields = [
            "person_type",
            "name",
            "document",
            "birth_date",
            "phone",
            "email",
            *ADDRESS_FIELDS,
            "notes",
        ]
        widgets = {"birth_date": DateInput(), "notes": forms.Textarea(attrs={"rows": 3})}

    def clean_birth_date(self):
        birth_date = self.cleaned_data["birth_date"]
        if birth_date and birth_date > timezone.localdate():
            raise forms.ValidationError("A data de nascimento não pode estar no futuro.")
        return birth_date


class SupplierForm(SectionedFormMixin, forms.ModelForm):
    cnpj = DocumentField(label="CNPJ", required=False, empty_value=None)
    phone = PhoneField(label="Telefone", required=False)
    zip_code = ZipCodeField(label="CEP", required=False)

    fieldsets = [
        ("Identificação", ["name", "trade_name", "cnpj", "payment_days"]),
        ("Contato", ["contact_name", "phone", "email"]),
        ("Endereço", ADDRESS_FIELDS),
        ("Outros", ["notes"]),
    ]

    class Meta:
        model = Supplier
        fields = [
            "name",
            "trade_name",
            "cnpj",
            "payment_days",
            "contact_name",
            "phone",
            "email",
            *ADDRESS_FIELDS,
            "notes",
        ]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}
