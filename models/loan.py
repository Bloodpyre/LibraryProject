"""Модель бронирования и очереди."""

from __future__ import annotations

from extensions import db
from .book import utcnow


ACTIVE_LOAN_STATUSES = ("waiting", "reserved")


class Loan(db.Model):
    __tablename__ = "loans"
    __table_args__ = (
        db.CheckConstraint(
            "status IN ('waiting', 'reserved', 'returned', 'cancelled')",
            name="ck_loans_status",
        ),
        db.Index("ix_loans_book_status_created", "book_id", "status", "created_at"),
        db.Index("ix_loans_user_status", "user_id", "status"),
    )

    STATUS_WAITING = "waiting"
    STATUS_RESERVED = "reserved"
    STATUS_RETURNED = "returned"
    STATUS_CANCELLED = "cancelled"

    STATUS_LABELS = {
        STATUS_WAITING: "В очереди",
        STATUS_RESERVED: "Забронирована",
        STATUS_RETURNED: "Возвращена",
        STATUS_CANCELLED: "Отменена",
    }
    STATUS_BADGE_CLASSES = {
        STATUS_WAITING: "status-waiting",
        STATUS_RESERVED: "status-reserved",
        STATUS_RETURNED: "status-returned",
        STATUS_CANCELLED: "status-cancelled",
    }

    id = db.Column(db.Integer, primary_key=True)
    book_id = db.Column(
        db.Integer,
        db.ForeignKey("books.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status = db.Column(db.String(20), nullable=False, default=STATUS_WAITING, index=True)

    # created_at         — когда читатель встал в очередь / оформил бронь
    # reserved_at        — когда экземпляр был закреплён за читателем
    # due_date           — срок, до которого книгу нужно вернуть
    # returned_at        — фактическая дата возврата
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    reserved_at = db.Column(db.DateTime, nullable=True)
    due_date = db.Column(db.DateTime, nullable=True)
    returned_at = db.Column(db.DateTime, nullable=True)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    book = db.relationship("Book", back_populates="loans")
    user = db.relationship("User", back_populates="loans")

    @property
    def status_label(self) -> str:
        return self.STATUS_LABELS.get(self.status, self.status)

    @property
    def status_badge_class(self) -> str:
        return self.STATUS_BADGE_CLASSES.get(self.status, "status-cancelled")

    @property
    def is_active(self) -> bool:
        return self.status in ACTIVE_LOAN_STATUSES

    @property
    def is_overdue(self) -> bool:
        return (
            self.status == self.STATUS_RESERVED
            and self.due_date is not None
            and self.due_date < utcnow()
        )

    def __repr__(self) -> str:
        return f"<Loan {self.id}: book={self.book_id}, user={self.user_id}, {self.status}>"
