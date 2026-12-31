from decimal import Decimal

from django import forms
from django.db.models import Q

from accounts.models import User
from catalog.models import Category
from core.forms import DateInput, DocumentField, PhoneField, SectionedFormMixin

from .models import CategoryRate, Employee


class EmployeeForm(SectionedFormMixin, forms.ModelForm):
    cpf = DocumentField(label="CPF", required=False, empty_value=None)
    phone = PhoneField(label="Telefone", required=False)

    class Meta:
        model = Employee
        fields = [
            "name",
            "cpf",
            "phone",
            "position",
            "hired_on",
            "salary",
            "user",
            "commission_rate",
        ]
        localized_fields = ["salary", "commission_rate"]
        widgets = {"hired_on": DateInput()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("salary", "commission_rate"):
            self.fields[name].widget.attrs["inputmode"] = "decimal"
        # Só usuários livres: cada um pertence a no máximo um funcionário.
        self.fields["user"].queryset = User.objects.filter(
            Q(is_active=True, employee=None) | Q(pk=self.instance.user_id)
        )

        self.current_rates = {}
        if self.instance.pk:
            self.current_rates = dict(
                self.instance.category_rates.values_list("category_id", "rate")
            )
        self.categories = {
            f"rate_{category.pk}": category
            for category in Category.objects.filter(Q(is_active=True) | Q(pk__in=self.current_rates))
        }
        for name, category in self.categories.items():
            self.fields[name] = forms.DecimalField(
                label=f"{category} (%)",
                required=False,
                min_value=Decimal("0"),
                max_value=Decimal("100"),
                max_digits=5,
                decimal_places=2,
                localize=True,
                initial=self.current_rates.get(category.pk),
                widget=forms.TextInput(attrs={"inputmode": "decimal", "placeholder": "Padrão"}),
            )
        self.fieldsets = [
            ("Identificação", ["name", "cpf", "phone"]),
            ("Contrato", ["position", "hired_on", "salary"]),
            ("Vendas", ["user", "commission_rate"]),
            ("Exceções por categoria: preencha só onde o percentual for diferente", self.categories),
        ]

    def extra_changes(self):
        """Percentuais por categoria alterados, para a auditoria."""
        changes = {}
        for name, category in self.categories.items():
            before, after = self.current_rates.get(category.pk), self.cleaned_data[name]
            if before != after:
                changes[f"Comissão em {category}"] = [
                    "" if value is None else str(value) for value in (before, after)
                ]
        return changes

    def save(self, commit=True):
        employee = super().save(commit)
        for name, category in self.categories.items():
            rate = self.cleaned_data[name]
            if rate is None:
                CategoryRate.objects.filter(employee=employee, category=category).delete()
            else:
                CategoryRate.objects.update_or_create(
                    employee=employee, category=category, defaults={"rate": rate}
                )
        return employee


class GoalsForm(SectionedFormMixin, forms.Form):
    """Uma meta por vendedor. Em branco, o vendedor fica sem meta no mês."""

    def __init__(self, *args, statements, **kwargs):
        super().__init__(*args, **kwargs)
        self.employees = {}
        for row in statements:
            name = f"goal_{row.employee.pk}"
            self.employees[name] = row.employee
            self.fields[name] = forms.DecimalField(
                label=str(row.employee),
                required=False,
                min_value=Decimal("0.01"),
                max_digits=14,
                decimal_places=2,
                localize=True,
                initial=row.goal,
                disabled=row.closing is not None,
                help_text="Mês já fechado." if row.closing else "",
                widget=forms.TextInput(attrs={"inputmode": "decimal"}),
            )
        self.fieldsets = [("Valor a vender no mês, em reais", self.employees)]

    def amounts(self):
        return {employee: self.cleaned_data[name] for name, employee in self.employees.items()}
