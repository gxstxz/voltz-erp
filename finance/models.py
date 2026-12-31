from decimal import Decimal

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Case, F, Q, Sum, Value, When
from django.urls import reverse
from django.utils import timezone

from core.money import ZERO, to_cents
from core.text import normalize_search
from partners.models import Customer, Supplier


class PaymentMethod(models.TextChoices):
    CASH = "cash", "Dinheiro"
    PIX = "pix", "Pix"
    DEBIT = "debit", "Cartão de débito"
    CREDIT = "credit", "Cartão de crédito"
    TRANSFER = "transfer", "Transferência ou boleto"


class EntryQuerySet(models.QuerySet):
    def payable(self):
        return self.filter(kind=Entry.Kind.PAYABLE)

    def receivable(self):
        return self.filter(kind=Entry.Kind.RECEIVABLE)

    def open(self):
        return self.filter(status=Entry.Status.OPEN)

    def paid(self):
        return self.filter(status=Entry.Status.PAID)

    def overdue(self):
        return self.open().filter(due_date__lt=timezone.localdate())

    def by_urgency(self):
        """Em aberto primeiro, da mais antiga para a mais nova; depois as encerradas."""
        is_open = When(status=Entry.Status.OPEN, then=Value(0))
        return self.order_by(
            Case(is_open, default=Value(1)),
            Case(When(status=Entry.Status.OPEN, then="due_date")),
            "-due_date",
            "-pk",
        )

    def total(self, field="amount"):
        """Soma das contas. O valor a receber já desconta a taxa do cartão."""
        value = F("amount") - F("fee") if field == "amount" else F(field)
        return to_cents(self.aggregate(total=Sum(value))["total"])


class Entry(models.Model):
    """Conta a pagar ou a receber. O caixa da empresa é a soma das contas quitadas."""

    class Kind(models.TextChoices):
        PAYABLE = "payable", "A pagar"
        RECEIVABLE = "receivable", "A receber"

    class Status(models.TextChoices):
        OPEN = "open", "Em aberto"
        PAID = "paid", "Quitada"
        CANCELED = "canceled", "Cancelada"

    class Category(models.TextChoices):
        SALE = "sale", "Vendas"
        CAPITAL = "capital", "Aporte de capital"
        OTHER_INCOME = "other_income", "Outras receitas"
        PURCHASE = "purchase", "Compra de mercadorias"
        RENT = "rent", "Aluguel"
        UTILITIES = "utilities", "Água, luz e internet"
        PAYROLL = "payroll", "Salários e encargos"
        COMMISSION = "commission", "Comissões"
        TAX = "tax", "Impostos e taxas"
        MARKETING = "marketing", "Marketing"
        MAINTENANCE = "maintenance", "Manutenção"
        REFUND = "refund", "Estorno de venda"
        CASH_DIFFERENCE = "cash_difference", "Diferença de caixa"
        OTHER_EXPENSE = "other_expense", "Outras despesas"

    # Categorias que podem ser lançadas à mão; as demais nascem de vendas, compras e comissões.
    MANUAL_CATEGORIES = {
        Kind.RECEIVABLE: [Category.CAPITAL, Category.OTHER_INCOME],
        Kind.PAYABLE: [
            Category.RENT,
            Category.UTILITIES,
            Category.PAYROLL,
            Category.TAX,
            Category.MARKETING,
            Category.MAINTENANCE,
            Category.OTHER_EXPENSE,
        ],
    }

    kind = models.CharField("tipo", max_length=12, choices=Kind)
    status = models.CharField("situação", max_length=10, choices=Status, default=Status.OPEN)
    category = models.CharField("categoria", max_length=20, choices=Category)
    description = models.CharField("descrição", max_length=160)
    amount = models.DecimalField(
        "valor",
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    fee = models.DecimalField(
        "taxa do cartão",
        max_digits=14,
        decimal_places=2,
        default=ZERO,
        help_text="Parte que a operadora retém antes de repassar o valor.",
    )
    due_date = models.DateField("vencimento", db_index=True)
    supplier = models.ForeignKey(
        Supplier, on_delete=models.PROTECT, null=True, blank=True, verbose_name="fornecedor"
    )
    customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, null=True, blank=True, verbose_name="cliente"
    )
    notes = models.TextField("observações", blank=True)

    paid_on = models.DateField("quitada em", null=True, blank=True, db_index=True)
    paid_amount = models.DecimalField(
        "valor quitado", max_digits=14, decimal_places=2, null=True, blank=True
    )
    method = models.CharField("forma", max_length=10, choices=PaymentMethod, blank=True)
    locked = models.BooleanField(
        default=False, help_text="Quitação feita pelo sistema; não pode ser desfeita à mão."
    )

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True)
    created_at = models.DateTimeField("criada em", default=timezone.now)
    search_text = models.TextField(editable=False, default="")

    # Documento de origem: recebimento de compra ou venda.
    source_type = models.ForeignKey(ContentType, on_delete=models.PROTECT, null=True, blank=True)
    source_id = models.PositiveBigIntegerField(null=True, blank=True)
    source = GenericForeignKey("source_type", "source_id")

    objects = EntryQuerySet.as_manager()

    class Meta:
        verbose_name = "conta"
        ordering = ["due_date", "pk"]
        indexes = [
            models.Index(fields=["source_type", "source_id"]),
            models.Index(fields=["kind", "status", "due_date"]),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="entry_amount_positive"),
            models.CheckConstraint(condition=Q(fee__gte=0), name="entry_fee_not_negative"),
            models.CheckConstraint(
                condition=(
                    Q(status="paid", paid_on__isnull=False, paid_amount__gt=0)
                    | (~Q(status="paid") & Q(paid_on__isnull=True, paid_amount__isnull=True))
                ),
                name="entry_paid_fields_match_status",
            ),
        ]

    def __str__(self):
        return self.description

    def save(self, *args, **kwargs):
        parts = [self.description, self.supplier or "", self.customer or ""]
        self.search_text = normalize_search(" ".join(str(part) for part in parts))
        if kwargs.get("update_fields") is not None:
            kwargs["update_fields"] = {*kwargs["update_fields"], "search_text"}
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("finance:entry_detail", args=[self.pk])

    @property
    def partner(self):
        return self.supplier or self.customer

    @property
    def net_amount(self):
        return self.amount - self.fee

    @property
    def is_open(self):
        return self.status == self.Status.OPEN

    @property
    def is_overdue(self):
        return self.is_open and self.due_date < timezone.localdate()

    @property
    def is_manual(self):
        return self.source_id is None

    @property
    def is_editable(self):
        return self.is_open and self.is_manual

    @property
    def is_reopenable(self):
        return self.status == self.Status.PAID and not self.locked
