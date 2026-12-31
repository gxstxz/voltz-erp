"""Páginas genéricas de cadastro: listagem, criação, edição e inativação.

Todas exigem uma capacidade (ver accounts.permissions) e registram auditoria.
"""

from django.contrib import messages
from django.db import IntegrityError, transaction
from django.http import HttpResponseRedirect
from django.utils.cache import patch_vary_headers
from django.views.generic import CreateView, ListView, UpdateView, View
from django.views.generic.detail import SingleObjectMixin

from accounts.mixins import CapabilityRequiredMixin

from . import audit
from .models import AuditLog
from .search import filter_by_words


class ListPage(CapabilityRequiredMixin, ListView):
    """Listagem com busca, filtros e paginação.

    Requisições do HTMX recebem só a tabela; as demais, a página inteira.
    """

    template_name = "core/list.html"
    table_template = None
    paginate_by = 15
    manage_capability = None
    page_title = ""
    page_subtitle = ""
    create_label = ""
    create_url = None
    search_placeholder = "Buscar"
    search_field = "search_text"
    status_filter = True  # False para modelos sem o campo is_active

    STATUS_CHOICES = [("ativos", "Ativos"), ("inativos", "Inativos"), ("todos", "Todos")]

    def get_choice_filters(self):
        """Lista de (parâmetro, rótulo, opções, filtro).

        O filtro é o nome de um campo ou uma função (queryset, valor) -> queryset.
        """
        return []

    def apply_search(self, queryset, term):
        return filter_by_words(queryset, term, self.search_field)

    def get_stats(self):
        """Valores em destaque sobre a lista: (rótulo, valor em reais, filtro do link)."""
        return []

    def get_queryset(self):
        queryset = super().get_queryset()
        self.search_term = self.request.GET.get("q", "").strip()
        if self.search_term:
            queryset = self.apply_search(queryset, self.search_term)

        self.filters = []
        for param, label, options, field in self.get_choice_filters():
            options = [(str(value), text) for value, text in options]
            selected = self.request.GET.get(param, "")
            if selected in dict(options):
                if callable(field):
                    queryset = field(queryset, selected)
                else:
                    queryset = queryset.filter(**{field: selected})
            else:
                selected = ""
            self.filters.append(
                {
                    "name": param,
                    "label": label,
                    "options": [("", "Todos"), *options],
                    "selected": selected,
                }
            )

        return self.apply_status(queryset) if self.status_filter else queryset

    def apply_status(self, queryset):
        status = self.request.GET.get("situacao", "ativos")
        if status not in dict(self.STATUS_CHOICES):
            status = "ativos"
        if status != "todos":
            queryset = queryset.filter(is_active=status == "ativos")
        self.filters.append(
            {
                "name": "situacao",
                "label": "Situação",
                "options": self.STATUS_CHOICES,
                "selected": status,
            }
        )
        return queryset

    def paginate_queryset(self, queryset, page_size):
        # get_page tolera páginas inexistentes, comuns quando um filtro muda.
        paginator = self.get_paginator(queryset, page_size)
        page = paginator.get_page(self.request.GET.get("page"))
        return paginator, page, page.object_list, page.has_other_pages()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        page = context["page_obj"]
        context.update(
            search_term=self.search_term,
            filters=self.filters,
            stats=[] if self.is_partial else self.get_stats(),
            table_template=self.table_template,
            can_manage=bool(
                self.manage_capability and self.request.user.can(self.manage_capability)
            ),
            page_range=page.paginator.get_elided_page_range(page.number, on_each_side=1),
            ellipsis=page.paginator.ELLIPSIS,
        )
        return context

    @property
    def is_partial(self):
        headers = self.request.headers
        return "HX-Request" in headers and "HX-History-Restore-Request" not in headers

    def get_template_names(self):
        return ["core/_results.html"] if self.is_partial else [self.template_name]

    def render_to_response(self, context, **response_kwargs):
        response = super().render_to_response(context, **response_kwargs)
        patch_vary_headers(response, ["HX-Request"])
        return response


class FormPageMixin(CapabilityRequiredMixin):
    template_name = "core/form.html"
    page_title = ""
    audit_action = None
    success_message = ""

    def form_valid(self, form):
        try:
            self.save(form)
        except IntegrityError:
            # Outra pessoa gravou o mesmo valor único entre a validação e o salvamento.
            # Validar de novo mostra a mensagem do campo repetido.
            is_update = self.audit_action == AuditLog.Action.UPDATE
            self.object = self.get_object() if is_update else None
            form = self.get_form()
            if form.is_valid():
                raise
            return self.form_invalid(form)
        messages.success(self.request, self.success_message.format(self.object))
        return HttpResponseRedirect(self.get_success_url())

    @transaction.atomic
    def save(self, form):
        changes = {}
        if self.audit_action == AuditLog.Action.UPDATE:
            changes = audit.form_changes(form)
        self.object = form.save()
        if changes or self.audit_action == AuditLog.Action.CREATE:
            audit.record(self.request.user, self.audit_action, self.object, changes)

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            page_title=self.page_title, cancel_url=self.get_cancel_url(), **kwargs
        )

    def get_cancel_url(self):
        return self.success_url


class CreatePage(FormPageMixin, CreateView):
    audit_action = AuditLog.Action.CREATE
    success_message = "Cadastro criado: {}."


class UpdatePage(FormPageMixin, UpdateView):
    audit_action = AuditLog.Action.UPDATE
    success_message = "Cadastro atualizado: {}."

    def get_object(self, queryset=None):
        obj = super().get_object(queryset)
        self.page_title = self.page_title or f"Editar {obj}"
        return obj


class ToggleActiveView(CapabilityRequiredMixin, SingleObjectMixin, View):
    """Ativa ou inativa um cadastro. Aceita somente POST."""

    http_method_names = ["post"]
    success_url = None

    def get_blocker(self, obj):
        """Motivo que impede a inativação, ou None."""
        return None

    def post(self, request, *args, **kwargs):
        with transaction.atomic():
            obj = self.get_object(self.get_queryset().select_for_update())
            blocker = self.get_blocker(obj) if obj.is_active else None
            if blocker is None:
                obj.is_active = not obj.is_active
                obj.save(update_fields=["is_active"])
                action = AuditLog.Action.ACTIVATE if obj.is_active else AuditLog.Action.DEACTIVATE
                audit.record(request.user, action, obj)
        if blocker:
            messages.error(request, blocker)
        else:
            state = "reativado" if obj.is_active else "inativado"
            messages.success(request, f"Cadastro {state}: {obj}.")
        return HttpResponseRedirect(self.success_url)
