"""Configuração de produção para a loja descartável do ataque simulado. Nunca usar em outro lugar."""

from config.settings import *  # noqa: F403

# O ataque roda na mesma máquina, sem HTTPS.
SECURE_SSL_REDIRECT = SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = False

# Com a proteção contra formulários forjados, quase todo envio do ZAP pararia nela, sem testar
# o que vem depois. A proteção em si é conferida em todas as rotas por core/tests/test_attacks.py.
MIDDLEWARE.remove("django.middleware.csrf.CsrfViewMiddleware")  # noqa: F405
