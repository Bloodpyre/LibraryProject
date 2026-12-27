"""Расширения Flask, общие для всего приложения."""

from __future__ import annotations

import sqlite3

from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import event
from sqlalchemy.engine import Engine


db = SQLAlchemy()
login_manager = LoginManager()
csrf = CSRFProtect()


def _unicode_lower(value):
    """SQLite-функция lower(), понимающая кириллицу и другие алфавиты."""

    if isinstance(value, str):
        return value.lower()
    return value


@event.listens_for(Engine, "connect")
def _configure_sqlite(dbapi_connection, _connection_record):
    """Включаем внешние ключи и регистронезависимый поиск для SQLite."""

    if not isinstance(dbapi_connection, sqlite3.Connection):
        return

    dbapi_connection.create_function("lower", 1, _unicode_lower, deterministic=True)
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()
