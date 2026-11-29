"""Единые форматы даты, времени и чисел.

Внутри БД и JSON — ISO (YYYY-MM-DD, HH:MM), пользователю — только
DD.MM.YYYY и 24 часа. Все преобразования живут здесь, чтобы формат
не расползался по роутам и шаблонам.
"""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.i18n import get_language, t

WEEKDAY_KEYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

NBSP = "\u00a0"


def local_tz(name: str | None) -> ZoneInfo | timezone:
    """Возвращает часовой пояс по имени, при неизвестном — UTC.

    На Windows без пакета tzdata база часовых поясов может отсутствовать;
    молча падать из-за этого не нужно.
    """
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return timezone.utc


def is_valid_timezone(name: str | None) -> bool:
    """Проверяет, что имя часового пояса существует в базе IANA."""
    if not name:
        return False
    try:
        ZoneInfo(str(name))
        return True
    except (ZoneInfoNotFoundError, ValueError):
        return False


def tz_label(name: str) -> str:
    """Название пояса с текущим смещением от UTC: Europe/Moscow (UTC+03:00)."""
    offset = datetime.now(local_tz(name)).utcoffset() or timedelta(0)
    total_minutes = int(offset.total_seconds() // 60)
    sign = "+" if total_minutes >= 0 else "-"
    hours, minutes = divmod(abs(total_minutes), 60)
    return f"{name} (UTC{sign}{hours:02d}:{minutes:02d})"


def local_now(tz_name: str | None) -> datetime:
    """Текущее локальное время в часовом поясе пользователя."""
    return datetime.now(local_tz(tz_name))


def today_iso(tz_name: str | None) -> str:
    """Сегодняшняя дата пользователя в ISO (для БД и URL API)."""
    return local_now(tz_name).date().isoformat()


def now_hhmm(tz_name: str | None) -> str:
    """Текущее время пользователя в формате HH:MM."""
    return local_now(tz_name).strftime("%H:%M")


def utc_now_iso() -> str:
    """Метка времени для БД: всегда UTC, без микросекунд."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _as_date(value) -> date:
    """Приводит строку ISO/дату/дату-время к date."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def fmt_date(value) -> str:
    """Дата для пользователя: 28.11.2026."""
    return _as_date(value).strftime("%d.%m.%Y")


def fmt_time(value) -> str:
    """Время для пользователя: 08:30 (всегда 24 часа, ведущий ноль)."""
    if isinstance(value, datetime):
        return value.strftime("%H:%M")
    if isinstance(value, time):
        return value.strftime("%H:%M")
    hours, minutes = _split_time(str(value))
    return f"{hours:02d}:{minutes:02d}"


def _split_time(text: str) -> tuple[int, int]:
    """Разбирает '8:30' или '08:30' и проверяет границы суток."""
    parts = str(text).strip().split(":")
    if len(parts) != 2 or not all(part.isdigit() for part in parts):
        raise ValueError("error.invalid_time")
    hours, minutes = int(parts[0]), int(parts[1])
    if not (0 <= hours <= 23 and 0 <= minutes <= 59):
        raise ValueError("error.invalid_time")
    return hours, minutes


def parse_time(text: str) -> str:
    """Проверяет время и возвращает его в нормальном виде HH:MM."""
    hours, minutes = _split_time(text)
    return f"{hours:02d}:{minutes:02d}"


def parse_date(text: str) -> str:
    """Разбирает дату DD.MM.YYYY и возвращает ISO для БД.

    Точка — основной разделитель; дефис принимается для старых ссылок
    и внешних вызовов, но наружу дата всегда выводится через точку.
    """
    cleaned = str(text).strip()
    for pattern in ("%d.%m.%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(cleaned, pattern).date().isoformat()
        except ValueError:
            continue
    raise ValueError("error.invalid_date")


def parse_iso_date(text: str) -> date:
    """Строгая проверка ISO-даты из JSON-API и URL."""
    try:
        return date.fromisoformat(str(text))
    except ValueError:
        raise ValueError("error.invalid_date") from None


def fmt_weekday(value) -> str:
    """Короткий день недели на языке интерфейса: Сб / Sat."""
    return t(f"weekday.{WEEKDAY_KEYS[_as_date(value).weekday()]}")


def fmt_date_weekday(value) -> str:
    """Дата с днём недели: «Сб, 28.11.2026»."""
    return f"{fmt_weekday(value)}, {fmt_date(value)}"


def fmt_local_datetime(value: str | None, tz_name: str | None) -> str:
    """UTC-метка из БД → локальные «28.11.2026 08:30»."""
    if not value:
        return "—"
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return "—"
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    local = moment.astimezone(local_tz(tz_name))
    return f"{local.strftime('%d.%m.%Y')} {local.strftime('%H:%M')}"


def local_date_iso(value: str | None, tz_name: str | None) -> str:
    """UTC-метка → локальная дата ISO (для фильтра по дню создания)."""
    if not value:
        return ""
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return ""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(local_tz(tz_name)).date().isoformat()


def fmt_num(value, decimals: int = 0) -> str:
    """Число с разделителями: 1 950 / 1,950 и 2,5 / 2.5."""
    if value is None:
        return "—"
    language = get_language()
    negative = float(value) < 0
    text = f"{abs(float(value)):.{decimals}f}"
    integer, _, fraction = text.partition(".")
    separator = NBSP if language == "ru" else ","
    thousands = f"{int(integer):,}".replace(",", separator)
    decimal_sep = "," if language == "ru" else "."
    result = thousands + (decimal_sep + fraction if fraction else "")
    return f"-{result}" if negative else result


def fmt_liters(milliliters: int | float) -> str:
    """Объём в литрах с двумя знаками: 1,25 л."""
    return fmt_num(float(milliliters) / 1000.0, 2)


def fmt_soft(value) -> str:
    """Число с одним знаком, но без лишнего «,0»: 95 / 85,4."""
    text = fmt_num(value, 1)
    for suffix in (",0", ".0"):
        if text.endswith(suffix):
            return text[: -len(suffix)]
    return text


def fmt_trim(value, decimals: int = 3) -> str:
    """Число без хвостовых нулей: 1,2 / 1,375 / 1,55 / 1,725 / 1,9."""
    text = fmt_num(value, decimals)
    if "," in text:
        text = text.rstrip("0").rstrip(",")
    elif "." in text:
        text = text.rstrip("0").rstrip(".")
    return text
