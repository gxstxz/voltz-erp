from urllib.parse import urlsplit

from django.contrib.auth.middleware import LoginRequiredMiddleware as BaseMiddleware
from django.contrib.auth.views import redirect_to_login
from django.http import HttpResponse


class LoginRequiredMiddleware(BaseMiddleware):
    """Com a sessão expirada, leva a página inteira ao login também nas buscas do HTMX.

    Sem isso, o HTMX seguiria o redirecionamento e poria o login dentro da listagem.
    """

    def handle_no_permission(self, request, view_func):
        if "HX-Request" not in request.headers:
            return super().handle_no_permission(request, view_func)
        page = urlsplit(request.headers.get("HX-Current-URL", ""))
        path = page.path + (f"?{page.query}" if page.query else "")
        return HttpResponse(headers={"HX-Redirect": redirect_to_login(path or "/").url})
