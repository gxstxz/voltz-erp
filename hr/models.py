from decimal import Decimal

from django.conf import settings
from django.contrib.contenttypes.fields import GenericRelation
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from catalog.models import Category
from core.models import RecordModel
from core.money import ZERO
from core.text import validate_cpf, validate_phone
from finance.models import Entry
from sales.models import Sale

RATE_VALIDATORS = [MinValueValidator(0), MaxValueValidator(100)]


class Employee(RecordModel):
    search_fields = ("name", "position", "cpf")

    name = models.CharField("nome", max_length=120)
    cpf = models.CharField(
        "CPF", max_length=11, unique=True, null=True, blank=True, validators=[validate_cpf]
    )
    phone = models.CharField("telefone", max_length=11, blank=True, validators=[validate_phone])
    position = models.CharField("cargo", max_length=60)
    hired_on = models.DateField(
        "admissão", help_text="Vendas anteriores a esta data não geram comissão."
    )
    salary = models.DecimalField(
        "salário mensal",
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0"))],
    )
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="employee",
        null=True,
        blank=True,
        verbose_name="usuário do sistema",
        help_text="Liga o funcionário às vendas que ele faz. Necessário para ter comissão.",
    )
    commission_rate = models.DecimalField(
        "comissão padrão (%)",
        max_digits=5,
        decimal_places=2,
        default=ZERO,
        validators=RATE_VALIDATORS,
        help_text="Sobre o valor vendido, já com desconto. Zero para quem não recebe.",
    )

    class Meta:
        verbose_name = "funcionário"
        ordering = ["name", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(salary__gte=0, commission_rate__gte=0, commission_rate__lte=100),
                name="employee_values_valid",
            )
        ]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("hr:employee_detail", args=[self.pk])

    def get_commission_url(self, month=None):
        url = reverse("hr:commission_detail", args=[self.pk])
        return f"{url}?mes={month:%Y-%m}" if month else url


class CategoryRate(models.Model):
    """Comissão diferente da padrão para uma categoria de produto."""

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="category_rates")
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="+")
    rate = models.DecimalField(
        "comissão (%)", max_digits=5, decimal_places=2, validators=RATE_VALIDATORS
    )

    class Meta:
        verbose_name = "comissão por categoria"
        ordering = ["category__name"]
        constraints = [
            models.UniqueConstraint(fields=["employee", "category"], name="employee_category_unique")
        ]


class Goal(models.Model):
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="goals")
    month = models.DateField("mês", help_text="Sempre o primeiro dia do mês.")
    amount = models.DecimalField(
        "meta", max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )

    class Meta:
        verbose_name = "meta"
        ordering = ["-month"]
        constraints = [
            models.UniqueConstraint(fields=["employee", "month"], name="employee_goal_unique")
        ]

    def __str__(self):
        return f"{self.employee}, {self.month:%m/%Y}"


class CommissionClosing(models.Model):
    """Comissão de um mês, com os valores congelados. Total negativo passa ao mês seguinte."""

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="closings")
    month = models.DateField("mês")
    previous_balance = models.DecimalField(
        "saldo do fechamento anterior", max_digits=14, decimal_places=2, default=ZERO
    )
    total = models.DecimalField("total", max_digits=14, decimal_places=2)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField("fechada em", default=timezone.now)
    canceled_at = models.DateTimeField("desfeita em", null=True, blank=True)

    entries = GenericRelation(
        Entry, content_type_field="source_type", object_id_field="source_id"
    )

    class Meta:
        verbose_name = "fechamento de comissão"
        ordering = ["-month", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["employee", "month"],
                condition=Q(canceled_at=None),
                name="one_active_closing_per_month",
            )
        ]

    def __str__(self):
        return f"Comissão {self.month:%m/%Y}, {self.employee}"

    def get_absolute_url(self):
        return self.employee.get_commission_url(self.month)


class CommissionItem(models.Model):
    """Comissão de uma venda. No estorno, valores negativos."""

    closing = models.ForeignKey(CommissionClosing, on_delete=models.PROTECT, related_name="items")
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name="commission_items")
    is_reversal = models.BooleanField("estorno", default=False)
    base = models.DecimalField("valor vendido", max_digits=14, decimal_places=2)
    amount = models.DecimalField("comissão", max_digits=14, decimal_places=2)

    class Meta:
        verbose_name = "item de comissão"
        ordering = ["sale__created_at", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["closing", "sale", "is_reversal"], name="closing_sale_unique"
            )
        ]
