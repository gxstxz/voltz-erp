from collections import namedtuple

from django.urls import reverse
from django.utils.formats import number_format
from django.views.generic import TemplateView

from accounts.mixins import CapabilityRequiredMixin
from core.money import ZERO
from core.templatetags.ui import brl, percent, rounded

from . import charts, services
from .periods import PRESETS, read_period
from .tables import Column, Table, csv_response

TABS = [
    ("reports:sales", "Vendas"),
    ("reports:margin", "Margem e ROI"),
    ("reports:stock", "Giro de estoque"),
    ("reports:income", "Resultado"),
    ("reports:sellers", "Vendedores"),
]

Line = namedtuple("Line", "label amount share strong")


def times(value):
    return "–" if value is None else f"{rounded(value, 1)}×"


def link_to(url_name):
    base = reverse(url_name, args=[0])
    return lambda pk: base.replace("/0/", f"/{pk}/")


class ReportView(CapabilityRequiredMixin, TemplateView):
    """Base dos relatórios: período, opções, tabela e exportação em CSV."""

    capability = "reports.view"
    template_name = "reports/report.html"
    page_title = ""
    description = ""
    notes = []
    slug = ""
    options = []  # [(parâmetro, rótulo, [(valor, texto)])]; a primeira opção é o padrão

    def get(self, request, *args, **kwargs):
        self.period = read_period(request.GET)
        self.selected = {}
        for name, _, choices in self.options:
            value = request.GET.get(name)
            self.selected[name] = value if value in dict(choices) else choices[0][0]
        if request.GET.get("formato") == "csv":
            period = self.period
            filename = f"{self.slug}-{period.start:%Y-%m-%d}-a-{period.end:%Y-%m-%d}.csv"
            return csv_response(self.build()["table"], filename)
        return super().get(request, *args, **kwargs)

    def build(self):
        """Devolve `table` e, se houver, `stats` [(rótulo, texto)] e `chart`."""
        raise NotImplementedError

    def get_context_data(self, **kwargs):
        # As abas mantêm o período escolhido.
        params = self.request.GET.copy()
        for name in [*self.selected, "formato"]:
            params.pop(name, None)
        query = f"?{params.urlencode()}" if params else ""
        return super().get_context_data(
            tabs=[
                (label, reverse(name) + query, name == self.request.resolver_match.view_name)
                for name, label in TABS
            ],
            period=self.period,
            presets=PRESETS,
            options=[
                (name, label, choices, self.selected[name]) for name, label, choices in self.options
            ],
            **self.build(),
            **kwargs,
        )


class SalesReportView(ReportView):
    page_title = "Vendas"
    slug = "vendas"
    description = "Quanto a loja vendeu ao longo do período."
    notes = [
        "Vendas canceladas e itens devolvidos não entram em nenhum relatório, nem no dia da venda."
    ]

    def build(self):
        total = services.totals(self.period)
        rows = services.timeline(self.period)
        return {
            "stats": [
                ("Faturamento", brl(total.revenue)),
                ("Vendas", number_format(total.sales, 0)),
                ("Ticket médio", brl(total.average_ticket)),
                ("Descontos dados", brl(total.discount)),
            ],
            "chart": charts.revenue_over_time(self.period, rows) if len(rows) > 1 else None,
            "breakdown": {
                "title": "Formas de pagamento",
                "rows": [
                    (method, brl(amount), percent(services.ratio(amount, total.revenue)))
                    for method, amount in services.by_payment_method(self.period)
                ],
            },
            "table": Table(
                columns=[
                    Column(services.bucket_name(self.period).capitalize(), "label"),
                    Column("Vendas", "sales", "integer"),
                    Column("Itens", "quantity", "integer"),
                    Column("Descontos", "discount", "money"),
                    Column("Faturamento", "revenue", "money"),
                    Column("Lucro bruto", "profit", "money"),
                    Column("Ticket médio", "average_ticket", "money"),
                ],
                rows=rows if total.sales else [],
                total=total,
            ),
        }


