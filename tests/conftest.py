from __future__ import annotations

from types import SimpleNamespace

import pytest

from app import create_app
from extensions import db
from models import ROLE_LIBRARIAN, ROLE_READER, Book, User


@pytest.fixture()
def app(tmp_path):
    """Экземпляр приложения с отдельной временной SQLite-базой."""

    application = create_app(
        config_overrides={
            "TESTING": True,
            "SECRET_KEY": "test-secret-key",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
            "WTF_CSRF_ENABLED": False,
            "AUTO_SEED": False,
            "LOAN_PERIOD_DAYS": 14,
        }
    )
    context = application.app_context()
    context.push()
    yield application
    db.session.remove()
    db.drop_all()
    context.pop()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def users(app):
    reader = User(login="reader", role=ROLE_READER)
    reader.set_password("reader12345")
    other = User(login="other", role=ROLE_READER)
    other.set_password("other12345")
    librarian = User(login="librarian", role=ROLE_LIBRARIAN)
    librarian.set_password("librarian12345")
    db.session.add_all([reader, other, librarian])
    db.session.commit()
    return SimpleNamespace(reader=reader, other=other, librarian=librarian)


@pytest.fixture()
def sample_books(app):
    hobbit = Book(
        title="The Hobbit",
        author="J. R. R. Tolkien",
        genre="Фэнтези",
        description="Путешествие туда и обратно.",
        year=1937,
        total_copies=2,
        available_copies=2,
    )
    hobbit_ru = Book(
        title="The Hobbit. Хоббит, или Туда и обратно",
        author="Джон Толкин",
        genre="Фэнтези",
        description="Русское издание.",
        year=1976,
        total_copies=1,
        available_copies=1,
    )
    pride = Book(
        title="Pride and Prejudice",
        author="Jane Austen",
        genre="Классика",
        description="Роман нравов.",
        year=1813,
        total_copies=2,
        available_copies=2,
    )
    dune = Book(
        title="Dune",
        author="Frank Herbert",
        genre="Фантастика",
        description="Планета Арракис.",
        year=1965,
        total_copies=2,
        available_copies=2,
    )
    db.session.add_all([hobbit, hobbit_ru, pride, dune])
    db.session.commit()
    return SimpleNamespace(hobbit=hobbit, hobbit_ru=hobbit_ru, pride=pride, dune=dune)
