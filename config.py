"""Конфигурация приложения."""

from __future__ import annotations

import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent


class Config:
    """Настройки по умолчанию для локального запуска и учёбы."""

    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")

    _database_url = os.environ.get("DATABASE_URL")
    if _database_url and _database_url.startswith("postgres://"):
        # Heroku/некоторые хостинги до сих пор выдают устаревшую схему URL.
        _database_url = _database_url.replace("postgres://", "postgresql://", 1)
    SQLALCHEMY_DATABASE_URI = _database_url or f"sqlite:///{BASE_DIR.as_posix()}/library.db"
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # При первом запуске создаём таблицы, загружаем снимок Open Library
    # и двух демонстрационных пользователей.
    AUTO_SEED = os.environ.get("AUTO_SEED", "1") == "1"
    SEED_FILE = BASE_DIR / "data" / "open_library_books.json"
    LOCALIZATION_FILE = BASE_DIR / "data" / "ru_localization.json"

    BOOKS_PER_PAGE = 8
    ADMIN_BOOKS_PER_PAGE = 8
    LOAN_PERIOD_DAYS = int(os.environ.get("LOAN_PERIOD_DAYS", "14"))

    WTF_CSRF_TIME_LIMIT = None
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"

    # Демонстрационные данные для курсового проекта. В реальном развёртывании
    # AUTO_SEED нужно отключить и сменить пароли.
    DEMO_READER_LOGIN = "reader"
    DEMO_READER_PASSWORD = "reader12345"
    DEMO_LIBRARIAN_LOGIN = "librarian"
    DEMO_LIBRARIAN_PASSWORD = "librarian12345"
