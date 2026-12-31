from decimal import Decimal

from django import forms
from django.db.models import Q

from catalog.models import Product
from core.forms import DateInput, SectionedFormMixin
from partners.models import Supplier

from .models import PurchaseOrder


class OrderForm(SectionedFormMixin, forms.ModelForm):
    fieldsets = [("Pedido", ["supplier", "expected_date", "notes"])]

    class Meta:
        model = PurchaseOrder
        fields = ["supplier", "expected_date", "notes"]
        widgets = {"expected_date": DateInput(), "notes": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["supplier"].queryset = Supplier.objects.filter(
            Q(is_active=True) | Q(pk=self.instance.supplier_id)
        )


class ItemForm(forms.Form):
    product = forms.ModelChoiceField(label="Produto", queryset=Product.objects.none())
    quantity = forms.IntegerField(label="Quantidade", min_value=1, max_value=1_000_000)
    unit_cost = forms.DecimalField(
        label="Custo unitário",
        min_value=Decimal("0.01"),
        max_digits=12,
        decimal_places=2,
        localize=True,
        widget=forms.TextInput(attrs={"inputmode": "decimal"}),
    )

    def __init__(self, *args, products, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = products


class BaseItemFormSet(forms.BaseFormSet):
    def clean(self):
        if any(self.errors):
            return
        seen = set()
        for product, _, _ in self.items():
            if product in seen:
                raise forms.ValidationError(f"{product} aparece em mais de uma linha.")
            seen.add(product)

    def items(self):
        return [
            (form.cleaned_data["product"], form.cleaned_data["quantity"], form.cleaned_data["unit_cost"])
            for form in self.forms
            if form.cleaned_data.get("product") and not form.cleaned_data.get("DELETE")
        ]


ItemFormSet = forms.formset_factory(
    ItemForm,
    formset=BaseItemFormSet,
    extra=0,
    min_num=1,
    validate_min=True,
    max_num=200,
    validate_max=True,
    can_delete=True,
)
ItemFormSet.default_error_messages = {
    **forms.BaseFormSet.default_error_messages,
    "too_few_forms": "Inclua pelo menos um produto no pedido.",
}


class ReceiveForm(forms.Form):
    invoice_number = forms.CharField(
        label="Nota fiscal do fornecedor", max_length=40, required=False
    )

    def __init__(self, *args, order, **kwargs):
        super().__init__(*args, **kwargs)
        self.items = [i for i in order.items.select_related("product") if i.pending]
        for item in self.items:
            self.fields[f"item_{item.pk}"] = forms.IntegerField(
                label=str(item.product),
                min_value=0,
                max_value=item.pending,
                initial=item.pending,
            )

    def rows(self):
        return [(item, self[f"item_{item.pk}"]) for item in self.items]

    def quantities(self):
        return {item.pk: self.cleaned_data[f"item_{item.pk}"] for item in self.items}
