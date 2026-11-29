"""Тесты разбора ответа DeepSeek (раздел 6.4)."""

import json

import pytest

from app import deepseek
from app.deepseek import ParseError, validate_response


def item(**overrides):
    """Продукт с корректными значениями по умолчанию."""
    base = {
        "name": "Яйцо",
        "grams": 100,
        "kcal": 155,
        "protein": 12.6,
        "fat": 10.6,
        "carbs": 1.1,
        "confidence": "high",
    }
    base.update(overrides)
    return base


def meal(items=None, **overrides):
    """Полный ответ модели."""
    base = {
        "title": "Омлет",
        "meal_type": "breakfast",
        "items": [item()] if items is None else items,
        "notes": "",
    }
    base.update(overrides)
    return json.dumps(base, ensure_ascii=False)


def test_valid_json():
    """Корректный JSON разбирается, числа нормализуются."""
    result = validate_response(meal())
    assert result["title"] == "Омлет"
    assert result["meal_type"] == "breakfast"
    assert result["items"][0]["grams"] == 100
    assert result["totals"]["kcal"] == 155
    assert result["items"][0]["check_values"] is False


def test_json_in_markdown_fence():
    """JSON в ```json … ``` тоже принимается."""
    wrapped = "```json\n" + meal() + "\n```"
    assert validate_response(wrapped)["items"][0]["name"] == "Яйцо"


def test_empty_items():
    """Пустой список продуктов — ошибка с ключом перевода."""
    with pytest.raises(ParseError) as error:
        validate_response(meal(items=[], notes="это не еда"))
    assert str(error.value) == "error.ai_no_items"


def test_garbage():
    """Мусор вместо JSON — ошибка разбора."""
    for content in ("привет", "{", "[1, 2, 3]", "null"):
        with pytest.raises(ParseError) as error:
            validate_response(content)
        assert str(error.value) == "error.ai_parse"


def test_negative_and_out_of_range_numbers():
    """Отрицательные и выходящие за лимиты числа отклоняются."""
    bad_grams = [item(grams=-10), item(grams=0), item(grams=3001)]
    bad_kcal = [item(kcal=-1), item(kcal=5001)]
    bad_macros = [item(protein=-2), item(fat=501), item(carbs=600)]
    for bad in bad_grams + bad_kcal + bad_macros:
        with pytest.raises(ParseError) as error:
            validate_response(meal(items=[bad]))
        assert str(error.value) == "error.ai_invalid"


def test_too_many_items():
    """Больше 20 продуктов — ошибка."""
    with pytest.raises(ParseError) as error:
        validate_response(meal(items=[item() for _ in range(21)]))
    assert str(error.value) == "error.ai_too_many"


def test_macros_mismatch_flagged():
    """Расхождение ккал с БЖУ больше 25 % помечается, но не отклоняется."""
    result = validate_response(meal(items=[item(kcal=500, protein=1, fat=1, carbs=1)]))
    assert result["items"][0]["check_values"] is True


def test_low_confidence_flagged():
    """Строки с низкой уверенностью помечаются."""
    result = validate_response(meal(items=[item(confidence="low")]))
    assert result["items"][0]["low_confidence"] is True


def test_unknown_meal_type_and_title():
    """Неизвестный тип приёма заменяется на snack, пустое имя — на заглушку."""
    result = validate_response(meal(meal_type="brunch", title=""))
    assert result["meal_type"] == "snack"
    assert result["title"]


def test_request_payload_has_json_mode():
    """Параметры вызова соответствуют разделу 6.2."""
    payload = deepseek.build_payload("2 яйца", "ru", "08:30")
    assert payload["response_format"] == {"type": "json_object"}
    assert payload["temperature"] == 0.2
    assert payload["max_tokens"] == 1500
    assert payload["stream"] is False
    assert payload["model"]
    assert "08:30" in payload["messages"][1]["content"]


def test_request_payload_with_image_uses_vision_model():
    """Фото уходит отдельным image_url-блоком, base64 не пишется в лог."""
    image = "data:image/jpeg;base64,AAAA"
    payload = deepseek.build_payload("", "ru", "08:30", image)
    assert payload["model"] == deepseek.config.DEEPSEEK_VISION_MODEL
    content = payload["messages"][1]["content"]
    assert isinstance(content, list)
    assert content[0]["type"] == "text"
    assert content[1] == {"type": "image_url", "image_url": {"url": image, "detail": "auto"}}

    logged = deepseek.request_for_log(payload)
    assert image not in logged
    assert "[image]" in logged


def test_strip_code_fence():
    """Обёртка снимается и без слова json."""
    assert deepseek.strip_code_fence('```\n{"a": 1}\n```') == '{"a": 1}'
    assert deepseek.strip_code_fence('{"a": 1}') == '{"a": 1}'
