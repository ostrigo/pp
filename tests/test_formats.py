"""Тесты форматов даты, времени и чисел (раздел 9.4)."""

import pytest

from app import formats, i18n


@pytest.fixture(autouse=True)
def russian():
    """По умолчанию все тесты идут на русском."""
    i18n.set_language("ru")
    yield
    i18n.set_language("ru")


def test_fmt_date():
    """Дата всегда DD.MM.YYYY."""
    assert formats.fmt_date("2026-11-28") == "28.11.2026"
    assert formats.fmt_date("2026-05-25T10:00:00") == "25.05.2026"


def test_fmt_time():
    """Время всегда HH:MM без AM/PM."""
    assert formats.fmt_time("8:30") == "08:30"
    assert formats.fmt_time("21:05") == "21:05"


def test_parse_date_round_trip():
    """Разбор и обратная сборка даты совпадают."""
    assert formats.parse_date("28.11.2026") == "2026-11-28"
    assert formats.fmt_date(formats.parse_date("01.01.2026")) == "01.01.2026"


def test_parse_date_rejects_invalid():
    """31 февраля, слэши и ISO недопустимы."""
    for text in ("31.02.2026", "28/11/2026", "2026-11-28", ""):
        with pytest.raises(ValueError):
            formats.parse_date(text)


def test_parse_date_accepts_old_dash_links():
    """Старые ссылки с дефисом продолжают открываться, но вывод — с точкой."""
    assert formats.fmt_date(formats.parse_date("28-11-2026")) == "28.11.2026"


def test_parse_time_round_trip():
    """Ведущий ноль добавляется, 24:00 — ошибка."""
    assert formats.parse_time("8:30") == "08:30"
    assert formats.parse_time("23:59") == "23:59"
    for text in ("24:00", "23:60", "abc", "12"):
        with pytest.raises(ValueError):
            formats.parse_time(text)


def test_numbers_russian():
    """Русский формат: неразрывный пробел в тысячах, запятая в дробях."""
    assert formats.fmt_num(1950) == "1\u00a0950"
    assert formats.fmt_num(2.5, 1) == "2,5"
    assert formats.fmt_liters(1250) == "1,25"
    assert formats.fmt_soft(95.0) == "95"
    assert formats.fmt_soft(85.4) == "85,4"


def test_numbers_english():
    """Английский формат: запятая в тысячах, точка в дробях."""
    i18n.set_language("en")
    assert formats.fmt_num(1950) == "1,950"
    assert formats.fmt_num(2.5, 1) == "2.5"
    assert formats.fmt_liters(2500) == "2.50"


def test_fmt_trim():
    """Коэффициенты активности печатаются без хвостовых нулей."""
    assert formats.fmt_trim(1.2) == "1,2"
    assert formats.fmt_trim(1.375) == "1,375"
    assert formats.fmt_trim(1.55) == "1,55"
    assert formats.fmt_trim(1.9) == "1,9"
    i18n.set_language("en")
    assert formats.fmt_trim(1.375) == "1.375"
    assert formats.fmt_trim(1.2) == "1.2"


def test_weekdays():
    """День недели переводится вместе с языком."""
    assert formats.fmt_weekday("2026-11-28") == "Сб"
    assert formats.fmt_date_weekday("2026-11-28") == "Сб, 28.11.2026"
    i18n.set_language("en")
    assert formats.fmt_weekday("2026-11-28") == "Sat"
    assert formats.fmt_date_weekday("2026-11-28") == "Sat, 28.11.2026"


def test_local_datetime_converts_timezone():
    """UTC-метка показывается в часовом поясе пользователя."""
    assert formats.fmt_local_datetime("2026-11-28T05:30:00+00:00", "Europe/Moscow") == "28.11.2026 08:30"
    assert formats.fmt_local_datetime(None, "Europe/Moscow") == "—"


def test_today_and_now_use_timezone():
    """Дата и время берутся в часовом поясе пользователя."""
    assert len(formats.today_iso("Europe/Moscow")) == 10
    assert formats.is_valid_timezone("Europe/Moscow") is True
    assert formats.is_valid_timezone("Mars/Olympus") is False


def test_timezone_label_shows_utc_offset():
    """В подписи часового пояса видно текущее смещение от UTC."""
    assert formats.tz_label("Europe/Moscow") == "Europe/Moscow (UTC+03:00)"
    assert formats.tz_label("UTC") == "UTC (UTC+00:00)"
    assert formats.tz_label("Asia/Kathmandu") == "Asia/Kathmandu (UTC+05:45)"
