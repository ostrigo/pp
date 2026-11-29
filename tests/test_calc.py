"""Тесты расчётов из раздела 7 ТЗ."""

import pytest

from app import calc


def test_bmr_male():
    """Миффлин — Сан Жеор для мужчины 86 кг, 180 см, 45 лет."""
    assert calc.bmr("male", 86, 180, 45) == pytest.approx(1765.0)


def test_bmr_female():
    """Женская формула вычитает 161 вместо прибавки 5."""
    expected = 10 * 70 + 6.25 * 165 - 5 * 30 - 161
    assert calc.bmr("female", 70, 165, 30) == pytest.approx(expected)


def test_tdee_uses_activity_coefficient():
    """TDEE = BMR × коэффициент активности."""
    assert calc.tdee(1765, "light") == pytest.approx(1765 * 1.375)
    assert calc.tdee(1765, "sedentary") == pytest.approx(1765 * 1.2)
    assert calc.tdee(1765, "unknown-level") == pytest.approx(1765 * 1.55)


def test_calorie_goal_by_goal_and_adjust():
    """Целевая калорийность: дефицит, TDEE или профицит."""
    assert calc.calorie_goal(2454, "loss", 20) == 1963
    assert calc.calorie_goal(2454, "loss", 10) == 2209
    assert calc.calorie_goal(2454, "maintain", 20) == 2454
    assert calc.calorie_goal(2454, "gain", 20) == 2945
    assert calc.calorie_goal(2454, "gain", 10) == 2699
    # процент ограничен 10–20, для поддержания всегда 0
    assert calc.calorie_goal(2000, "loss", 5) == 1800
    assert calc.normalize_adjust("maintain", 20) == 0


def test_goal_macro_percents_max_protein_min_fat():
    """Белки — максимум диапазона, жиры — минимум, углеводы — остаток."""
    assert calc.goal_macro_percents("loss") == {"protein": 35.0, "fat": 25.0, "carbs": 40.0}
    assert calc.goal_macro_percents("maintain") == {"protein": 30.0, "fat": 25.0, "carbs": 45.0}
    assert calc.goal_macro_percents("gain") == {"protein": 35.0, "fat": 20.0, "carbs": 45.0}
    for goal in calc.GOAL_TYPES:
        percents = calc.goal_macro_percents(goal)
        ranges = calc.GOAL_MACRO_RANGES[goal]
        assert percents["protein"] == ranges["protein"][1]
        assert percents["fat"] == ranges["fat"][0]
        assert sum(percents.values()) == pytest.approx(100.0)
        assert ranges["carbs"][0] <= percents["carbs"] <= ranges["carbs"][1]

    assert calc.goal_macros(2000, "loss") == {"protein": 175, "fat": 56, "carbs": 200}


def test_goal_targets_returns_bmr_tdee_and_goal():
    """Один вызов отдаёт BMR, TDEE, целевую калорийность и БЖУ."""
    values = calc.goal_targets("male", 86, 180, 45, "light", "loss", 20)
    assert values["bmr"] == 1765
    assert values["tdee"] == 2427
    assert values["kcal"] == 1942
    assert values["protein"] == 170
    assert values["fat"] == 54
    assert values["carbs"] == 194
    assert values["adjust_pct"] == 20


def test_remaining_and_percent():
    """Остаток может быть отрицательным, процент ограничен 0–100."""
    assert calc.remaining(1950, 1230) == 720
    assert calc.remaining(1950, 2100) == -150
    assert calc.percent_of_target(720, 1950) == 37
    assert calc.percent_of_target(-150, 1950) == 0
    assert calc.percent_of_target(5000, 1950) == 100


def test_weight_progress_clamped():
    """Прогресс к весу не выходит за 0–100 и учитывает равенство старта и цели."""
    assert calc.weight_progress(86, 80.5, 75) == 50
    assert calc.weight_progress(86, 90, 75) == 0
    assert calc.weight_progress(86, 70, 75) == 100
    assert calc.weight_progress(86, 80, 86) == 100


def test_plan_day_index_and_rate():
    """День плана и темп считаются по датам старта и цели."""
    index, total = calc.plan_day_index("2026-11-28", "2026-11-01", "2027-01-29")
    assert (index, total) == (28, 90)
    assert calc.plan_rate_kg_per_week(86, 75, 90) == pytest.approx(-0.86)
    assert calc.plan_day_index("2026-11-28", None, None) == (0, 0)


def test_age_on_handles_birthday():
    """Возраст считается по полным годам."""
    assert calc.age_on("1981-05-20", "2026-11-28") == 45
    assert calc.age_on("1981-12-01", "2026-11-28") == 44
    assert calc.age_on(None, "2026-11-28") == 30


def test_meal_totals_and_mismatch():
    """Итоги приёма суммируются, расхождение ккал с БЖУ ловится."""
    items = [
        {"kcal": 155, "protein": 12.6, "fat": 10.6, "carbs": 1.1},
        {"kcal": 180, "protein": 25.5, "fat": 7.5, "carbs": 4.5},
    ]
    totals = calc.meal_totals(items)
    assert totals["kcal"] == 335
    assert totals["protein"] == pytest.approx(38.1)

    bad = {"kcal": 500, "protein": 1, "fat": 1, "carbs": 1}
    assert calc.macros_mismatch(bad) is True
    assert calc.macros_mismatch(items[0]) is False


def test_macro_hint_rules():
    """Подсказки: день не начат, нет белка, перебор, остаток."""
    assert calc.macro_hint("protein", 0, 170, False)["key"] == "hint.day_not_started"
    assert calc.macro_hint("protein", 0, 170, True)["key"] == "hint.no_protein"
    assert calc.macro_hint("fat", 0, 65, True)["key"] == "hint.no_entries"
    assert calc.macro_hint("fat", 80, 65, True) == {"key": "hint.over", "n": 15, "unit": "g"}
    assert calc.macro_hint("kcal", 1000, 1950, True)["key"] == "hint.left_kcal"
