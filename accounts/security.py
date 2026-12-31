"""Proteção do login: limite de tentativas e registro de acessos na auditoria."""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from core import audit
from core.models import AuditLog

from .models import LoginAttempt, User

WINDOW = timedelta(minutes=15)
MAX_PER_USER = 5
# Mais alto, porque todos os computadores da loja podem sair pelo mesmo endereço.
MAX_PER_ADDRESS = 30


def client_ip(request):
    # Atrás de um proxy, quem corrige este valor é o servidor WSGI. Ler
    # X-Forwarded-For aqui deixaria o invasor escolher o próprio endereço.
    return request.META.get("REMOTE_ADDR") or None


def _user_key(username):
    # O nome digitado não é guardado: às vezes a pessoa digita a senha no campo errado.
    return salted_hmac("accounts.login", username.casefold()).hexdigest()


def _is_blocked(ip, user_key):
    attempts = LoginAttempt.objects.filter(ip=ip)
    return (
        attempts.filter(user_key=user_key).count() >= MAX_PER_USER
        or attempts.count() >= MAX_PER_ADDRESS
    )


@transaction.atomic
def start_attempt(request, username):
    """Registra a tentativa antes de conferir a senha. Devolve None se houver bloqueio.

    Contar antes impede que várias tentativas simultâneas passem do limite.
    """
    LoginAttempt.objects.filter(created_at__lt=timezone.now() - WINDOW).delete()
    ip, user_key = client_ip(request), _user_key(username)
    if _is_blocked(ip, user_key):
        return None
    return LoginAttempt.objects.create(ip=ip, user_key=user_key)


def attempt_failed(attempt, username):
    user = User.objects.filter(username=username).first()
    _record_unidentified(AuditLog.Action.LOGIN_FAILED, user, attempt.ip)
    if _is_blocked(attempt.ip, attempt.user_key):
        _record_unidentified(AuditLog.Action.LOGIN_BLOCKED, user, attempt.ip)


def attempt_succeeded(attempt):
    LoginAttempt.objects.filter(ip=attempt.ip, user_key=attempt.user_key).delete()


def release(user):
    """Libera o usuário, por exemplo quando o administrador redefine a senha."""
    LoginAttempt.objects.filter(user_key=_user_key(user.username)).delete()


def _record_unidentified(action, user, ip):
    if user is not None:
        audit.record(None, action, user, ip=ip)
    else:
        AuditLog.objects.create(
            action=action,
            entity=str(User._meta.verbose_name),
            object_label="Nome de usuário não cadastrado",
            ip=ip,
        )
