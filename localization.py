"""Русская локализация книг из Open Library.

Файл data/ru_localization.json хранит для каждого произведения Open Library
русское название, оригинальное название и русское описание. Локализация
применяется при первичном наполнении базы, при повторном запуске парсера и
при обновлении уже существующих книг — поэтому перевод не теряется.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_LOCALIZATION_PATH = BASE_DIR / "data" / "ru_localization.json"


def load_localizations(path: Path = DEFAULT_LOCALIZATION_PATH) -> dict[str, dict[str, str]]:
    """Прочитать файл локализации и вернуть словарь по open_library_id."""

    path = Path(path)
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    items = payload.get("books", []) if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        raise ValueError("Файл локализации должен содержать список books.")

    localizations: dict[str, dict[str, str]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        external_id = str(item.get("open_library_id") or "").strip()
        title_ru = str(item.get("title_ru") or "").strip()
        if not external_id or not title_ru:
            continue
        localizations[external_id] = {
            "title_ru": title_ru,
            "original_title": str(item.get("original_title") or "").strip(),
            "description_ru": str(item.get("description_ru") or "").strip(),
        }
    return localizations


def localized_title(title_ru: str, original_title: str) -> str:
    """Собрать название вида «Русское название / Original title».

    Для произведений, изначально написанных по-русски, оригинал совпадает
    с русским названием — в этом случае дублировать его через слэш не нужно.
    """

    title_ru = (title_ru or "").strip()
    original_title = (original_title or "").strip()
    if not title_ru:
        return original_title
    if not original_title or title_ru.casefold() == original_title.casefold():
        return title_ru
    return f"{title_ru} / {original_title}"


def localize_book(book: dict, localizations: dict[str, dict[str, str]]) -> dict:
    """Вернуть копию книги с русским названием и описанием, если перевод есть."""

    external_id = str(book.get("open_library_id") or "").strip()
    entry = localizations.get(external_id)
    if not entry:
        return dict(book)

    original_title = entry["original_title"] or str(book.get("title") or "").strip()
    localized = dict(book)
    localized["title"] = localized_title(entry["title_ru"], original_title)
    localized["original_title"] = original_title
    if entry["description_ru"]:
        localized["description"] = entry["description_ru"]
    return localized


def apply_localization(
    books: Iterable[dict],
    path: Path = DEFAULT_LOCALIZATION_PATH,
    localization_map: dict[str, dict[str, str]] | None = None,
) -> list[dict]:
    """Применить переводы к списку книг. Книги без перевода остаются как есть."""

    mapping = localization_map if localization_map is not None else load_localizations(path)
    return [localize_book(dict(book), mapping) for book in books]
