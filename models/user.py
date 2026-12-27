"""Модель пользователя и роли."""

from __future__ import annotations

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from extensions import db, login_manager
from .book import utcnow


ROLE_READER = "reader"
ROLE_LIBRARIAN = "librarian"
ROLES = (ROLE_READER, ROLE_LIBRARIAN)
ROLE_LABELS = {
    ROLE_READER: "Читатель",
    ROLE_LIBRARIAN: "Библиотекарь",
}


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    login = db.Column(db.String(50), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default=ROLE_READER)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    loans = db.relationship(
        "Loan",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    @property
    def is_librarian(self) -> bool:
        return self.role == ROLE_LIBRARIAN

    @property
    def role_label(self) -> str:
        return ROLE_LABELS.get(self.role, self.role)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def __repr__(self) -> str:
        return f"<User {self.id}: {self.login!r} ({self.role})>"


@login_manager.user_loader
def load_user(user_id: str):
    try:
        return db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return None
