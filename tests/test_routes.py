from __future__ import annotations

import re

from sqlalchemy import select

from app import create_app
from extensions import db
from models import Book, Loan, User
from services import LoanService


def _login(client, login, password):
    return client.post(
        "/login",
        data={"login": login, "password": password},
        follow_redirects=True,
    )


def test_public_pages_render_and_missing_book_returns_404(client, sample_books):
    assert client.get("/").status_code == 200
    search_page = client.get("/search?q=hobbit&sort=title")
    assert search_page.status_code == 200
    assert b"The Hobbit" in search_page.data
    assert "Хоббит".encode() in search_page.data

    detail = client.get(f"/book/{sample_books.hobbit.id}")
    assert detail.status_code == 200
    assert b"The Hobbit" in detail.data
    assert "J. R. R. Tolkien".encode() in detail.data

    missing = client.get("/book/99999")
    assert missing.status_code == 404
    assert "Такой страницы нет".encode() in missing.data


def test_reader_books_and_cancels_then_other_joins_queue(client, users, sample_books):
    book = sample_books.hobbit_ru  # один экземпляр
    _login(client, "reader", "reader12345")

    reserved = client.post(
        f"/reserve/{book.id}",
        data={"next": f"/book/{book.id}"},
        follow_redirects=True,
    )
    assert reserved.status_code == 200
    assert "забронирована".encode() in reserved.data
    db.session.refresh(book)
    assert book.available_copies == 0

    profile = client.get("/profile")
    assert "Забронирована".encode() in profile.data
    assert book.title.encode() in profile.data

    # Повторная бронь через HTTP не создаёт дубль.
    repeated = client.post(f"/reserve/{book.id}", follow_redirects=True)
    assert repeated.status_code == 200
    assert "уже забронирована".encode() in repeated.data
    assert db.session.scalar(select(Loan).where(Loan.book_id == book.id)) is not None
    client.post("/logout")

    _login(client, "other", "other12345")
    detail = client.get(f"/book/{book.id}")
    assert "Встать в очередь".encode() in detail.data
    queued = client.post(f"/reserve/{book.id}", follow_redirects=True)
    assert queued.status_code == 200
    assert "Вы встали в очередь".encode() in queued.data

    profile = client.get("/profile")
    assert "В очереди".encode() in profile.data
    assert "Место в очереди".encode() in profile.data
    detail = client.get(f"/book/{book.id}")
    assert "Вы в очереди".encode() in detail.data

    loan = db.session.scalar(
        select(Loan).where(Loan.book_id == book.id, Loan.status == Loan.STATUS_WAITING)
    )
    cancelled = client.post(
        f"/cancel/{loan.id}", data={"next": "/profile"}, follow_redirects=True
    )
    assert cancelled.status_code == 200
    assert "отменена".encode() in cancelled.data
    db.session.refresh(loan)
    assert loan.status == Loan.STATUS_CANCELLED
    assert client.get("/profile").status_code == 200


def test_returning_book_promotes_queue_through_service_and_ui(client, users, sample_books):
    book = sample_books.hobbit_ru
    first = LoanService.reserve(book.id, users.reader.id)
    second = LoanService.reserve(book.id, users.other.id)

    _login(client, "reader", "reader12345")
    returned = client.post(
        f"/return/{first.id}",
        data={"next": "/profile"},
        follow_redirects=True,
    )
    assert returned.status_code == 200
    assert "возвращена в фонд".encode() in returned.data
    db.session.refresh(first)
    db.session.refresh(second)
    assert first.status == Loan.STATUS_RETURNED
    assert second.status == Loan.STATUS_RESERVED
    assert "История заявок".encode() in client.get("/profile").data
    client.post("/logout")

    _login(client, "other", "other12345")
    profile = client.get("/profile")
    assert "Забронирована".encode() in profile.data
    assert "Вернуть книгу".encode() in profile.data


def test_reader_cannot_manage_someone_elses_loan(client, users, sample_books):
    loan = LoanService.reserve(sample_books.hobbit_ru.id, users.reader.id)
    _login(client, "other", "other12345")
    assert client.post(f"/cancel/{loan.id}").status_code == 403
    assert client.post(f"/return/{loan.id}").status_code == 403
    db.session.refresh(loan)
    assert loan.status == Loan.STATUS_RESERVED


