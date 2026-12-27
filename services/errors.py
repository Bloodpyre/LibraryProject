"""Исключения предметной области."""


class LibraryError(Exception):
    """Базовое исключение для ошибок бизнес-логики."""


class ValidationError(LibraryError):
    """Переданы некорректные данные."""


class NotFoundError(LibraryError):
    """Запрошенный объект не найден."""


class ConflictError(LibraryError):
    """Действие противоречит текущему состоянию книги или брони."""


class PermissionDeniedError(LibraryError):
    """У пользователя нет прав на действие."""
