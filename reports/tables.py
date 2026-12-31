"""Tabela de relatório: a mesma definição gera a tela e o arquivo CSV."""

import csv
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from operator import attrgetter

from django.http import HttpResponse
from django.utils.formats import number_format

from core.money import CENT
from core.templatetags.ui import brl, percent, rounded

MAX_ROWS = 100  # na tela; o CSV traz todas as linhas

_FORMATTERS = {
    "text": str,
    "money": brl,
    "percent": percent,
    "integer": lambda value: number_format(value, 0),
    "decimal": lambda value: rounded(value, 2),
}


@dataclass(frozen=True)
class Column:
    label: str
    source: object  # nome do atributo ou função que recebe a linha
    kind: str = "text"

    def value(self, row):
        getter = self.source if callable(self.source) else attrgetter(self.source)
        return getter(row)

    def display(self, row):
        value = self.value(row)
        return "–" if value is None else _FORMATTERS[self.kind](value)

    @property
    def is_number(self):
        return self.kind != "text"


@dataclass
class Table:
    columns: list
    rows: list
    total: object = None
    link: object = None  # função que devolve a URL da linha
    strong: object = None  # função que diz se a linha é um subtotal
    empty: str = "Nenhuma venda neste período."
    _cells: list = field(default=None, repr=False)

    def _cells_of(self, row):
        return [
            {"text": column.display(row), "is_number": column.is_number} for column in self.columns
        ]

    def visible_rows(self):
        return [
            {
                "cells": self._cells_of(row),
                "url": self.link(row) if self.link else None,
                "strong": bool(self.strong and self.strong(row)),
            }
            for row in self.rows[:MAX_ROWS]
        ]

    def total_cells(self):
        return self._cells_of(self.total) if self.total and self.rows else None

    @property
    def hidden_count(self):
        return max(len(self.rows) - MAX_ROWS, 0)


def _csv_value(value):
    """Valor no formato que o Excel em português entende."""
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return str(value.quantize(CENT, ROUND_HALF_UP)).replace(".", ",")
    text = str(value)
    # Um nome como "=SOMA(...)" seria executado como fórmula pela planilha.
    if not isinstance(value, int) and text.startswith(("=", "+", "-", "@", "\t", "\r")):
        return f"'{text}"
    return text


def csv_response(table, filename):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.write("\ufeff")  # sem esta marca, o Excel erra os acentos
    writer = csv.writer(response, delimiter=";")
    writer.writerow(
        f"{column.label} (%)" if column.kind == "percent" else column.label
        for column in table.columns
    )
    for row in table.rows:
        writer.writerow(_csv_value(column.value(row)) for column in table.columns)
    return response
