from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.db.models import Q
from django.urls import reverse_lazy

from core import audit
from core.crud import CreatePage, ListPage, ToggleActiveView, UpdatePage
from core.models import AuditLog

from .forms import LoginForm, UserCreateForm, UserUpdateForm
from .models import User
from .permissions import Role
from .security import client_ip, remember_device


class LoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        response = super().form_valid(form)
        user = form.get_user()
        audit.record(user, AuditLog.Action.LOGIN, user, ip=client_ip(self.request))
        remember_device(response, user)
        return response


class LogoutView(auth_views.LogoutView):
    def post(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            user = request.user
            audit.record(user, AuditLog.Action.LOGOUT, user, ip=client_ip(request))
        return super().post(request, *args, **kwargs)


class PasswordChangeView(auth_views.PasswordChangeView):
    template_name = "accounts/password_change.html"
    success_url = reverse_lazy("core:dashboard")

    def form_valid(self, form):
        messages.success(self.request, "Senha alterada.")
        return super().form_valid(form)


class UserListView(ListPage):
    model = User
    capability = "users.manage"
    manage_capability = "users.manage"
    page_title = "Usuários"
    page_subtitle = "Quem acessa o sistema e com qual perfil"
    create_label = "Novo usuário"
    create_url = reverse_lazy("accounts:user_create")
    search_placeholder = "Nome, usuário ou e-mail"
    table_template = "accounts/_user_table.html"

    def apply_search(self, queryset, term):
        return queryset.filter(
            Q(first_name__icontains=term)
            | Q(last_name__icontains=term)
            | Q(username__icontains=term)
            | Q(email__icontains=term)
        )

    def get_choice_filters(self):
        return [("role", "Perfil", Role.choices, "role")]


class UserCreateView(CreatePage):
    model = User
    form_class = UserCreateForm
    capability = "users.manage"
    page_title = "Novo usuário"
    success_url = reverse_lazy("accounts:user_list")


class UserUpdateView(UpdatePage):
    model = User
    form_class = UserUpdateForm
    capability = "users.manage"
    success_url = reverse_lazy("accounts:user_list")


class UserToggleView(ToggleActiveView):
    model = User
    capability = "users.manage"
    success_url = reverse_lazy("accounts:user_list")

    def get_blocker(self, obj):
        if obj == self.request.user:
            return "Você não pode inativar o próprio usuário."
        if obj.is_last_admin:
            return "Este é o único administrador ativo do sistema."
        return None
