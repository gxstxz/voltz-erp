from decimal import Decimal

from django import forms

from core.forms import SectionedFormMixin
from finance.models import PaymentMethod

from .models import CashMovement
from .services import MAX_INSTALLMENTS, POS_METHODS, PaymentInput, refund_methods


def money_field(label, minimum="0", **kwargs):
    return forms.DecimalField(
        label=label,
        min_value=Decimal(minimum),
        max_digits=12,
        decimal_places=2,
        localize=True,
        widget=forms.TextInput(attrs={"inputmode": "decimal"}),
        **kwargs,
    )


class OpenSessionForm(SectionedFormMixin, forms.Form):
    opening_amount = money_field(
        "Troco inicial", help_text="Dinheiro que já está na gaveta. Pode ser zero."
    )
    fieldsets = [("Abertura", ["opening_amount"])]


class CashMovementForm(SectionedFormMixin, forms.Form):
    kind = forms.ChoiceField(
        label="Operação",
        choices=[
            (CashMovement.Kind.WITHDRAWAL.value, "Sangria: retirar dinheiro"),
            (CashMovement.Kind.SUPPLY.value, "Suprimento: colocar dinheiro"),
        ],
    )
    amount = money_field("Valor", "0.01")
    reason = forms.CharField(label="Motivo", max_length=200)
    fieldsets = [("Movimento", ["kind", "amount", "reason"])]


class CloseSessionForm(SectionedFormMixin, forms.Form):
    counted_amount = money_field(
        "Dinheiro contado", help_text="Conte as notas e moedas da gaveta, incluindo o troco inicial."
    )
    notes = forms.CharField(label="Observações", max_length=200, required=False)
    fieldsets = [("Conferência", ["counted_amount", "notes"])]


class CancelSaleForm(SectionedFormMixin, forms.Form):
    reason = forms.CharField(label="Motivo", max_length=200)
    fieldsets = [("Cancelamento", ["reason"])]


class ReturnForm(forms.Form):
    """Uma quantidade por item da venda, mais a forma e o motivo."""

    # Total já devolvido quando a página abriu: evita registrar a mesma devolução duas vezes.
    seen = forms.DecimalField(widget=forms.HiddenInput)
    method = forms.ChoiceField(label="Devolver o valor em")
    reason = forms.CharField(label="Motivo", max_length=200)

    def __init__(self, *args, sale, **kwargs):
        # Sugere a forma em que a maior parte foi paga.
        paid = max(sale.payments.all(), key=lambda payment: payment.amount)
        kwargs["initial"] = {"seen": sale.returned, "method": paid.method}
        super().__init__(*args, **kwargs)
        self.fields["method"].choices = [(m.value, m.label) for m in refund_methods(sale)]
        self.items = {f"item_{item.pk}": item for item in sale.items.all()}
        for name, item in self.items.items():
            self.fields[name] = forms.IntegerField(
                label=f"Devolver {item.product}",
                required=False,
                min_value=0,
                max_value=item.net_quantity,
                disabled=not item.net_quantity,
                widget=forms.NumberInput(attrs={"placeholder": "0"}),
            )

    def rows(self):
        return [(item, self[name]) for name, item in self.items.items()]

    def quantities(self):
        return {item.pk: self.cleaned_data[name] or 0 for name, item in self.items.items()}


# --- Dados enviados pelo PDV em JSON --------------------------------------


class SalePayloadForm(forms.Form):
    request_id = forms.UUIDField()
    customer = forms.IntegerField(required=False, min_value=1)
    discount = forms.DecimalField(min_value=Decimal("0"), max_digits=12, decimal_places=2)
    total = forms.DecimalField(max_digits=14, decimal_places=2)


class ItemPayloadForm(forms.Form):
    product = forms.IntegerField(min_value=1)
    quantity = forms.IntegerField(min_value=1, max_value=100_000)


class PaymentPayloadForm(forms.Form):
    method = forms.ChoiceField(choices=[(m.value, m.label) for m in POS_METHODS])
    amount = forms.DecimalField(min_value=Decimal("0.01"), max_digits=12, decimal_places=2)
    installments = forms.IntegerField(min_value=1, max_value=MAX_INSTALLMENTS, required=False)


def parse_sale_payload(data):
    """Converte o JSON do PDV em argumentos de create_sale. Levanta ValidationError."""
    if not isinstance(data, dict):
        raise forms.ValidationError("Dados da venda inválidos.")
    header = _clean(SalePayloadForm, data)
    items = {}
    for row in _rows(data, "items"):
        item = _clean(ItemPayloadForm, row)
        items[item["product"]] = items.get(item["product"], 0) + item["quantity"]
    payments = [
        PaymentInput(
            method=PaymentMethod(row["method"]),
            amount=row["amount"],
            installments=row["installments"] or 1,
        )
        for row in (_clean(PaymentPayloadForm, row) for row in _rows(data, "payments"))
    ]
    return header, items, payments


def _rows(data, name):
    rows = data.get(name)
    if not isinstance(rows, list) or len(rows) > 500:
        raise forms.ValidationError("Dados da venda inválidos.")
    return rows


def _clean(form_class, data):
    form = form_class(data if isinstance(data, dict) else {})
    if not form.is_valid():
        raise forms.ValidationError("Dados da venda inválidos. Confira quantidades e valores.")
    return form.cleaned_data
