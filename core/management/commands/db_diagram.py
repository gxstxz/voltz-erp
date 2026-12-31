"""Gera docs/banco-de-dados.md a partir dos modelos, para o diagrama nunca ficar desatualizado."""

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import models

PATH = settings.BASE_DIR / "docs" / "banco-de-dados.md"
HIDDEN_FIELDS = {"search_text"}

INTRO = """\
# Banco de dados

> Gerado por `python manage.py db_diagram` a partir dos modelos. Não edite à mão: um teste
> confere se este arquivo corresponde ao código.

Como ler: `||` é exatamente um, `|o` é zero ou um e `o{` é zero ou muitos.

`StockMovement` e `Entry` também apontam para a operação que os gerou (venda, compra, recebimento
ou fechamento de comissão) por uma relação genérica, `source_type` e `source_id`, que não aparece
como linha nos diagramas.

## Visão geral

As ligações com `User`, que indicam o responsável por cada operação, ficam só nos diagramas por área.
"""


def project_models():
    for config in apps.get_app_configs():
        if not config.name.startswith("django."):
            found = sorted(config.get_models(), key=lambda model: model.__name__)
            if found:
                yield config, found


def label(field):
    """Nome do campo em português; sem nome próprio, uma relação usa o do cadastro ligado."""
    if field.verbose_name != field.name.replace("_", " "):
        return field.verbose_name
    return field.related_model._meta.verbose_name if field.is_relation else ""


def relations(model):
    for field in model._meta.local_fields:
        if field.is_relation and not field.related_model.__module__.startswith("django."):
            one = "|o" if field.null else "||"
            many = "o|" if field.one_to_one else "o{"
            yield (
                field.related_model,
                f'    {field.related_model.__name__} {one}--{many} {model.__name__} : "{label(field)}"',
            )


def entity(model):
    yield f"    {model.__name__} {{"
    for field in model._meta.local_fields:
        if field.name in HIDDEN_FIELDS:
            continue
        kind = field.get_internal_type().removesuffix("Field").lower()
        if field.is_relation:
            kind = "bigint"
        elif isinstance(field, models.AutoField):
            kind = "bigint"
        keys = []
        if field.primary_key:
            keys.append("PK")
        if field.is_relation:
            keys.append("FK")
        if field.unique and not field.primary_key:
            keys.append("UK")
        key = f" {', '.join(keys)}" if keys else ""
        comment = f' "{label(field)}"' if label(field) else ""
        yield f"        {kind} {field.column}{key}{comment}"
    yield "    }"


def diagram(lines):
    return "\n".join(["```mermaid", "erDiagram", *lines, "```", ""])


def render():
    areas = list(project_models())
    overview = [
        line
        for _, found in areas
        for model in found
        for target, line in relations(model)
        if target.__name__ != "User"
    ]
    parts = [INTRO, diagram(overview)]
    for config, found in areas:
        lines = [line for model in found for _, line in relations(model)]
        lines += [line for model in found for line in entity(model)]
        parts += [f"## {config.verbose_name} (`{config.label}`)\n", diagram(lines)]
    return "\n".join(parts)


class Command(BaseCommand):
    help = "Atualiza o diagrama do banco em docs/banco-de-dados.md."

    def handle(self, *args, **options):
        PATH.write_text(render(), encoding="utf-8", newline="\n")
        self.stdout.write(self.style.SUCCESS(f"Diagrama atualizado: {PATH}"))
