"""Período analisado nos indicadores e relatórios."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.utils import timezone

DEFAULT = "30"
CUSTOM = "personalizado"
PRESETS = [
    ("hoje", "Hoje"),
    ("7", "Últimos 7 dias"),
    ("30", "Últimos 30 dias"),
    ("90", "Últimos 90 dias"),
    ("mes", "Este mês"),
    ("mes-passado", "Mês passado"),
    ("ano", "Este ano"),
    ("365", "Últimos 12 meses"),
    (CUSTOM, "Personalizado"),
]
OLDEST = date(2000, 1, 1)


def _midnight(day):
    return datetime.combine(day, time.min, tzinfo=timezone.get_current_timezone())


@dataclass(frozen=True)
class Period:
    """Do dia `start` ao dia `end`, inclusive, no fuso da loja."""

    start: date
    end: date
    key: str = CUSTOM

    @property
    def days(self):
        return (self.end - self.start).days + 1

    @property
    def starts_at(self):
        return _midnight(self.start)

    @property
    def ends_at(self):
        """Primeiro instante depois do período."""
        return _midnight(self.end + timedelta(days=1))

    @property
    def previous(self):
        """Período de mesma duração imediatamente anterior, para comparação."""
        return Period(self.start - timedelta(days=self.days), self.start - timedelta(days=1))

    @property
    def previous_label(self):
        return "o dia anterior" if self.days == 1 else f"os {self.days} dias anteriores"

    @property
    def label(self):
        if self.days == 1:
            return f"{self.start:%d/%m/%Y}"
        return f"{self.start:%d/%m/%Y} a {self.end:%d/%m/%Y}"


def _parse_day(text):
    try:
        return date.fromisoformat(text or "")
    except ValueError:
        return None


def read_period(params, today=None):
    """Período pedido na URL. Valores inválidos caem no padrão de 30 dias."""
    today = today or timezone.localdate()
    key = params.get("periodo", DEFAULT)
    if key == CUSTOM:
        start, end = _parse_day(params.get("de")), _parse_day(params.get("ate"))
        if start and end:
            # Datas trocadas são reordenadas; o futuro ainda não tem dados.
            start, end = sorted(min(max(day, OLDEST), today) for day in (start, end))
            return Period(start, end)
    first_of_month = today.replace(day=1)
    if key == "hoje":
        return Period(today, today, key)
    if key == "mes":
        return Period(first_of_month, today, key)
    if key == "mes-passado":
        last = first_of_month - timedelta(days=1)
        return Period(last.replace(day=1), last, key)
    if key == "ano":
        return Period(today.replace(month=1, day=1), today, key)
    if key not in {"7", "30", "90", "365"}:
        key = DEFAULT
    return Period(today - timedelta(days=int(key) - 1), today, key)
