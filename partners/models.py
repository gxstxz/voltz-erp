from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse

from core.models import RecordModel
from core.text import (
    UF_CHOICES,
    only_alnum,
    validate_cnpj,
    validate_cpf,
    validate_phone,
    validate_zip_code,
)


class Partner(RecordModel):
    """Campos comuns a clientes e fornecedores."""

    email = models.EmailField("e-mail", blank=True)
    phone = models.CharField("telefone", max_length=11, blank=True, validators=[validate_phone])
    zip_code = models.CharField("CEP", max_length=8, blank=True, validators=[validate_zip_code])
    street = models.CharField("logradouro", max_length=120, blank=True)
    number = models.CharField("número", max_length=10, blank=True)
    complement = models.CharField("complemento", max_length=60, blank=True)
    district = models.CharField("bairro", max_length=60, blank=True)
    city = models.CharField("cidade", max_length=60, blank=True)
    state = models.CharField("UF", max_length=2, blank=True, choices=UF_CHOICES)
    notes = models.TextField("observações", blank=True)

    class Meta:
        abstract = True

    @property
    def address_lines(self):
        street = ", ".join(p for p in (self.street, self.number, self.complement) if p)
        city = "/".join(p for p in (self.city, self.state) if p)
        return [line for line in (street, self.district, city) if line]


class Customer(Partner):
    class PersonType(models.TextChoices):
        INDIVIDUAL = "PF", "Pessoa física"
        COMPANY = "PJ", "Pessoa jurídica"

    search_fields = ("name", "document", "email", "phone")

    person_type = models.CharField(
        "tipo", max_length=2, choices=PersonType, default=PersonType.INDIVIDUAL
    )
    name = models.CharField("nome ou razão social", max_length=120)
    document = models.CharField("CPF/CNPJ", max_length=14, unique=True, null=True, blank=True)
    birth_date = models.DateField("data de nascimento", null=True, blank=True)
    anonymized_at = models.DateTimeField("anonimizado em", null=True, editable=False)

    class Meta:
        verbose_name = "cliente"
        ordering = ["name", "pk"]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("partners:customer_detail", args=[self.pk])

    def clean(self):
        self.document = only_alnum(self.document) or None
        if self.document:
            is_company = self.person_type == self.PersonType.COMPANY
            try:
                (validate_cnpj if is_company else validate_cpf)(self.document)
            except ValidationError as error:
                raise ValidationError({"document": error}) from error


class Supplier(Partner):
    search_fields = ("name", "trade_name", "cnpj", "contact_name", "email")

    name = models.CharField("razão social", max_length=120)
    trade_name = models.CharField("nome fantasia", max_length=120, blank=True)
    cnpj = models.CharField(
        "CNPJ", max_length=14, unique=True, null=True, blank=True, validators=[validate_cnpj]
    )
    contact_name = models.CharField("pessoa de contato", max_length=80, blank=True)
    payment_days = models.PositiveSmallIntegerField(
        "prazo de pagamento (dias)", default=30, help_text="Sugerido nas contas a pagar."
    )

    class Meta:
        verbose_name = "fornecedor"
        ordering = ["name", "pk"]

    def __str__(self):
        return self.trade_name or self.name

    def get_absolute_url(self):
        return reverse("partners:supplier_detail", args=[self.pk])
