"""Бизнес-логика бронирования, очереди и возврата книг."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta

from flask import current_app
from sqlalchemy import and_, func, or_, select

from extensions import db
from models import ACTIVE_LOAN_STATUSES, ROLE_LIBRARIAN, Book, Loan, User
from models.book import utcnow
from .errors import ConflictError, NotFoundError, PermissionDeniedError


class LoanService:
    """Брони, очередь и возвраты.

    Статусы брони:
      waiting   — читатель стоит в очереди, экземпляр ещё не закреплён;
      reserved  — экземпляр закреплён за читателем, available_copies уже уменьшен;
      returned  — книга возвращена;
      cancelled — бронь или место в очереди отменены.

    При возврате или отмене брони освободившийся экземпляр автоматически
    переходит к первому человеку в очереди.
    """

    # ---------- вспомогательные методы ----------

    @staticmethod
    def _period_days() -> int:
        return int(current_app.config.get("LOAN_PERIOD_DAYS", 14))

    @staticmethod
    def _get_loan(loan_id: int) -> Loan:
        loan = db.session.get(Loan, loan_id)
        if loan is None:
            raise NotFoundError("Бронь не найдена.")
        return loan

    @staticmethod
    def _check_access(actor, loan: Loan) -> None:
        """Владелец может управлять своей бронью, библиотекарь — любой."""

        if isinstance(actor, int):
            allowed = actor == loan.user_id
        else:
            actor_id = getattr(actor, "id", None)
            actor_role = getattr(actor, "role", None)
            allowed = actor_id == loan.user_id or actor_role == ROLE_LIBRARIAN
        if not allowed:
            raise PermissionDeniedError("Нельзя управлять чужой бронью.")

    @staticmethod
    def _promote_next(book: Book, now: datetime) -> Loan | None:
        """Закрепить освободившийся экземпляр за первым в очереди.

        Метод не делает commit(): транзакцией управляет вызывающий код.
        """

        if book.available_copies <= 0:
            return None
        next_loan = db.session.scalar(
            select(Loan)
            .where(
                Loan.book_id == book.id,
                Loan.status == Loan.STATUS_WAITING,
            )
            .order_by(Loan.created_at.asc(), Loan.id.asc())
            .limit(1)
        )
        if next_loan is None:
            return None

        book.available_copies -= 1
        next_loan.status = Loan.STATUS_RESERVED
        next_loan.reserved_at = now
        next_loan.due_date = now + timedelta(days=LoanService._period_days())
        next_loan.updated_at = now
        return next_loan

    @classmethod
    def promote_waiting(cls, book: Book, now: datetime | None = None) -> int:
        """Закрепить все доступные экземпляры за очередью (без commit)."""

        now = now or utcnow()
        promoted = 0
        while cls._promote_next(book, now) is not None:
            promoted += 1
        return promoted

    # ---------- основные операции ----------

    @staticmethod
    def reserve(book_id: int, user_id: int) -> Loan:
        """Забронировать книгу или встать в очередь, если копий нет."""

        book = db.session.get(Book, book_id)
        if book is None:
            raise NotFoundError("Книга не найдена.")
        user = db.session.get(User, user_id)
        if user is None:
            raise NotFoundError("Пользователь не найден.")

        existing = db.session.scalar(
            select(Loan)
            .where(
                Loan.book_id == book.id,
                Loan.user_id == user.id,
                Loan.status.in_(ACTIVE_LOAN_STATUSES),
            )
            .limit(1)
        )
        if existing is not None:
            if existing.status == Loan.STATUS_WAITING:
                raise ConflictError("Вы уже стоите в очереди на эту книгу.")
            raise ConflictError("Эта книга уже забронирована вами.")

        now = utcnow()
        if book.available_copies > 0:
            book.available_copies -= 1
            loan = Loan(
                book=book,
                user=user,
                status=Loan.STATUS_RESERVED,
                created_at=now,
                reserved_at=now,
                due_date=now + timedelta(days=LoanService._period_days()),
                updated_at=now,
            )
        else:
            loan = Loan(
                book=book,
                user=user,
                status=Loan.STATUS_WAITING,
                created_at=now,
                updated_at=now,
            )

        db.session.add(loan)
        db.session.commit()
        return loan

    @staticmethod
    def cancel(loan_id: int, actor) -> Loan:
        """Отменить бронь или выйти из очереди.

        actor — объект пользователя (владелец или библиотекарь) либо id владельца.
        """

        loan = LoanService._get_loan(loan_id)
        LoanService._check_access(actor, loan)

        if loan.status == Loan.STATUS_CANCELLED:
            raise ConflictError("Эта бронь уже отменена.")
        if loan.status == Loan.STATUS_RETURNED:
            raise ConflictError("Книга уже возвращена — отменять нечего.")

        now = utcnow()
        if loan.status == Loan.STATUS_RESERVED:
            book = loan.book
            loan.status = Loan.STATUS_CANCELLED
            loan.updated_at = now
            loan.due_date = None
            # Возвращаем экземпляр в фонд и сразу передаём его очереди.
            book.available_copies = min(book.total_copies, book.available_copies + 1)
            LoanService._promote_next(book, now)
        else:
            loan.status = Loan.STATUS_CANCELLED
            loan.updated_at = now

        db.session.commit()
        return loan

    @staticmethod
    def return_book(loan_id: int, actor) -> Loan:
        """Принять возврат забронированной книги и передать её следующему."""

        loan = LoanService._get_loan(loan_id)
        LoanService._check_access(actor, loan)

        if loan.status == Loan.STATUS_WAITING:
            raise ConflictError("Книга ещё не выдана: вы находитесь в очереди.")
        if loan.status != Loan.STATUS_RESERVED:
            raise ConflictError("Эту бронь нельзя вернуть: она уже закрыта.")

        now = utcnow()
        book = loan.book
        loan.status = Loan.STATUS_RETURNED
        loan.returned_at = now
        loan.updated_at = now
        book.available_copies = min(book.total_copies, book.available_copies + 1)
        LoanService._promote_next(book, now)
        db.session.commit()
        return loan

    # ---------- запросы для интерфейса ----------

    @staticmethod
    def get_queue_position(loan: Loan) -> int | None:
        """Позиция читателя в очереди (1 — первый) или None."""

        if loan.status != Loan.STATUS_WAITING:
            return None
        earlier = db.session.scalar(
            select(func.count(Loan.id)).where(
                Loan.book_id == loan.book_id,
                Loan.status == Loan.STATUS_WAITING,
                or_(
                    Loan.created_at < loan.created_at,
                    and_(Loan.created_at == loan.created_at, Loan.id <= loan.id),
                ),
            )
        )
        return int(earlier) if earlier else None

    @staticmethod
    def queue_length(book_id: int) -> int:
        return int(
            db.session.scalar(
                select(func.count(Loan.id)).where(
                    Loan.book_id == book_id,
                    Loan.status == Loan.STATUS_WAITING,
                )
            )
            or 0
        )

    @staticmethod
    def counts_by_book_ids(book_ids: Iterable[int]) -> dict[int, dict[str, int]]:
        """Активные брони и очередь по списку книг одним агрегирующим запросом.

        Используется в списке фонда админ-панели, чтобы не выполнять два
        отдельных COUNT-запроса для каждой строки (устранение N+1).
        """

        ids = sorted({int(book_id) for book_id in book_ids})
        result = {book_id: {Loan.STATUS_RESERVED: 0, Loan.STATUS_WAITING: 0} for book_id in ids}
        if not ids:
            return result

        rows = db.session.execute(
            select(Loan.book_id, Loan.status, func.count(Loan.id))
            .where(
                Loan.book_id.in_(ids),
                Loan.status.in_((Loan.STATUS_RESERVED, Loan.STATUS_WAITING)),
            )
            .group_by(Loan.book_id, Loan.status)
        ).all()
        for book_id, status, count in rows:
            result[int(book_id)][status] = int(count)
        return result

    @staticmethod
    def stats() -> dict[str, int]:
        """Статистика для админ-панели."""

        now = utcnow()
        return {
            "books_total": int(db.session.scalar(select(func.count(Book.id))) or 0),
            "copies_total": int(
                db.session.scalar(select(func.coalesce(func.sum(Book.total_copies), 0))) or 0
            ),
            "available_total": int(
                db.session.scalar(select(func.coalesce(func.sum(Book.available_copies), 0))) or 0
            ),
            "reserved_total": int(
                db.session.scalar(
                    select(func.count(Loan.id)).where(Loan.status == Loan.STATUS_RESERVED)
                )
                or 0
            ),
            "waiting_total": int(
                db.session.scalar(
                    select(func.count(Loan.id)).where(Loan.status == Loan.STATUS_WAITING)
                )
                or 0
            ),
            "overdue_total": int(
                db.session.scalar(
                    select(func.count(Loan.id)).where(
                        Loan.status == Loan.STATUS_RESERVED,
                        Loan.due_date.is_not(None),
                        Loan.due_date < now,
                    )
                )
                or 0
            ),
            "users_total": int(db.session.scalar(select(func.count(User.id))) or 0),
        }
