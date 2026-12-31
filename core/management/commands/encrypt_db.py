"""Criptografa o banco SQLite já existente. O original é mantido até o usuário apagar."""

import os
import secrets
from contextlib import closing
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.utils import timezone
from sqlcipher3 import dbapi2 as sqlcipher

from core.sqlcipher.base import key_literal, open_database

PLAIN_HEADER = b"SQLite format 3\x00"


def is_plain(path):
    with path.open("rb") as file:
        return file.read(len(PLAIN_HEADER)) == PLAIN_HEADER


class Command(BaseCommand):
    help = "Criptografa o banco SQLite. Pare o sistema antes de rodar."
    # O banco ainda pode não abrir com a chave: nada aqui usa a conexão do Django.
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument(
            "--env", type=Path, default=settings.BASE_DIR / ".env", help="Onde gravar a chave."
        )

    def handle(self, *args, **options):
        if connection.vendor != "sqlite":
            raise CommandError("Este comando é para SQLite. No PostgreSQL, criptografe o disco.")
        path = Path(connection.settings_dict["NAME"])
        if not path.is_file():
            raise CommandError(
                "O banco ainda não existe. Defina DB_KEY e rode migrate: ele já nasce criptografado."
            )
        if not is_plain(path):
            raise CommandError("Este banco já está criptografado.")

        key = settings.DB_KEY or secrets.token_hex(32)
        stamp = timezone.localtime().strftime("%Y%m%d-%H%M%S")
        encrypted = path.with_name(f"{path.stem}-novo-{stamp}{path.suffix}")
        original = path.with_name(f"{path.stem}-sem-criptografia-{stamp}{path.suffix}")
        try:
            self.create_copy(path, encrypted, key)
            if not settings.DB_KEY:
                # Antes da troca: o banco novo nunca existe sem a chave guardada.
                self.save_key(options["env"], key)
            path.rename(original)
            try:
                encrypted.rename(path)
            except OSError:
                original.rename(path)
                raise
        except (OSError, sqlcipher.Error) as error:
            raise CommandError(
                f"Nada foi trocado. Confira se o sistema está parado e tente de novo. ({error})"
            ) from error
        finally:
            encrypted.unlink(missing_ok=True)

        self.stdout.write(self.style.SUCCESS(f"Banco criptografado e conferido: {path}"))
        self.stdout.write(
            f"A chave é a linha DB_KEY de {options['env']}.\n"
            "Guarde uma cópia dela fora deste computador: sem a chave, ninguém recupera os dados.\n"
            f"O banco antigo, ainda legível, ficou em {original}. Abra o sistema, confira os dados "
            "e depois apague esse arquivo e as cópias de segurança anteriores."
        )

    @staticmethod
    def create_copy(path, target, key):
        with closing(sqlcipher.connect(path, isolation_level=None, timeout=5)) as db:
            # Junta ao arquivo o que estiver no -wal; falha se o banco estiver em uso.
            if db.execute("PRAGMA journal_mode = DELETE").fetchone()[0] != "delete":
                raise CommandError("O banco está em uso. Pare o sistema e tente de novo.")
            before = path.stat().st_mtime_ns
            db.execute(f"ATTACH DATABASE ? AS novo KEY {key_literal(key)}", [str(target)])
            db.execute("SELECT sqlcipher_export('novo')")
            tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
            for name in tables:
                table = '"' + name.replace('"', '""') + '"'
                # Nomes vindos do próprio banco e entre aspas.
                same = db.execute(
                    f"SELECT (SELECT COUNT(*) FROM main.{table}) = (SELECT COUNT(*) FROM novo.{table})"  # nosec B608
                    f" AND NOT EXISTS (SELECT * FROM main.{table} EXCEPT SELECT * FROM novo.{table})"
                ).fetchone()[0]
                if not same:
                    raise CommandError(f"A cópia da tabela {name} saiu diferente. Nada foi trocado.")
            db.execute("DETACH DATABASE novo")
        with closing(open_database(target, key)) as copy:
            if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise CommandError("A cópia não passou na conferência. Nada foi trocado.")
        wal = path.with_name(path.name + "-wal")
        if path.stat().st_mtime_ns != before or wal.exists():
            raise CommandError("O banco mudou durante a cópia. Pare o sistema e tente de novo.")

    @staticmethod
    def save_key(env, key):
        text = env.read_text(encoding="utf-8") if env.exists() else ""
        lines = [line for line in text.splitlines() if line.strip() != "DB_KEY="]
        lines.append(f"DB_KEY={key}")
        partial = env.with_name(env.name + ".tmp")
        partial.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.replace(partial, env)
