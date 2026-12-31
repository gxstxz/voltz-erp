"""Criptografia do banco, com arquivos de verdade em uma pasta temporária."""

import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from core.sqlcipher.base import open_database

SECRET = "Marca muito secreta"
CREATE = f"from catalog.models import Brand; Brand.objects.create(name={SECRET!r})"
COUNT = (
    "from catalog.models import Brand;"
    "print('achou', Brand.objects.filter(search_text__contains='secreta').count())"
)


class EncryptionTests(SimpleTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.db = self.folder / "loja.sqlite3"
        self.env = self.folder / "chave.env"

    def manage(self, *args, key="", ok=True):
        skip = {"DB_ENGINE", "DB_USER", "DB_PASSWORD", "DB_HOST", "SECRET_KEY"}
        env = {name: value for name, value in os.environ.items() if name not in skip}
        env.update(DB_NAME=str(self.db), DB_KEY=key, DEBUG="True", PYTHONIOENCODING="utf-8")
        result = subprocess.run(
            [sys.executable, "manage.py", *map(str, args)],
            cwd=settings.BASE_DIR,
            env=env,
            capture_output=True,
            encoding="utf-8",
        )
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode == 0, ok, output)
        return output

    def assert_unreadable(self, path):
        self.assertNotIn(SECRET.encode(), path.read_bytes())
        with closing(sqlite3.connect(path)) as db, self.assertRaises(sqlite3.DatabaseError):
            db.execute("SELECT * FROM catalog_brand").fetchall()

    def test_existing_database_is_encrypted_and_keeps_working(self):
        self.manage("migrate", "-v0")
        self.manage("shell", "-v0", "-c", CREATE)
        self.assertIn(SECRET.encode(), self.db.read_bytes())
        self.env.write_text("DEBUG=True\nDB_KEY=\n", encoding="utf-8")

        self.manage("encrypt_db", "--env", self.env)
        text = self.env.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("DEBUG=True\n"))
        (key,) = re.findall(r"^DB_KEY=(.*)$", text, re.MULTILINE)
        self.assertRegex(key, "^[0-9a-f]{64}$")
        self.assert_unreadable(self.db)
        (original,) = self.folder.glob("*-sem-criptografia-*")
        self.assertIn(SECRET.encode(), original.read_bytes())

        self.assertIn("achou 1", self.manage("shell", "-v0", "-c", COUNT, key=key))
        wrong = self.manage("shell", "-v0", "-c", COUNT, key="0" * 64, ok=False)
        self.assertIn("chave está errada", wrong)
        again = self.manage("encrypt_db", "--env", self.env, key=key, ok=False)
        self.assertIn("já está criptografado", again)

        copies = self.folder / "copias"
        output = self.manage("backup", "--pasta", copies, key=key)
        self.assertNotIn("não é criptografada", output)
        (file,) = copies.iterdir()
        with zipfile.ZipFile(file) as archive:
            archive.extract("db.sqlite3", copies)
        self.assert_unreadable(copies / "db.sqlite3")
        with closing(open_database(copies / "db.sqlite3", key)) as copy:
            rows = copy.execute("SELECT name FROM catalog_brand").fetchall()
        self.assertEqual(rows, [(SECRET,)])

    def test_database_in_use_is_left_alone(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.execute("CREATE TABLE catalog_brand (name)")
            db.execute("INSERT INTO catalog_brand VALUES ('x')")
            db.commit()
            output = self.manage("encrypt_db", "--env", self.env, ok=False)
            self.assertIn("sistema", output)
        self.assertFalse(self.env.exists())
        self.assertEqual([file.name for file in self.folder.iterdir()], [self.db.name])

    def test_malformed_key_is_refused(self):
        for key in ("curta", "0" * 63 + "'", "z" * 64):
            with self.subTest(key=key), self.assertRaises(ImproperlyConfigured):
                open_database(self.db, key)
