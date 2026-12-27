from __future__ import annotations

from sqlalchemy import select

from extensions import db
from models import ROLE_READER, User


def _login(client, login, password, **extra):
    return client.post(
        "/login",
        data={"login": login, "password": password, **extra},
        follow_redirects=True,
    )


def test_register_hashes_password_and_forces_reader_role(client, app):
    response = client.post(
        "/register",
        data={
            "login": "  NewUser ",
            "password": "strong-pass",
            "confirm_password": "strong-pass",
            "role": "librarian",  # попытка подменить роль не должна сработать
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "Аккаунт создан".encode() in response.data

    user = db.session.scalar(select(User).where(User.login == "newuser"))
    assert user is not None
    assert user.role == ROLE_READER
    assert user.password_hash != "strong-pass"
    assert "strong-pass" not in user.password_hash
    assert user.check_password("strong-pass")
    assert not user.check_password("wrong-pass")

    duplicate = client.post(
        "/register",
        data={
            "login": "NEWUSER",
            "password": "another-pass",
            "confirm_password": "another-pass",
        },
    )
    assert duplicate.status_code == 200
    assert "Такой логин уже занят".encode() in duplicate.data
    assert len(db.session.scalars(select(User).where(User.login == "newuser")).all()) == 1


def test_register_rejects_mismatched_passwords(client, app):
    response = client.post(
        "/register",
        data={
            "login": "newreader",
            "password": "strong-pass",
            "confirm_password": "different-pass",
        },
    )
    assert response.status_code == 200
    assert "Пароли не совпадают".encode() in response.data
    assert db.session.scalar(select(User).where(User.login == "newreader")) is None


def test_login_logout_and_profile_access(client, users):
    anonymous = client.get("/profile")
    assert anonymous.status_code == 302
    assert "/login" in anonymous.headers["Location"]

    failed = _login(client, "reader", "wrong-password")
    assert failed.status_code == 200
    assert "Неверный логин или пароль".encode() in failed.data
    assert client.get("/profile").status_code == 302

    success = _login(client, "Reader", "reader12345")
    assert success.status_code == 200
    assert "С возвращением, reader!".encode() in success.data
    profile = client.get("/profile")
    assert profile.status_code == 200
    assert "reader".encode() in profile.data

    logout = client.post("/logout", follow_redirects=True)
    assert logout.status_code == 200
    assert client.get("/profile").status_code == 302


def test_login_next_redirect_is_validated(client, users, sample_books):
    safe = client.post(
        "/login",
        data={"login": "reader", "password": "reader12345", "next_url": "/profile"},
    )
    assert safe.status_code == 302
    assert safe.headers["Location"].endswith("/profile")
    client.post("/logout")

    evil = client.post(
        "/login",
        data={
            "login": "reader",
            "password": "reader12345",
            "next_url": "https://evil.example/steal",
        },
    )
    assert evil.status_code == 302
    assert evil.headers["Location"] == "/"
    client.post("/logout")

    protocol_relative = client.post(
        "/login",
        data={
            "login": "reader",
            "password": "reader12345",
            "next_url": "//evil.example/steal",
        },
    )
    assert protocol_relative.headers["Location"] == "/"


def test_admin_access_depends_on_role(client, users):
    anonymous = client.get("/admin/books")
    assert anonymous.status_code == 302
    assert "/login" in anonymous.headers["Location"]

    _login(client, "reader", "reader12345")
    assert client.get("/admin/books").status_code == 403
    assert client.get("/admin/book/add").status_code == 403
    client.post("/logout")

    _login(client, "librarian", "librarian12345")
    page = client.get("/admin/books")
    assert page.status_code == 200
    assert "Управление фондом".encode() in page.data
    assert client.get("/admin/").status_code == 302
