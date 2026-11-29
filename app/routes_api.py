"""JSON-эндпоинты пользователя: приёмы пищи, день, вес, профиль."""

import base64
import binascii
import re
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import PlainTextResponse, Response

from app import auth, calc, config, db, deepseek, formats
from app.day import (
    build_day,
    build_summary,
    current_weight_kg,
    latest_weight,
    local_hhmm,
    profile_row,
)
from app.i18n import t

router = APIRouter(prefix="/api", dependencies=[Depends(auth.check_csrf)])

ONE_HOUR_AGO_SECONDS = 3600
AI_REQUESTS_PER_HOUR = 30
MAX_MEAL_ITEMS = 50
IMAGE_DATA_URL_RE = re.compile(r"^data:image/(jpeg|png|webp|gif);base64,(.+)$", re.IGNORECASE | re.DOTALL)


def normalize_meal_image(raw) -> str | None:
    """Проверяет data URL и формат фото, возвращает нормализованный data URL."""
    if not raw:
        return None
    match = IMAGE_DATA_URL_RE.match(str(raw).strip())
    if not match:
        raise HTTPException(status_code=400, detail=t("error.image_invalid"))
    encoded = re.sub(r"\s+", "", match.group(2))
    try:
        payload = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail=t("error.image_invalid")) from None
    if len(payload) > config.MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail=t("error.image_too_large"))
    if payload.startswith(b"\xff\xd8\xff"):
        mime = "jpeg"
    elif payload.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "png"
    elif payload.startswith((b"GIF87a", b"GIF89a")):
        mime = "gif"
    elif payload[:4] == b"RIFF" and payload[8:12] == b"WEBP":
        mime = "webp"
    else:
        raise HTTPException(status_code=400, detail=t("error.image_invalid"))
    return f"data:image/{mime};base64,{encoded}"


# --------------------------------------------------------------------------
# Общие помощники
# --------------------------------------------------------------------------


def parse_day(day: str) -> str:
    """Проверяет дату из API: ISO, существует в календаре."""
    try:
        return date.fromisoformat(day).isoformat()
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail=t("error.invalid_date")) from None


def _get_meal(conn, user_id: int, meal_id: int):
    """Приём пищи текущего пользователя или 404."""
    meal = conn.execute(
        "SELECT * FROM meals WHERE id = ? AND user_id = ?", (meal_id, user_id)
    ).fetchone()
    if meal is None:
        raise HTTPException(status_code=404, detail=t("error.meal_not_found"))
    return meal


def _clean_items(raw_items) -> list[dict]:
    """Проверяет продукты, присланные клиентом, и нормализует числа."""
    if not isinstance(raw_items, list) or not raw_items:
        raise HTTPException(status_code=400, detail=t("error.items_required"))
    if len(raw_items) > MAX_MEAL_ITEMS:
        raise HTTPException(status_code=400, detail=t("error.too_many_items"))
    cleaned = []
    for raw in raw_items:
        if not isinstance(raw, dict):
            raise HTTPException(status_code=400, detail=t("error.invalid_item"))
        name = str(raw.get("name") or "").strip()[:120]
        if not name:
            raise HTTPException(status_code=400, detail=t("error.invalid_item"))
        grams = _bounded(raw.get("grams"), 0, 3000, "error.invalid_item")
        kcal = _bounded(raw.get("kcal"), 0, 5000, "error.invalid_item")
        protein = _bounded(raw.get("protein", 0), 0, 500, "error.invalid_item")
        fat = _bounded(raw.get("fat", 0), 0, 500, "error.invalid_item")
        carbs = _bounded(raw.get("carbs", 0), 0, 500, "error.invalid_item")
        cleaned.append(
            {
                "name": name,
                "grams": round(grams),
                "kcal": round(kcal, 1),
                "protein": round(protein, 1),
                "fat": round(fat, 1),
                "carbs": round(carbs, 1),
                "edited_by_user": 1 if raw.get("edited_by_user") else 0,
            }
        )
    return cleaned


