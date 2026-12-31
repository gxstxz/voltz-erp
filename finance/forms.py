from decimal import Decimal

from django import forms
from django.db.models import Q
from django.utils import timezone

from core.forms import DateInput, SectionedFormMixin

from .models import Entry, PaymentMethod


class EntryForm(SectionedFormMixin, forms.ModelForm):
    """Lançamento manual. O tipo (pagar ou receber) vem da instância."""

    fieldsets = [
        ("Conta", ["description", "category", "amount", "due_date", "supplier", "customer"]),
        ("Outros", ["notes"]),
    ]

    class Meta:
        model = Entry
        fields = [
            "description",
            "category",
            "amount",
            "due_date",
            "supplier",
            "customer",
            "notes",
        ]
        localized_fields = ["amount"]
        widgets = {"due_date": DateInput(), "notes": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        kind = self.instance.kind
        self.fields["category"].choices = [("", "---------")] + [
            (category.value, category.label) for category in Entry.MANUAL_CATEGORIES[kind]
        ]
        self.fields["amount"].widget.attrs["inputmode"] = "decimal"
        unused, partner = "customer", "supplier"
        if kind == Entry.Kind.RECEIVABLE:
            unused, partner = partner, unused
        del self.fields[unused]
        current = getattr(self.instance, f"{partner}_id")
        field = self.fields[partner]
        field.queryset = field.queryset.filter(Q(is_active=True) | Q(pk=current))


class SettleForm(SectionedFormMixin, forms.Form):
    paid_on = forms.DateField(label="Data", widget=DateInput())
    paid_amount = forms.DecimalField(
        label="Valor",
        min_value=Decimal("0.01"),
        max_digits=14,
        decimal_places=2,
        localize=True,
        help_text="Altere se houve juros, multa ou desconto. A taxa do cartão já foi descontada.",
    )
    method = forms.ChoiceField(label="Forma", choices=PaymentMethod.choices)

    fieldsets = [("Quitação", ["paid_on", "paid_amount", "method"])]

    def __init__(self, *args, entry, **kwargs):
        method = (
            PaymentMethod.CREDIT
            if entry.category == Entry.Category.SALE
            else PaymentMethod.TRANSFER
        )
        kwargs["initial"] = {
            "paid_on": timezone.localdate(),
            "paid_amount": entry.net_amount,
            "method": method,
        }
        super().__init__(*args, **kwargs)
