"""Сборка сводки дня: цели, факт, остатки, подсказки, вес и план.

Модуль не знает про HTTP: получает соединение и id пользователя, возвращает
обычный словарь. Им пользуются страница дня, JSON-API и текст для чата,
поэтому цифры на экране и в API не могут разойтись.
"""

from datetime import date, datetime, timedelta, timezone

from app import calc, db, formats
from app.i18n import t

# Длина окружности кольца прогресса на дашборде (r = 54 в SVG 128×128).
RING_CIRCUMFERENCE = 339.29


def add_days(day_iso: str, days: int) -> str:
    """Сдвигает ISO-дату на N дней."""
    return (date.fromisoformat(day_iso) + timedelta(days=days)).isoformat()


def profile_row(conn, user_id: int):
    """Возвращает профиль пользователя; для старых записей создаёт его."""
    row = conn.execute("SELECT * FROM profiles WHERE user_id = ?", (user_id,)).fetchone()
    if row is None:
        db.create_profile(conn, user_id)
        row = conn.execute("SELECT * FROM profiles WHERE user_id = ?", (user_id,)).fetchone()
    return row


def latest_weight(conn, user_id: int, day_iso: str):
    """Последняя запись веса на дату или раньше."""
    return conn.execute(
        """SELECT weight_kg, waist_cm, day FROM body_logs
           WHERE user_id = ? AND day <= ? ORDER BY day DESC LIMIT 1""",
        (user_id, day_iso),
    ).fetchone()


MEAL_TYPE_ORDER = ("breakfast", "lunch", "dinner", "snack")


def meals_by_type(meals: list[dict]) -> list[dict]:
    """Группирует приёмы по типу в фиксированном порядке завтрак→перекус."""
    groups = []
    for meal_type in MEAL_TYPE_ORDER:
        group_meals = [meal for meal in meals if meal["meal_type"] == meal_type]
        if not group_meals:
            continue
        groups.append(
            {
                "type": meal_type,
                "meals": group_meals,
                "count": len(group_meals),
                "kcal": sum(meal["totals"]["kcal"] for meal in group_meals),
            }
        )
    return groups


def healthy_targets(profile) -> dict:
    """Цели КБЖУ: от сохранённой калорийности или рассчитанные по цели."""
    if profile["kcal_target"]:
        kcal = int(profile["kcal_target"])
        return {"kcal": kcal, **calc.goal_macros(kcal, profile["goal_type"])}
    values = calc.goal_targets(
        profile["sex"],
        current_weight_kg(profile),
        profile["height_cm"] or 175,
        calc.age_on(profile["birth_date"], formats.today_iso(profile["timezone"])),
        profile["activity_level"],
        profile["goal_type"],
        profile["calorie_adjust_pct"],
    )
    return {key: values[key] for key in ("kcal", "protein", "fat", "carbs")}


def current_weight_kg(profile) -> float:
    """Вес для расчётов: стартовый из профиля или 80 кг по умолчанию."""
    return float(profile["start_weight_kg"] or 80.0)


def _bmr_tdee(profile, weight_kg: float) -> tuple[int, int]:
    """Базовый обмен и суточный расход по текущему весу."""
    age = calc.age_on(profile["birth_date"], formats.today_iso(profile["timezone"]))
    bmr_value = calc.bmr(profile["sex"], weight_kg, profile["height_cm"] or 175, age)
    return int(round(bmr_value)), int(round(calc.tdee(bmr_value, profile["activity_level"])))


def _localize_hint(hint: dict) -> dict:
    """Подставляет в подсказку отформатированное число и единицу."""
    return {
        "key": hint["key"],
        "n": hint["n"],
        "unit": t(f"unit.{'kcal' if hint['unit'] == 'kcal' else 'g'}"),
    }


def _ring(eaten: float, target: float) -> dict:
    """Параметры кольца прогресса: процент съеденного и смещение обводки."""
    percent = int(round(calc.clamp(eaten / target * 100.0, 0, 100))) if target else 0
    return {
        "percent": percent,
        "dash": round(RING_CIRCUMFERENCE * (1 - percent / 100.0), 1),
        "over": eaten > target,
    }


