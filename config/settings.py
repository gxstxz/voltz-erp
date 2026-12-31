"""Configurações do projeto. Valores sensíveis vêm do ambiente ou do arquivo .env."""

import os
import sys
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def load_env_file(path):
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def env_list(name, default=""):
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


load_env_file(BASE_DIR / ".env")

DEBUG = os.environ.get("DEBUG", "True").lower() in {"1", "true", "yes"}
TESTING = "test" in sys.argv

SECRET_KEY = os.environ.get("SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("Defina SECRET_KEY quando DEBUG=False.")
    SECRET_KEY = "dev-only-insecure-key"

ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")

# O admin do Django fica de fora de propósito: ele permitiria alterar dados
# sem passar pelas regras de negócio e pela auditoria.
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core",
    "accounts",
    "catalog",
    "partners",
    "inventory",
    "purchasing",
    "finance",
    "sales",
    "hr",
    "reports",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "core.middleware.SecurityHeadersMiddleware",
    "core.middleware.RequestLimitMiddleware",
    "core.middleware.NullCharacterMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "accounts.middleware.LoginRequiredMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.layout",
            ],
            "builtins": ["core.templatetags.ui"],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Chave que criptografa o arquivo do SQLite e as cópias de segurança.
DB_KEY = os.environ.get("DB_KEY", "")

if os.environ.get("DB_ENGINE", "sqlite") == "postgresql":
    if DB_KEY:
        raise ImproperlyConfigured("DB_KEY é só para SQLite. No PostgreSQL, criptografe o disco.")
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("DB_NAME"),
            "USER": os.environ.get("DB_USER"),
            "PASSWORD": os.environ.get("DB_PASSWORD"),
            "HOST": os.environ.get("DB_HOST", "localhost"),
            "PORT": os.environ.get("DB_PORT", "5432"),
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "core.sqlcipher" if DB_KEY else "django.db.backends.sqlite3",
            "NAME": BASE_DIR / (os.environ.get("DB_NAME") or "db.sqlite3"),
            "OPTIONS": {
                # Obtém o bloqueio de escrita já no início da transação, para que
                # duas operações simultâneas não leiam o mesmo saldo.
                "transaction_mode": "IMMEDIATE",
                "timeout": 20,
                "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
            },
        }
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "core:dashboard"
LOGOUT_REDIRECT_URL = "accounts:login"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

if TESTING:
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Sao_Paulo"
USE_I18N = True
USE_TZ = True
USE_THOUSAND_SEPARATOR = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

# A sessão termina após este tempo sem uso; cada página aberta reinicia a contagem.
SESSION_COOKIE_AGE = int(os.environ.get("SESSION_MINUTES") or 120) * 60
SESSION_SAVE_EVERY_REQUEST = True

# Páginas por minuto que um mesmo endereço pode pedir; zero desliga o limite.
# É folgado porque todos os computadores da loja podem sair pelo mesmo endereço.
REQUESTS_PER_MINUTE = 0 if TESTING else int(os.environ.get("REQUESTS_PER_MINUTE") or 600)

if not DEBUG:
    # Os cabeçalhos do proxy (HTTPS e endereço do visitante) são tratados pelo
    # Waitress, que só os aceita do proxy indicado na inicialização.
    SECURE_SSL_REDIRECT = True
    SECURE_HSTS_SECONDS = 30 * 24 * 60 * 60
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # Subdomínios e a lista pública de HSTS afetam o domínio inteiro, não só este sistema.
    SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]

    # CSS e JavaScript servidos pela própria aplicação, compactados e com cache longo.
    WHITENOISE_ALLOW_ALL_ORIGINS = False
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
    }
