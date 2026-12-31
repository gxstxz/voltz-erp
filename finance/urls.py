from django.urls import path

from . import views
from .models import Entry

app_name = "finance"

urlpatterns = [
    path("pagar/", views.PayableListView.as_view(), name="payable_list"),
    path(
        "pagar/nova/",
        views.EntryFormView.as_view(kind=Entry.Kind.PAYABLE),
        name="payable_create",
    ),
    path("receber/", views.ReceivableListView.as_view(), name="receivable_list"),
    path(
        "receber/nova/",
        views.EntryFormView.as_view(kind=Entry.Kind.RECEIVABLE),
        name="receivable_create",
    ),
    path("contas/<int:pk>/", views.EntryDetailView.as_view(), name="entry_detail"),
    path("contas/<int:pk>/editar/", views.EntryFormView.as_view(), name="entry_update"),
    path("contas/<int:pk>/quitar/", views.EntrySettleView.as_view(), name="entry_settle"),
    path("contas/<int:pk>/reabrir/", views.EntryReopenView.as_view(), name="entry_reopen"),
    path("contas/<int:pk>/cancelar/", views.EntryCancelView.as_view(), name="entry_cancel"),
    path("fluxo/", views.CashFlowView.as_view(), name="cashflow"),
]
