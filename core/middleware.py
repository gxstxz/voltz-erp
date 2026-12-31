"""Proteções aplicadas a todas as páginas: cabeçalhos do navegador e limite de acessos."""

import time
from collections import Counter
from ipaddress import ip_address, ip_network
from threading import Lock

from django.conf import settings
from django.http import HttpResponse, HttpResponseBadRequest

from accounts.security import client_ip

# O navegador só executa arquivos do próprio sistema: um script que alguém
# conseguisse gravar em um cadastro não rodaria.
CONTENT_SECURITY_POLICY = {
    "default-src": "'self'",
    "img-src": "'self' data:",
    "object-src": "'none'",
    "base-uri": "'none'",
    "form-action": "'self'",
    "frame-ancestors": "'none'",
}
PERMISSIONS_POLICY = "camera=(), geolocation=(), microphone=(), payment=(), usb=()"


class SecurityHeadersMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault("Permissions-Policy", PERMISSIONS_POLICY)
        policy = dict(CONTENT_SECURITY_POLICY)
        if response.status_code >= 500:
            # A página de erro leva o próprio estilo, para não depender de mais nada.
            policy["style-src"] = "'unsafe-inline'"
        # As páginas de erro do modo de desenvolvimento têm scripts próprios.
        if not (settings.DEBUG and response.status_code >= 400):
            text = "; ".join(f"{name} {value}" for name, value in policy.items())
            response.setdefault("Content-Security-Policy", text)
        return response


class NullCharacterMiddleware:
    """Recusa o caractere nulo no endereço: o PostgreSQL não o aceita e a página falharia.

    Os formulários já fazem essa conferência nos próprios campos.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if "%00" in request.META.get("QUERY_STRING", "") or "\x00" in request.path:
            return HttpResponseBadRequest("Endereço inválido.", content_type="text/plain; charset=utf-8")
        return self.get_response(request)


class RequestLimitMiddleware:
    """Recusa o excesso de acessos de um endereço antes de tocar no banco.

    A contagem fica na memória deste processo e recomeça a cada minuto. Um ataque
    que esgote a própria conexão de internet só pode ser contido antes do servidor.
    """

    def __init__(self, get_response):
        self.get_response = get_response
        self.lock = Lock()
        self.minute = None
        self.counts = Counter()

    def __call__(self, request):
        limit = settings.REQUESTS_PER_MINUTE
        if limit and self.count(client_ip(request)) > limit:
            return HttpResponse(
                "Muitos acessos em pouco tempo. Aguarde um minuto e tente de novo.",
                status=429,
                content_type="text/plain; charset=utf-8",
                headers={"Retry-After": "60"},
            )
        return self.get_response(request)

    def count(self, ip):
        minute = int(time.monotonic() // 60)
        with self.lock:
            if minute != self.minute:
                self.minute = minute
                self.counts.clear()
            source = self.source(ip)
            self.counts[source] += 1
            return self.counts[source]

    @staticmethod
    def source(ip):
        # Em IPv6, uma única conexão residencial dispõe de uma rede /64 inteira.
        if ip and ip_address(ip).version == 6:
            return str(ip_network(f"{ip}/64", strict=False))
        return ip