def build_day(conn, user_id: int, day_iso: str) -> dict:
    """Собирает всю сводку дня: цели, приёмы, воду, шаги, вес и план.

    Укладывается в пять SQL-запросов: профиль, приёмы с продуктами,
    daily_logs, последний вес и настройки из профиля.
    """
    # Заодно раз в сутки чистим старый лог DeepSeek — отдельный cron не нужен.
    db.cleanup_ai_requests(conn)
    profile = profile_row(conn, user_id)
    tz_name = profile["timezone"]
    today = formats.today_iso(tz_name)
    if day_iso > today:
        day_iso = today

    meals_rows = conn.execute(
        """SELECT m.id AS meal_id, m.eaten_at, m.title, m.meal_type, m.source_text,
                  m.ai_request_id,
                  CASE WHEN m.photo_data IS NOT NULL THEN 1 ELSE 0 END AS has_photo,
                  i.id AS item_id, i.name, i.grams, i.kcal,
                  i.protein, i.fat, i.carbs, i.edited_by_user
           FROM meals m LEFT JOIN meal_items i ON i.meal_id = m.id
           WHERE m.user_id = ? AND m.day = ?
           ORDER BY m.eaten_at, m.id, i.id""",
        (user_id, day_iso),
    ).fetchall()

    daily = conn.execute(
        "SELECT * FROM daily_logs WHERE user_id = ? AND day = ?",
        (user_id, day_iso),
    ).fetchone()
    body = latest_weight(conn, user_id, day_iso)

    meals = _group_meals(meals_rows)
    totals = calc.meal_totals([item for meal in meals for item in meal["items"]])
    targets = healthy_targets(profile)

    current_weight = float(body["weight_kg"]) if body and body["weight_kg"] else current_weight_kg(profile)
    goal_weight = profile["goal_weight_kg"]
    start_weight = profile["start_weight_kg"]
    bmr_value, tdee_value = _bmr_tdee(profile, current_weight)

    day_started_iso = daily["day_started_at"] if daily else None
    day_started = local_hhmm(day_started_iso, tz_name)
    water_ml = int(daily["water_ml"]) if daily else 0
    steps = int(daily["steps"]) if daily else 0
    glass_ml = int(profile["glass_ml"] or 250)
    water_target = int(profile["water_ml_target"] or 2500)
    steps_target = int(profile["steps_target"] or 10000)

    plan_index, plan_total = calc.plan_day_index(day_iso, profile["plan_start_date"], profile["goal_date"])
    plan_percent = int(round(plan_index / plan_total * 100)) if plan_total else 0

    ctx = {
        "day": day_iso,
        "day_label": formats.fmt_date_weekday(day_iso),
        "date_label": formats.fmt_date(day_iso),
        "today": today,
        "yesterday": add_days(today, -1),
        "is_today": day_iso == today,
        "prev_iso": add_days(day_iso, -1),
        "next_iso": None if day_iso >= today else add_days(day_iso, 1),
        "language": profile["language"] or "ru",
        "theme": profile["theme"] if profile["theme"] in ("light", "dark") else "light",
        "timezone": tz_name,
        "now": formats.now_hhmm(tz_name),
        "targets": targets,
        "bmr": bmr_value,
        "tdee": tdee_value,
        "balance": tdee_value - targets["kcal"],
        "totals": totals,
        "remaining": {
            key: calc.remaining(targets[key], totals[key]) for key in ("kcal", "protein", "fat", "carbs")
        },
        "percents": {
            key: calc.percent_of_target(calc.remaining(targets[key], totals[key]), targets[key])
            for key in ("kcal", "protein", "fat", "carbs")
        },
        "hints": {
            key: _localize_hint(calc.macro_hint(key, totals[key], targets[key], bool(day_started)))
            for key in ("kcal", "protein", "fat", "carbs")
        },
        "ring": _ring(totals["kcal"], targets["kcal"]),
        "meals": meals,
        "meals_count": len(meals),
        "water": {
            "ml": water_ml,
            "target_ml": water_target,
            "glass_ml": glass_ml,
            "glasses": water_ml // glass_ml if glass_ml else 0,
            "liters": formats.fmt_liters(water_ml),
            "target_liters": formats.fmt_liters(water_target),
            "percent": int(round(min(100, water_ml / water_target * 100))) if water_target else 0,
        },
        "steps": {
            "value": steps,
            "target": steps_target,
            "percent": int(round(min(100, steps / steps_target * 100))) if steps_target else 0,
        },
        "day_started": day_started,
        "weight": {
            "current": current_weight,
            "start": start_weight,
            "goal": goal_weight,
            "waist": body["waist_cm"] if body else None,
            "record_day": body["day"] if body else None,
            "has_record": body is not None,
            "progress": calc.weight_progress(start_weight, current_weight, goal_weight),
            "goal_date_label": formats.fmt_date(profile["goal_date"]) if profile["goal_date"] else "—",
        },
        "plan": {
            "index": plan_index,
            "total": plan_total,
            "percent": plan_percent,
            "rate": calc.plan_rate_kg_per_week(start_weight, goal_weight, plan_total),
            "goal_date_label": formats.fmt_date(profile["goal_date"]) if profile["goal_date"] else "—",
        },
        "profile": {
            "sex": profile["sex"],
            "birth_date": profile["birth_date"],
            "height_cm": profile["height_cm"],
            "activity_level": profile["activity_level"],
            "start_weight_kg": start_weight,
            "goal_weight_kg": goal_weight,
            "goal_date": profile["goal_date"],
            "goal_type": profile["goal_type"],
            "calorie_adjust_pct": profile["calorie_adjust_pct"],
            "plan_start_date": profile["plan_start_date"],
            "timezone": tz_name,
            "water_ml_target": water_target,
            "glass_ml": glass_ml,
            "steps_target": steps_target,
            "kcal_target": profile["kcal_target"],
            "protein_g": profile["protein_g"],
            "fat_g": profile["fat_g"],
            "carbs_g": profile["carbs_g"],
        },
    }
    return ctx


