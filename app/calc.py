"""Все формулы проекта: чистые функции без доступа к БД.

Каждая функция получает числа и возвращает числа, поэтому расчёты
покрываются тестами без базы и без FastAPI.
"""

import math

ACTIVITY_LEVELS = {
    "sedentary": 1.2,
    "light": 1.375,
    "moderate": 1.55,
    "active": 1.725,
    "very_active": 1.9,
}

GOAL_TYPES = ("loss", "maintain", "gain")
DEFAULT_ADJUST_PCT = 20.0
MIN_ADJUST_PCT = 10.0
MAX_ADJUST_PCT = 20.0

# Рекомендуемые диапазоны БЖУ, % от калорий (справочник для профиля).
GOAL_MACRO_RANGES = {
    "loss": {"protein": (25.0, 35.0), "fat": (25.0, 30.0), "carbs": (40.0, 50.0)},
    "maintain": {"protein": (25.0, 30.0), "fat": (25.0, 30.0), "carbs": (40.0, 50.0)},
    "gain": {"protein": (30.0, 35.0), "fat": (20.0, 25.0), "carbs": (45.0, 55.0)},
}


def round_half_up(value: float) -> int:
    """Обычное округление до целого (0,5 — вверх), без банковского."""
    return int(math.floor(float(value) + 0.5))


def clamp(value: float, low: float, high: float) -> float:
    """Ограничивает значение отрезком [low, high]."""
    return max(low, min(high, value))


def age_on(birth_date_iso: str | None, today_iso: str) -> int:
    """Полных лет на указанную дату."""
    if not birth_date_iso:
        return 30
    born = _date(birth_date_iso)
    today = _date(today_iso)
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def _date(value):
    """Мини-парсер ISO-даты, чтобы calc.py не зависел от остальных модулей."""
    from datetime import date

    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def bmr(sex: str | None, weight_kg: float, height_cm: float, age_years: int) -> float:
    """Базовый обмен по Миффлину — Сан Жеору, ккал/сутки."""
    base = 10.0 * weight_kg + 6.25 * height_cm - 5.0 * age_years
    if sex == "female":
        return base - 161.0
    return base + 5.0


def tdee(bmr_kcal: float, activity_level: str | None) -> float:
    """Суточный расход: BMR × коэффициент активности."""
    coefficient = ACTIVITY_LEVELS.get(activity_level or "moderate", 1.55)
    return bmr_kcal * coefficient


def normalize_goal(goal_type: str | None) -> str:
    """Приводит цель к одному из трёх известных значений."""
    return goal_type if goal_type in GOAL_TYPES else "loss"


def normalize_adjust(goal_type: str | None, adjust_pct) -> int:
    """Дефицит/профицит в процентах: 0 для поддержания, 10–20 для остальных."""
    if normalize_goal(goal_type) == "maintain":
        return 0
    try:
        value = float(adjust_pct)
    except (TypeError, ValueError):
        value = DEFAULT_ADJUST_PCT
    return int(round(clamp(value, MIN_ADJUST_PCT, MAX_ADJUST_PCT)))


def calorie_goal(tdee_kcal: float, goal_type: str | None, adjust_pct=DEFAULT_ADJUST_PCT) -> int:
    """Целевая калорийность: TDEE минус дефицит, равна TDEE или плюс профицит."""
    goal = normalize_goal(goal_type)
    if goal == "maintain":
        return int(round(tdee_kcal))
    percent = normalize_adjust(goal, adjust_pct)
    factor = 1.0 - percent / 100.0 if goal == "loss" else 1.0 + percent / 100.0
    return int(round(tdee_kcal * factor))


def goal_macro_percents(goal_type: str | None) -> dict:
    """Проценты БЖУ: белки по максимуму, жиры по минимуму, углеводы — остаток."""
    ranges = GOAL_MACRO_RANGES[normalize_goal(goal_type)]
    protein = ranges["protein"][1]
    fat = ranges["fat"][0]
    return {"protein": protein, "fat": fat, "carbs": 100.0 - protein - fat}


def goal_macros(kcal: int, goal_type: str | None) -> dict:
    """Граммы БЖУ от целевой калорийности: белки/углеводы ÷ 4, жиры ÷ 9."""
    shares = goal_macro_percents(goal_type)
    return {
        "protein": round_half_up(kcal * shares["protein"] / 100.0 / 4),
        "fat": round_half_up(kcal * shares["fat"] / 100.0 / 9),
        "carbs": round_half_up(kcal * shares["carbs"] / 100.0 / 4),
    }