def _bounded(value, low: float, high: float, error_key: str) -> float:
    """Проверяет число в границах и возвращает float."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail=t(error_key)) from None
    if not low <= number <= high:
        raise HTTPException(status_code=400, detail=t(error_key))
    return number


def _replace_items(conn, meal_id: int, items: list[dict]) -> dict:
    """Перезаписывает продукты приёма и пересчитывает его итоги."""
    conn.execute("DELETE FROM meal_items WHERE meal_id = ?", (meal_id,))
    conn.executemany(
        """INSERT INTO meal_items (meal_id, name, grams, kcal, protein, fat, carbs, edited_by_user)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                meal_id,
                item["name"],
                item["grams"],
                item["kcal"],
                item["protein"],
                item["fat"],
                item["carbs"],
                item["edited_by_user"],
            )
            for item in items
        ],
    )
    return recalc_meal_totals(conn, meal_id)


def recalc_meal_totals(conn, meal_id: int) -> dict:
    """Единственная точка пересчёта meals.total_* по продуктам."""
    totals = calc.meal_totals(
        [dict(row) for row in conn.execute("SELECT * FROM meal_items WHERE meal_id = ?", (meal_id,))]
    )
    conn.execute(
        """UPDATE meals SET total_kcal = ?, total_protein = ?, total_fat = ?,
                            total_carbs = ?, updated_at = ?
           WHERE id = ?""",
        (
            totals["kcal"],
            totals["protein"],
            totals["fat"],
            totals["carbs"],
            db.utc_now_iso(),
            meal_id,
        ),
    )
    return totals


def _meal_payload_into(payload: dict, conn, user_id: int) -> dict:
    """Проверяет тело запроса на создание/изменение приёма пищи."""
    day = parse_day(str(payload.get("day") or ""))
    profile = profile_row(conn, user_id)
    if day > formats.today_iso(profile["timezone"]):
        raise HTTPException(status_code=400, detail=t("error.future_day"))
    try:
        eaten_at = formats.parse_time(str(payload.get("time") or ""))
    except ValueError:
        raise HTTPException(status_code=400, detail=t("error.invalid_time")) from None
    title = str(payload.get("title") or "").strip()[:120]
    if not title:
        raise HTTPException(status_code=400, detail=t("error.title_required"))
    meal_type = str(payload.get("meal_type") or "snack")
    if meal_type not in deepseek.MEAL_TYPES:
        meal_type = "snack"
    source_text = str(payload.get("source_text") or "")[:500]
    image_data_url = normalize_meal_image(payload.get("image")) if payload.get("image") else None
    photo = None
    if image_data_url:
        mime = image_data_url.split(";", 1)[0].split("/", 1)[1]
        encoded = image_data_url.split(",", 1)[1]
        photo = {"mime": f"image/{mime}", "data": base64.b64decode(encoded)}
    ai_request_id = payload.get("ai_request_id")
    if ai_request_id:
        owned = conn.execute(
            "SELECT id FROM ai_requests WHERE id = ? AND user_id = ?",
            (ai_request_id, user_id),
        ).fetchone()
        ai_request_id = owned["id"] if owned else None
    return {
        "day": day,
        "eaten_at": eaten_at,
        "title": title,
        "meal_type": meal_type,
        "source_text": source_text,
        "photo": photo,
        "remove_photo": bool(payload.get("remove_photo")),
        "items": _clean_items(payload.get("items")),
        "ai_request_id": ai_request_id,
    }


# --------------------------------------------------------------------------
# Приёмы пищи
# --------------------------------------------------------------------------


