"""HTML-страницы: вход, главный экран, профиль.

Страницы рендерятся на сервере. Всё, что видит пользователь (даты, числа,
подписи), форматируется здесь и в шаблонах, а не в браузере.
"""

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse

from app import auth, calc, config, db, formats, i18n
from app.day import build_day, meals_by_type, profile_row
from app.i18n import get_language, t

router = APIRouter(dependencies=[Depends(auth.check_csrf)])

# Список часовых поясов для профиля: популярные у пользователей, без простыни IANA.
TIMEZONES = [
    "UTC",
    "Europe/Moscow",
    "Europe/Kaliningrad",
    "Europe/Samara",
    "Asia/Yekaterinburg",
    "Asia/Omsk",
    "Asia/Novosibirsk",
    "Asia/Krasnoyarsk",
    "Asia/Irkutsk",
    "Asia/Yakutsk",
    "Asia/Vladivostok",
    "Asia/Magadan",
    "Asia/Kamchatka",
    "Europe/Minsk",
    "Europe/Kyiv",
    "Asia/Almaty",
    "Asia/Tbilisi",
    "Asia/Yerevan",
    "Asia/Baku",
    "Asia/Tashkent",
    "Asia/Dubai",
    "Europe/Istanbul",
    "Europe/Berlin",
    "Europe/London",
    "Europe/Lisbon",
    "America/New_York",
    "America/Chicago",
    "America/Denver",
    "America/Los_Angeles",
    "Asia/Bangkok",
    "Asia/Shanghai",
    "Asia/Tokyo",
    "Australia/Sydney",
]

# Цель дневника и рекомендуемые диапазоны БЖУ (в % от калорий).
GOAL_TYPES = ("loss", "maintain", "gain")


def _macro_notes(profile, goal_type: str | None) -> dict:
    """Строки под БЖУ: «175,0 г (700 ккал) 35,0 %»."""
    macros = (
        ("protein", profile["protein_g"], 4),
        ("fat", profile["fat_g"], 9),
        ("carbs", profile["carbs_g"], 4),
    )
    percents = calc.goal_macro_percents(goal_type)
    notes = {}
    for key, grams, factor in macros:
        if not grams:
            notes[key] = ""
            continue
        notes[key] = t(
            "profile.macro_note",
            grams=formats.fmt_num(grams, 1),
            kcal=formats.fmt_num(round(float(grams) * factor)),
            percent=formats.fmt_num(percents[key], 1),
        )
    return notes


def render(request: Request, template: str, context: dict, status_code: int = 200):
    """Рендерит Jinja2-шаблон, добавляя общие для всех страниц данные."""
    user = getattr(request.state, "user", None)
    base = {
        "request": request,
        "user": user,
        "lang": get_language(),
        "theme": "light",
        "version": config.APP_VERSION,
        "i18n_json": i18n.strings_for_js(),
    }
    base.update(context)
    return request.app.state.templates.TemplateResponse(request, template, base, status_code=status_code)


@router.get("/health", response_class=PlainTextResponse)
def health():
    """Проверка живости для мониторинга — без авторизации."""
    return "ok"


@router.get("/")
def index(user=Depends(auth.current_user), conn=Depends(db.get_db)):
    """Админа отправляем в его панель, остальных — на сегодняшний день."""
    profile = profile_row(conn, user["id"])
    if user["role"] == "admin":
        return RedirectResponse("/admin")
    today = formats.today_iso(profile["timezone"])
    return RedirectResponse(f"/day/{formats.fmt_date(today)}")


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, conn=Depends(db.get_db)):
    """Страница входа. Уже вошедшего отправляем на главный экран."""
    user = auth.load_user(conn, request.cookies.get(auth.SESSION_COOKIE))
    if user is not None:
        if user["role"] == "admin":
            return RedirectResponse("/admin")
        profile = profile_row(conn, user["id"])
        today = formats.today_iso(profile["timezone"])
        return RedirectResponse(f"/day/{formats.fmt_date(today)}")
    return render(request, "login.html", {})


