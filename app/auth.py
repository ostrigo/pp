"""Авторизация: пароли, серверные сессии, проверка роли и CSRF.

Регистрации нет: пользователей заводит администратор. Пароли — bcrypt,
сессии — случайный токен в таблице sessions и HttpOnly-cookie.
"""

import secrets
import time
from datetime import datetime, timedelta, timezone

import bcrypt
from fastapi import Depends, Request

from app import config, db
from app.i18n import t

SESSION_COOKIE = "pp_session"
SESSION_DAYS = 30
RENEW_BEFORE = timedelta(days=15)

LOGIN_MAX_FAILURES = 5
LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_BLOCK_SECONDS = 15 * 60

# Счётчики неудачных попыток по IP. Хранятся в памяти процесса: этого
# достаточно для одного воркера и не требует Redis.
_login_failures: dict[str, list[float]] = {}
_login_blocked_until: dict[str, float] = {}


class NotAuthenticated(Exception):
    """Нет или истекла сессия."""


class Forbidden(Exception):
    """Действие запрещено: чужая запись, не админ, нет CSRF-заголовка."""


def hash_password(password: str) -> str:
    """Хэширует пароль bcrypt-ом (длинные пароли обрезаются до 72 байт)."""
    return bcrypt.hashpw(password.encode("utf-8")[:72], bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Проверяет пароль; на битом хэше возвращает False, а не падает."""
    try:
        return bcrypt.checkpw(password.encode("utf-8")[:72], password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_user(conn, login: str, display_name: str, password: str, role: str) -> int:
    """Создаёт пользователя и его профиль. Возвращает id."""
    now = db.utc_now_iso()
    cursor = conn.execute(
        """INSERT INTO users (login, password_hash, display_name, role, created_at)
           VALUES (?, ?, ?, ?, ?)""",
        (login.strip(), hash_password(password), display_name.strip() or login.strip(), role, now),
    )
    user_id = int(cursor.lastrowid)
    db.create_profile(conn, user_id)
    conn.commit()
    return user_id


def create_session(conn, user_id: int) -> str:
    """Выдаёт новый токен сессии и сохраняет его в БД."""
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    conn.execute(
        "INSERT INTO sessions (token, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
        (token, user_id, (now + timedelta(days=SESSION_DAYS)).isoformat(), now.isoformat()),
    )
    conn.commit()
    return token


def delete_session(conn, token: str | None) -> None:
    """Удаляет сессию при выходе."""
    if not token:
        return
    conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
    conn.commit()


def set_session_cookie(response, token: str) -> None:
    """Ставит cookie сессии с флагами из раздела безопасности."""
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_DAYS * 24 * 3600,
        httponly=True,
        secure=config.COOKIE_SECURE,
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response) -> None:
    """Удаляет cookie сессии."""
    response.delete_cookie(SESSION_COOKIE, path="/")


def load_user(conn, token: str | None):
    """Находит активного пользователя по токену и продлевает сессию.

    Продление при активности: если до истечения меньше 15 дней, срок
    сдвигается на 30 дней вперёд.
    """
    if not token:
        return None
    row = conn.execute(
        """SELECT u.*, s.expires_at AS session_expires_at
           FROM sessions s JOIN users u ON u.id = s.user_id
           WHERE s.token = ?""",
        (token,),
    ).fetchone()
    if row is None or not row["is_active"]:
        return None
    expires_at = datetime.fromisoformat(row["session_expires_at"])
    now = datetime.now(timezone.utc)
    if expires_at <= now:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
        conn.commit()
        return None
    if expires_at - now < RENEW_BEFORE:
        conn.execute(
            "UPDATE sessions SET expires_at = ? WHERE token = ?",
            ((now + timedelta(days=SESSION_DAYS)).replace(microsecond=0).isoformat(), token),
        )
        conn.commit()
    return row


def current_user(request: Request, conn=Depends(db.get_db)):
    """FastAPI-зависимость: пользователь текущей сессии или исключение."""
    user = load_user(conn, request.cookies.get(SESSION_COOKIE))
    if user is None:
        raise NotAuthenticated()
    request.state.user = user
    request.state.conn = conn
    return user


def current_admin(user=Depends(current_user)):
    """Зависимость для /admin: пускает только роль admin."""
    if user["role"] != "admin":
        raise Forbidden()
    return user


def client_ip(request: Request) -> str:
    """IP клиента с учётом прокси Caddy (X-Forwarded-For)."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def login_blocked(ip: str) -> bool:
    """Проверяет, не заблокирован ли IP после серии неудачных входов."""
    until = _login_blocked_until.get(ip)
    if until is None:
        return False
    if until > time.monotonic():
        return True
    _login_blocked_until.pop(ip, None)
    _login_failures.pop(ip, None)
    return False


def register_login_failure(ip: str) -> None:
    """Считает неудачную попытку и при переполнении блокирует IP на 15 минут."""
    now = time.monotonic()
    attempts = [moment for moment in _login_failures.get(ip, []) if now - moment < LOGIN_WINDOW_SECONDS]
    attempts.append(now)
    _login_failures[ip] = attempts
    if len(attempts) >= LOGIN_MAX_FAILURES:
        _login_blocked_until[ip] = now + LOGIN_BLOCK_SECONDS
        _login_failures[ip] = []


def reset_login_failures(ip: str) -> None:
    """Сбрасывает счётчик после успешного входа."""
    _login_failures.pop(ip, None)
    _login_blocked_until.pop(ip, None)


def check_csrf(request: Request) -> None:
    """Защита от CSRF: заголовок fetch и совпадение Origin со своим доменом."""
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    if request.headers.get("x-requested-with") != "fetch":
        raise Forbidden(t("error.csrf"))
    origin = request.headers.get("origin")
    if origin:
        host = request.headers.get("host", "")
        if origin.split("://")[-1] != host:
            raise Forbidden(t("error.csrf"))