def _group_meals(rows) -> list[dict]:
    """Склеивает строки join-запроса в приёмы пищи с продуктами."""
    meals: dict[int, dict] = {}
    for row in rows:
        meal = meals.setdefault(
            row["meal_id"],
            {
                "id": row["meal_id"],
                "time": formats.fmt_time(row["eaten_at"]),
                "title": row["title"],
                "meal_type": row["meal_type"],
                "source_text": row["source_text"],
                "has_photo": bool(row["has_photo"]),
                "items": [],
                "totals": {"kcal": 0.0, "protein": 0.0, "fat": 0.0, "carbs": 0.0},
            },
        )
        if row["item_id"] is None:
            continue
        item = {
            "id": row["item_id"],
            "name": row["name"],
            "grams": row["grams"],
            "kcal": row["kcal"],
            "protein": row["protein"],
            "fat": row["fat"],
            "carbs": row["carbs"],
            "edited_by_user": bool(row["edited_by_user"]),
        }
        item["check_values"] = calc.macros_mismatch(item)
        meal["items"].append(item)
    for meal in meals.values():
        meal["totals"] = calc.meal_totals(meal["items"])
    return sorted(meals.values(), key=lambda meal: meal["time"])


def local_hhmm(value: str | None, tz_name: str | None) -> str | None:
    """Переводит UTC-метку из БД в локальное HH:MM пользователя."""
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(formats.local_tz(tz_name)).strftime("%H:%M")


def build_summary(ctx: dict) -> str:
    """Собирает простой текст для вставки в мессенджер."""
    targets = ctx["targets"]
    totals = ctx["totals"]
    left = round(ctx["remaining"]["kcal"])
    if left >= 0:
        kcal_line = t(
            "summary.kcal",
            eaten=formats.fmt_num(totals["kcal"]),
            target=formats.fmt_num(targets["kcal"]),
            left=formats.fmt_num(left),
        )
    else:
        kcal_line = t(
            "summary.kcal_over",
            eaten=formats.fmt_num(totals["kcal"]),
            target=formats.fmt_num(targets["kcal"]),
            over=formats.fmt_num(abs(left)),
        )
    meals_line = (
        "; ".join(
            f"{meal['time']} {meal['title']} — {formats.fmt_num(meal['totals']['kcal'])} {t('unit.kcal')}"
            for meal in ctx["meals"]
        )
        or t("summary.none")
    )
    weight_line = t(
        "summary.weight",
        weight=formats.fmt_soft(ctx["weight"]["current"]),
        goal=formats.fmt_soft(ctx["weight"]["goal"]) if ctx["weight"]["goal"] else "—",
    )
    lines = [
        t("summary.header", date=ctx["day_label"]),
        kcal_line,
        t(
            "summary.macros",
            p=formats.fmt_num(totals["protein"]),
            pt=formats.fmt_num(targets["protein"]),
            f=formats.fmt_num(totals["fat"]),
            ft=formats.fmt_num(targets["fat"]),
            c=formats.fmt_num(totals["carbs"]),
            ct=formats.fmt_num(targets["carbs"]),
        ),
        t("summary.meals", list=meals_line),
        t(
            "summary.water",
            water=ctx["water"]["liters"],
            target=ctx["water"]["target_liters"],
            steps=formats.fmt_num(ctx["steps"]["value"]),
            steps_target=formats.fmt_num(ctx["steps"]["target"]),
        ),
        weight_line,
    ]
    return "\n".join(lines) + "\n"


