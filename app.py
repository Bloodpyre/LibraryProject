"""Точка входа и фабрика Flask-приложения «Библиотека».

Запуск для разработки:
    python app.py

Flask CLI (команды ниже описаны в README):
    flask --app app run
    flask --app app seed --force
    flask --app app reset-db --yes
    flask --app app create-user
"""

from __future__ import annotations

import os
import re

import click
from flask import Flask, flash, redirect, render_template, request, url_for
from flask_wtf.csrf import CSRFError
from sqlalchemy import select

from config import Config
from extensions import csrf, db, login_manager
from models import ROLE_LABELS, ROLE_LIBRARIAN, ROLE_READER, ROLES, Loan, User
from routes import register_blueprints
from routes.utils import is_safe_url


def _register_template_helpers(app: Flask) -> None:
    @app.template_filter("ru_date")
    def ru_date(value):
        if value is None:
            return "—"
        return value.strftime("%d.%m.%Y")

    @app.template_filter("ru_datetime")
    def ru_datetime(value):
        if value is None:
            return "—"
        return value.strftime("%d.%m.%Y, %H:%M")

    @app.context_processor
    def inject_globals():
        return {
            "ROLE_LABELS": ROLE_LABELS,
            "LOAN_STATUS_LABELS": Loan.STATUS_LABELS,
            "ROLE_LIBRARIAN": ROLE_LIBRARIAN,
        }


def _register_error_handlers(app: Flask) -> None:
    @app.errorhandler(403)
    def forbidden(_error):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("errors/404.html"), 404

    @app.errorhandler(CSRFError)
    def csrf_error(_error):
        flash("Форма устарела или была отправлена без защитного токена. Попробуйте ещё раз.", "warning")
        referrer = request.referrer
        if referrer and is_safe_url(referrer):
            return redirect(referrer)
        return redirect(url_for("main.index"))


def _register_cli(app: Flask) -> None:
    @app.cli.command("init-db")
    def init_db_command():
        """Создать таблицы и наполнить пустую базу."""

        db.create_all()
        from services.seed_service import seed_database

        stats = seed_database()
        click.echo(
            f"База готова. Добавлено книг: {stats['books_created']}, "
            f"пользователей: {stats['users_created']}."
        )

    @app.cli.command("seed")
    @click.option(
        "--force",
        is_flag=True,
        help="Заменить книги текущим снимком data/open_library_books.json.",
    )
    def seed_command(force: bool):
        """Загрузить книги из снимка Open Library."""

        from services.seed_service import seed_database

        try:
            stats = seed_database(force_books=force)
        except FileNotFoundError as exc:
            raise click.ClickException(str(exc)) from exc
        if force:
            click.echo(f"Удалено старых книг: {stats['books_deleted']}.")
        click.echo(
            f"Добавлено книг: {stats['books_created']}, "
            f"пользователей: {stats['users_created']}."
        )

    @app.cli.command("reset-db")
    @click.option(
        "--yes",
        is_flag=True,
        help="Подтвердить удаление всех пользователей, книг и броней.",
    )
    def reset_db_command(yes: bool):
        """Удалить базу и создать её заново из снимка."""

        if not yes:
            raise click.UsageError(
                "Команда удалит все данные. Добавьте --yes, если действительно хотите сбросить базу."
            )
        from services.seed_service import seed_database

        db.drop_all()
        db.create_all()
        stats = seed_database(force_books=True)
        click.echo(
            f"База пересоздана. Книг: {stats['books_created']}, "
            f"пользователей: {stats['users_created']}."
        )

    @app.cli.command("create-user")
    @click.option("--login", prompt="Логин")
    @click.option(
        "--password",
        prompt="Пароль",
        hide_input=True,
        confirmation_prompt=True,
    )
    @click.option(
        "--role",
        type=click.Choice(ROLES),
        default=ROLE_READER,
        show_default=True,
        help="Роль пользователя.",
    )
    def create_user_command(login: str, password: str, role: str):
        """Создать читателя или библиотекаря из командной строки."""

        normalized = (login or "").strip().lower()
        if not re.fullmatch(r"[A-Za-z0-9_.-]{3,30}", normalized):
            raise click.ClickException(
                "Логин: от 3 до 30 латинских букв, цифр, точек, дефисов или подчёркиваний."
            )
        if len(password) < 6:
            raise click.ClickException("Пароль должен содержать не менее 6 символов.")
        if db.session.scalar(select(User).where(User.login == normalized)) is not None:
            raise click.ClickException("Пользователь с таким логином уже существует.")

        user = User(login=normalized, role=role)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        click.echo(f"Пользователь {user.login} создан с ролью {user.role}.")


def create_app(config_object=Config, config_overrides: dict | None = None) -> Flask:
    """Создать и настроить экземпляр приложения."""

    app = Flask(__name__)
    app.config.from_object(config_object)
    if config_overrides:
        app.config.update(config_overrides)

    app.jinja_env.trim_blocks = True
    app.jinja_env.lstrip_blocks = True

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    login_manager.login_view = "auth.login"
    login_manager.login_message = "Войдите, чтобы продолжить."
    login_manager.login_message_category = "warning"

    @login_manager.unauthorized_handler
    def unauthorized():
        flash("Войдите, чтобы продолжить.", "warning")
        if request.method == "GET":
            next_url = request.full_path.rstrip("?")
        elif request.referrer and is_safe_url(request.referrer):
            # После POST нельзя возвращать на тот же POST-адрес — ведём
            # обратно на страницу, с которой была отправлена форма.
            next_url = request.referrer
        else:
            next_url = None
        if next_url and is_safe_url(next_url):
            return redirect(url_for("auth.login", next=next_url))
        return redirect(url_for("auth.login"))

    _register_template_helpers(app)
    register_blueprints(app)
    _register_error_handlers(app)
    _register_cli(app)

    with app.app_context():
        db.create_all()
        if app.config.get("AUTO_SEED"):
            from services.seed_service import seed_database

            seed_database()

    return app


def run() -> None:
    """Запустить локальный сервер разработки."""

    application = create_app()
    application.run(
        host="127.0.0.1",
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG", "0") == "1",
    )


if __name__ == "__main__":
    run()
