"""Операции с фондом книг (создание, редактирование, удаление)."""

from __future__ import annotations

from urllib.parse import urlsplit

from sqlalchemy import func, select

from extensions import db
from models import Book, Loan
from models.book import utcnow
from .errors import ConflictError, NotFoundError, ValidationError
from .loan_service import LoanService


class BookService:
    """CRUD книг с контролем количества экземпляров."""

    @staticmethod
    def get(book_id: int) -> Book:
        book = db.session.get(Book, book_id)
        if book is None:
            raise NotFoundError("Книга не найдена.")
        return book

    @staticmethod
    def _text(data, key: str) -> str:
        value = data.get(key)
        if value is None:
            return ""
        return str(value).strip()

    @staticmethod
    def _parse_copies(value) -> int:
        if value is None or value == "":
            return 1
        try:
            copies = int(value)
        except (TypeError, ValueError) as exc:
            raise ValidationError("Количество экземпляров должно быть целым числом.") from exc
        if copies < 1 or copies > 100:
            raise ValidationError("Количество экземпляров должно быть от 1 до 100.")
        return copies

    @staticmethod
    def _validated_values(data) -> dict:
        title = BookService._text(data, "title")
        if not title:
            raise ValidationError("Укажите название книги.")
        if len(title) > 300:
            raise ValidationError("Название книги не должно превышать 300 символов.")

        author = BookService._text(data, "author") or "Автор неизвестен"
        if len(author) > 200:
            raise ValidationError("Имя автора не должно превышать 200 символов.")

        genre = BookService._text(data, "genre") or "Без жанра"
        if len(genre) > 80:
            raise ValidationError("Название жанра не должно превышать 80 символов.")

        description = BookService._text(data, "description")
        if len(description) > 5000:
            raise ValidationError("Описание не должно превышать 5000 символов.")

        cover_url = BookService._text(data, "cover_url") or None
        if cover_url:
            if len(cover_url) > 500:
                raise ValidationError("Ссылка на обложку не должна превышать 500 символов.")
            parsed = urlsplit(cover_url)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise ValidationError(
                    "Ссылка на обложку должна начинаться с http:// или https://."
                )

        raw_year = data.get("year")
        year = None
        if raw_year is not None and raw_year != "":
            try:
                year = int(raw_year)
            except (TypeError, ValueError) as exc:
                raise ValidationError("Год издания должен быть целым числом.") from exc
            max_year = utcnow().year + 1
            if year < 1 or year > max_year:
                raise ValidationError(f"Год издания должен быть от 1 до {max_year}.")

        total_copies = BookService._parse_copies(data.get("total_copies"))

        return {
            "title": title,
            "author": author,
            "genre": genre,
            "description": description,
            "cover_url": cover_url,
            "year": year,
            "total_copies": total_copies,
        }

    @staticmethod
    def _apply_metadata(book: Book, values: dict) -> None:
        for field in ("title", "author", "genre", "description", "cover_url", "year"):
            setattr(book, field, values[field])

    @staticmethod
    def create(data) -> Book:
        values = BookService._validated_values(data)
        book = Book(
            **{key: values[key] for key in ("title", "author", "genre", "description", "cover_url", "year")},
            total_copies=values["total_copies"],
            available_copies=values["total_copies"],
        )
        db.session.add(book)
        db.session.commit()
        return book

    @staticmethod
    def update(book_id: int, data) -> Book:
        book = BookService.get(book_id)
        values = BookService._validated_values(data)
        new_total = values.pop("total_copies")

        reserved = book.reserved_count
        if new_total < reserved:
            raise ValidationError(
                f"Нельзя уменьшить фонд ниже числа действующих броней ({reserved}). "
                "Дождитесь возврата книг или отмените брони."
            )

        BookService._apply_metadata(book, values)
        book.total_copies = new_total
        # Свободные экземпляры всегда вычисляются из общего числа и броней.
        book.available_copies = new_total - reserved
        db.session.flush()

        # Если библиотекарь добавил экземпляры, они сразу уходят людям из очереди.
        LoanService.promote_waiting(book)
        db.session.commit()
        return book

    @staticmethod
    def delete(book_id: int) -> None:
        book = BookService.get(book_id)
        active = (
            db.session.scalar(
                select(func.count(Loan.id)).where(
                    Loan.book_id == book.id,
                    Loan.status.in_(("waiting", "reserved")),
                )
            )
            or 0
        )
        if active:
            raise ConflictError(
                "Нельзя удалить книгу: есть действующие брони или очередь "
                f"({active}). Сначала закройте их."
            )
        db.session.delete(book)
        db.session.commit()

    @staticmethod
    def upsert_from_external(data) -> tuple[Book, bool]:
        """Создать или обновить книгу из парсера Open Library.

        Возвращает (книга, создана_ли_новая). Количество экземпляров
        у существующей книги не меняется — это данные библиотеки.
        """

        external_id = BookService._text(data, "open_library_id")
        if not external_id:
            raise ValidationError("У внешней книги отсутствует open_library_id.")
        if len(external_id) > 64:
            raise ValidationError("Слишком длинный open_library_id.")

        values = BookService._validated_values(data)
        existing = db.session.scalar(
            select(Book).where(Book.open_library_id == external_id)
        )
        if existing is not None:
            values.pop("total_copies")
            BookService._apply_metadata(existing, values)
            db.session.commit()
            return existing, False

        total = values.pop("total_copies")
        book = Book(
            open_library_id=external_id,
            **values,
            total_copies=total,
            available_copies=total,
        )
        db.session.add(book)
        db.session.commit()
        return book, True
