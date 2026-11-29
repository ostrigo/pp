"""Плоские словари интерфейса и функция t().

Язык текущего запроса хранится в ContextVar: его выставляет middleware,
а шаблоны и обработчики просто вызывают t('ключ'). Библиотек локализации нет.
"""

import json
from contextvars import ContextVar

from app import config

DEFAULT_LANGUAGE = "ru"
SUPPORTED_LANGUAGES = ("ru", "en")


def _load(language: str) -> dict[str, str]:
    """Читает словарь языка из locales/ один раз при импорте."""
    path = config.BASE_DIR / "locales" / f"{language}.json"
    return json.loads(path.read_text(encoding="utf-8"))


LOCALES = {language: _load(language) for language in SUPPORTED_LANGUAGES}
_current_language: ContextVar[str] = ContextVar("language", default=DEFAULT_LANGUAGE)


def set_language(language: str | None) -> None:
    """Запоминает язык на время текущего запроса."""
    _current_language.set(language if language in LOCALES else DEFAULT_LANGUAGE)


def get_language() -> str:
    """Возвращает язык текущего запроса (для JS и форматирования чисел)."""
    return _current_language.get()


def t(key: str, **params) -> str:
    """Переводит ключ на язык запроса и подставляет параметры.

    Если ключа нет, возвращается сам ключ — так пропуск видно сразу.
    """
    language = get_language()
    text = LOCALES[language].get(key) or LOCALES[DEFAULT_LANGUAGE].get(key) or key
    if not params:
        return text
    try:
        return text.format(**params)
    except (KeyError, IndexError):
        return text


def strings_for_js() -> str:
    """JSON-словарь текущего языка для <script id="i18n">."""
    return json.dumps(LOCALES[get_language()], ensure_ascii=False)
