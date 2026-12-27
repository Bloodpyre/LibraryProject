"""Формы регистрации и входа."""

from __future__ import annotations

from flask_wtf import FlaskForm
from sqlalchemy import select
from wtforms import BooleanField, HiddenField, PasswordField, StringField, SubmitField
from wtforms.validators import DataRequired, EqualTo, Length, Regexp, ValidationError

from extensions import db
from forms import strip_filter
from models import User


def normalize_login(value: str | None) -> str:
    return (value or "").strip().lower()


class LoginForm(FlaskForm):
    login = StringField(
        "Логин",
        filters=[strip_filter],
        validators=[
            DataRequired(message="Введите логин."),
            Length(min=3, max=50, message="Логин должен содержать от 3 до 50 символов."),
        ],
    )
    password = PasswordField(
        "Пароль",
        validators=[DataRequired(message="Введите пароль.")],
    )
    remember = BooleanField("Запомнить меня")
    next_url = HiddenField()
    submit = SubmitField("Войти")


class RegisterForm(FlaskForm):
    login = StringField(
        "Логин",
        filters=[strip_filter],
        validators=[
            DataRequired(message="Придумайте логин."),
            Length(min=3, max=30, message="Логин должен содержать от 3 до 30 символов."),
            Regexp(
                r"^[A-Za-z0-9_.-]+$",
                message="Логин может содержать латинские буквы, цифры, точку, дефис и подчёркивание.",
            ),
        ],
    )
    password = PasswordField(
        "Пароль",
        validators=[
            DataRequired(message="Придумайте пароль."),
            Length(min=6, max=128, message="Пароль должен содержать от 6 до 128 символов."),
        ],
    )
    confirm_password = PasswordField(
        "Повторите пароль",
        validators=[
            DataRequired(message="Повторите пароль."),
            EqualTo("password", message="Пароли не совпадают."),
        ],
    )
    submit = SubmitField("Зарегистрироваться")

    def validate_login(self, field):
        login = normalize_login(field.data)
        existing = db.session.scalar(select(User).where(User.login == login))
        if existing is not None:
            raise ValidationError("Такой логин уже занят. Придумайте другой.")
