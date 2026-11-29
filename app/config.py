"""Настройки приложения из .env.

Все остальные модули читают параметры только отсюда, чтобы не размазывать
os.getenv по коду и держать конфиг в одном месте.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

APP_VERSION = "1.1.3"


def _flag(name: str, default: str = "false") -> bool:
    """Читает булеву переменную окружения в терпимом к регистру виде."""
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "on"}


DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data")))
DB_PATH = Path(os.getenv("DB_PATH", str(DATA_DIR / "poodleplate.db")))

SECRET_KEY = os.getenv("SECRET_KEY", "")

DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
DEEPSEEK_VISION_MODEL = os.getenv("DEEPSEEK_VISION_MODEL", "deepseek-flash")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_TIMEOUT = float(os.getenv("DEEPSEEK_TIMEOUT", "30"))

DOMAIN = os.getenv("DOMAIN", "")
TZ_DEFAULT = os.getenv("TZ_DEFAULT", "Europe/Moscow")
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
COOKIE_SECURE = _flag("COOKIE_SECURE", "true")

# Ограничения из раздела 11 ТЗ: тело запроса 64 КБ, текст приёма 500 символов.
# Для распознавания по фото отдельный лимит: изображение до 5 МБ в base64.
MAX_BODY_BYTES = 64 * 1024
MAX_MEAL_TEXT = 500
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_PARSE_BODY_BYTES = 8 * 1024 * 1024
