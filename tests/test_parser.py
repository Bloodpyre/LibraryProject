from __future__ import annotations

from collections import Counter
from pathlib import Path

from sqlalchemy import func, select

from extensions import db
from localization import (
    DEFAULT_LOCALIZATION_PATH,
    apply_localization,
    load_localizations,
    localize_book,
    localized_title,
)
from models import Book, User
import parser as parser_module
from parser import (
    DEFAULT_OUTPUT,
    _candidate_from_work,
    _clean_text,
    _extract_description,
    load_snapshot,
)
from services.seed_service import load_seed_books, seed_database


def _cyrillic_ratio(text: str) -> float:
    letters = [char for char in text if char.isalpha()]
    if not letters:
        return 0.0
    cyrillic = sum("\u0400" <= char <= "\u04ff" for char in letters)
    return cyrillic / len(letters)


def test_snapshot_contains_50_to_100_localized_books_with_required_fields():
    books = load_snapshot(DEFAULT_OUTPUT)
    localizations = load_localizations(DEFAULT_LOCALIZATION_PATH)
    assert 50 <= len(books) <= 100
    assert len(books) == len({book["open_library_id"] for book in books})
    assert len(books) == len({(book["title"].casefold(), book["author"].casefold()) for book in books})
    assert len(localizations) == len(books)

    for book in books:
        assert book["title"].strip()
        assert book["original_title"].strip()
        assert book["author"].strip()
        assert book["genre"].strip()
        assert book["description"].strip()
        assert book["open_library_id"]
        assert book["cover_url"].startswith("https://covers.openlibrary.org/")
        assert 1 <= book["total_copies"] <= 100
        if book["year"] is not None:
            assert 1 <= book["year"] <= 2027

        # Русское название / оригинал; у русских произведений слэша нет.
        entry = localizations[book["open_library_id"]]
        expected_title = localized_title(entry["title_ru"], entry["original_title"])
        assert book["title"] == expected_title
        assert len(book["title"]) <= 300
        if entry["title_ru"].casefold() != entry["original_title"].casefold():
            assert " / " in book["title"]
            assert book["title"].startswith(entry["title_ru"] + " / ")
        else:
            assert " / " not in book["title"]

        # Описание полностью на русском и совпадает с файлом локализации.
        assert book["description"] == entry["description_ru"]
        assert _cyrillic_ratio(book["description"]) >= 0.9
        for artifact in ("http://", "https://", "[1]", "(Source:", "Publisher.", "Container."):
            assert artifact not in book["description"]

    genres = Counter(book["genre"] for book in books)
    assert len(genres) >= 6
    assert all(count >= 3 for count in genres.values())
    original_only_works = [
        book for book in books if localizations[book["open_library_id"]]["title_ru"].casefold()
        == localizations[book["open_library_id"]]["original_title"].casefold()
    ]
    assert {book["title"] for book in original_only_works} == {
        "Преступление и наказание",
        "Анна Каренина",
    }

    # Снимок, который использует приложение, совпадает с ожидаемым форматом.
    seed_path = Path(DEFAULT_OUTPUT)
    assert len(load_seed_books(seed_path)) == len(books)


def test_localization_helpers_compose_titles_and_apply_without_mutating_source():
    assert localized_title("Эмма", "Emma") == "Эмма / Emma"
    assert localized_title("Преступление и наказание", "Преступление и наказание") == "Преступление и наказание"
    assert localized_title("Эмма", "эмма") == "Эмма"
    assert localized_title("", "Original") == "Original"
    assert localized_title("Название", "") == "Название"

    mapping = {
        "OL1W": {
            "title_ru": "Гордость и предубеждение",
            "original_title": "Pride and Prejudice",
            "description_ru": "Русское описание.",
        }
    }
    source = {"open_library_id": "OL1W", "title": "Pride and Prejudice", "description": "English."}
    original = dict(source)
    localized = localize_book(source, mapping)
    assert source == original  # исходный словарь не изменяется
    assert localized["title"] == "Гордость и предубеждение / Pride and Prejudice"
    assert localized["description"] == "Русское описание."
    assert localized["original_title"] == "Pride and Prejudice"

    untouched = localize_book({"open_library_id": "OL2W", "title": "Unknown"}, mapping)
    assert untouched == {"open_library_id": "OL2W", "title": "Unknown"}

    result = apply_localization([source, {"open_library_id": "OL2W", "title": "Unknown"}], localization_map=mapping)
    assert result[0]["title"] == "Гордость и предубеждение / Pride and Prejudice"
    assert result[1]["title"] == "Unknown"
    # Повторное применение не добавляет второй слэш и не портит описание.
    assert apply_localization(result, localization_map=mapping)[0]["title"] == result[0]["title"]


