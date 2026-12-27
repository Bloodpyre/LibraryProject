"""Первичное наполнение базы: снимок Open Library и демо-пользователи."""

from __future__ import annotations

import json
from pathlib import Path

from flask import current_app
from sqlalchemy import delete, func, select

from extensions import db
from localization import DEFAULT_LOCALIZATION_PATH, apply_localization, load_localizations
from models import ROLE_LIBRARIAN, ROLE_READER, Book, Loan, User


def load_seed_books(path: Path) -> list[dict]:
    """Прочитать снимок книг; поддерживаются список и объект с ключом books."""

    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if isinstance(payload, dict):
        payload = payload.get("books", [])
    if not isinstance(payload, list):
        raise ValueError("Файл с книгами должен содержать список или объект с ключом books.")
    return [item for item in payload if isinstance(item, dict)]


def seed_database(force_books: bool = False, seed_demo_users: bool = True) -> dict[str, int]:
    """Наполнить пустую базу. force_books заменяет фонд, но не пользователей.

    Пустая база получает снимок из data/open_library_books.json. Пользователи
    создаются только если таблица users пуста. Возвращает счётчики для CLI.
    """

    stats = {"books_created": 0, "books_deleted": 0, "users_created": 0}
    seed_path = Path(current_app.config["SEED_FILE"])

    if force_books:
        existing_books = db.session.scalar(select(func.count(Book.id))) or 0
        if not seed_path.exists():
            raise FileNotFoundError(f"Не найден снимок книг: {seed_path}")
        db.session.execute(delete(Loan))
        db.session.execute(delete(Book))
        db.session.commit()
        stats["books_deleted"] = int(existing_books)

    books_total = db.session.scalar(select(func.count(Book.id))) or 0
    if books_total == 0:
        if seed_path.exists():
            items = load_seed_books(seed_path)
            localization_path = Path(
                current_app.config.get("LOCALIZATION_FILE") or DEFAULT_LOCALIZATION_PATH
            )
            localizations = load_localizations(localization_path)
            if localizations:
                items = apply_localization(items, localization_map=localizations)
            books = []
            for item in items:
                try:
                    total_copies = int(item.get("total_copies", 2))
                except (TypeError, ValueError):
                    total_copies = 2
                total_copies = max(1, min(total_copies, 100))
                books.append(
                    Book(
                        open_library_id=item.get("open_library_id"),
                        title=str(item.get("title") or "Без названия").strip()[:300],
                        author=str(item.get("author") or "Автор неизвестен").strip()[:200],
                        genre=str(item.get("genre") or "Без жанра").strip()[:80],
                        description=str(item.get("description") or "").strip(),
                        cover_url=item.get("cover_url") or None,
                        year=item.get("year") if isinstance(item.get("year"), int) else None,
                        total_copies=total_copies,
                        available_copies=total_copies,
                    )
                )
            db.session.add_all(books)
            db.session.commit()
            stats["books_created"] = len(books)
        else:
            current_app.logger.warning(
                "Снимок книг не найден (%s). Запустите parser.py или проверьте SEED_FILE.",
                seed_path,
            )

    users_total = db.session.scalar(select(func.count(User.id))) or 0
    if seed_demo_users and users_total == 0:
        accounts = (
            (
                current_app.config["DEMO_READER_LOGIN"],
                current_app.config["DEMO_READER_PASSWORD"],
                ROLE_READER,
            ),
            (
                current_app.config["DEMO_LIBRARIAN_LOGIN"],
                current_app.config["DEMO_LIBRARIAN_PASSWORD"],
                ROLE_LIBRARIAN,
            ),
        )
        for login, password, role in accounts:
            user = User(login=login, role=role)
            user.set_password(password)
            db.session.add(user)
            stats["users_created"] += 1
        db.session.commit()

    return stats
