from decimal import ROUND_HALF_UP, Decimal

ZERO = Decimal("0")
CENT = Decimal("0.01")


def to_cents(value):
    """Arredonda para centavos; None vira zero.

    Obrigatório nas somas feitas pelo banco: o SQLite guarda decimais como ponto
    flutuante e uma soma longa pode voltar como 1234.56000000001.
    """
    return ZERO if value is None else Decimal(value).quantize(CENT, ROUND_HALF_UP)