def goal_targets(
    sex: str | None,
    current_weight_kg: float,
    height_cm: float,
    age_years: int,
    activity_level: str | None,
    goal_type: str | None = "loss",
    adjust_pct=DEFAULT_ADJUST_PCT,
) -> dict:
    """Считает BMR, TDEE, целевую калорийность и БЖУ за один вызов."""
    bmr_value = bmr(sex, current_weight_kg, height_cm, age_years)
    tdee_value = tdee(bmr_value, activity_level)
    kcal = calorie_goal(tdee_value, goal_type, adjust_pct)
    macros = goal_macros(kcal, goal_type)
    return {
        "bmr": int(round(bmr_value)),
        "tdee": int(round(tdee_value)),
        "kcal": kcal,
        **macros,
        "adjust_pct": normalize_adjust(goal_type, adjust_pct),
    }


def remaining(target: float, eaten: float) -> float:
    """Остаток до цели; при перерасходе становится отрицательным."""
    return float(target) - float(eaten)


def percent_of_target(remaining_value: float, target: float) -> int:
    """Доля остатка от цели в процентах, ограниченная 0–100."""
    if not target:
        return 0
    return int(round(clamp(remaining_value / float(target) * 100.0, 0, 100)))


def weight_progress(start: float | None, current: float | None, goal: float | None) -> int:
    """Прогресс к цели по весу в процентах, 0–100."""
    if not start or current is None or not goal:
        return 0
    if abs(start - goal) < 0.01:
        return 100
    return int(round(clamp((start - current) / (start - goal) * 100.0, 0, 100)))


def plan_day_index(selected_iso: str, start_iso: str | None, goal_iso: str | None) -> tuple[int, int]:
    """День плана: (номер дня, всего дней). Без дат плана — (0, 0)."""
    if not start_iso or not goal_iso:
        return 0, 0
    start = _date(start_iso)
    goal = _date(goal_iso)
    total = (goal - start).days + 1
    if total <= 0:
        return 0, 0
    index = ( _date(selected_iso) - start).days + 1
    return max(1, min(total, index)), total


def plan_rate_kg_per_week(start_kg: float | None, goal_kg: float | None, total_days: int) -> float:
    """Темп плана в кг/нед: для похудения число отрицательное."""
    if not start_kg or not goal_kg or total_days <= 0:
        return 0.0
    weeks = total_days / 7.0
    return round(-(start_kg - goal_kg) / weeks, 2)


def meal_totals(items: list[dict]) -> dict:
    """Суммирует КБЖУ продуктов одного приёма пищи."""
    return {
        "kcal": round(sum(float(item.get("kcal") or 0) for item in items), 1),
        "protein": round(sum(float(item.get("protein") or 0) for item in items), 1),
        "fat": round(sum(float(item.get("fat") or 0) for item in items), 1),
        "carbs": round(sum(float(item.get("carbs") or 0) for item in items), 1),
    }


def macros_mismatch(item: dict, tolerance: float = 0.25) -> bool:
    """Проверяет, расходятся ли ккал с БЖУ больше чем на 25 %."""
    kcal = float(item.get("kcal") or 0)
    if kcal <= 0:
        return False
    from_macros = 4 * float(item.get("protein") or 0) + 9 * float(item.get("fat") or 0) + 4 * float(item.get("carbs") or 0)
    return abs(kcal - from_macros) > tolerance * kcal


def macro_hint(kind: str, eaten: float, target: float, day_started: bool) -> dict:
    """Статичная подсказка под строкой макроса (без ИИ).

    Возвращает ключ перевода и сырые числа: форматирование числа под язык
    делает слой отображения.
    """
    if not day_started and eaten <= 0:
        return {"key": "hint.day_not_started", "n": 0, "unit": "g"}
    if eaten <= 0:
        if kind == "protein":
            return {"key": "hint.no_protein", "n": 0, "unit": "g"}
        return {"key": "hint.no_entries", "n": 0, "unit": "g"}
    if eaten > target:
        over = round(eaten - target)
        return {"key": "hint.over", "n": over, "unit": "kcal" if kind == "kcal" else "g"}
    left = round(target - eaten)
    return {"key": f"hint.left_{kind}", "n": left, "unit": "kcal" if kind == "kcal" else "g"}