@router.post("/meals/parse")
def parse_meal_endpoint(
    payload: dict = Body(...),
    user=Depends(auth.current_user),
    conn=Depends(db.get_db),
):
    """Текст → DeepSeek → черновик приёма. В meals ничего не пишет."""
    hour_ago = (datetime.now(timezone.utc) - timedelta(seconds=ONE_HOUR_AGO_SECONDS)).isoformat()
    used = conn.execute(
        "SELECT COUNT(*) FROM ai_requests WHERE user_id = ? AND created_at >= ?",
        (user["id"], hour_ago),
    ).fetchone()[0]
    if used >= AI_REQUESTS_PER_HOUR:
        raise HTTPException(status_code=429, detail=t("error.rate_limit"))

    text = str(payload.get("text") or "").strip()
    image_data_url = normalize_meal_image(payload.get("image"))
    if not text and not image_data_url:
        raise HTTPException(status_code=400, detail=t("error.text_or_photo"))
    if len(text) > 500:
        raise HTTPException(status_code=400, detail=t("error.text_too_long"))

    profile = profile_row(conn, user["id"])
    language = profile["language"] or "ru"
    time_hint = formats.now_hhmm(profile["timezone"])
    if payload.get("time"):
        try:
            time_hint = formats.parse_time(str(payload["time"]))
        except ValueError:
            time_hint = formats.now_hhmm(profile["timezone"])

    result = deepseek.parse_meal(text, language, time_hint, image_data_url)
    cursor = conn.execute(
        """INSERT INTO ai_requests (user_id, created_at, model, input_text, request_json,
                                    raw_response, http_status, parsed_ok, error, latency_ms,
                                    prompt_tokens, completion_tokens)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            user["id"],
            db.utc_now_iso(),
            config.DEEPSEEK_VISION_MODEL if image_data_url else config.DEEPSEEK_MODEL,
            text or t("meals.photo_source"),
            result["request_json"],
            result["raw_response"],
            result["http_status"],
            1 if result["parsed_ok"] else 0,
            result["error"],
            result["latency_ms"],
            result["prompt_tokens"],
            result["completion_tokens"],
        ),
    )
    ai_request_id = int(cursor.lastrowid)
    conn.commit()

    if not result["parsed_ok"]:
        detail = {"error": t(result["error"]), "ai_request_id": ai_request_id}
        if result.get("notes"):
            detail["notes"] = result["notes"]
        raise HTTPException(status_code=502, detail=detail)

    data = result["data"]
    return {
        "ai_request_id": ai_request_id,
        "title": data["title"],
        "meal_type": data["meal_type"],
        "items": data["items"],
        "totals": data["totals"],
        "notes": data["notes"],
    }


@router.post("/meals")
def create_meal(
    payload: dict = Body(...),
    user=Depends(auth.current_user),
    conn=Depends(db.get_db),
):
    """Сохраняет подтверждённый приём пищи и пересчитывает итоги на сервере."""
    data = _meal_payload_into(payload, conn, user["id"])
    now = db.utc_now_iso()
    photo = data["photo"]
    cursor = conn.execute(
        """INSERT INTO meals (user_id, day, eaten_at, title, meal_type, source_text,
                              photo_mime, photo_data, ai_request_id, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            user["id"],
            data["day"],
            data["eaten_at"],
            data["title"],
            data["meal_type"],
            data["source_text"],
            photo["mime"] if photo else None,
            photo["data"] if photo else None,
            data["ai_request_id"],
            now,
            now,
        ),
    )
    meal_id = int(cursor.lastrowid)
    totals = _replace_items(conn, meal_id, data["items"])
    conn.commit()
    return {"id": meal_id, "day": data["day"], "totals": totals}


@router.put("/meals/{meal_id}")
def update_meal(
    meal_id: int,
    payload: dict = Body(...),
    user=Depends(auth.current_user),
    conn=Depends(db.get_db),
):
    """Изменяет приём пищи и его продукты."""
    meal = _get_meal(conn, user["id"], meal_id)
    data = _meal_payload_into(payload, conn, user["id"])
    if data["photo"]:
        photo_mime = data["photo"]["mime"]
        photo_data = data["photo"]["data"]
    elif data["remove_photo"]:
        photo_mime = None
        photo_data = None
    else:
        photo_mime = meal["photo_mime"]
        photo_data = meal["photo_data"]
    conn.execute(
        """UPDATE meals SET day = ?, eaten_at = ?, title = ?, meal_type = ?,
                            source_text = ?, photo_mime = ?, photo_data = ?, updated_at = ?
           WHERE id = ?""",
        (
            data["day"],
            data["eaten_at"],
            data["title"],
            data["meal_type"],
            data["source_text"],
            photo_mime,
            photo_data,
            db.utc_now_iso(),
            meal_id,
        ),
    )
    _replace_items(conn, meal_id, data["items"])
    conn.commit()
    return {"id": meal_id, "day": data["day"], "totals": recalc_meal_totals(conn, meal_id)}

