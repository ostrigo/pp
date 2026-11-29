"""Работа с SQLite: подключение, миграции, служебные записи.

Один файл БД, один процесс — никакой ORM и пула соединений. Соединение
открывается на запрос и закрывается после ответа.
"""

import sqlite3
from datetime import date, datetime, timedelta, timezone

from app import config

MIGRATIONS_DIR = config.BASE_DIR / "migrations"

# Дата последней очистки ai_requests в этом процессе. Нужна, чтобы не
# запускать DELETE на каждый запрос, но и не заводить cron.
_last_cleanup_day: date | None = None


def utc_now_iso() -> str:
    """Текущее время в UTC в формате ISO-8601 без микросекунд."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect() -> sqlite3.Connection:
    """Открывает соединение с нужными PRAGMA и словарными строками."""
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def get_db():
    """FastAPI-зависимость: соединение живёт до конца запроса."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def migrate(conn: sqlite3.Connection) -> None:
    """Применяет по порядку недостающие SQL-файлы из migrations/.

    Номер последней применённой миграции хранится в PRAGMA user_version,
    отдельная таблица версий не нужна.
    """
    current = conn.execute("PRAGMA user_version").fetchone()[0]
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        number = int(path.name.split("_")[0])
        if number <= current:
            continue
        conn.executescript(path.read_text(encoding="utf-8"))
        # PRAGMA не поддерживает параметры, но число берётся из имени файла.
        conn.execute(f"PRAGMA user_version = {number}")
        conn.commit()


def create_profile(conn: sqlite3.Connection, user_id: int) -> None:
    """Создаёт профиль с настройками по умолчанию для нового пользователя."""
    today = date.today().isoformat()
    conn.execute(
        """INSERT INTO profiles (user_id, timezone, plan_start_date, theme, language)
           VALUES (?, ?, ?, 'light', 'ru')""",
        (user_id, config.TZ_DEFAULT, today),
    )
    conn.commit()


def cleanup_ai_requests(conn: sqlite3.Connection, force: bool = False) -> None:
    """Удаляет лог DeepSeek старше 180 дней не чаще раза в сутки.

    Вызывается при старте и при первом запросе дня — так лог не растёт
    бесконечно и не нужен cron внутри приложения.
    """
    global _last_cleanup_day
    today = date.today()
    if not force and _last_cleanup_day == today:
        return
    cutoff = (datetime.now(timezone.utc) - timedelta(days=180)).replace(microsecond=0)
    conn.execute("DELETE FROM ai_requests WHERE created_at < ?", (cutoff.isoformat(),))
    conn.commit()
    _last_cleanup_day = today


def db_size_bytes() -> int:
    """Размер файла БД в байтах (для блока «Система» в админке)."""
    try:
        return config.DB_PATH.stat().st_size
    except OSError:
        return 0
