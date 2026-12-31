"""Cópia de segurança do banco SQLite e das fotos, em um único arquivo .zip.

Com DB_KEY definida, o banco dentro do .zip é criptografado com a mesma chave.
"""

import re
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.utils import timezone

from core.sqlcipher.base import open_database


class Command(BaseCommand):
    help = "Cria uma cópia de segurança do banco e das fotos. Pode rodar com o sistema em uso."

    def add_arguments(self, parser):
        parser.add_argument(
            "--pasta", type=Path, default=settings.BASE_DIR / "backups", help="Onde salvar."
        )
        parser.add_argument(
            "--manter", type=int, default=30, help="Quantas cópias manter (padrão: 30)."
        )

    def handle(self, *args, **options):
        if connection.vendor != "sqlite":
            raise CommandError("Este comando é para SQLite. No PostgreSQL, use o pg_dump.")
        if options["manter"] < 1:
            raise CommandError("--manter deve ser pelo menos 1.")
        folder = options["pasta"]
        folder.mkdir(parents=True, exist_ok=True)

        name = re.sub(r"[^\w-]+", "-", Path(connection.settings_dict["NAME"]).stem)
        stamp = timezone.localtime().strftime("%Y%m%d-%H%M%S-%f")
        target = folder / f"{name}-{stamp}.zip"
        partial = target.with_suffix(".tmp")
        try:
            with tempfile.TemporaryDirectory() as temp:
                copy = Path(temp) / "db.sqlite3"
                self.copy_database(copy)
                with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as archive:
                    archive.write(copy, "db.sqlite3")
                    media = Path(settings.MEDIA_ROOT)
                    for file in sorted(media.rglob("*")):
                        if file.is_file():
                            archive.write(file, Path("media") / file.relative_to(media))
            partial.replace(target)
        finally:
            partial.unlink(missing_ok=True)

        # Só apaga arquivos com o formato de nome criado aqui, e deste mesmo banco.
        digits = "[0-9]"
        pattern = f"{name}-{digits * 8}-{digits * 6}-{digits * 6}.zip"
        for old in sorted(folder.glob(pattern))[: -options["manter"]]:
            old.unlink()
        self.stdout.write(self.style.SUCCESS(f"Cópia criada e conferida: {target}"))
        if not settings.DB_KEY:
            self.stdout.write(
                self.style.WARNING("Ela não é criptografada. Para proteger: manage.py encrypt_db")
            )

    @staticmethod
    def open_copy(path):
        if settings.DB_KEY and not connection.is_in_memory_db():
            return open_database(path, settings.DB_KEY)
        return connection.Database.connect(path)

    def copy_database(self, path):
        connection.ensure_connection()
        with closing(self.open_copy(path)) as copy:
            # A cópia do próprio SQLite é consistente mesmo durante uma venda.
            connection.connection.backup(copy)
            if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise CommandError("A cópia não passou na conferência de integridade.")
