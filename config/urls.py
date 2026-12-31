from django.conf import settings
from django.urls import include, path
from django.views.static import serve

urlpatterns = [
    path("", include("core.urls")),
    path("conta/", include("accounts.urls")),
    path("catalogo/", include("catalog.urls")),
    path("cadastros/", include("partners.urls")),
    path("estoque/", include("inventory.urls")),
    path("compras/", include("purchasing.urls")),
    path("financeiro/", include("finance.urls")),
    path("rh/", include("hr.urls")),
    path("relatorios/", include("reports.urls")),
    path("", include("sales.urls")),
    # Fotos dos produtos. Como as demais páginas, exigem login.
    path("media/<path:path>", serve, {"document_root": settings.MEDIA_ROOT}, name="media"),
]
