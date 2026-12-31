from decimal import Decimal

from django.conf import settings
from django.contrib.contenttypes.fields import GenericRelation
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import DecimalField, F, Q, Sum
from django.urls import reverse
from django.utils import timezone

from catalog.models import Product
from finance.models import Entry
from inventory.models import StockMovement
from partners.models import Supplier


class PurchaseOrderQuerySet(models.QuerySet):
    def with_total(self):
        return self.annotate(
            total_amount=Sum(
                F("items__quantity") * F("items__unit_cost"),
                output_field=DecimalField(max_digits=14, decimal_places=2),
            )
        )


class PurchaseOrder(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Rascunho"
        SENT = "sent", "Enviado"
        PARTIAL = "partial", "Recebido em parte"
        RECEIVED = "received", "Recebido"
        CANCELED = "canceled", "Cancelado"
        # Recebido em parte e encerrado: o fornecedor não entregará o restante.
        CLOSED = "closed", "Encerrado com pendência"

    supplier = models.ForeignKey(
        Supplier, on_delete=models.PROTECT, related_name="orders", verbose_name="fornecedor"
    )
    status = models.CharField("situação", max_length=20, choices=Status, default=Status.DRAFT)
    expected_date = models.DateField("previsão de entrega", null=True, blank=True)
    notes = models.TextField("observações", blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, verbose_name="criado por"
    )
    created_at = models.DateTimeField("criado em", default=timezone.now, db_index=True)
    sent_at = models.DateTimeField("enviado em", null=True, blank=True)

    objects = PurchaseOrderQuerySet.as_manager()

    class Meta:
        verbose_name = "pedido de compra"
        verbose_name_plural = "pedidos de compra"
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return self.number

    def get_absolute_url(self):
        return reverse("purchasing:order_detail", args=[self.pk])

    @property
    def number(self):
        return f"PC-{self.pk:05d}"

    @property
    def total(self):
        return sum((item.total for item in self.items.all()), Decimal("0"))

    @property
    def is_editable(self):
        return self.status == self.Status.DRAFT

    @property
    def is_receivable(self):
        return self.status in {self.Status.SENT, self.Status.PARTIAL}

    @property
    def is_cancelable(self):
        return self.is_editable or self.is_receivable

    @property
    def is_late(self):
        return bool(
            self.is_receivable
            and self.expected_date
            and self.expected_date < timezone.localdate()
        )


class PurchaseOrderItem(models.Model):
    order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, verbose_name="produto")
    quantity = models.PositiveIntegerField("quantidade", validators=[MinValueValidator(1)])
    unit_cost = models.DecimalField(
        "custo unitário",
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    received = models.PositiveIntegerField("recebido", default=0)

    class Meta:
        verbose_name = "item do pedido"
        verbose_name_plural = "itens do pedido"
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(fields=["order", "product"], name="order_product_unique"),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="order_quantity_positive"),
            models.CheckConstraint(condition=Q(unit_cost__gt=0), name="order_cost_positive"),
            models.CheckConstraint(
                condition=Q(received__lte=F("quantity")), name="order_received_within_quantity"
            ),
        ]

    def __str__(self):
        return f"{self.quantity} × {self.product}"

    @property
    def total(self):
        return self.quantity * self.unit_cost

    @property
    def pending(self):
        return self.quantity - self.received


class Receipt(models.Model):
    """Uma entrega do fornecedor. Os itens recebidos são as movimentações ligadas a ela."""

    order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name="receipts")
    created_at = models.DateTimeField("data", default=timezone.now)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    invoice_number = models.CharField("nota fiscal do fornecedor", max_length=40, blank=True)
    movements = GenericRelation(
        StockMovement, content_type_field="source_type", object_id_field="source_id"
    )
    entries = GenericRelation(
        Entry, content_type_field="source_type", object_id_field="source_id"
    )

    class Meta:
        verbose_name = "recebimento"
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return f"Recebimento {self.pk} do pedido PC-{self.order_id:05d}"

    def get_absolute_url(self):
        return reverse("purchasing:order_detail", args=[self.order_id])