def test_admin_creates_edits_and_deletes_book(client, users, sample_books):
    _login(client, "librarian", "librarian12345")

    invalid = client.post(
        "/admin/book/add",
        data={"title": "", "author": "", "genre": "", "total_copies": "2"},
    )
    assert invalid.status_code == 200
    assert "Укажите название книги".encode() in invalid.data

    created = client.post(
        "/admin/book/add",
        data={
            "title": "Новая книга",
            "author": "Иван Автор",
            "genre": "Проза",
            "description": "Описание для каталога.",
            "cover_url": "",
            "year": "2024",
            "total_copies": "3",
        },
        follow_redirects=True,
    )
    assert created.status_code == 200
    assert "добавлена в фонд".encode() in created.data

    book = db.session.scalar(select(Book).where(Book.title == "Новая книга"))
    assert book is not None
    assert book.total_copies == book.available_copies == 3
    assert client.get(f"/admin/book/{book.id}/edit").status_code == 200

    edited = client.post(
        f"/admin/book/{book.id}/edit",
        data={
            "title": "Обновлённая книга",
            "author": "Иван Автор",
            "genre": "Проза",
            "description": "Новое описание.",
            "cover_url": "https://example.com/cover.jpg",
            "year": "2025",
            "total_copies": "5",
        },
        follow_redirects=True,
    )
    assert edited.status_code == 200
    assert "сохранены".encode() in edited.data
    db.session.refresh(book)
    assert book.title == "Обновлённая книга"
    assert book.available_copies == book.total_copies == 5
    assert book.cover_url == "https://example.com/cover.jpg"

    deleted = client.post(f"/admin/book/{book.id}/delete", follow_redirects=True)
    assert deleted.status_code == 200
    assert "удалена из фонда".encode() in deleted.data
    assert db.session.get(Book, book.id) is None


def test_admin_cannot_delete_book_with_active_loan(client, users, sample_books):
    book = sample_books.hobbit_ru
    loan = LoanService.reserve(book.id, users.reader.id)
    _login(client, "librarian", "librarian12345")

    blocked = client.post(f"/admin/book/{book.id}/delete", follow_redirects=True)
    assert blocked.status_code == 200
    assert "Нельзя удалить книгу".encode() in blocked.data
    assert db.session.get(Book, book.id) is not None

    LoanService.cancel(loan.id, users.reader)
    allowed = client.post(f"/admin/book/{book.id}/delete", follow_redirects=True)
    assert allowed.status_code == 200
    assert db.session.get(Book, book.id) is None


def test_admin_edit_cannot_reduce_copies_below_reserved(client, users, sample_books):
    book = sample_books.hobbit  # два экземпляра
    LoanService.reserve(book.id, users.reader.id)
    LoanService.reserve(book.id, users.other.id)
    _login(client, "librarian", "librarian12345")
    response = client.post(
        f"/admin/book/{book.id}/edit",
        data={
            "title": book.title,
            "author": book.author,
            "genre": book.genre,
            "total_copies": "1",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "Нельзя уменьшить фонд".encode() in response.data
    db.session.refresh(book)
    assert book.total_copies == 2 and book.reserved_count == 2


def test_csrf_is_enforced_for_post_requests(tmp_path):
    application = create_app(
        config_overrides={
            "TESTING": True,
            "SECRET_KEY": "csrf-test",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'csrf.db').as_posix()}",
            "WTF_CSRF_ENABLED": True,
            "AUTO_SEED": False,
        }
    )
    client = application.test_client()
    login_page = client.get("/login").get_data(as_text=True)
    token_match = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', login_page)
    assert token_match is not None

    with application.app_context():
        user = User(login="csrfuser", role="reader")
        user.set_password("csrf-pass")
        db.session.add(user)
        db.session.commit()

    without_token = client.post(
        "/login",
        data={"login": "csrfuser", "password": "csrf-pass"},
        follow_redirects=True,
    )
    assert without_token.status_code == 200
    assert "защитного токена".encode() in without_token.data
    assert client.get("/profile").status_code == 302

    with_token = client.post(
        "/login",
        data={
            "login": "csrfuser",
            "password": "csrf-pass",
            "csrf_token": token_match.group(1),
        },
        follow_redirects=True,
    )
    assert with_token.status_code == 200
    assert client.get("/profile").status_code == 200
