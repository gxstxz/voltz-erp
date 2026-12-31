"""Backend do Django para o SQLCipher: igual ao SQLite, mas o arquivo só abre com a chave.

O SQLCipher tem a mesma interface do módulo sqlite3 do Python. Só muda o que o
Django liga diretamente àquele módulo: a conexão, os cursores e os conversores.
"""

import datetime
import decimal
import re
from collections.abc import Mapping
from itertools import chain

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db.backends.sqlite3 import base
from django.db.backends.sqlite3._functions import register as register_functions
from sqlcipher3 import dbapi2 as Database

KEY_FORMAT = re.compile(r"[0-9a-fA-F]{64}")

Database.register_converter("bool", b"1".__eq__)
Database.register_converter("date", base.decoder(base.parse_date))
Database.register_converter("time", base.decoder(base.parse_time))
Database.register_converter("datetime", base.decoder(base.parse_datetime))
Database.register_converter("timestamp", base.decoder(base.parse_datetime))
Database.register_adapter(decimal.Decimal, str)
Database.register_adapter(datetime.date, base.adapt_date)
Database.register_adapter(datetime.datetime, base.adapt_datetime)


def key_literal(key):
    """Chave pronta para o PRAGMA. O formato fixo também impede injeção de SQL."""
    if not KEY_FORMAT.fullmatch(key):
        raise ImproperlyConfigured("DB_KEY deve ter 64 caracteres, de 0 a 9 e de a a f.")
    return f"\"x'{key}'\""


def open_database(path, key, **params):
    connection = Database.connect(path, **params)
    try:
        connection.execute(f"PRAGMA key = {key_literal(key)}")
        # A chave só é conferida na primeira leitura.
        connection.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
    except Database.DatabaseError as error:
        connection.close()
        if isinstance(error, Database.OperationalError):
            raise  # banco ocupado, por exemplo
        raise ImproperlyConfigured(
            "O banco não abriu com a DB_KEY informada: a chave está errada ou o banco ainda "
            "não foi criptografado (python manage.py encrypt_db)."
        ) from error
    except ImproperlyConfigured:
        connection.close()
        raise
    return connection


class CursorWrapper(Database.Cursor):
    """Converte os parâmetros do Django (%s e %(nome)s), como o cursor original."""

    def execute(self, query, params=None):
        if params is None:
            return super().execute(query)
        return super().execute(self.convert_query(query, params), params)

    def executemany(self, query, param_list):
        param_list = iter(param_list)
        first = next(param_list, None)
        if first is None:
            return self
        return super().executemany(self.convert_query(query, first), chain([first], param_list))

    @staticmethod
    def convert_query(query, params):
        if isinstance(params, Mapping):
            return query % {name: f":{name}" for name in params}
        return base.FORMAT_QMARK_REGEX.sub("?", query).replace("%%", "%")


class DatabaseWrapper(base.DatabaseWrapper):
    display_name = "SQLite criptografado"
    Database = Database

    def get_new_connection(self, conn_params):
        # O banco em memória, usado nos testes, não tem arquivo para proteger.
        if self.is_in_memory_db():
            connection = Database.connect(**conn_params)
        else:
            connection = open_database(conn_params.pop("database"), settings.DB_KEY, **conn_params)
        register_functions(connection)
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA legacy_alter_table = OFF")
        for command in self.init_commands:
            if command.strip():
                connection.execute(command)
        return connection

    def create_cursor(self, name=None):
        return self.connection.cursor(factory=CursorWrapper)
