"""Normalização, validação e formatação de textos e documentos brasileiros."""

import re
import unicodedata

from django.core.exceptions import ValidationError

UF_CHOICES = [
    (uf, uf)
    for uf in (
        "AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO"
    ).split()
]


def normalize_search(value):
    """Minúsculas e sem acentos, para 'câmera' e 'CAMERA' se encontrarem."""
    decomposed = unicodedata.normalize("NFKD", str(value))
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower().strip()


def only_digits(value):
    return re.sub(r"[^0-9]", "", value or "")


def only_alnum(value):
    return re.sub(r"[^0-9A-Z]", "", (value or "").upper())


def _check_digit(body, weights):
    # ord(c) - 48 vale para dígitos e também para as letras do CNPJ alfanumérico.
    remainder = sum((ord(c) - 48) * w for c, w in zip(body, weights, strict=True)) % 11
    return "0" if remainder < 2 else str(11 - remainder)


def cpf_check_digits(body):
    first = _check_digit(body, range(10, 1, -1))
    return first + _check_digit(body + first, range(11, 1, -1))


def cnpj_check_digits(body):
    weights = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    first = _check_digit(body, weights)
    return first + _check_digit(body + first, [6, *weights])


def validate_cpf(value):
    if (
        not re.fullmatch(r"[0-9]{11}", value)
        or len(set(value)) == 1
        or cpf_check_digits(value[:9]) != value[9:]
    ):
        raise ValidationError("CPF inválido.", code="invalid_cpf")


def validate_cnpj(value):
    """Aceita o CNPJ numérico e o alfanumérico (em vigor desde julho de 2026)."""
    if (
        not re.fullmatch(r"[0-9A-Z]{12}[0-9]{2}", value)
        or len(set(value)) == 1
        or cnpj_check_digits(value[:12]) != value[12:]
    ):
        raise ValidationError("CNPJ inválido.", code="invalid_cnpj")


def validate_phone(value):
    if not re.fullmatch(r"[1-9][0-9]{9,10}", value):
        raise ValidationError("Informe o telefone com DDD.", code="invalid_phone")


def validate_zip_code(value):
    if not re.fullmatch(r"[0-9]{8}", value):
        raise ValidationError("O CEP deve ter 8 dígitos.", code="invalid_zip")


def gtin_check_digit(body):
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return str(-total % 10)


def validate_gtin(value):
    if (
        not re.fullmatch(r"[0-9]+", value)
        or len(value) not in {8, 12, 13, 14}
        or gtin_check_digit(value[:-1]) != value[-1]
    ):
        raise ValidationError(
            "Código de barras inválido. Confira os números digitados.", code="invalid_gtin"
        )


def format_document(value):
    value = value or ""
    if len(value) == 11:
        return f"{value[:3]}.{value[3:6]}.{value[6:9]}-{value[9:]}"
    if len(value) == 14:
        return f"{value[:2]}.{value[2:5]}.{value[5:8]}/{value[8:12]}-{value[12:]}"
    return value


def format_phone(value):
    value = value or ""
    if len(value) in {10, 11}:
        return f"({value[:2]}) {value[2:-4]}-{value[-4:]}"
    return value


def format_zip_code(value):
    value = value or ""
    return f"{value[:5]}-{value[5:]}" if len(value) == 8 else value
