"""Proteção do login: limite de tentativas e registro de acessos na auditoria."""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from core import audit
from core.models import AuditLog

from .models import LoginAttempt, User

WINDOW = timedelta(minutes=15)
MAX_PER_USER = 5
# Mais alto, porque todos os computadores da loja podem sair pelo mesmo endereço.
MAX_PER_ADDRESS = 30
# Soma de todos os endereços: contém o ataque que usa muitos computadores. Ao
# atingir este limite, só entram os aparelhos em que a pessoa já entrou antes;
# assim, quem ataca não consegue deixar o dono da conta do lado de fora.
MAX_PER_ACCOUNT = 20
DEVICE_COOKIE_AGE = timedelta(days=180)


def client_ip(request):
    # Atrás de um proxy, quem corrige este valor é o servidor WSGI. Ler
    # X-Forwarded-For aqui deixaria o invasor escolher o próprio endereço.
    return request.META.get("REMOTE_ADDR") or None


def _user_key(username):
    # O nome digitado não é guardado: às vezes a pessoa digita a senha no campo errado.
    return salted_hmac("accounts.login", username.casefold()).hexdigest()


def _device_token(user):
    # Inclui a senha: ao trocá-la, os aparelhos antigos deixam de ser conhecidos.
    value = f"{user.pk}:{user.password}"
    return salted_hmac("accounts.device", value, algorithm="sha256").hexdigest()


def _device_cookie(user):
    # Um por usuário, porque vários funcionários usam o mesmo computador.
    return f"device_{user.pk}"


def remember_device(response, user):
    response.set_cookie(
        _device_cookie(user),
        _device_token(user),
        max_age=DEVICE_COOKIE_AGE,
        secure=settings.SESSION_COOKIE_SECURE,
        httponly=True,
        samesite="Lax",
    )


def _is_known_device(request, username):
    user = User.objects.filter(username=username).first()
    if user is None:
        return False
    return constant_time_compare(request.COOKIES.get(_device_cookie(user), ""), _device_token(user))


def _account_is_blocked(user_key):
    return LoginAttempt.objects.filter(user_key=user_key).count() >= MAX_PER_ACCOUNT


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
    if _account_is_blocked(user_key) and not _is_known_device(request, username):
        return None
    return LoginAttempt.objects.create(ip=ip, user_key=user_key)


def attempt_failed(attempt, username):
    user = User.objects.filter(username=username).first()
    _record_unidentified(AuditLog.Action.LOGIN_FAILED, user, attempt.ip)
    if _is_blocked(attempt.ip, attempt.user_key) or _account_is_blocked(attempt.user_key):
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
