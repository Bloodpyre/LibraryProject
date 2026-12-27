"""Регистрация, вход и выход."""

from __future__ import annotations

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from extensions import db
from forms.auth import LoginForm, RegisterForm, normalize_login
from models import ROLE_READER, User
from .utils import is_safe_url


auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))

    form = RegisterForm()
    if form.validate_on_submit():
        user = User(login=normalize_login(form.login.data), role=ROLE_READER)
        user.set_password(form.password.data)
        db.session.add(user)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("Такой логин уже занят. Придумайте другой.", "danger")
        else:
            flash("Аккаунт создан. Теперь войдите в библиотеку.", "success")
            return redirect(url_for("auth.login"))

    return render_template("auth/register.html", form=form)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))

    form = LoginForm()
    next_candidate = (
        request.args.get("next") or request.form.get("next_url") or ""
    ).strip()

    if form.validate_on_submit():
        login_value = normalize_login(form.login.data)
        user = db.session.scalar(select(User).where(User.login == login_value))
        if user is not None and user.check_password(form.password.data):
            login_user(user, remember=form.remember.data)
            flash(f"С возвращением, {user.login}!", "success")
            if next_candidate and is_safe_url(next_candidate):
                return redirect(next_candidate)
            return redirect(url_for("main.index"))
        flash("Неверный логин или пароль.", "danger")
    elif request.method == "GET":
        form.next_url.data = next_candidate

    return render_template("auth/login.html", form=form, next_url=next_candidate)


@auth_bp.post("/logout")
@login_required
def logout():
    logout_user()
    flash("Вы вышли из аккаунта.", "info")
    return redirect(url_for("main.index"))
