"""Мини-панель администратора: пользователи, журнал DeepSeek, система.

Одна HTML-страница и несколько POST-действий. Каждое действие возвращает
JSON, после чего фронтенд перезагружает страницу.
"""

import secrets
import shutil
import sqlite3
import time
from pathlib import Path

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from app import auth, config, db, formats
from app.day import profile_row
from app.i18n import t

router = APIRouter(prefix="/admin", dependencies=[Depends(auth.check_csrf)])


def _users_with_counts(conn):
    """Список пользователей и число их приёмов пищи."""
    return conn.execute(
        """SELECT u.id, u.login, u.display_name, u.role, u.is_active, u.created_at,
                  (SELECT COUNT(*) FROM meals m WHERE m.user_id = u.id) AS meals_count
           FROM users u ORDER BY u.created_at, u.id"""
    ).fetchall()


def _journal(conn, errors_only: bool = False):
    """Последние 50 запросов к DeepSeek для отладки."""
    condition = "WHERE r.parsed_ok = 0" if errors_only else ""
    return conn.execute(
        f"""SELECT r.*, u.login
            FROM ai_requests r JOIN users u ON u.id = r.user_id
            {condition}
            ORDER BY r.created_at DESC LIMIT 50"""
    ).fetchall()


def _system_info(conn) -> dict:
    """Размер БД, свободное место и версия приложения."""
    usage = shutil.disk_usage(config.DATA_DIR if config.DATA_DIR.exists() else config.BASE_DIR)
    return {
        "db_bytes": db.db_size_bytes(),
        "db_mb": round(db.db_size_bytes() / (1024 * 1024), 2),
        "disk_free_gb": round(usage.free / (1024**3), 1),
        "version": config.APP_VERSION,
    }


@router.get("")
@router.get("/")
def admin_page(
    request: Request,
    errors_only: int = 0,
    admin=Depends(auth.current_admin),
    conn=Depends(db.get_db),
):
    """Единая страница админки."""
    from app.routes_pages import render

    profile = profile_row(conn, admin["id"])
    tz_name = profile["timezone"]
    users = []
    for row in _users_with_counts(conn):
        item = dict(row)
        item["created_label"] = formats.fmt_local_datetime(row["created_at"], tz_name)
        item["created_day"] = formats.local_date_iso(row["created_at"], tz_name)
        users.append(item)
    journal = []
    for row in _journal(conn, errors_only=bool(errors_only)):
        item = dict(row)
        item["created_label"] = formats.fmt_local_datetime(row["created_at"], tz_name)
        item["user_login"] = row["login"]
        item["error_label"] = t(row["error"]) if row["error"] else ""
        journal.append(item)
    ctx = {
        "theme": profile["theme"] if profile["theme"] in ("light", "dark") else "light",
        "admin_section": True,
        "users": users,
        "journal": journal,
        "errors_only": bool(errors_only),
        "system": _system_info(conn),
        "current_user_id": admin["id"],
    }
    return render(request, "admin.html", ctx)


@router.post("/users")
def create_user(
    payload: dict = Body(...),
    admin=Depends(auth.current_admin),
    conn=Depends(db.get_db),
):
    """Создаёт аккаунт с временным паролем."""
    login = str(payload.get("login") or "").strip()
    display_name = str(payload.get("display_name") or "").strip()
    password = str(payload.get("password") or "")
    role = str(payload.get("role") or "user")
    if not login or len(login) < 3:
        raise HTTPException(status_code=400, detail=t("admin.login_short"))
    if role not in ("admin", "user"):
        role = "user"
    if len(password) < 8:
        raise HTTPException(status_code=400, detail=t("profile.password_short"))
    if conn.execute("SELECT 1 FROM users WHERE login = ?", (login,)).fetchone():
        raise HTTPException(status_code=400, detail=t("admin.login_exists"))
    user_id = auth.create_user(conn, login, display_name, password, role)
    return {"ok": True, "id": user_id}


@router.post("/users/{user_id}/password")
def reset_password(
    user_id: int,
    payload: dict = Body(default_factory=dict),
    admin=Depends(auth.current_admin),
    conn=Depends(db.get_db),
):
    """Сбрасывает пароль: принятый из формы или сгенерированный."""
    target = conn.execute("SELECT id FROM users WHERE id = ?", (user_id,)).fetchone()
    if target is None:
        raise HTTPException(status_code=404, detail=t("admin.user_not_found"))
    password = str(payload.get("password") or "").strip()
    generated = False
    if not password:
        password = secrets.token_urlsafe(9)
        generated = True
    if len(password) < 8:
        raise HTTPException(status_code=400, detail=t("profile.password_short"))
    conn.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (auth.hash_password(password), user_id),
    )
    conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    conn.commit()
    return {"ok": True, "password": password, "generated": generated}


@router.post("/users/{user_id}/toggle")
def toggle_user(
    user_id: int,
    admin=Depends(auth.current_admin),
    conn=Depends(db.get_db),
):
    """Деактивирует или активирует аккаунт. Себя выключить нельзя."""
    if user_id == admin["id"]:
        raise HTTPException(status_code=400, detail=t("admin.cannot_toggle_self"))
    target = conn.execute("SELECT id, is_active FROM users WHERE id = ?", (user_id,)).fetchone()
    if target is None:
        raise HTTPException(status_code=404, detail=t("admin.user_not_found"))
    new_state = 0 if target["is_active"] else 1
    conn.execute("UPDATE users SET is_active = ? WHERE id = ?", (new_state, user_id))
    if not new_state:
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    conn.commit()
    return {"ok": True, "is_active": bool(new_state)}


@router.post("/users/{user_id}/delete")
def delete_user(
    user_id: int,
    payload: dict = Body(...),
    admin=Depends(auth.current_admin),
    conn=Depends(db.get_db),
):
    """Удаляет аккаунт после подтверждения паролем администратора."""
    if user_id == admin["id"]:
        raise HTTPException(status_code=400, detail=t("admin.cannot_delete_self"))
    target = conn.execute("SELECT id, login FROM users WHERE id = ?", (user_id,)).fetchone()
    if target is None:
        raise HTTPException(status_code=404, detail=t("admin.user_not_found"))
    password = str(payload.get("password") or "")
    if not password or not auth.verify_password(password, admin["password_hash"]):
        raise HTTPException(status_code=400, detail=t("admin.wrong_password"))
    conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    conn.commit()
    return {"ok": True}


@router.get("/backup")
def download_backup(admin=Depends(auth.current_admin), conn=Depends(db.get_db)):
    """Отдаёт консистентную копию БД, сделанную через sqlite3 backup API."""
    folder = config.DATA_DIR / "downloads"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"poodleplate-{int(time.time())}.db"
    destination = sqlite3.connect(path)
    try:
        conn.backup(destination)
    finally:
        destination.close()
    return FileResponse(
        path,
        filename=f"poodleplate-{formats.today_iso(None)}.db",
        media_type="application/octet-stream",
        background=BackgroundTask(_remove_quietly, path),
    )


def _remove_quietly(path: Path) -> None:
    """Удаляет временный файл бэкапа, не ломая ответ при ошибке."""
    try:
        path.unlink()
    except OSError:
        pass
