"""Декораторы проверки ролей."""

from __future__ import annotations

from functools import wraps

from flask import abort
from flask_login import current_user

from extensions import login_manager


def role_required(role: str):
    """Пустить к маршруту только пользователя с указанной ролью.

    Для анонимного пользователя выполняется стандартный редирект на вход,
    для пользователя с другой ролью — 403 Forbidden.
    """

    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not getattr(current_user, "is_authenticated", False):
                return login_manager.unauthorized()
            if getattr(current_user, "role", None) != role:
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator
