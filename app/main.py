"""Сборка FastAPI-приложения: роуты, шаблоны, статика, middleware.

Точка входа для Uvicorn: `uvicorn app.main:app`.
"""

import logging
import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import auth, config, db, formats, i18n
from app.i18n import t
from app.routes_admin import router as admin_router
from app.routes_api import router as api_router
from app.routes_pages import router as pages_router

logger = logging.getLogger("poodleplate")

ICONS_DIR = config.BASE_DIR / "static" / "icons"


def _load_icons() -> dict[str, str]:
    """Читает SVG из static/icons один раз при старте."""
    return {
        path.stem: path.read_text(encoding="utf-8")
        for path in ICONS_DIR.glob("*.svg")
    }


ICONS = _load_icons()


def icon(name: str, size: int = 20) -> Markup:
    """Вставляет inline-SVG из набора Lucide нужного размера."""
    svg = ICONS.get(name, "")
    svg = re.sub(r'width="24"\s+height="24"', f'width="{size}" height="{size}"', svg, count=1)
    return Markup(svg)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Готовит БД и предупреждает о незаполненном конфиге при старте."""
    logging.basicConfig(
        level=getattr(logging, config.LOG_LEVEL.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = db.connect()
    try:
        db.migrate(conn)
        db.cleanup_ai_requests(conn, force=True)
    finally:
        conn.close()
    if not config.SECRET_KEY or config.SECRET_KEY.startswith("change-me"):
        logger.warning("SECRET_KEY не задан в .env — заполните его перед деплоем")
    if not config.DEEPSEEK_API_KEY:
        logger.warning("DEEPSEEK_API_KEY не задан — распознавание приёмов будет недоступно")
    logger.info("Poodle's Plate %s запущен, БД: %s", config.APP_VERSION, config.DB_PATH)
    yield


app = FastAPI(title="Poodle's Plate", version=config.APP_VERSION, lifespan=lifespan)

templates = Jinja2Templates(directory=str(config.BASE_DIR / "templates"))
templates.env.globals.update(
    t=t,
    icon=icon,
    asset=lambda path: f"/static/{path}?v={config.APP_VERSION}",
)
templates.env.filters.update(
    ddate=formats.fmt_date,
    ttime=formats.fmt_time,
    num=formats.fmt_num,
    soft=formats.fmt_soft,
    trim=formats.fmt_trim,
    weekday=formats.fmt_weekday,
)
app.state.templates = templates

app.mount("/static", StaticFiles(directory=str(config.BASE_DIR / "static")), name="static")

app.include_router(pages_router)
app.include_router(api_router)
app.include_router(admin_router)


@app.middleware("http")
async def request_context(request: Request, call_next):
    """Определяет язык, проверяет размер тела и ставит заголовки безопасности."""
    path = request.url.path
    if path.startswith("/static/"):
        response = await call_next(request)
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response

    i18n.set_language(i18n.DEFAULT_LANGUAGE)
    language = i18n.DEFAULT_LANGUAGE
    try:
        conn = db.connect()
        try:
            row = conn.execute(
                """SELECT p.language FROM sessions s
                   JOIN profiles p ON p.user_id = s.user_id
                   WHERE s.token = ? AND s.expires_at > ?""",
                (request.cookies.get(auth.SESSION_COOKIE), db.utc_now_iso()),
            ).fetchone()
            if row and row["language"] in i18n.LOCALES:
                language = row["language"]
        finally:
            conn.close()
    except Exception:  # БД может быть ещё не готова — страница всё равно откроется
        logger.exception("Не удалось определить язык запроса")
    i18n.set_language(language)

    length = request.headers.get("content-length")
    limit = (
        config.MAX_PARSE_BODY_BYTES
        if request.url.path.startswith("/api/meals")
        else config.MAX_BODY_BYTES
    )
    if length and length.isdigit() and int(length) > limit:
        return JSONResponse({"error": t("error.body_too_large")}, status_code=413)

    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


@app.exception_handler(auth.NotAuthenticated)
async def not_authenticated_handler(request: Request, exc: auth.NotAuthenticated):
    """Страницы уводят на вход, API отвечает 401."""
    if request.url.path.startswith("/api/"):
        return JSONResponse({"error": t("error.unauthorized")}, status_code=401)
    return RedirectResponse("/login")


@app.exception_handler(auth.Forbidden)
async def forbidden_handler(request: Request, exc: auth.Forbidden):
    """403 для чужих данных, не-админов и проваленной CSRF-проверки."""
    message = str(exc) or t("error.forbidden")
    return JSONResponse({"error": message}, status_code=403)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    """Единый формат ошибки: {"error": "текст для пользователя"}."""
    detail = exc.detail
    if isinstance(detail, dict):
        payload = detail
    else:
        payload = {"error": str(detail)}
    return JSONResponse(payload, status_code=exc.status_code, headers=getattr(exc, "headers", None))


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    """Ошибки формата запроса тоже отдаём текстом на языке пользователя."""
    return JSONResponse({"error": t("error.validation")}, status_code=422)


@app.exception_handler(Exception)
async def unhandled_handler(request: Request, exc: Exception):
    """Логируем внутреннюю ошибку и не показываем стек пользователю."""
    logger.exception("Необработанная ошибка на %s", request.url.path)
    return JSONResponse({"error": t("error.generic")}, status_code=500)
