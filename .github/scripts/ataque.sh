#!/usr/bin/env bash
# Percorre e ataca o sistema já conectado como administrador. Só para uma loja descartável:
# o ZAP preenche e envia todos os formulários que encontra.
set -euo pipefail

session=$(python manage.py shell -v0 -c "
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY
from django.contrib.sessions.backends.db import SessionStore
from accounts.models import User
user = User.objects.get(username='admin')
session = SessionStore()
session[SESSION_KEY] = str(user.pk)
session[BACKEND_SESSION_KEY] = 'django.contrib.auth.backends.ModelBackend'
session[HASH_SESSION_KEY] = user.get_session_auth_hash()
session.create()
print(session.session_key)
")

mkdir -p zap && chmod 777 zap

options=(
  # Sair ou inativar usuários encerraria o próprio teste.
  "-config globalexcludeurl.url_list.url(0).regex=^.*/conta/(sair|senha|usuarios/[0-9]+)/.*$"
  "-config globalexcludeurl.url_list.url(0).description=conta"
  "-config globalexcludeurl.url_list.url(0).enabled=true"
  "-config scanner.maxScanDurationInMins=15"
  "-config scanner.threadPerHost=4"
)

docker run --rm --network host -v "$PWD/zap:/zap/wrk:rw" \
  -e ZAP_AUTH_HEADER=Cookie -e "ZAP_AUTH_HEADER_VALUE=sessionid=$session" \
  ghcr.io/zaproxy/zaproxy:stable \
  zap-full-scan.py -t http://localhost:8000/ -m 3 -T 25 -I -J ataque.json \
  -z "${options[*]}" | tail -n 60