@router.delete("/meals/{meal_id}")
def delete_meal(
    meal_id: int,
    user=Depends(auth.current_user),
    conn=Depends(db.get_db),
):
    """Удаляет приём пищи вместе с продуктами (ON DELETE CASCADE)."""
    _get_meal(conn, user["id"], meal_id)
    conn.execute("DELETE FROM meals WHERE id = ?", (meal_id,))
    conn.commit()
    return {"ok": True}


@router.post("/meals/{meal_id}/repeat")
def repeat_meal(
    meal_id: int,
    user=Depends(auth.current_user),
    conn=Depends(db.get_db),
):
    """Копирует приём пищи на сегодня без обращения к DeepSeek."""
    meal = _get_meal(conn, user["id"], meal_id)
    profile = profile_row(conn, user["id"])
    today = formats.today_iso(profile["timezone"])
    items = [dict(row) for row in conn.execute("SELECT * FROM meal_items WHERE meal_id = ?", (meal_id,))]
    now = db.utc_now_iso()
    cursor = conn.execute(
        """INSERT INTO meals (user_id, day, eaten_at, title, meal_type, source_text,
                              photo_mime, photo_data, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            user["id"],
            today,
            meal["eaten_at"],
            meal["title"],
            meal["meal_type"],
            meal["source_text"],
            meal["photo_mime"],
            meal["photo_data"],
            now,
            now,
        ),
    )
    new_id = int(cursor.lastrowid)
    _replace_items(
        conn,
        new_id,
        [
            {
                "name": item["name"],
                "grams": item["grams"],
                "kcal": item["kcal"],
                "protein": item["protein"],
                "fat": item["fat"],
                "carbs": item["carbs"],
                "edited_by_user": item["edited_by_user"],
            }
            for item in items
        ],
    )
    conn.commit()
    return {"id": new_id, "day": today}


@router.get("/meals/{meal_id}/photo")
def meal_photo(
    meal_id: int,
    user=Depends(auth.current_user),
    conn=Depends(db.get_db),
):
    """Отдаёт сохранённое сжатое фото приёма пищи."""
    meal = _get_meal(conn, user["id"], meal_id)
    if not meal["photo_data"]:
        raise HTTPException(status_code=404, detail=t("error.photo_not_found"))
    media_type = meal["photo_mime"] or "image/jpeg"
    if "/" not in media_type:
        media_type = f"image/{media_type}"
    return Response(
        content=bytes(meal["photo_data"]),
        media_type=media_type,
        headers={"Cache-Control": "private, no-cache"},
    )


# --------------------------------------------------------------------------
# День: сводка, старт, вода, шаги
# --------------------------------------------------------------------------


@router.get("/day/{day}")
def get_day(
    day: str,
    user=Depends(auth.current_user),
    conn=Depends(db.get_db),
):
    """Сводка дня в JSON (даты — ISO, числа — без локализации)."""
    return build_day(conn, user["id"], parse_day(day))


@router.get("/day/{day}/summary.txt", response_class=PlainTextResponse)
def get_summary(
    day: str,
    user=Depends(auth.current_user),
    conn=Depends(db.get_db),
):
    """Текст «Дашборд в чат» с локализованными числами и датой."""
    ctx = build_day(conn, user["id"], parse_day(day))
    return build_summary(ctx)


@router.post("/day/{day}/start")
def start_day(
    day: str,
    user=Depends(auth.current_user),
    conn=Depends(db.get_db),
):
    """Отмечает время начала дня (UTC в БД, HH:MM — в интерфейсе)."""
    day_iso = parse_day(day)
    now = db.utc_now_iso()
    conn.execute(
        """INSERT INTO daily_logs (user_id, day, water_ml, steps, day_started_at)
           VALUES (?, ?, 0, 0, ?)
           ON CONFLICT(user_id, day) DO UPDATE SET
               day_started_at = COALESCE(daily_logs.day_started_at, excluded.day_started_at)""",
        (user["id"], day_iso, now),
    )
    conn.commit()
    profile = profile_row(conn, user["id"])
    return {"day_started_at": now, "time": local_hhmm(now, profile["timezone"])}


@router.post("/day/{day}/water")
def change_water(
    day: str,
    payload: dict = Body(...),
    user=Depends(auth.current_user),
    conn=Depends(db.get_db),
):
    """Меняет воду на размер стакана; ниже нуля не опускается."""
    day_iso = parse_day(day)
    delta = int(_bounded(payload.get("delta_ml", 0), -5000, 5000, "error.invalid_number"))
    conn.execute(
        """INSERT INTO daily_logs (user_id, day, water_ml, steps) VALUES (?, ?, MAX(0, ?), 0)
           ON CONFLICT(user_id, day) DO UPDATE SET
               water_ml = MAX(0, daily_logs.water_ml + ?)""",
        (user["id"], day_iso, delta, delta),
    )
    conn.commit()
    row = conn.execute(
        "SELECT water_ml FROM daily_logs WHERE user_id = ? AND day = ?", (user["id"], day_iso)
    ).fetchone()
    ctx = build_day(conn, user["id"], day_iso)
    return {
        "water_ml": int(row["water_ml"]),
        "glasses": ctx["water"]["glasses"],
        "liters": ctx["water"]["liters"],
        "percent": ctx["water"]["percent"],
    }


@router.post("/day/{day}/steps")
def change_steps(
    day: str,
    payload: dict = Body(...),
    user=Depends(auth.current_user),
    conn=Depends(db.get_db),
):
    """Ставит точное число шагов или прибавляет дельту."""
    day_iso = parse_day(day)
    current = conn.execute(
        "SELECT steps FROM daily_logs WHERE user_id = ? AND day = ?", (user["id"], day_iso)
    ).fetchone()
    steps = int(current["steps"]) if current else 0
    if payload.get("steps") is not None:
        steps = int(_bounded(payload.get("steps"), 0, 200000, "error.invalid_number"))
    else:
        steps = max(0, steps + int(_bounded(payload.get("delta", 0), -100000, 100000, "error.invalid_number")))
    conn.execute(
        """INSERT INTO daily_logs (user_id, day, water_ml, steps) VALUES (?, ?, 0, ?)
           ON CONFLICT(user_id, day) DO UPDATE SET steps = excluded.steps""",
        (user["id"], day_iso, steps),
    )
    conn.commit()
    profile = profile_row(conn, user["id"])
    step_target = int(profile["steps_target"] or 10000)
    return {
        "steps": steps,
        "target": step_target,
        "percent": int(round(min(100, steps / step_target * 100))) if step_target else 0,
    }


# --------------------------------------------------------------------------
# Вес, профиль, пароль
# --------------------------------------------------------------------------


@router.post("/body")
def save_body(
    payload: dict = Body(...),
    user=Depends(auth.current_user),
    conn=Depends(db.get_db),
):
    """Записывает вес и талию; одна запись на день, повторная перезаписывает."""
    day_iso = parse_day(str(payload.get("day") or ""))
    weight = payload.get("weight_kg")
    waist = payload.get("waist_cm")
    weight_value = None if weight in (None, "") else _bounded(weight, 20, 400, "error.invalid_number")
    waist_value = None if waist in (None, "") else _bounded(waist, 30, 300, "error.invalid_number")
    if weight_value is None and waist_value is None:
        raise HTTPException(status_code=400, detail=t("error.invalid_number"))
    conn.execute(
        """INSERT INTO body_logs (user_id, day, weight_kg, waist_cm, created_at)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(user_id, day) DO UPDATE SET
               weight_kg = COALESCE(excluded.weight_kg, body_logs.weight_kg),
               waist_cm = COALESCE(excluded.waist_cm, body_logs.waist_cm)""",
        (user["id"], day_iso, weight_value, waist_value, db.utc_now_iso()),
    )
    conn.commit()
    ctx = build_day(conn, user["id"], day_iso)
    return {"weight": ctx["weight"], "progress": ctx["weight"]["progress"]}


@router.get("/body")
def body_history(
    days: int = 30,
    user=Depends(auth.current_user),
    conn=Depends(db.get_db),
):
    """История веса для мини-графика: только дни, где вес записан."""
    days = max(1, min(365, days))
    rows = conn.execute(
        """SELECT day, weight_kg, waist_cm FROM body_logs
           WHERE user_id = ? AND weight_kg IS NOT NULL
           ORDER BY day DESC LIMIT ?""",
        (user["id"], days),
    ).fetchall()
    return {
        "points": [
            {"day": row["day"], "weight_kg": row["weight_kg"]} for row in reversed(rows)
        ]
    }


@router.get("/profile")
def get_profile(user=Depends(auth.current_user), conn=Depends(db.get_db)):
    """Профиль и цели в JSON."""
    profile = profile_row(conn, user["id"])
    ctx = build_day(conn, user["id"], formats.today_iso(profile["timezone"]))
    data = dict(profile)
    data["targets"] = ctx["targets"]
    data["tdee"] = ctx["tdee"]
    data["current_weight"] = ctx["weight"]["current"]
    data["login"] = user["login"]
    data["display_name"] = user["display_name"]
    return data


PROFILE_FIELDS = {
    "sex": str,
    "birth_date": str,
    "height_cm": float,
    "start_weight_kg": float,
    "goal_weight_kg": float,
    "goal_date": str,
    "goal_type": str,
    "calorie_adjust_pct": float,
    "activity_level": str,
    "kcal_target": int,
    "protein_g": int,
    "fat_g": int,
    "carbs_g": int,
    "water_ml_target": int,
    "glass_ml": int,
    "steps_target": int,
    "timezone": str,
    "theme": str,
    "language": str,
}


@router.put("/profile")
def update_profile(
    payload: dict = Body(...),
    user=Depends(auth.current_user),
    conn=Depends(db.get_db),
):
    """Обновляет только переданные поля профиля с проверкой значений."""
    current_profile = profile_row(conn, user["id"])
    updates: dict[str, object] = {}
    for field, caster in PROFILE_FIELDS.items():
        if field not in payload:
            continue
        raw = payload[field]
        if raw in (None, ""):
            updates[field] = None
            continue
        try:
            value = caster(raw)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail=t("error.invalid_number")) from None
        updates[field] = value
    if "language" in updates and updates["language"] not in ("ru", "en"):
        updates["language"] = "ru"
    if "theme" in updates and updates["theme"] not in ("light", "dark"):
        updates["theme"] = "light"
    if "sex" in updates and updates["sex"] not in ("male", "female"):
        updates["sex"] = "male"
    if "goal_type" in updates and updates["goal_type"] not in ("loss", "maintain", "gain"):
        updates["goal_type"] = "loss"
    goal_type = updates.get("goal_type") or current_profile["goal_type"]
    if "calorie_adjust_pct" in updates:
        updates["calorie_adjust_pct"] = calc.normalize_adjust(goal_type, updates["calorie_adjust_pct"])
    elif "goal_type" in updates and goal_type == "maintain":
        updates["calorie_adjust_pct"] = 0.0

    # БЖУ не храним как самостоятельные настройки: всегда пересчитываем
    # от целевой калорийности по правилам выбранной цели.
    kcal_value = updates.get("kcal_target", current_profile["kcal_target"])
    if kcal_value:
        macros = calc.goal_macros(int(round(float(kcal_value))), goal_type)
        updates.update({f"{key}_g": macros[key] for key in ("protein", "fat", "carbs")})
    else:
        updates.update({"protein_g": None, "fat_g": None, "carbs_g": None})
    if "activity_level" in updates and updates["activity_level"] not in calc.ACTIVITY_LEVELS:
        updates["activity_level"] = "moderate"
    if "timezone" in updates and updates["timezone"] and not formats.is_valid_timezone(str(updates["timezone"])):
        updates["timezone"] = "Europe/Moscow"
    if "goal_date" in updates and updates["goal_date"]:
        try:
            updates["goal_date"] = formats.parse_date(str(updates["goal_date"]))
        except ValueError:
            raise HTTPException(status_code=400, detail=t("error.invalid_date")) from None
    if "birth_date" in updates and updates["birth_date"]:
        try:
            updates["birth_date"] = formats.parse_date(str(updates["birth_date"]))
        except ValueError:
            raise HTTPException(status_code=400, detail=t("error.invalid_date")) from None
    if "glass_ml" in updates and updates["glass_ml"]:
        updates["glass_ml"] = max(50, min(1000, int(updates["glass_ml"])))
    limits = {
        "height_cm": (50, 300),
        "start_weight_kg": (20, 400),
        "goal_weight_kg": (20, 400),
        "kcal_target": (1, 100000),
        "water_ml_target": (100, 10000),
        "steps_target": (0, 200000),
    }
    for field, (low, high) in limits.items():
        if field in updates and updates[field] is not None:
            updates[field] = max(low, min(high, updates[field]))
    if updates.get("kcal_target") is not None:
        updates["kcal_target"] = int(round(updates["kcal_target"]))
    if updates:
        columns = ", ".join(f"{field} = ?" for field in updates)
        conn.execute(
            f"UPDATE profiles SET {columns} WHERE user_id = ?",
            list(updates.values()) + [user["id"]],
        )
        conn.commit()
    return {"ok": True, "updated": sorted(updates)}


@router.post("/profile/auto-targets")
def auto_targets(
    payload: dict | None = Body(default=None),
    user=Depends(auth.current_user),
    conn=Depends(db.get_db),
):
    """Считает цели КБЖУ по разделу 7.

    Берёт значения из формы (их мог ещё не сохранить пользователь), а если
    поле пустое — из профиля. Так кнопка работает сразу после заполнения
    «Основного», без промежуточного «Сохранить».
    """
    data = payload or {}
    profile = profile_row(conn, user["id"])

    def chosen(key: str, caster, fallback):
        """Значение из формы, иначе запасное значение."""
        raw = data.get(key)
        if raw in (None, ""):
            return fallback
        try:
            return caster(raw)
        except (TypeError, ValueError):
            return fallback

    body = latest_weight(conn, user["id"], formats.today_iso(profile["timezone"]))
    start = chosen("start_weight_kg", float, current_weight_kg(profile))
    height = chosen("height_cm", float, profile["height_cm"] or 175)
    sex = chosen("sex", str, profile["sex"] or "male")
    activity = chosen("activity_level", str, profile["activity_level"])
    if activity not in calc.ACTIVITY_LEVELS:
        activity = "moderate"
    goal_type = chosen("goal_type", str, profile["goal_type"])
    if goal_type not in calc.GOAL_TYPES:
        goal_type = "loss"
    adjust_pct = chosen("calorie_adjust_pct", float, profile["calorie_adjust_pct"])
    birth_date = chosen("birth_date", str, profile["birth_date"] or "")
    if birth_date:
        try:
            birth_date = formats.parse_date(birth_date)
        except ValueError:
            birth_date = profile["birth_date"]

    current = float(body["weight_kg"]) if body and body["weight_kg"] else start
    age = calc.age_on(birth_date, formats.today_iso(profile["timezone"]))
    return calc.goal_targets(sex, current, height, age, activity, goal_type, adjust_pct)


@router.post("/profile/password")
def change_password(
    payload: dict = Body(...),
    user=Depends(auth.current_user),
    conn=Depends(db.get_db),
):
    """Меняет пароль после проверки текущего."""
    current_password = str(payload.get("current_password") or "")
    new_password = str(payload.get("new_password") or "")
    if not auth.verify_password(current_password, user["password_hash"]):
        raise HTTPException(status_code=400, detail=t("profile.password_wrong"))
    if len(new_password) < 8:
        raise HTTPException(status_code=400, detail=t("profile.password_short"))
    conn.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (auth.hash_password(new_password), user["id"]),
    )
    conn.commit()
    return {"ok": True}
