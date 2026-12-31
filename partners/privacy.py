"""Direitos do cliente na LGPD: receber os próprios dados e tê-los anonimizados.

As vendas nunca são apagadas, porque o estoque, o financeiro e os relatórios
dependem delas. A anonimização apaga o que diz de quem elas são.
"""

from django.db import transaction
from django.utils import timezone

from core import audit
from core.models import AuditLog
from core.templatetags.ui import brl
from core.text import format_document, format_phone, format_zip_code

from .models import Customer

PERSONAL_FIELDS = [
    "name",
    "document",
    "birth_date",
    "email",
    "phone",
    "zip_code",
    "street",
    "number",
    "complement",
    "district",
    "city",
    "state",
    "notes",
]
FORMATS = {"document": format_document, "phone": format_phone, "zip_code": format_zip_code}
REMOVED = "Nome removido"


class PrivacyError(Exception):
    """Pedido recusado. A mensagem pode ser mostrada ao usuário."""


def _moment(value):
    return timezone.localtime(value).strftime("%d/%m/%Y %H:%M")


def _label(name):
    label = Customer._meta.get_field(name).verbose_name
    return label[:1].upper() + label[1:]


def _open_entries(customer):
    """Contas lançadas à mão. As parcelas de uma venda são devidas pela operadora do cartão."""
    return customer.entry_set.filter(status="open", source_id=None)


def customer_data(customer):
    """Tudo o que o sistema guarda sobre o cliente, em um formato legível."""
    record = {"Tipo": customer.get_person_type_display()}
    for name in PERSONAL_FIELDS:
        value = getattr(customer, name)
        if name == "birth_date" and value:
            value = value.strftime("%d/%m/%Y")
        elif value and name in FORMATS:
            value = FORMATS[name](value)
        record[_label(name)] = value or ""
    record["Cadastrado em"] = _moment(customer.created_at)
    record["Atualizado em"] = _moment(customer.updated_at)

    sales = customer.sales.select_related("seller").prefetch_related(
        "items__product", "payments", "returns__items__item__product"
    )
    return {
        "Gerado em": _moment(timezone.now()),
        "Cadastro": record,
        "Compras": [
            {
                "Número": sale.number,
                "Data": _moment(sale.created_at),
                "Situação": sale.get_status_display(),
                "Motivo do cancelamento": sale.cancel_reason,
                "Vendedor": str(sale.seller),
                "Desconto": brl(sale.discount),
                "Total": brl(sale.total),
                "Itens": [
                    {
                        "Produto": str(item.product),
                        "Quantidade": item.quantity,
                        "Preço unitário": brl(item.unit_price),
                        "Total": brl(item.total),
                    }
                    for item in sale.items.all()
                ],
                "Pagamentos": [
                    {"Forma": str(payment), "Valor": brl(payment.amount)}
                    for payment in sale.payments.all()
                ],
                "Devoluções": [
                    {
                        "Data": _moment(entry.created_at),
                        "Motivo": entry.reason,
                        "Valor": brl(entry.total),
                        "Itens": [str(item) for item in entry.items.all()],
                    }
                    for entry in sale.returns.all()
                ],
            }
            for sale in sales
        ],
        "Contas": [
            {
                "Descrição": entry.description,
                "Tipo": entry.get_kind_display(),
                "Valor": brl(entry.amount),
                "Vencimento": entry.due_date.strftime("%d/%m/%Y"),
                "Situação": entry.get_status_display(),
                "Observações": entry.notes,
            }
            for entry in customer.entry_set.all()
        ],
    }


def export(customer, user):
    data = customer_data(customer)
    audit.record(user, AuditLog.Action.EXPORT, customer)
    return data


@transaction.atomic
def anonymize(customer, user):
    """Apaga os dados pessoais do cadastro, do financeiro e da auditoria. Não tem volta."""
    customer = Customer.objects.select_for_update().get(pk=customer.pk)
    if customer.anonymized_at:
        raise PrivacyError("Este cliente já foi anonimizado.")
    if _open_entries(customer).exists():
        raise PrivacyError(
            "Este cliente tem conta em aberto no financeiro. Quite ou cancele a conta antes."
        )

    logs = AuditLog.objects.filter(
        entity=str(Customer._meta.verbose_name), object_id=str(customer.pk)
    )
    names = {customer.name, *logs.values_list("object_label", flat=True)}
    for name in PERSONAL_FIELDS:
        field = Customer._meta.get_field(name)
        setattr(customer, name, None if field.null else "")
    customer.name = f"Cliente anonimizado {customer.pk}"
    customer.is_active = False
    customer.anonymized_at = timezone.now()
    customer.save()

    logs.update(object_label=customer.name, changes={})
    _clean_entry_logs(names)
    for entry in customer.entry_set.select_related("supplier"):
        # O texto de busca da conta guarda uma cópia do nome.
        entry.customer = customer
        entry.save(update_fields=["search_text"])
    audit.record(user, AuditLog.Action.ANONYMIZE, customer)
    return customer


def _clean_entry_logs(names):
    """Trocar o cliente de uma conta deixa o nome dele nos valores de antes e depois."""
    for log in AuditLog.objects.filter(entity="conta").exclude(changes={}).iterator():
        values = log.changes.get("Cliente")
        if values and names.intersection(values):
            log.changes["Cliente"] = [REMOVED if value in names else value for value in values]
            log.save(update_fields=["changes"])
