import uuid

from django.conf import settings
from django.contrib.contenttypes.fields import GenericRelation
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q, Sum
from django.urls import reverse
from django.utils import timezone

from catalog.models import Product
from core.money import ZERO, to_cents
from finance.models import Entry, PaymentMethod
from partners.models import Customer


class CashSession(models.Model):
    """Turno de caixa de um operador, da abertura ao fechamento."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="cash_sessions",
        verbose_name="operador",
    )
    opened_at = models.DateTimeField("abertura", default=timezone.now)
    opening_amount = models.DecimalField(
        "troco inicial", max_digits=12, decimal_places=2, validators=[MinValueValidator(ZERO)]
    )
    closed_at = models.DateTimeField("fechamento", null=True, blank=True)
    expected_amount = models.DecimalField(
        "dinheiro esperado", max_digits=12, decimal_places=2, null=True, blank=True
    )
    counted_amount = models.DecimalField(
        "dinheiro contado", max_digits=12, decimal_places=2, null=True, blank=True
    )
    notes = models.CharField("observações", max_length=200, blank=True)

    entries = GenericRelation(
        Entry, content_type_field="source_type", object_id_field="source_id"
    )

    class Meta:
        verbose_name = "caixa"
        ordering = ["-opened_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["user"], condition=Q(closed_at=None), name="one_open_session_per_user"
            )
        ]

    def __str__(self):
        return f"Caixa {self.pk}"

    def get_absolute_url(self):
        return reverse("sales:session_detail", args=[self.pk])

    @property
    def is_open(self):
        return self.closed_at is None

    @property
    def difference(self):
        return None if self.is_open else self.counted_amount - self.expected_amount

    def payments_by_method(self):
        rows = (
            Payment.objects.filter(sale__session=self)
            .order_by()
            .values("method")
            .annotate(total=Sum("amount"))
        )
        return {row["method"]: to_cents(row["total"]) for row in rows}

    def cash_in_drawer(self):
        """Dinheiro que deve estar na gaveta agora."""
        moved = {
            row["kind"]: to_cents(row["total"])
            for row in self.movements.order_by().values("kind").annotate(total=Sum("amount"))
        }
        return (
            self.opening_amount
            + self.payments_by_method().get(PaymentMethod.CASH, ZERO)
            + moved.get(CashMovement.Kind.SUPPLY, ZERO)
            - moved.get(CashMovement.Kind.WITHDRAWAL, ZERO)
            - moved.get(CashMovement.Kind.REFUND, ZERO)
        )


class CashMovement(models.Model):
    class Kind(models.TextChoices):
        SUPPLY = "supply", "Suprimento"
        WITHDRAWAL = "withdrawal", "Sangria"
        REFUND = "refund", "Devolução ao cliente"

    session = models.ForeignKey(CashSession, on_delete=models.PROTECT, related_name="movements")
    kind = models.CharField("tipo", max_length=12, choices=Kind)
    amount = models.DecimalField("valor", max_digits=12, decimal_places=2)
    reason = models.CharField("motivo", max_length=200)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField("data", default=timezone.now)

    class Meta:
        verbose_name = "movimento de caixa"
        ordering = ["created_at", "pk"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="cash_movement_positive")
        ]

    def __str__(self):
        return f"{self.get_kind_display()}: {self.reason}"


class SaleQuerySet(models.QuerySet):
    def visible_to(self, user):
        """Vendedor enxerga as próprias vendas; os demais perfis, todas."""
        return self if user.can("sales.view_all") else self.filter(seller=user)

    def completed(self):
        return self.filter(status=Sale.Status.COMPLETED)

    def net_total(self):
        """Total vendido, sem o que os clientes devolveram."""
        return to_cents(self.aggregate(total=Sum(F("total") - F("returned")))["total"])


class Sale(models.Model):
    class Status(models.TextChoices):
        COMPLETED = "completed", "Concluída"
        CANCELED = "canceled", "Cancelada"

    # Gerado pelo PDV: reenviar a mesma venda não a registra duas vezes.
    request_id = models.UUIDField(unique=True, default=uuid.uuid4, editable=False)
    status = models.CharField("situação", max_length=10, choices=Status, default=Status.COMPLETED)
    session = models.ForeignKey(
        CashSession, on_delete=models.PROTECT, related_name="sales", verbose_name="caixa"
    )
    seller = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="sales",
        verbose_name="vendedor",
    )
    customer = models.ForeignKey(
        Customer,
        on_delete=models.PROTECT,
        related_name="sales",
        verbose_name="cliente",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField("data", default=timezone.now, db_index=True)
    subtotal = models.DecimalField("subtotal", max_digits=14, decimal_places=2)
    discount = models.DecimalField("desconto", max_digits=14, decimal_places=2, default=ZERO)
    total = models.DecimalField("total", max_digits=14, decimal_places=2)
    change = models.DecimalField("troco", max_digits=12, decimal_places=2, default=ZERO)
    returned = models.DecimalField("devolvido", max_digits=14, decimal_places=2, default=ZERO)

    canceled_at = models.DateTimeField("cancelada em", null=True, blank=True)
    canceled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    cancel_reason = models.CharField("motivo do cancelamento", max_length=200, blank=True)

    entries = GenericRelation(
        Entry, content_type_field="source_type", object_id_field="source_id"
    )

    objects = SaleQuerySet.as_manager()

    class Meta:
        verbose_name = "venda"
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(total__gt=0, discount__gte=0), name="sale_total_positive"
            )
        ]

    def __str__(self):
        return f"Venda V-{self.pk:06d}"

    def get_absolute_url(self):
        return reverse("sales:sale_detail", args=[self.pk])

    @property
    def number(self):
        return f"V-{self.pk:06d}"

    @property
    def is_canceled(self):
        return self.status == self.Status.CANCELED

    @property
    def net_total(self):
        return self.total - self.returned

    @property
    def cost(self):
        return sum((item.unit_cost * item.net_quantity for item in self.items.all()), ZERO)

    @property
    def profit(self):
        return self.net_total - self.cost


class SaleItem(models.Model):
    """Guarda preço e custo do momento da venda, para a margem histórica não mudar."""

    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name="items")
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="sale_items", verbose_name="produto"
    )
    quantity = models.PositiveIntegerField("quantidade")
    unit_price = models.DecimalField("preço unitário", max_digits=12, decimal_places=2)
    unit_cost = models.DecimalField("custo unitário", max_digits=12, decimal_places=2)
    # Parte do desconto da venda que coube a este item.
    discount = models.DecimalField("desconto", max_digits=14, decimal_places=2, default=ZERO)
    total = models.DecimalField("total", max_digits=14, decimal_places=2)
    # Soma das devoluções deste item. Os relatórios usam sempre os valores líquidos.
    returned_quantity = models.PositiveIntegerField("quantidade devolvida", default=0)
    returned_discount = models.DecimalField(
        "desconto devolvido", max_digits=14, decimal_places=2, default=ZERO
    )
    returned_total = models.DecimalField(
        "valor devolvido", max_digits=14, decimal_places=2, default=ZERO
    )

    class Meta:
        verbose_name = "item da venda"
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(fields=["sale", "product"], name="sale_product_unique"),
            models.CheckConstraint(
                condition=Q(quantity__gt=0, discount__gte=0, total__gte=0),
                name="sale_item_values_valid",
            ),
            models.CheckConstraint(
                condition=Q(returned_quantity__lte=F("quantity")), name="sale_item_return_limit"
            ),
        ]

    def __str__(self):
        return f"{self.quantity} × {self.product}"

    @property
    def gross(self):
        return self.quantity * self.unit_price

    @property
    def net_quantity(self):
        return self.quantity - self.returned_quantity

    @property
    def net_total(self):
        return self.total - self.returned_total


class Payment(models.Model):
    """Parte paga em cada forma. Em dinheiro, já descontado o troco."""

    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name="payments")
    method = models.CharField("forma", max_length=10, choices=PaymentMethod)
    amount = models.DecimalField("valor", max_digits=14, decimal_places=2)
    installments = models.PositiveSmallIntegerField("parcelas", default=1)

    class Meta:
        verbose_name = "pagamento"
        ordering = ["pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=0, installments__gte=1, installments__lte=12),
                name="payment_values_valid",
            )
        ]

    def __str__(self):
        suffix = f" em {self.installments}x" if self.installments > 1 else ""
        return f"{self.get_method_display()}{suffix}"


class SaleReturn(models.Model):
    """Devolução de parte dos itens de uma venda. Para devolver tudo, a venda é cancelada."""

    sale = models.ForeignKey(
        Sale, on_delete=models.PROTECT, related_name="returns", verbose_name="venda"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, verbose_name="usuário"
    )
    created_at = models.DateTimeField("data", default=timezone.now)
    reason = models.CharField("motivo", max_length=200)
    method = models.CharField("forma da devolução", max_length=10, choices=PaymentMethod)
    total = models.DecimalField("valor devolvido", max_digits=14, decimal_places=2)

    class Meta:
        verbose_name = "devolução"
        verbose_name_plural = "devoluções"
        ordering = ["created_at", "pk"]
        constraints = [
            models.CheckConstraint(condition=Q(total__gt=0), name="sale_return_total_positive")
        ]

    def __str__(self):
        return f"Devolução da {self.sale}"


class SaleReturnItem(models.Model):
    sale_return = models.ForeignKey(
        SaleReturn, on_delete=models.PROTECT, related_name="items", verbose_name="devolução"
    )
    item = models.ForeignKey(
        SaleItem, on_delete=models.PROTECT, related_name="+", verbose_name="item da venda"
    )
    quantity = models.PositiveIntegerField("quantidade")
    total = models.DecimalField("total", max_digits=14, decimal_places=2)

    class Meta:
        verbose_name = "item devolvido"
        verbose_name_plural = "itens devolvidos"
        ordering = ["pk"]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="sale_return_quantity_positive")
        ]

    def __str__(self):
        return f"{self.quantity} × {self.item.product}"
