"""WTForms-формы приложения."""


def strip_filter(value):
    """Убирать пробелы по краям текстовых полей до валидации."""

    if value is None:
        return None
    return str(value).strip()
