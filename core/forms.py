from django import forms

from .models import StoreSettings
from .text import (
    format_document,
    format_phone,
    format_zip_code,
    only_alnum,
    only_digits,
)


class SectionedFormMixin:
    """Agrupa os campos em seções para o template genérico core/form.html."""

    fieldsets = []

    def sections(self):
        for title, names in self.fieldsets:
            yield title, [self[name] for name in names if name in self.fields]


class MaskedField(forms.CharField):
    """Aceita o valor com ou sem pontuação, guarda sem e exibe formatado."""

    normalize = staticmethod(only_digits)
    display = staticmethod(str)

    def __init__(self, **kwargs):
        kwargs.setdefault("max_length", 24)
        super().__init__(**kwargs)

    def to_python(self, value):
        return self.normalize(super().to_python(value)) or self.empty_value

    def prepare_value(self, value):
        return self.display(value) if value else value

    def has_changed(self, initial, data):
        return (self.normalize(initial or "")) != (self.normalize(data or ""))


class DocumentField(MaskedField):
    normalize = staticmethod(only_alnum)
    display = staticmethod(format_document)


class PhoneField(MaskedField):
    display = staticmethod(format_phone)

    def widget_attrs(self, widget):
        return {**super().widget_attrs(widget), "inputmode": "tel"}


class ZipCodeField(MaskedField):
    display = staticmethod(format_zip_code)

    def widget_attrs(self, widget):
        return {**super().widget_attrs(widget), "inputmode": "numeric"}


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%d", **kwargs)


class StoreSettingsForm(SectionedFormMixin, forms.ModelForm):
    cnpj = DocumentField(label="CNPJ", required=False)
    phone = PhoneField(label="Telefone", required=False)

    fieldsets = [
        ("Loja", ["name", "cnpj", "phone", "email"]),
        ("Endereço", ["address", "city", "state"]),
        ("Vendas", ["max_seller_discount"]),
        ("Taxas da operadora de cartão", ["debit_fee", "credit_fee", "installment_fee"]),
    ]

    class Meta:
        model = StoreSettings
        fields = [
            "name",
            "cnpj",
            "phone",
            "email",
            "address",
            "city",
            "state",
            "max_seller_discount",
            "debit_fee",
            "credit_fee",
            "installment_fee",
        ]
        localized_fields = [
            "max_seller_discount",
            "debit_fee",
            "credit_fee",
            "installment_fee",
        ]
