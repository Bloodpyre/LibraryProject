"""Вспомогательные функции для безопасных редиректов."""

from urllib.parse import urljoin, urlsplit

from flask import request


def is_safe_url(target: str | None) -> bool:
    """Разрешить редирект только на этот же сайт (защита от open redirect)."""

    if not target or "\\" in target:
        return False
    host_url = request.host_url
    reference = urlsplit(host_url)
    candidate = urlsplit(urljoin(host_url, target))
    return candidate.scheme in ("http", "https") and candidate.netloc == reference.netloc


def safe_next(default: str) -> str:
    """Взять next из формы/строки запроса, если он ведёт на наш сайт."""

    target = request.form.get("next") or request.args.get("next")
    if target and is_safe_url(target):
        return target
    return default
