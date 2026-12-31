from decimal import Decimal

from django import forms
from django.db import models

from core.forms import SectionedFormMixin

from . import services
from .models import StockMovement


class MovementForm(SectionedFormMixin, forms.Form):
    class Operation(models.TextChoices):
        ENTRY = "entry", "Entrada: somar ao saldo"
        EXIT = "exit", "Saída: retirar do saldo"
        COUNT = "count", "Contagem: definir o saldo correto"

    operation = forms.ChoiceField(label="Operação", choices=Operation.choices)
    quantity = forms.IntegerField(
        label="Quantidade",
        min_value=0,
        max_value=1_000_000,
        help_text="Na contagem, informe o total encontrado na prateleira.",
    )
    unit_cost = forms.DecimalField(
        label="Custo unitário",
        required=False,
        min_value=Decimal("0.01"),
        max_digits=12,
        decimal_places=2,
        localize=True,
        help_text="Só para entradas. Em branco, usa o custo atual do produto.",
    )
    reason = forms.CharField(
        label="Motivo", max_length=200, help_text="Ex.: avaria, uso interno, contagem mensal."
    )

    fieldsets = [("Movimentação", ["operation", "quantity", "unit_cost", "reason"])]

    def clean(self):
        data = super().clean()
        operation = data.get("operation")
        if data.get("quantity") == 0 and operation != self.Operation.COUNT:
            self.add_error("quantity", "Informe uma quantidade maior que zero.")
        if data.get("unit_cost") is not None and operation != self.Operation.ENTRY:
            self.add_error("unit_cost", "O custo só pode ser informado em entradas.")
        return data

    def save(self, product, user):
        data = self.cleaned_data
        if data["operation"] == self.Operation.COUNT:
            return services.adjust_to_count(product, data["quantity"], user, reason=data["reason"])
        is_entry = data["operation"] == self.Operation.ENTRY
        return services.register_movement(
            product,
            StockMovement.Kind.ENTRY if is_entry else StockMovement.Kind.EXIT,
            data["quantity"] if is_entry else -data["quantity"],
            user,
            unit_cost=data["unit_cost"],
            reason=data["reason"],
        )
