"""Загрузка книг из Open Library.

Используются два штатных публичных эндпоинта Open Library:
  * /subjects/{slug}.json        — подборки произведений по жанрам;
  * /works/{id}.json             — аннотация конкретного произведения.

Примеры:
    python parser.py                # скачать 80 книг, сохранить снимок и загрузить в library.db
    python parser.py --limit 100    # загрузить больше книг (допустимо от 1 до 100)
    python parser.py --no-db        # только обновить data/open_library_books.json
    python parser.py --offline      # загрузить в БД уже сохранённый снимок без сети

Снимок data/open_library_books.json используется при первом запуске приложения,
поэтому для демонстрации проекта интернет при старте не нужен.
Русские названия и описания из data/ru_localization.json применяются автоматически
(см. localization.py); произведения без перевода остаются на языке оригинала.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from html import unescape
from pathlib import Path
from typing import Iterable

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from localization import apply_localization


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT = BASE_DIR / "data" / "open_library_books.json"
OPEN_LIBRARY_BASE = "https://openlibrary.org"
COVERS_BASE = "https://covers.openlibrary.org/b/id"
USER_AGENT = "LibraryCourseProject/1.0 (educational Flask project)"
DEFAULT_LIMIT = 80
MIN_LIMIT = 1
MAX_LIMIT = 100
DESCRIPTION_LIMIT = 1200

# Жанры и размер подборок. Итог ограничивается параметром --limit.
SUBJECT_COLLECTIONS = (
    ("classic_literature", "Классика", 20),
    ("science_fiction", "Фантастика", 20),
    ("fantasy", "Фэнтези", 18),
    ("mystery", "Детектив", 18),
    ("adventure", "Приключения", 16),
    ("romance", "Романтика", 16),
    ("historical_fiction", "Исторический роман", 14),
    ("poetry", "Поэзия", 12),
)

_thread_local = threading.local()


class ParserError(RuntimeError):
    """Не удалось получить или разобрать данные Open Library."""


def _build_session() -> requests.Session:
    retry = Retry(
        total=4,
        connect=4,
        read=4,
        status=4,
        backoff_factor=0.9,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET"}),
        respect_retry_after_header=True,
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=8, pool_maxsize=8)
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def _session() -> requests.Session:
    """У каждого потока свой Session: requests.Session не потокобезопасен."""

    session = getattr(_thread_local, "session", None)
    if session is None:
        session = _build_session()
        _thread_local.session = session
    return session


def _get_json(url: str, timeout: float) -> dict:
    response = _session().get(url, timeout=(min(timeout, 15), timeout))
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as exc:
        raise ParserError(f"Open Library вернул не JSON: {url}") from exc
    if not isinstance(payload, dict):
        raise ParserError(f"Неожиданный формат ответа Open Library: {url}")
    return payload


def _clean_text(value, limit: int | None = None) -> str:
    """Убрать HTML-теги и лишние пробелы из строки."""

    if value is None:
        return ""
    if isinstance(value, dict):
        value = value.get("value", "")
    if isinstance(value, (list, tuple)):
        value = " ".join(str(part) for part in value)
    text = str(value)
    text = re.sub(r"<\s*br\s*/?\s*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</\s*p\s*>", "\n\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = unescape(text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = text.strip()
    if limit and len(text) > limit:
        cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:.-")
        text = f"{cut}…"
    return text


def _extract_description(value, limit: int = DESCRIPTION_LIMIT) -> str:
    """Достать описание произведения из поля description ответа /works."""

    return _clean_text(value, limit=limit)


def _open_library_id(work_key: str) -> str:
    key = (work_key or "").strip().rstrip("/")
    if "/" in key:
        key = key.rsplit("/", 1)[-1]
    return key[:64]


def _author_name(raw: dict) -> str:
    authors = raw.get("authors") or []
    names = []
    for author in authors:
        if isinstance(author, dict) and author.get("name"):
            names.append(str(author["name"]).strip())
    if not names:
        alt_names = raw.get("author_name") or []
        if isinstance(alt_names, str):
            alt_names = [alt_names]
        names = [str(name).strip() for name in alt_names if str(name).strip()]
    return names[0][:200] if names else "Автор неизвестен"


def _year(raw: dict) -> int | None:
    value = raw.get("first_publish_year")
    try:
        year = int(value)
    except (TypeError, ValueError):
        return None
    max_year = datetime.now().year + 1
    return year if 1 <= year <= max_year else None


def _cover_id(raw: dict) -> int | None:
    value = raw.get("cover_id") or raw.get("cover_i")
    try:
        cover = int(value)
    except (TypeError, ValueError):
        return None
    return cover if cover > 0 else None


def _topics(raw: dict) -> list[str]:
    subjects = raw.get("subject") or []
    if isinstance(subjects, str):
        subjects = [subjects]
    result: list[str] = []
    for subject in subjects:
        if not isinstance(subject, str):
            continue
        for part in subject.split(","):
            part = part.strip()
            if part and part.lower() not in {item.lower() for item in result}:
                result.append(part[:60])
            if len(result) >= 3:
                return result
    return result


def _candidate_from_work(raw: dict, genre: str, index: int) -> dict | None:
    """Преобразовать произведение Open Library в запись для каталога."""

    if not isinstance(raw, dict):
        return None
    external_id = _open_library_id(str(raw.get("key") or ""))
    title = _clean_text(raw.get("title"), limit=300)
    if not external_id or not title:
        return None

    cover = _cover_id(raw)
    return {
        "open_library_id": external_id,
        "title": title,
        "author": _author_name(raw),
        "genre": genre,
        "year": _year(raw),
        "cover_url": f"{COVERS_BASE}/{cover}-L.jpg" if cover else None,
        # Количество экземпляров — уже библиотечные данные, а не Open Library.
        "total_copies": 2 + (index % 3),
        "_topics": _topics(raw),
    }


def _fallback_description(genre: str, topics: list[str]) -> str:
    parts = [f"Произведение в жанре «{genre}»."]
    if topics:
        parts.append("Темы: " + "; ".join(topics[:3]) + ".")
    parts.append(
        "Аннотация Open Library для этого издания пока не заполнена — "
        "вы можете дополнить описание в админ-панели."
    )
    return " ".join(parts)


def _fetch_description(book: dict, timeout: float) -> str:
    """Получить описание произведения; при ошибке вернуть осмысленный текст."""

    url = f"{OPEN_LIBRARY_BASE}/works/{book['open_library_id']}.json"
    try:
        payload = _get_json(url, timeout)
        description = _extract_description(payload.get("description"))
        if description:
            return description
    except (requests.RequestException, ParserError) as exc:
        print(
            f"  ! не удалось получить описание {book['open_library_id']}: {exc}",
            file=sys.stderr,
        )
    return _fallback_description(book["genre"], book.get("_topics", []))


def _fetch_subject(slug: str, fetch: int, timeout: float) -> list[dict]:
    url = f"{OPEN_LIBRARY_BASE}/subjects/{slug}.json?limit={max(1, min(fetch, 100))}"
    try:
        payload = _get_json(url, timeout)
    except (requests.RequestException, ParserError) as exc:
        print(f"  ! подборка «{slug}» недоступна: {exc}", file=sys.stderr)
        return []
    works = payload.get("works") or []
    return [work for work in works if isinstance(work, dict)][:fetch]


def fetch_books(limit: int = DEFAULT_LIMIT, timeout: float = 30.0) -> list[dict]:
    """Скачать до `limit` книг из тематических подборок Open Library.

    Книги берутся по кругу из всех жанров, дубликаты по id и паре
    «название + автор» отбрасываются. Затем параллельно запрашиваются
    аннотации произведений (до 6 одновременных запросов).
    """

    if not MIN_LIMIT <= limit <= MAX_LIMIT:
        raise ValueError(f"limit должен быть от {MIN_LIMIT} до {MAX_LIMIT}.")

    queues: list[list[dict]] = []
    genres: list[str] = []
    accessible_collections = 0
    for slug, genre, fetch in SUBJECT_COLLECTIONS:
        print(f"Запрашиваю подборку Open Library: {slug} ({genre})…")
        works = _fetch_subject(slug, fetch, timeout)
        if works:
            accessible_collections += 1
        queues.append(works)
        genres.append(genre)

    if accessible_collections == 0:
        raise ParserError(
            "Ни одна подборка Open Library не ответила. Проверьте интернет-соединение "
            "или запустите: python parser.py --offline (загрузит сохранённый снимок)."
        )

    positions = [0] * len(queues)
    seen_keys: set[str] = set()
    seen_titles: set[tuple[str, str]] = set()
    selected: list[dict] = []

    # Берём по одной книге из каждой подборки за проход — так жанры
    # представлены равномерно, даже если лимит меньше суммы подборок.
    while len(selected) < limit:
        progressed = False
        for queue_index, works in enumerate(queues):
            while positions[queue_index] < len(works):
                raw = works[positions[queue_index]]
                positions[queue_index] += 1
                candidate = _candidate_from_work(raw, genres[queue_index], len(selected))
                if candidate is None:
                    continue
                title_key = (candidate["title"].casefold(), candidate["author"].casefold())
                if candidate["open_library_id"] in seen_keys or title_key in seen_titles:
                    continue
                seen_keys.add(candidate["open_library_id"])
                seen_titles.add(title_key)
                selected.append(candidate)
                progressed = True
                break
            if len(selected) >= limit:
                break
        if not progressed:
            break

    if not selected:
        raise ParserError("Open Library ответил, но в подборках не нашлось книг с названием и автором.")

    print(f"Получено произведений: {len(selected)}. Загружаю аннотации…")
    with ThreadPoolExecutor(max_workers=6) as executor:
        descriptions = list(
            executor.map(lambda item: _fetch_description(item, timeout), selected)
        )

    books: list[dict] = []
    for index, (candidate, description) in enumerate(zip(selected, descriptions)):
        candidate = dict(candidate)
        candidate.pop("_topics", None)
        candidate["description"] = description
        candidate["total_copies"] = 2 + (index % 3)
        books.append(candidate)
    return books


def save_snapshot(books: list[dict], output: Path = DEFAULT_OUTPUT) -> Path:
    """Сохранить снимок книг в JSON (UTF-8, читаемый для человека)."""

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "source": "Open Library (https://openlibrary.org)",
        "endpoints": ["/subjects/{slug}.json", "/works/{id}.json"],
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "count": len(books),
        "books": books,
    }
    if any(book.get("original_title") for book in books):
        payload["localization"] = "ru"
    with output.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    return output


def load_snapshot(path: Path = DEFAULT_OUTPUT) -> list[dict]:
    """Прочитать снимок книг, сохранённый ранее."""

    path = Path(path)
    if not path.exists():
        raise ParserError(
            f"Снимок не найден: {path}. Запустите python parser.py (нужен интернет)."
        )
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if isinstance(payload, dict):
        books = payload.get("books", [])
    elif isinstance(payload, list):
        books = payload
    else:
        raise ParserError("Некорректный формат снимка книг.")
    if not isinstance(books, list) or not books:
        raise ParserError("Снимок книг пуст.")
    return [book for book in books if isinstance(book, dict)]


def load_books_into_db(books: Iterable[dict]) -> tuple[int, int]:
    """Создать/обновить книги в library.db. Возвращает (создано, обновлено)."""

    # Импорты внутри функции: модуль parser можно использовать как библиотеку,
    # не создавая приложение и не открывая базу до вызова этой функции.
    from sqlalchemy.exc import SQLAlchemyError

    from app import create_app
    from extensions import db
    from services import BookService, ValidationError

    application = create_app(config_overrides={"AUTO_SEED": False})
    books = apply_localization(books)
    created = updated = 0
    with application.app_context():
        for book in books:
            try:
                _, is_new = BookService.upsert_from_external(book)
            except (ValidationError, SQLAlchemyError) as exc:
                db.session.rollback()
                print(
                    f"  ! пропущена книга {book.get('title', '?')!r}: {exc}",
                    file=sys.stderr,
                )
                continue
            if is_new:
                created += 1
            else:
                updated += 1
    return created, updated


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Загрузка книг из Open Library в каталог библиотеки."
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_LIMIT,
        help=f"Сколько книг загрузить из сети, от {MIN_LIMIT} до {MAX_LIMIT} (по умолчанию {DEFAULT_LIMIT}).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="Путь к JSON-снимку (по умолчанию data/open_library_books.json).",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Не обращаться к Open Library, взять готовый снимок.",
    )
    parser.add_argument(
        "--no-db",
        action="store_true",
        help="Не загружать книги в library.db (только снимок / проверка).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="Таймаут одного HTTP-запроса в секундах (по умолчанию 30).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(argv)
    if not MIN_LIMIT <= args.limit <= MAX_LIMIT:
        print(
            f"Ошибка: --limit должен быть от {MIN_LIMIT} до {MAX_LIMIT}.",
            file=sys.stderr,
        )
        return 2
    if args.timeout <= 0:
        print("Ошибка: --timeout должен быть положительным числом.", file=sys.stderr)
        return 2

    try:
        if args.offline:
            books = load_snapshot(args.output)
            print(f"Офлайн-режим: прочитано книг из снимка: {len(books)}.")
        else:
            books = fetch_books(limit=args.limit, timeout=args.timeout)
            books = apply_localization(books)
            output = save_snapshot(books, args.output)
            print(f"Снимок сохранён: {output}. Книг в снимке: {len(books)}.")
    except (ParserError, ValueError) as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 1
    except requests.RequestException as exc:
        print(
            f"Сетевая ошибка при обращении к Open Library: {exc}\n"
            "Проверьте подключение или запустите: python parser.py --offline",
            file=sys.stderr,
        )
        return 1

    if args.no_db:
        print("Книги в базу не загружались (--no-db).")
        return 0

    created, updated = load_books_into_db(books)
    print(
        f"База library.db обновлена: создано книг — {created}, "
        f"обновлено — {updated}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
