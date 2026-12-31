from django.urls import reverse

from .models import StoreSettings

# (seção, [(rótulo, ícone, url, capacidade, prefixos de url_name que o deixam ativo)])
NAVIGATION = [
    (
        "",
        [
            ("Início", "home", "core:dashboard", None, ["core:dashboard"]),
            ("Relatórios", "report", "reports:sales", "reports.view", ["reports:"]),
        ],
    ),
    (
        "Operação",
        [
            ("PDV", "register", "sales:pos", "sales.sell", ["sales:pos"]),
            ("Vendas", "receipt", "sales:sale_list", "sales.view", ["sales:sale_"]),
            ("Caixa", "drawer", "sales:session_list", "cash.view", ["sales:session_"]),
            ("Estoque", "layers", "inventory:stock_list", "inventory.view", ["inventory:stock_"]),
            ("Movimentações", "swap", "inventory:movement_list", "inventory.view", ["inventory:movement_"]),
            ("Compras", "cart", "purchasing:order_list", "purchases.view", ["purchasing:order_"]),
        ],
    ),
    (
        "Financeiro",
        [
            ("Contas a pagar", "out", "finance:payable_list", "finance.view", ["finance:payable_"]),
            ("Contas a receber", "in", "finance:receivable_list", "finance.view", ["finance:receivable_"]),
            ("Fluxo de caixa", "chart", "finance:cashflow", "finance.view", ["finance:cashflow"]),
        ],
    ),
    (
        "Equipe",
        [
            ("Funcionários", "badge", "hr:employee_list", "hr.view", ["hr:employee_"]),
            ("Comissões", "percent", "hr:commission_list", "commissions.view", ["hr:commission_"]),
            ("Folha", "receipt", "hr:payroll", "hr.view", ["hr:payroll"]),
        ],
    ),
    (
        "Catálogo",
        [
            ("Produtos", "box", "catalog:product_list", "catalog.view", ["catalog:product_"]),
            ("Categorias", "grid", "catalog:category_list", "catalog.manage", ["catalog:category_"]),
            ("Marcas", "tag", "catalog:brand_list", "catalog.manage", ["catalog:brand_"]),
        ],
    ),
    (
        "Cadastros",
        [
            ("Clientes", "users", "partners:customer_list", "customers.view", ["partners:customer_"]),
            ("Fornecedores", "truck", "partners:supplier_list", "suppliers.view", ["partners:supplier_"]),
        ],
    ),
    (
        "Administração",
        [
            ("Usuários", "shield", "accounts:user_list", "users.manage", ["accounts:user_"]),
            ("Auditoria", "history", "core:audit_list", "audit.view", ["core:audit_"]),
            ("Loja", "settings", "core:store_settings", "settings.manage", ["core:store_settings"]),
        ],
    ),
]


def build_navigation(user, current):
    sections = []
    for title, items in NAVIGATION:
        links = [
            {
                "label": label,
                "icon": icon,
                "url": reverse(url_name),
                "active": any(current.startswith(prefix) for prefix in prefixes),
            }
            for label, icon, url_name, capability, prefixes in items
            if capability is None or user.can(capability)
        ]
        if links:
            sections.append({"title": title, "links": links})
    return sections


def layout(request):
    context = {"store": StoreSettings.load()}
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        match = request.resolver_match
        context["navigation"] = build_navigation(user, match.view_name if match else "")
        # Permite escrever {% if can.catalog_view_cost %} nos templates.
        context["can"] = CapabilityLookup(user)
    return context


class CapabilityLookup:
    def __init__(self, user):
        self.user = user

    def __getitem__(self, key):
        return self.user.can(key.replace("_", ".", 1))
