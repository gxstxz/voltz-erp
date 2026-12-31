from django.db.models import Q

from .text import normalize_search


def filter_by_words(queryset, term, field="search_text"):
    """Registros que contêm todas as palavras do termo, sem diferenciar acentos."""
    for word in normalize_search(term).split():
        # Documentos e telefones são guardados sem pontuação.
        bare = "".join(c for c in word if c.isalnum())
        match = Q(**{f"{field}__contains": word})
        if bare:
            match |= Q(**{f"{field}__contains": bare})
        queryset = queryset.filter(match)
    return queryset
