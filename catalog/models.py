from decimal import Decimal

from django.core.validators import FileExtensionValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower
from django.urls import reverse

from core.models import RecordModel
from core.text import validate_gtin


class Category(RecordModel):
    name = models.CharField("nome", max_length=60)

    class Meta:
        verbose_name = "categoria"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                name="category_name_unique",
                violation_error_message="Já existe uma categoria com este nome.",
            )
        ]

    def __str__(self):
        return self.name


class Brand(RecordModel):
    name = models.CharField("nome", max_length=60)

    class Meta:
        verbose_name = "marca"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                name="brand_name_unique",
                violation_error_message="Já existe uma marca com este nome.",
            )
        ]

    def __str__(self):
        return self.name


class ProductQuerySet(models.QuerySet):
    def low_stock(self):
        return self.filter(stock__lt=F("min_stock"))


class Product(RecordModel):
    search_fields = ("name", "sku", "barcode")

    name = models.CharField("nome", max_length=120)
    sku = models.CharField(
        "SKU", max_length=30, unique=True, help_text="Código interno, único por produto."
    )
    barcode = models.CharField(
        "código de barras",
        max_length=14,
        unique=True,
        null=True,
        blank=True,
        validators=[validate_gtin],
        help_text="EAN/GTIN de 8, 12, 13 ou 14 dígitos.",
    )
    category = models.ForeignKey(
        Category, on_delete=models.PROTECT, related_name="products", verbose_name="categoria"
    )
    brand = models.ForeignKey(
        Brand,
        on_delete=models.PROTECT,
        related_name="products",
        verbose_name="marca",
        null=True,
        blank=True,
    )
    description = models.TextField("descrição", blank=True)
    cost = models.DecimalField(
        "custo",
        max_digits=12,
        decimal_places=2,
        default=Decimal("0"),
        validators=[MinValueValidator(Decimal("0"))],
    )
    price = models.DecimalField(
        "preço de venda",
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    min_stock = models.PositiveIntegerField(
        "estoque mínimo", default=0, help_text="Abaixo disso o produto entra no alerta."
    )
    # Alterado somente por inventory.services.register_movement.
    stock = models.PositiveIntegerField("saldo em estoque", default=0, editable=False)
    photo = models.ImageField(
        "foto",
        upload_to="products/",
        blank=True,
        validators=[FileExtensionValidator(["jpg", "jpeg", "png", "webp"])],
        help_text="JPG, PNG ou WebP de até 4 MB.",
    )

    objects = ProductQuerySet.as_manager()

    class Meta:
        verbose_name = "produto"
        ordering = ["name", "pk"]
        constraints = [
            models.CheckConstraint(condition=Q(cost__gte=0), name="product_cost_not_negative"),
            models.CheckConstraint(condition=Q(price__gt=0), name="product_price_positive"),
            models.CheckConstraint(condition=Q(stock__gte=0), name="product_stock_not_negative"),
        ]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("catalog:product_detail", args=[self.pk])

    @property
    def is_low_stock(self):
        return self.stock < self.min_stock

    @property
    def stock_value(self):
        return self.stock * self.cost

    @property
    def profit(self):
        return self.price - self.cost

    @property
    def margin(self):
        """Margem bruta sobre o preço de venda, em %. None sem custo informado."""
        if not self.cost or not self.price:
            return None
        return self.profit / self.price * 100