def test_parser_text_helpers_strip_html_and_clean_description():
    raw = "<p>First <b>line</b> &amp; more.</p><br/>Second [link](https://example.com) line."
    cleaned = _clean_text(raw)
    assert "<" not in cleaned and "&amp;" not in cleaned
    assert "First line & more." in cleaned
    assert "Second link line." in cleaned

    assert _extract_description({"type": "text", "value": "<p>Описание</p>"}) == "Описание"
    long_text = " ".join(["слово"] * 500)
    shortened = _extract_description(long_text, limit=1200)
    assert len(shortened) <= 1201
    assert shortened.endswith("…")


def test_parser_candidate_from_open_library_work():
    raw = {
        "key": "/works/OL123W",
        "title": "  Пример книги  ",
        "authors": [{"name": "Иван Автор"}],
        "first_publish_year": 1984,
        "cover_id": 42,
        "subject": ["Fiction", "Adventure, Classics", "Drama"],
    }
    candidate = _candidate_from_work(raw, "Классика", index=2)
    assert candidate["open_library_id"] == "OL123W"
    assert candidate["title"] == "Пример книги"
    assert candidate["author"] == "Иван Автор"
    assert candidate["genre"] == "Классика"
    assert candidate["year"] == 1984
    assert candidate["cover_url"] == "https://covers.openlibrary.org/b/id/42-L.jpg"
    assert candidate["total_copies"] == 4
    assert candidate["_topics"] == ["Fiction", "Adventure", "Classics"]

    # Запасные варианты полей поискового API и отсутствие обязательных данных.
    alt = _candidate_from_work(
        {"key": "/works/OL456W", "title": "Book", "author_name": ["A. Author"], "cover_i": 7},
        "Фэнтези",
        index=0,
    )
    assert alt["author"] == "A. Author"
    assert alt["cover_url"].endswith("/7-L.jpg")
    assert alt["total_copies"] == 2
    assert _candidate_from_work({"key": "/works/OL0W", "title": "  "}, "Жанр", 0) is None
    assert _candidate_from_work({"title": "No key"}, "Жанр", 0) is None


def test_fetch_subject_passes_limit_to_open_library_url(monkeypatch):
    captured = {}

    def fake_get_json(url, timeout):
        captured["url"] = url
        captured["timeout"] = timeout
        return {"works": [{"key": "/works/OL1W", "title": "Book"}]}

    monkeypatch.setattr(parser_module, "_get_json", fake_get_json)
    works = parser_module._fetch_subject("fantasy", 18, 25)
    assert captured["url"] == "https://openlibrary.org/subjects/fantasy.json?limit=18"
    assert captured["timeout"] == 25
    assert works == [{"key": "/works/OL1W", "title": "Book"}]


def test_seed_database_loads_snapshot_and_demo_users_idempotently(app):
    expected = len(load_seed_books(Path(app.config["SEED_FILE"])))

    stats = seed_database()
    assert stats == {
        "books_created": expected,
        "books_deleted": 0,
        "users_created": 2,
    }
    assert db.session.scalar(select(func.count(Book.id))) == expected
    first_book = db.session.scalar(select(Book).order_by(Book.id.asc()))
    assert first_book.title == "Алиса в Стране чудес / Alice's Adventures in Wonderland"
    assert first_book.description.startswith("«Алиса в Стране чудес» — сказочная повесть")

    reader = db.session.scalar(select(User).where(User.login == "reader"))
    librarian = db.session.scalar(select(User).where(User.login == "librarian"))
    assert reader is not None and reader.role == "reader"
    assert librarian is not None and librarian.role == "librarian"
    assert reader.check_password("reader12345")
    assert librarian.check_password("librarian12345")
    assert reader.password_hash != "reader12345"

    # Повторный запуск не создаёт дублей.
    again = seed_database()
    assert again == {"books_created": 0, "books_deleted": 0, "users_created": 0}
    assert db.session.scalar(select(func.count(Book.id))) == expected
    assert db.session.scalar(select(func.count(User.id))) == 2

    # Принудительное обновление фонда заменяет книги, но сохраняет пользователей.
    forced = seed_database(force_books=True)
    assert forced == {
        "books_deleted": expected,
        "books_created": expected,
        "users_created": 0,
    }
    assert db.session.scalar(select(func.count(Book.id))) == expected
    assert db.session.scalar(select(func.count(User.id))) == 2
