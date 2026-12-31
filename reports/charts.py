"""Dados dos gráficos, desenhados no navegador por static/js/charts.js."""

from django.utils.formats import number_format

from core.templatetags.ui import brl, percent

from . import services

TOP = 10


def _chart(kind, title, subtitle, results, value, unit, details, column):
    points = [(result.label, value(result)) for result in results]
    return {
        "title": title,
        "subtitle": subtitle,
        "is_empty": not any(amount for _, amount in points),
        "column": column,
        "rows": [
            (label, brl(amount) if unit == "money" else number_format(amount, 0))
            for label, amount in points
        ],
        "data": {
            "kind": kind,
            "unit": unit,
            "labels": [label for label, _ in points],
            "values": [float(amount) for _, amount in points],
            "details": [details(result) for result in results],
        },
    }


def _money_details(result):
    return [f"Lucro bruto: {brl(result.profit)}", f"Vendas: {number_format(result.sales, 0)}"]


def revenue_over_time(period, results):
    return _chart(
        "column",
        "Faturamento no período",
        f"Por {services.bucket_name(period)}",
        results,
        lambda r: r.revenue,
        "money",
        _money_details,
        "Faturamento",
    )


def revenue_ranking(title, subtitle, results):
    return _chart(
        "bar",
        title,
        f"{subtitle}, {TOP} maiores" if len(results) > TOP else subtitle,
        results[:TOP],
        lambda r: r.revenue,
        "money",
        lambda r: [f"Lucro bruto: {brl(r.profit)}", f"ROI: {percent(r.roi)}"],
        "Faturamento",
    )


def profit_ranking(title, results):
    best = sorted((r for r in results if r.profit > 0), key=lambda r: -r.profit)
    return _chart(
        "bar",
        title,
        f"Os {TOP} maiores" if len(best) > TOP else "Do maior para o menor",
        best[:TOP],
        lambda r: r.profit,
        "money",
        lambda r: [f"Faturamento: {brl(r.revenue)}", f"ROI: {percent(r.roi)}"],
        "Lucro bruto",
    )


def best_sellers(results):
    best = sorted(results, key=lambda r: (-r.quantity, r.label))[:TOP]
    return _chart(
        "bar",
        "Mais vendidos",
        "Unidades por produto",
        best,
        lambda r: r.quantity,
        "integer",
        lambda r: [f"Faturamento: {brl(r.revenue)}"],
        "Unidades",
    )
