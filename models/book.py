"""Модель книги."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select

from extensions import db


def utcnow() -> datetime:
    """Наивное UTC-время: одинаково удобно для SQLite и шаблонов."""

    return datetime.now(timezone.utc).replace(tzinfo=None)


class Book(db.Model):
    __tablename__ = "books"

    id = db.Column(db.Integer, primary_key=True)
    open_library_id = db.Column(db.String(64), unique=True, nullable=True, index=True)
    title = db.Column(db.String(300), nullable=False, index=True)
    author = db.Column(db.String(200), nullable=False, default="Автор неизвестен")
    genre = db.Column(db.String(80), nullable=False, default="Без жанра", index=True)
    description = db.Column(db.Text, nullable=False, default="")
    cover_url = db.Column(db.String(500), nullable=True)
    year = db.Column(db.Integer, nullable=True)
    total_copies = db.Column(db.Integer, nullable=False, default=1)
    available_copies = db.Column(db.Integer, nullable=False, default=1)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    loans = db.relationship(
        "Loan",
        back_populates="book",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    @property
    def is_available(self) -> bool:
        return self.available_copies > 0

    @property
    def reserved_count(self) -> int:
        """Сколько экземпляров сейчас забронировано читателями."""

        from .loan import Loan

        return db.session.scalar(
            select(func.count(Loan.id)).where(
                Loan.book_id == self.id,
                Loan.status == Loan.STATUS_RESERVED,
            )
        ) or 0

    @property
    def waiting_count(self) -> int:
        """Сколько человек стоят в очереди на книгу."""

        from .loan import Loan

        return db.session.scalar(
            select(func.count(Loan.id)).where(
                Loan.book_id == self.id,
                Loan.status == Loan.STATUS_WAITING,
            )
        ) or 0

    def __repr__(self) -> str:
        return f"<Book {self.id}: {self.title!r}>"