class MarginReportView(ReportView):
    page_title = "Margem e ROI"
    slug = "margem-roi"
    description = "O que dá mais lucro e quanto cada real investido em mercadoria rendeu."
    notes = [
        "Lucro bruto = faturamento menos o custo do que foi vendido. Não desconta aluguel, "
        "salários e outras despesas; para isso, veja o Resultado.",
        "Margem = lucro bruto ÷ faturamento.",
        "ROI = lucro bruto ÷ custo do que foi vendido. ROI de 60% quer dizer que cada R$ 1,00 "
        "de mercadoria vendida voltou com R$ 0,60 de lucro.",
    ]
    options = [
        ("agrupar", "Agrupar por", [("produto", "Produto"), ("categoria", "Categoria")]),
        (
            "ordem",
            "Ordenar por",
            [
                ("lucro", "Lucro bruto"),
                ("roi", "ROI"),
                ("faturamento", "Faturamento"),
                ("quantidade", "Quantidade"),
            ],
        ),
    ]
    ORDERS = {
        "lucro": lambda r: r.profit,
        "roi": lambda r: ZERO if r.roi is None else r.roi,
        "faturamento": lambda r: r.revenue,
        "quantidade": lambda r: r.quantity,
    }

    def build(self):
        by_product = self.selected["agrupar"] == "produto"
        group = services.by_product if by_product else services.by_category
        rows = sorted(group(self.period), key=self.ORDERS[self.selected["ordem"]], reverse=True)
        total = services.totals(self.period)
        name = "Produto" if by_product else "Categoria"
        product_url = link_to("catalog:product_detail")
        return {
            "stats": [
                ("Lucro bruto", brl(total.profit)),
                ("Custo do que foi vendido", brl(total.cost)),
                ("Margem", percent(total.margin)),
                ("ROI", percent(total.roi)),
            ],
            "chart": charts.profit_ranking(f"Lucro bruto por {name.lower()}", rows),
            "table": Table(
                columns=[
                    Column(name, "label"),
                    Column("Itens", "quantity", "integer"),
                    Column("Faturamento", "revenue", "money"),
                    Column("Custo", "cost", "money"),
                    Column("Lucro bruto", "profit", "money"),
                    Column("Margem", "margin", "percent"),
                    Column("ROI", "roi", "percent"),
                ],
                rows=rows,
                total=total,
                link=(lambda row: product_url(row.key)) if by_product else None,
            ),
        }


class StockReportView(ReportView):
    page_title = "Giro de estoque"
    slug = "giro-estoque"
    description = "Quais produtos vendem rápido e onde há dinheiro parado."
    notes = [
        "Estoque médio = saldo médio ao longo do período, pelo custo atual do produto.",
        "Giro = quantas vezes o estoque médio foi vendido no período.",
        "Retorno sobre o estoque = lucro bruto ÷ valor do estoque médio. Mostra quanto rendeu "
        "o dinheiro que ficou parado na prateleira.",
        "Dura = dias até o saldo atual acabar, se as vendas seguirem no ritmo do período.",
    ]
    options = [
        (
            "ordem",
            "Ordenar por",
            [
                ("valor", "Valor em estoque"),
                ("parados", "Sem venda primeiro"),
                ("giro", "Maior giro"),
                ("retorno", "Maior retorno"),
            ],
        )
    ]
    ORDERS = {
        "valor": lambda r: r.product.stock_value,
        "parados": lambda r: (r.is_stale, r.product.stock_value),
        "giro": lambda r: r.turnover or ZERO,
        "retorno": lambda r: r.stock_return or ZERO,
    }

    def build(self):
        report = services.stock_report(self.period)
        rows = sorted(report.rows, key=self.ORDERS[self.selected["ordem"]], reverse=True)
        return {
            "stats": [
                ("Valor em estoque hoje", brl(report.stock_value)),
                ("Giro no período", times(report.turnover)),
                ("Retorno sobre o estoque", percent(report.stock_return)),
                ("Parado, sem venda no período", brl(report.stale_value)),
            ],
            "table": Table(
                columns=[
                    Column("Produto", "product"),
                    Column("Saldo", "product.stock", "integer"),
                    Column("Valor em estoque", "product.stock_value", "money"),
                    Column("Vendidos", "sold", "integer"),
                    Column("Estoque médio", "average_value", "money"),
                    Column("Giro", "turnover", "decimal"),
                    Column("Retorno", "stock_return", "percent"),
                    Column("Dura (dias)", "days_left", "integer"),
                ],
                rows=rows,
                link=lambda row: row.product.get_absolute_url(),
                empty="Nenhum produto com estoque ou venda neste período.",
            ),
        }


