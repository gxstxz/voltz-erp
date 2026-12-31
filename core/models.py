from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from .text import UF_CHOICES, normalize_search, validate_cnpj, validate_phone


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField("criado em", auto_now_add=True)
    updated_at = models.DateTimeField("atualizado em", auto_now=True)

    class Meta:
        abstract = True


class RecordModel(TimeStampedModel):
    """Base dos cadastros: podem ser inativados, nunca apagados, e são pesquisáveis.

    `search_text` guarda os campos de `search_fields` sem acentos, porque a
    busca do SQLite não ignora acentuação.
    """

    search_fields = ("name",)

    is_active = models.BooleanField("ativo", default=True)
    search_text = models.TextField(editable=False, default="")

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        values = (getattr(self, name) for name in self.search_fields)
        self.search_text = normalize_search(" ".join(str(v) for v in values if v))
        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            kwargs["update_fields"] = {*update_fields, "search_text", "updated_at"}
        super().save(*args, **kwargs)


CARD_FEE_VALIDATORS = [MinValueValidator(0), MaxValueValidator(30)]


class StoreSettings(models.Model):
    """Dados da loja. Existe uma única linha, com pk=1."""

    name = models.CharField("nome da loja", max_length=80, default="Voltz Eletrônicos")
    cnpj = models.CharField("CNPJ", max_length=14, blank=True, validators=[validate_cnpj])
    phone = models.CharField("telefone", max_length=11, blank=True, validators=[validate_phone])
    email = models.EmailField("e-mail", blank=True)
    address = models.CharField("endereço", max_length=200, blank=True)
    city = models.CharField("cidade", max_length=80, blank=True)
    state = models.CharField("UF", max_length=2, blank=True, choices=UF_CHOICES)

    max_seller_discount = models.DecimalField(
        "desconto máximo do vendedor (%)",
        max_digits=5,
        decimal_places=2,
        default=5,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Gerentes e administradores não têm limite.",
    )
    debit_fee = models.DecimalField(
        "taxa do débito (%)",
        max_digits=4,
        decimal_places=2,
        default=0,
        validators=CARD_FEE_VALIDATORS,
    )
    credit_fee = models.DecimalField(
        "taxa do crédito à vista (%)",
        max_digits=4,
        decimal_places=2,
        default=0,
        validators=CARD_FEE_VALIDATORS,
    )
    installment_fee = models.DecimalField(
        "taxa do crédito parcelado (%)",
        max_digits=4,
        decimal_places=2,
        default=0,
        validators=CARD_FEE_VALIDATORS,
        help_text="Taxas cobradas pela operadora do cartão. Valem para as próximas vendas.",
    )

    class Meta:
        verbose_name = "configurações da loja"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        """Devolve a configuração salva, ou os valores padrão sem gravar nada."""
        return cls.objects.filter(pk=1).first() or cls(pk=1)


class AuditLog(models.Model):
    class Action(models.TextChoices):
        CREATE = "create", "Criou"
        UPDATE = "update", "Alterou"
        ACTIVATE = "activate", "Reativou"
        DEACTIVATE = "deactivate", "Inativou"
        SEND = "send", "Enviou"
        RECEIVE = "receive", "Recebeu"
        CANCEL = "cancel", "Cancelou"
        CLOSE = "close", "Encerrou"
        SETTLE = "settle", "Quitou"
        REOPEN = "reopen", "Reabriu"
        RETURN = "return", "Registrou devolução"
        EXPORT = "export", "Exportou os dados"
        ANONYMIZE = "anonymize", "Anonimizou"
        LOGIN = "login", "Entrou"
        LOGOUT = "logout", "Saiu"
        LOGIN_FAILED = "login_failed", "Errou a senha"
        LOGIN_BLOCKED = "login_blocked", "Login bloqueado"

    UNIDENTIFIED_ACTIONS = (Action.LOGIN_FAILED, Action.LOGIN_BLOCKED)
    ACCESS_ACTIONS = (Action.LOGIN, Action.LOGOUT, *UNIDENTIFIED_ACTIONS)

    created_at = models.DateTimeField("data", default=timezone.now, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, verbose_name="usuário"
    )
    action = models.CharField("ação", max_length=20, choices=Action)
    entity = models.CharField("cadastro", max_length=60)
    object_id = models.CharField(max_length=40)
    object_label = models.CharField("registro", max_length=200)
    changes = models.JSONField("alterações", default=dict)
    ip = models.GenericIPAddressField("endereço de rede", null=True)

    class Meta:
        verbose_name = "registro de auditoria"
        verbose_name_plural = "registros de auditoria"
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["entity", "object_id"])]

    def __str__(self):
        return f"{self.get_action_display()} {self.entity}: {self.object_label}"

    @property
    def actor(self):
        if self.user:
            return str(self.user)
        return "Não identificado" if self.action in self.UNIDENTIFIED_ACTIONS else "Sistema"