@router.post("/login")
def login_submit(
    request: Request,
    payload: dict = Body(...),
    conn=Depends(db.get_db),
):
    """Проверяет логин и пароль, выдаёт cookie сессии."""
    ip = auth.client_ip(request)
    if auth.login_blocked(ip):
        raise HTTPException(status_code=429, detail=t("login.blocked"))
    login = str(payload.get("login") or "").strip()
    password = str(payload.get("password") or "")
    row = conn.execute(
        "SELECT * FROM users WHERE login = ? AND is_active = 1", (login,)
    ).fetchone()
    if row is None or not auth.verify_password(password, row["password_hash"]):
        auth.register_login_failure(ip)
        raise HTTPException(status_code=401, detail=t("login.error"))
    auth.reset_login_failures(ip)
    token = auth.create_session(conn, row["id"])
    profile = profile_row(conn, row["id"])
    today = formats.today_iso(profile["timezone"])
    if row["role"] == "admin":
        redirect = "/admin"
    else:
        redirect = f"/day/{formats.fmt_date(today)}"
    response = JSONResponse({"ok": True, "redirect": redirect})
    auth.set_session_cookie(response, token)
    return response


@router.post("/logout")
def logout(request: Request, conn=Depends(db.get_db)):
    """Удаляет сессию и cookie."""
    auth.delete_session(conn, request.cookies.get(auth.SESSION_COOKIE))
    response = JSONResponse({"ok": True, "redirect": "/login"})
    auth.clear_session_cookie(response)
    return response


@router.get("/logout")
def logout_page(request: Request, conn=Depends(db.get_db)):
    """Выход по ссылке — на случай, если JS отключён."""
    auth.delete_session(conn, request.cookies.get(auth.SESSION_COOKIE))
    response = RedirectResponse("/login")
    auth.clear_session_cookie(response)
    return response


@router.get("/day/{day}", response_class=HTMLResponse)
def day_page(
    request: Request,
    day: str,
    user=Depends(auth.current_user),
    conn=Depends(db.get_db),
):
    """Главный экран за выбранную дату DD.MM.YYYY. Админу недоступен."""
    if user["role"] == "admin":
        return RedirectResponse("/admin")
    profile = profile_row(conn, user["id"])
    today = formats.today_iso(profile["timezone"])
    try:
        day_iso = formats.parse_date(day)
    except ValueError:
        return RedirectResponse(f"/day/{formats.fmt_date(today)}")
    if day_iso > today:
        return RedirectResponse(f"/day/{formats.fmt_date(today)}")
    ctx = build_day(conn, user["id"], day_iso)
    ctx["meal_groups"] = meals_by_type(ctx["meals"])
    ctx["theme"] = profile["theme"] or "system"
    ctx["show_datenav"] = True
    ctx["today_label"] = t("common.today")
    return render(request, "day.html", ctx)


@router.get("/profile", response_class=HTMLResponse)
def profile_page(
    request: Request,
    user=Depends(auth.current_user),
    conn=Depends(db.get_db),
):
    """Страница профиля: настройки, цели КБЖУ, пароль."""
    profile = profile_row(conn, user["id"])
    ctx = build_day(conn, user["id"], formats.today_iso(profile["timezone"]))
    ctx["theme"] = profile["theme"] or "system"
    ctx["timezones"] = [(zone, formats.tz_label(zone)) for zone in TIMEZONES]
    ctx["activities"] = list(calc.ACTIVITY_LEVELS.keys())
    ctx["activity_levels"] = list(calc.ACTIVITY_LEVELS.items())
    ctx["goal_types"] = GOAL_TYPES
    profile_values = dict(profile)
    if profile["kcal_target"]:
        macros = calc.goal_macros(int(profile["kcal_target"]), profile["goal_type"])
        display_macros = {f"{key}_g": macros[key] for key in ("protein", "fat", "carbs")}
    else:
        display_macros = {"protein_g": None, "fat_g": None, "carbs_g": None}
    profile_values.update(display_macros)
    ctx["profile"].update(display_macros)
    ctx["macro_notes"] = _macro_notes(profile_values, profile["goal_type"])
    return render(request, "profile.html", ctx)
