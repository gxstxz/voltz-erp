"""Testes do que mantém o sistema no ar: backup, diagrama e configuração de produção."""

import io
import os
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path
from unittest import skipUnless

from django.conf import settings
from django.core.management import CommandError, call_command
from django.db import connection
from django.template.loader import render_to_string
from django.test import SimpleTestCase, TransactionTestCase, override_settings

from catalog.models import Brand
from core.management.commands import db_diagram


@skipUnless(connection.vendor == "sqlite", "O backup é próprio do SQLite.")
class BackupTests(TransactionTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "copias"
        media = self.root / "media"
        (media / "produtos").mkdir(parents=True)
        (media / "produtos" / "foto.jpg").write_bytes(b"foto")
        override = override_settings(MEDIA_ROOT=media)
        override.enable()
        self.addCleanup(override.disable)

    def backup(self, **options):
        call_command("backup", pasta=self.folder, stdout=io.StringIO(), **options)

    def test_backup_can_be_opened_and_has_the_data(self):
        Brand.objects.create(name="Marca guardada")
        self.backup()
        (file,) = self.folder.iterdir()
        with zipfile.ZipFile(file) as archive:
            self.assertEqual(archive.read("media/produtos/foto.jpg"), b"foto")
            archive.extract("db.sqlite3", self.root)
        with closing(sqlite3.connect(self.root / "db.sqlite3")) as copy:
            self.assertEqual(
                copy.execute("SELECT name FROM catalog_brand").fetchall(), [("Marca guardada",)]
            )

    def test_only_old_backups_are_removed(self):
        self.folder.mkdir()
        other = self.folder / "fotos-da-familia.zip"
        other.write_bytes(b"")
        for _ in range(4):
            self.backup(manter=2)
        self.assertTrue(other.exists())
        self.assertEqual(len(list(self.folder.iterdir())), 3)
        with self.assertRaises(CommandError):
            self.backup(manter=0)


class DiagramTests(SimpleTestCase):
    def test_diagram_matches_the_models(self):
        self.assertEqual(
            db_diagram.PATH.read_text(encoding="utf-8"),
            db_diagram.render(),
            "Rode: python manage.py db_diagram",
        )


class ProductionTests(SimpleTestCase):
    def run_check(self, **env):
        clean = {k: v for k, v in os.environ.items() if k not in {"SECRET_KEY", "DEBUG"}}
        return subprocess.run(
            [sys.executable, "manage.py", "check", "--deploy", "--fail-level", "WARNING"],
            cwd=settings.BASE_DIR,
            env={**clean, "DEBUG": "False", **env},
            capture_output=True,
        )

    def test_production_settings_have_no_security_warnings(self):
        result = self.run_check(SECRET_KEY="chave-so-deste-teste-0123456789-abcdefghijklmnopqrstuvwxyz")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_production_refuses_to_start_without_secret_key(self):
        self.assertNotEqual(self.run_check(SECRET_KEY="").returncode, 0)

    def test_static_files_can_be_prepared_for_production(self):
        storage = "whitenoise.storage.CompressedManifestStaticFilesStorage"
        with (
            tempfile.TemporaryDirectory() as folder,
            override_settings(STATIC_ROOT=folder, STORAGES={"staticfiles": {"BACKEND": storage}}),
        ):
            call_command("collectstatic", interactive=False, stdout=io.StringIO())
            self.assertTrue((Path(folder) / "staticfiles.json").exists())

    def test_error_page_needs_nothing_from_the_system(self):
        self.assertIn("Algo deu errado", render_to_string("500.html"))
