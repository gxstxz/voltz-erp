from django import forms
from django.utils import timezone
from django.utils.html import format_html

from core.forms import DateInput, DocumentField, PhoneField, SectionedFormMixin, ZipCodeField
from core.text import normalize_search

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


class AnonymizeForm(SectionedFormMixin, forms.Form):
    """Pede o nome do cliente, porque a operação não pode ser desfeita."""

    name = forms.CharField(label="Nome do cliente", widget=forms.TextInput(attrs={"autocomplete": "off"}))

    fieldsets = [("Confirmação", ["name"])]

    def __init__(self, *args, customer, **kwargs):
        super().__init__(*args, **kwargs)
        self.customer = customer
        self.fields["name"].help_text = format_html("Digite {} para confirmar.", customer.name)

    def clean_name(self):
        name = self.cleaned_data["name"]
        if normalize_search(name) != normalize_search(self.customer.name):
            raise forms.ValidationError("O nome não confere com o do cadastro.")
        return name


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
