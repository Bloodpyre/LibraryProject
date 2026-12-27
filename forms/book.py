"""Форма добавления и редактирования книги."""

from __future__ import annotations

from datetime import datetime

from flask_wtf import FlaskForm
from wtforms import IntegerField, StringField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, InputRequired, Length, NumberRange, Optional, URL

from forms import strip_filter


class BookForm(FlaskForm):
    title = StringField(
        "Название книги",
        filters=[strip_filter],
        validators=[
            DataRequired(message="Укажите название книги."),
            Length(max=300, message="Название не должно превышать 300 символов."),
        ],
    )
    author = StringField(
        "Автор",
        filters=[strip_filter],
        validators=[
            DataRequired(message="Укажите автора."),
            Length(max=200, message="Имя автора не должно превышать 200 символов."),
        ],
    )
    genre = StringField(
        "Жанр",
        filters=[strip_filter],
        validators=[
            DataRequired(message="Укажите жанр."),
            Length(max=80, message="Название жанра не должно превышать 80 символов."),
        ],
    )
    description = TextAreaField(
        "Описание",
        filters=[strip_filter],
        validators=[Optional(), Length(max=5000, message="Описание не должно превышать 5000 символов.")],
    )
    cover_url = StringField(
        "Ссылка на обложку",
        filters=[strip_filter],
        validators=[
            Optional(),
            URL(message="Укажите корректную ссылку, начинающуюся с http:// или https://."),
            Length(max=500, message="Ссылка не должна превышать 500 символов."),
        ],
    )
    year = IntegerField(
        "Год издания",
        validators=[
            Optional(),
            NumberRange(
                min=1,
                max=datetime.now().year + 1,
                message="Укажите корректный год издания.",
            ),
        ],
    )
    total_copies = IntegerField(
        "Экземпляров в фонде",
        default=2,
        validators=[
            InputRequired(message="Укажите количество экземпляров."),
            NumberRange(min=1, max=100, message="Количество экземпляров должно быть от 1 до 100."),
        ],
    )
    submit = SubmitField("Сохранить книгу")
