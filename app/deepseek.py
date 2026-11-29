"""DeepSeek: запрос разбора приёма пищи и строгая валидация ответа.

Модуль ничего не пишет в БД и не знает про FastAPI. Он возвращает готовый
результат и «сырой» лог, а сохраняет его вызывающий слой — так разбор
легко тестировать без сети.
"""

import json
import time

import httpx

from app import calc, config
from app.i18n import t

MAX_ITEMS = 20
MAX_GRAMS = 3000
MAX_KCAL = 5000
MAX_MACRO_G = 500
RETRY_PAUSE_SECONDS = 2

SYSTEM_PROMPT = """Ты — нутрициолог. Пользователь описывает съеденное на русском или английском.
Названия продуктов, title и notes пиши на языке {language}.
Разбери текст на продукты, оцени вес в граммах (если не указан — типичная порция)
и КБЖУ по справочным данным для готового продукта.
Отвечай ТОЛЬКО JSON без пояснений, строго по схеме:
{{"title": str, "meal_type": "breakfast|lunch|dinner|snack",
 "items": [{{"name": str, "grams": number, "kcal": number,
            "protein": number, "fat": number, "carbs": number,
            "confidence": "high|medium|low"}}],
 "notes": str}}
Если текст не про еду — верни {{"items": [], "notes": "причина"}}."""

MEAL_TYPES = ("breakfast", "lunch", "dinner", "snack")


class ParseError(Exception):
    """Ответ модели не прошёл валидацию. В аргументе — ключ перевода."""


def build_payload(text: str, language: str, time_hint: str, image_data_url: str | None = None) -> dict:
    """Собирает тело запроса к OpenAI-совместимому /chat/completions.

    Без фото использует обычную текстовую модель, с фото — мультимодальную
    и content-блоки text + image_url (base64 data URL).
    """
    system = SYSTEM_PROMPT.format(language=language)
    prompt = f"Текст приёма пищи: {text}\nТекущее время: {time_hint}"
    if image_data_url:
        system += (
            "\nПользователь может приложить фото приёма пищи. "
            "Определи блюда и продукты по изображению, оцени порции и КБЖУ; "
            "текст пользователя уточняет состав. Если на фото нет еды — верни пустой items."
        )
        prompt = (
            f"Фото приёма пищи. {('Текст пользователя: ' + text) if text else 'Текст не указан — определи состав и порции по фото.'}\n"
            f"Текущее время: {time_hint}"
        )
        content = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": image_data_url, "detail": "auto"}},
        ]
        model = config.DEEPSEEK_VISION_MODEL
    else:
        content = prompt
        model = config.DEEPSEEK_MODEL
    return {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": content},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.2,
        "max_tokens": 1500,
        "stream": False,
    }


def request_for_log(payload: dict) -> str:
    """Сериализует запрос для ai_requests, не сохраняя base64-изображение."""
    safe = json.loads(json.dumps(payload, ensure_ascii=False))
    for message in safe.get("messages", []):
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for part in content:
            if isinstance(part, dict) and part.get("type") == "image_url":
                part["image_url"] = {"url": "[image]"}
    return json.dumps(safe, ensure_ascii=False)


def strip_code_fence(content: str) -> str:
    """Убирает ```json … ``` — модели иногда оборачивают JSON в markdown."""
    text = content.strip()
    if not text.startswith("```"):
        return text
    text = text[3:]
    if text.lower().startswith("json"):
        text = text[4:]
    return text.strip().removesuffix("```").strip()


def _number(raw) -> float:
    """Приводит значение к числу, отсекая строки и bool."""
    if isinstance(raw, bool):
        raise ParseError("error.ai_invalid")
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, str):
        try:
            return float(raw.replace(",", "."))
        except ValueError:
            raise ParseError("error.ai_invalid") from None
    raise ParseError("error.ai_invalid")


def _validate_item(raw: dict) -> dict:
    """Проверяет один продукт и нормализует числа."""
    if not isinstance(raw, dict):
        raise ParseError("error.ai_invalid")
    name = str(raw.get("name") or "").strip()
    if not name:
        raise ParseError("error.ai_invalid")
    grams = _number(raw.get("grams"))
    kcal = _number(raw.get("kcal"))
    protein = _number(raw.get("protein", 0))
    fat = _number(raw.get("fat", 0))
    carbs = _number(raw.get("carbs", 0))
    if not (1 <= grams <= MAX_GRAMS):
        raise ParseError("error.ai_invalid")
    if not (0 <= kcal <= MAX_KCAL):
        raise ParseError("error.ai_invalid")
    if not all(0 <= value <= MAX_MACRO_G for value in (protein, fat, carbs)):
        raise ParseError("error.ai_invalid")
    confidence = str(raw.get("confidence") or "medium").lower()
    if confidence not in {"high", "medium", "low"}:
        confidence = "medium"
    item = {
        "name": name[:120],
        "grams": float(round(grams)),
        "kcal": round(kcal, 1),
        "protein": round(protein, 1),
        "fat": round(fat, 1),
        "carbs": round(carbs, 1),
        "confidence": confidence,
    }
    item["check_values"] = calc.macros_mismatch(item)
    item["low_confidence"] = confidence == "low"
    return item


