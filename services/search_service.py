"""Поиск и выборки книг."""

from __future__ import annotations

import re

from sqlalchemy import case, func, select

from extensions import db
from models import Book


class SearchService:
    """Логика поиска по названию, автору и жанру."""

    SORT_OPTIONS = (
        ("relevance", "По релевантности"),
        ("new", "Сначала новые"),
        ("title", "По названию"),
        ("available", "Сначала доступные"),
    )
    ALLOWED_SORTS = {value for value, _label in SORT_OPTIONS}

    @staticmethod
    def search(
        query: str = "",
        genre: str = "",
        only_available: bool = False,
        sort: str = "relevance",
        page: int = 1,
        per_page: int = 12,
    ):
        """Вернуть страницу результатов поиска (Flask-SQLAlchemy Pagination).

        Запрос разбивается на слова. Каждое слово должно встретиться хотя бы
        в одном из трёх полей: title, author или genre. Поэтому запрос
        «tolkien hobbit» находит книгу, даже если слова стоят в разных полях.
        """

        stmt = select(Book)
        query = (query or "").strip()[:200]
        genre = (genre or "").strip()[:80]

        terms = [term for term in re.split(r"\s+", query.lower()) if term]
        for term in terms:
            stmt = stmt.where(
                Book.title.icontains(term, autoescape=True)
                | Book.author.icontains(term, autoescape=True)
                | Book.genre.icontains(term, autoescape=True)
            )

        if genre:
            stmt = stmt.where(func.lower(Book.genre) == genre.lower())
        if only_available:
            stmt = stmt.where(Book.available_copies > 0)

        sort = (sort or "relevance").strip().lower()
        if sort not in SearchService.ALLOWED_SORTS:
            sort = "relevance"

        if sort == "title":
            stmt = stmt.order_by(func.lower(Book.title).asc(), Book.id.asc())
        elif sort == "available":
            stmt = stmt.order_by(Book.available_copies.desc(), Book.title.asc(), Book.id.asc())
        elif sort == "new":
            stmt = stmt.order_by(Book.created_at.desc(), Book.id.desc())
        elif query:
            # Релевантность: совпадение в названии важнее автора и жанра.
            stmt = stmt.order_by(
                case(
                    (Book.title.istartswith(query, autoescape=True), 0),
                    (Book.title.icontains(query, autoescape=True), 1),
                    (Book.author.icontains(query, autoescape=True), 2),
                    else_=3,
                ),
                func.lower(Book.title).asc(),
                Book.id.asc(),
            )
        else:
            stmt = stmt.order_by(Book.created_at.desc(), Book.id.desc())

        try:
            page = max(1, int(page))
        except (TypeError, ValueError):
            page = 1
        try:
            per_page = max(1, min(int(per_page), 60))
        except (TypeError, ValueError):
            per_page = 12

        return db.paginate(stmt, page=page, per_page=per_page, error_out=False)

    @staticmethod
    def genres() -> list[str]:
        """Список жанров для фильтра и подсказок в форме."""

        values = db.session.scalars(
            select(Book.genre).where(Book.genre.is_not(None), Book.genre != "").distinct()
        ).all()
        return sorted(values, key=str.casefold)

    @staticmethod
    def summary() -> dict[str, int]:
        """Небольшая сводка для главной страницы."""

        books_total = db.session.scalar(select(func.count(Book.id))) or 0
        copies_total = (
            db.session.scalar(select(func.coalesce(func.sum(Book.total_copies), 0))) or 0
        )
        available_total = (
            db.session.scalar(select(func.coalesce(func.sum(Book.available_copies), 0))) or 0
        )
        return {
            "books_total": int(books_total),
            "copies_total": int(copies_total),
            "available_total": int(available_total),
            "genres_total": len(SearchService.genres()),
        }

    @staticmethod
    def featured(limit: int = 3) -> list[Book]:
        """Книги с обложками для декоративной подборки на главной."""

        books = list(
            db.session.scalars(
                select(Book)
                .where(Book.cover_url.is_not(None), Book.cover_url != "")
                .order_by(Book.id.asc())
                .limit(limit)
            ).all()
        )
        if len(books) < limit:
            selected_ids = [book.id for book in books]
            extra_stmt = select(Book).order_by(Book.id.asc()).limit(limit - len(books))
            if selected_ids:
                extra_stmt = extra_stmt.where(Book.id.not_in(selected_ids))
            books.extend(db.session.scalars(extra_stmt).all())
        return books[:limit]

    @staticmethod
    def related(book: Book, limit: int = 3) -> list[Book]:
        """Другие книги того же жанра для карточки книги."""

        if not book.genre:
            return []
        return list(
            db.session.scalars(
                select(Book)
                .where(
                    func.lower(Book.genre) == book.genre.lower(),
                    Book.id != book.id,
                )
                .order_by(Book.available_copies.desc(), Book.created_at.desc(), Book.id.desc())
                .limit(limit)
            ).all()
        )
