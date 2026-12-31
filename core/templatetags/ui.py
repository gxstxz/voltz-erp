from decimal import ROUND_HALF_UP, Decimal

from django import template
from django.utils.formats import number_format
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from core import text

register = template.Library()

ICONS = {
    "home": '<path d="M3 10.5 12 3l9 7.5V21h-6v-6H9v6H3z"/>',
    "box": '<path d="M12 3 4 7v10l8 4 8-4V7z"/><path d="m4 7 8 4 8-4M12 11v10"/>',
    "grid": '<path d="M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z"/>',
    "register": '<path d="M5 3h14v6H5zM3 9h18v12H3z"/><path d="M7 13h.01M12 13h.01M17 13h.01M7 17h.01M12 17h.01M17 17h.01" stroke-width="2.4"/>',
    "receipt": '<path d="M5 3h14v18l-3-2-2 2-2-2-2 2-2-2-3 2zM9 8h6M9 12h6"/>',
    "drawer": '<path d="M3 6h18v12H3z"/><circle cx="12" cy="12" r="2.6"/><path d="M6.500 12h.01M17.500 12h.01"/>',
    "out": '<path d="M12 4v13M6.500 9.500 12 4l5.500 5.500M4 20.500h16"/>',
    "in": '<path d="M12 4v13M6.500 11.500 12 17l5.500-5.500M4 20.500h16"/>',
    "chart": '<path d="M4 4v16h16M8 15l4-5 3 3 5-7"/>',
    "report": '<path d="M4 20.500h16M6 20V11M12 20V4M18 20v-6" /><path d="M6 11v9M12 4v16M18 14v6" stroke-width="3"/>',
    "history": '<path d="M4 12a8 8 0 1 0 2.500-5.800L4 8.500M4 4v4.500h4.500M12 7.500V12l3 2"/>',
    "close": '<path d="M6 6l12 12M18 6 6 18"/>',
    "print": '<path d="M7 9V3h10v6M7 17H4V9h16v8h-3M7 14h10v7H7z"/>',
    "layers": '<path d="m12 3 9 5-9 5-9-5zM3 12.5l9 5 9-5M3 17l9 5 9-5"/>',
    "swap": '<path d="M7 4v15M3.5 7.500 7 4l3.500 3.500M17 20V5M13.500 16.500 17 20l3.500-3.500"/>',
    "cart": '<path d="M2 4h3l2.500 11h10.500L21 7H6"/><circle cx="9" cy="19.500" r="1.500"/><circle cx="17" cy="19.500" r="1.500"/>',
    "trash": '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
    "tag": '<path d="M3 12V4a1 1 0 0 1 1-1h8l9 9-9 9z"/><path d="M7.5 7.5h.01"/>',
    "users": '<circle cx="9" cy="8" r="4"/><path d="M2 21a7 7 0 0 1 14 0M16 4.2a4 4 0 0 1 0 7.6M18.5 14.5A7 7 0 0 1 22 21"/>',
    "truck": '<path d="M2 6h12v11H2zM14 10h4l4 4v3h-8z"/><circle cx="7" cy="18" r="2"/><circle cx="17.5" cy="18" r="2"/>',
    "shield": '<path d="M12 3 4 6v6c0 5 3.5 8 8 9 4.5-1 8-4 8-9V6z"/><path d="m9 12 2 2 4-4"/>',
    "settings": '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    "badge": '<path d="M4 6h16v14H4zM9 6V3h6v3"/><circle cx="12" cy="12" r="2"/><path d="M8.500 17a3.500 3.500 0 0 1 7 0"/>',
    "percent": '<path d="M19 5 5 19"/><circle cx="7" cy="7" r="2.500"/><circle cx="17" cy="17" r="2.500"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "menu": '<path d="M4 6h16M4 12h16M4 18h16"/>',
    "theme": '<circle cx="12" cy="12" r="9"/><path d="M12 3v18a9 9 0 0 0 0-18z" fill="currentColor"/>',
    "logout": '<path d="M10 4H4v16h6M15 8l4 4-4 4M19 12H9"/>',
    "key": '<circle cx="8" cy="15" r="4"/><path d="m11 12 9-9M16 7l3 3"/>',
    "bolt": '<path d="M13 2 5 13.5h6L10 22l9-12.5h-6.500z" fill="currentColor" stroke="none"/>',
}


@register.simple_tag
def icon(name):
    # Conteúdo constante deste arquivo; nunca recebe dados do usuário.
    return format_html(
        '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" '
        'aria-hidden="true">{}</svg>',
        mark_safe(ICONS[name]),  # nosec B308 B703
    )


@register.filter
def brl(value):
    if value is None or value == "":
        return "–"
    amount = Decimal(value).quantize(Decimal("0.01"), ROUND_HALF_UP)
    sign = "-" if amount < 0 else ""
    return f"{sign}R$ {number_format(abs(amount), 2, force_grouping=True)}"


def rounded(value, places):
    """Número arredondado. O number_format do Django corta as casas que sobram."""
    amount = Decimal(value).quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP)
    return number_format(amount, places)


@register.filter
def percent(value):
    return "–" if value is None else f"{rounded(value, 1)}%"


@register.filter
def document(value):
    return text.format_document(value)


@register.filter
def phone(value):
    return text.format_phone(value)


@register.filter
def zip_code(value):
    return text.format_zip_code(value)