def validate_response(content: str) -> dict:
    """Разбирает и валидирует content ответа модели.

    Возвращает готовый черновик приёма; при любой проблеме бросает ParseError
    с ключом перевода.
    """
    try:
        data = json.loads(strip_code_fence(content))
    except (json.JSONDecodeError, TypeError):
        raise ParseError("error.ai_parse") from None
    if not isinstance(data, dict):
        raise ParseError("error.ai_parse")

    raw_items = data.get("items")
    if not isinstance(raw_items, list):
        raise ParseError("error.ai_parse")
    if not raw_items:
        raise ParseError("error.ai_no_items")
    if len(raw_items) > MAX_ITEMS:
        raise ParseError("error.ai_too_many")

    items = [_validate_item(item) for item in raw_items]

    title = str(data.get("title") or "").strip() or t("meals.default_title")
    meal_type = str(data.get("meal_type") or "snack").lower()
    if meal_type not in MEAL_TYPES:
        meal_type = "snack"
    notes = str(data.get("notes") or "").strip()
    return {
        "title": title[:120],
        "meal_type": meal_type,
        "items": items,
        "totals": calc.meal_totals(items),
        "notes": notes,
    }


def _error_result(message_key: str, meta: dict) -> dict:
    """Формирует неуспешный результат в общем формате."""
    return {
        **meta,
        "parsed_ok": False,
        "error": message_key,
        "data": None,
    }


def _request_once(payload: dict) -> httpx.Response:
    """Один HTTP-вызов к DeepSeek с таймаутом из конфига."""
    return httpx.post(
        f"{config.DEEPSEEK_BASE_URL}/chat/completions",
        json=payload,
        headers={
            "Authorization": f"Bearer {config.DEEPSEEK_API_KEY}",
            "Content-Type": "application/json",
        },
        timeout=config.DEEPSEEK_TIMEOUT,
    )


def _should_retry(response: httpx.Response | None, exc: Exception | None) -> bool:
    """Повторяем один раз только таймаут, 429 и 5xx."""
    if exc is not None:
        return isinstance(exc, httpx.TimeoutException)
    return response is not None and (response.status_code == 429 or response.status_code >= 500)


def parse_meal(text: str, language: str, time_hint: str, image_data_url: str | None = None) -> dict:
    """Отправляет текст (и опционально фото) в DeepSeek и возвращает черновик.

    Никогда не бросает исключений наружу: вызывающий слой всегда пишет
    запись в ai_requests — и при успехе, и при ошибке.
    """
    payload = build_payload(text, language, time_hint, image_data_url)
    request_json = request_for_log(payload)
    meta = {
        "request_json": request_json,
        "raw_response": "",
        "http_status": None,
        "latency_ms": 0,
        "prompt_tokens": None,
        "completion_tokens": None,
    }

    if not config.DEEPSEEK_API_KEY:
        return _error_result("error.ai_not_configured", meta)

    started = time.monotonic()
    response: httpx.Response | None = None
    error: Exception | None = None
    for attempt in range(2):
        try:
            response = _request_once(payload)
        except Exception as exc:  # сеть, таймаут, DNS
            response, error = None, exc
        meta["latency_ms"] = int((time.monotonic() - started) * 1000)
        if not _should_retry(response, error) or attempt == 1:
            break
        time.sleep(RETRY_PAUSE_SECONDS)

    if response is not None:
        meta["http_status"] = response.status_code
        meta["raw_response"] = response.text

    if response is None:
        return _error_result("error.ai_unavailable", meta)
    if response.status_code in (401, 402):
        return _error_result("error.ai_key", meta)
    if response.status_code >= 400:
        return _error_result("error.ai_unavailable", meta)

    try:
        body = response.json()
        usage = body.get("usage") or {}
        meta["prompt_tokens"] = usage.get("prompt_tokens")
        meta["completion_tokens"] = usage.get("completion_tokens")
        content = body["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        return _error_result("error.ai_parse", meta)

    try:
        data = validate_response(content)
    except ParseError as exc:
        result = _error_result(str(exc), meta)
        result["notes"] = _notes_from_raw(meta["raw_response"])
        return result

    return {**meta, "parsed_ok": True, "error": None, "data": data}


def _notes_from_raw(raw_response: str) -> str:
    """Достаёт notes из невалидного ответа — там модель объясняет отказ."""
    try:
        data = json.loads(strip_code_fence(raw_response))
        content = data["choices"][0]["message"]["content"]
        parsed = json.loads(strip_code_fence(content))
        return str(parsed.get("notes") or "")[:300]
    except Exception:
        return ""
