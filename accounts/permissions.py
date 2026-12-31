"""Matriz única de permissões: o que cada perfil pode fazer.

As views declaram a capacidade exigida (`capability = "catalog.manage"`) e o
menu usa a mesma matriz, então interface e servidor nunca divergem.
"""

from django.db import models


class Role(models.TextChoices):
    ADMIN = "admin", "Administrador"
    MANAGER = "manager", "Gerente"
    SELLER = "seller", "Vendedor"
    STOCK = "stock", "Estoquista"
    FINANCE = "finance", "Financeiro"


_EVERYONE = frozenset(Role)
_MANAGEMENT = frozenset({Role.ADMIN, Role.MANAGER})

CAPABILITIES = {
    "catalog.view": _EVERYONE,
    "catalog.manage": _MANAGEMENT | {Role.STOCK},
    "catalog.view_cost": _MANAGEMENT | {Role.STOCK, Role.FINANCE},
    "customers.view": _MANAGEMENT | {Role.SELLER, Role.FINANCE},
    "customers.manage": _MANAGEMENT | {Role.SELLER},
    # Exportar e anonimizar os dados de um cliente (LGPD).
    "customers.privacy": _MANAGEMENT,
    "suppliers.view": _MANAGEMENT | {Role.STOCK, Role.FINANCE},
    "suppliers.manage": _MANAGEMENT | {Role.STOCK},
    "inventory.view": _MANAGEMENT | {Role.STOCK},
    "inventory.manage": _MANAGEMENT | {Role.STOCK},
    "purchases.view": _MANAGEMENT | {Role.STOCK, Role.FINANCE},
    "purchases.manage": _MANAGEMENT | {Role.STOCK},
    "sales.sell": _MANAGEMENT | {Role.SELLER},
    "sales.view": _MANAGEMENT | {Role.SELLER, Role.FINANCE},
    "sales.view_all": _MANAGEMENT | {Role.FINANCE},
    "sales.discount": _MANAGEMENT,
    "sales.cancel": _MANAGEMENT,
    "cash.view": _MANAGEMENT | {Role.SELLER, Role.FINANCE},
    "cash.view_all": _MANAGEMENT | {Role.FINANCE},
    "finance.view": _MANAGEMENT | {Role.FINANCE},
    "finance.manage": _MANAGEMENT | {Role.FINANCE},
    # Funcionários, com salário.
    "hr.view": _MANAGEMENT | {Role.FINANCE},
    "hr.manage": _MANAGEMENT,
    "hr.payroll": _MANAGEMENT | {Role.FINANCE},
    "commissions.view": _MANAGEMENT | {Role.SELLER, Role.FINANCE},
    "commissions.view_all": _MANAGEMENT | {Role.FINANCE},
    "commissions.goals": _MANAGEMENT,
    "commissions.close": _MANAGEMENT | {Role.FINANCE},
    # Indicadores do início e relatórios, com custo e lucro da loja inteira.
    "reports.view": _MANAGEMENT | {Role.FINANCE},
    "audit.view": frozenset({Role.ADMIN}),
    "users.manage": frozenset({Role.ADMIN}),
    "settings.manage": frozenset({Role.ADMIN}),
}


def role_can(role, capability):
    # Capacidade inexistente é erro de programação: KeyError é intencional.
    return role in CAPABILITIES[capability]
