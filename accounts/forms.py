from django import forms
from django.contrib.auth.forms import AuthenticationForm, BaseUserCreationForm
from django.contrib.auth.password_validation import validate_password

from core.forms import SectionedFormMixin

from . import security
from .models import User
from .permissions import Role


class LoginForm(AuthenticationForm):
    def clean(self):
        username = self.cleaned_data.get("username")
        if not username or not self.cleaned_data.get("password"):
            return self.cleaned_data
        attempt = security.start_attempt(self.request, username)
        if attempt is None:
            raise forms.ValidationError(
                "Muitas tentativas erradas. Aguarde 15 minutos ou fale com um administrador.",
                code="blocked",
            )
        try:
            cleaned_data = super().clean()
        except forms.ValidationError:
            security.attempt_failed(attempt, username)
            raise
        security.attempt_succeeded(attempt)
        return cleaned_data


class UserCreateForm(SectionedFormMixin, BaseUserCreationForm):
    fieldsets = [
        ("Identificação", ["first_name", "last_name", "email"]),
        ("Acesso", ["username", "role", "password1", "password2"]),
    ]

    class Meta:
        model = User
        fields = ["first_name", "last_name", "email", "username", "role"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["first_name"].required = True


class UserUpdateForm(SectionedFormMixin, forms.ModelForm):
    new_password = forms.CharField(
        label="Nova senha",
        required=False,
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text="Preencha apenas para redefinir a senha deste usuário.",
    )

    fieldsets = [
        ("Identificação", ["first_name", "last_name", "email"]),
        ("Acesso", ["username", "role", "new_password"]),
    ]

    class Meta:
        model = User
        fields = ["first_name", "last_name", "email", "username", "role"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["first_name"].required = True
        # Calculado antes de a validação copiar o novo perfil para a instância.
        self._is_last_admin = self.instance.is_last_admin

    def clean_role(self):
        role = self.cleaned_data["role"]
        if self._is_last_admin and role != Role.ADMIN:
            raise forms.ValidationError("Este é o único administrador ativo do sistema.")
        return role

    def clean_new_password(self):
        password = self.cleaned_data["new_password"]
        if password:
            validate_password(password, self.instance)
        return password

    def save(self, commit=True):
        if self.cleaned_data["new_password"]:
            self.instance.set_password(self.cleaned_data["new_password"])
            security.release(self.instance)
        return super().save(commit)
