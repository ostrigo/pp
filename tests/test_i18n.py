"""Проверка, что словари локализации не расходятся."""

import re

from app.i18n import LOCALES, SUPPORTED_LANGUAGES

PLACEHOLDER = re.compile(r"\{(\w+)\}")


def test_languages_loaded():
    """Загружены оба языка из раздела 9.4."""
    assert set(SUPPORTED_LANGUAGES) == {"ru", "en"}
    assert len(LOCALES["ru"]) > 100


def test_same_keys():
    """Наборы ключей в ru.json и en.json полностью совпадают."""
    ru_keys = set(LOCALES["ru"])
    en_keys = set(LOCALES["en"])
    assert ru_keys - en_keys == set()
    assert en_keys - ru_keys == set()


def test_no_empty_values():
    """Пустых переводов быть не должно."""
    for language, strings in LOCALES.items():
        for key, value in strings.items():
            assert value.strip(), f"{language}:{key} пустой"


def test_same_placeholders():
    """Плейсхолдеры {n}, {date} и прочие совпадают в обоих переводах."""
    for key, text in LOCALES["ru"].items():
        ru_params = set(PLACEHOLDER.findall(text))
        en_params = set(PLACEHOLDER.findall(LOCALES["en"][key]))
        assert ru_params == en_params, key


def test_weekdays_and_months_present():
    """Все дни недели и месяцы для календаря переведены."""
    for language, strings in LOCALES.items():
        for weekday in ("mon", "tue", "wed", "thu", "fri", "sat", "sun"):
            assert f"weekday.{weekday}" in strings
        for month in range(1, 13):
            assert f"month.{month}" in strings
