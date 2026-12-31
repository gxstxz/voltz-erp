from django.contrib.auth.models import AbstractUser
from django.contrib.auth.models import UserManager as BaseUserManager
from django.db import models
from django.db.models import Q
from django.utils import timezone

from .permissions import CAPABILITIES, Role, role_can


class UserManager(BaseUserManager):
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault("role", Role.ADMIN)
        return super().create_superuser(username, email, password, **extra_fields)

    def active_admins(self):
        return self.filter(Q(role=Role.ADMIN) | Q(is_superuser=True), is_active=True)


class User(AbstractUser):
    role = models.CharField("perfil", max_length=20, choices=Role, default=Role.SELLER)

    objects = UserManager()

    class Meta:
        verbose_name = "usuário"
        verbose_name_plural = "usuários"
        ordering = ["first_name", "username"]

    def __str__(self):
        return self.get_full_name() or self.username

    def can(self, capability):
        if self.is_superuser:
            return capability in CAPABILITIES
        return role_can(self.role, capability)

    @property
    def is_last_admin(self):
        admins = type(self).objects.active_admins()
        return admins.filter(pk=self.pk).exists() and not admins.exclude(pk=self.pk).exists()

    @property
    def initials(self):
        parts = str(self).split()
        letters = parts[0][:1] + (parts[-1][:1] if len(parts) > 1 else "")
        return letters.upper()


class LoginAttempt(models.Model):
    """Tentativa de login recente que não terminou em sucesso. Ver accounts/security.py."""

    user_key = models.CharField("identificador do usuário", max_length=64)
    ip = models.GenericIPAddressField("endereço de rede", null=True)
    created_at = models.DateTimeField("data", default=timezone.now, db_index=True)

    class Meta:
        verbose_name = "tentativa de login"
        verbose_name_plural = "tentativas de login"
        indexes = [models.Index(fields=["ip", "user_key"]), models.Index(fields=["user_key"])]

    def __str__(self):
        return f"{self.ip} em {self.created_at:%d/%m/%Y %H:%M}"