class IncomeReportView(ReportView):
    page_title = "Resultado"
    slug = "resultado"
    description = "O que sobrou depois do custo das mercadorias e das despesas da loja."
    notes = [
        "As despesas entram pelo vencimento, pagas ou não. Por isso o valor é diferente do "
        "Fluxo de caixa, que mostra só o dinheiro que já entrou ou saiu.",
        "Comprar mercadoria não é despesa aqui: o custo só aparece quando o produto é vendido.",
        "Aporte de capital não é receita e fica de fora.",
        "As taxas de cartão entram na data da venda, mesmo que as parcelas ainda não tenham caído.",
        "Perdas e ajustes são saídas manuais e diferenças de inventário, pelo custo.",
    ]

    def build(self):
        result = services.income_statement(self.period)
        sales = result.sales

        def line(label, amount, strong=False):
            return Line(label, amount, services.ratio(amount, sales.revenue), strong)

        lines = [
            line("Vendas pelo preço de tabela", sales.gross),
            line("Descontos", -sales.discount),
            line("Faturamento", sales.revenue, True),
            line("Custo do que foi vendido", -sales.cost),
            line("Lucro bruto", sales.profit, True),
        ]
        if result.losses:
            lines.append(line("Perdas e ajustes de estoque", -result.losses))
        if result.card_fees:
            lines.append(line("Taxas de cartão", -result.card_fees))
        if result.other_income:
            lines.append(line("Outras receitas", result.other_income))
        lines += [line(label, -amount) for label, amount in result.expenses]
        lines.append(line("Resultado do período", result.net, True))
        has_data = sales.sales or result.total_expenses or result.losses or result.other_income
        return {
            "stats": [
                ("Faturamento", brl(sales.revenue)),
                ("Lucro bruto", brl(sales.profit)),
                ("Despesas", brl(result.total_expenses)),
                ("Resultado", brl(result.net)),
            ],
            "table": Table(
                columns=[
                    Column("Conta", "label"),
                    Column("Valor", "amount", "money"),
                    Column("Sobre o faturamento", "share", "percent"),
                ],
                rows=lines if has_data else [],
                strong=lambda row: row.strong,
                empty="Nenhuma venda ou despesa neste período.",
            ),
        }


class SellersReportView(ReportView):
    page_title = "Vendedores"
    slug = "vendedores"
    description = "Desempenho de cada pessoa que vendeu no período."
    notes = [
        "Metas e comissões ficam em Equipe, na tela Comissões.",
        "Desconto médio = descontos dados ÷ vendas pelo preço de tabela.",
    ]

    def build(self):
        total = services.totals(self.period)
        rows = services.by_seller(self.period)
        return {
            "stats": [
                ("Faturamento", brl(total.revenue)),
                ("Vendas", number_format(total.sales, 0)),
                ("Ticket médio", brl(total.average_ticket)),
                ("Desconto médio", percent(total.discount_rate)),
            ],
            "chart": (
                charts.revenue_ranking("Faturamento por vendedor", "Do maior para o menor", rows)
                if len(rows) > 1
                else None
            ),
            "table": Table(
                columns=[
                    Column("Vendedor", "label"),
                    Column("Vendas", "sales", "integer"),
                    Column("Itens", "quantity", "integer"),
                    Column("Faturamento", "revenue", "money"),
                    Column("Participação", lambda r: services.ratio(r.revenue, total.revenue), "percent"),
                    Column("Ticket médio", "average_ticket", "money"),
                    Column("Desconto médio", "discount_rate", "percent"),
                    Column("Lucro bruto", "profit", "money"),
                    Column("Margem", "margin", "percent"),
                ],
                rows=rows,
                total=total,
            ),
        }
