import json
from unittest.mock import MagicMock, patch

from app.service import recipe_ocr


def _mock_completion(content: str) -> MagicMock:
    response = MagicMock()
    response.choices[0].message.content = content
    return response


def _use_llm(monkeypatch):
    monkeypatch.setattr(recipe_ocr, "LLM_MODEL", "test-model")


def test_is_configured_reflects_llm_model(monkeypatch):
    monkeypatch.setattr(recipe_ocr, "LLM_MODEL", None)
    assert recipe_ocr.is_configured() is False

    monkeypatch.setattr(recipe_ocr, "LLM_MODEL", "test-model")
    assert recipe_ocr.is_configured() is True


def test_scan_recipe_photos_parses_valid_response(monkeypatch):
    _use_llm(monkeypatch)
    payload = {
        "name": "Pancakes",
        "steps": ["Mix 300g flour with milk.", "Fry until golden."],
        "time": 20,
        "cook_time": 10,
        "prep_time": 10,
        "yields": 4,
        "ingredients": ["300g flour", "2 eggs"],
    }
    with patch.object(
        recipe_ocr, "completion", return_value=_mock_completion(json.dumps(payload))
    ):
        result = recipe_ocr.scan_recipe_photos([b"photo-bytes"])

    assert result is not None
    assert "steps" not in result
    assert result["description"] == "1. Mix 300g flour with milk.\n2. Fry until golden."
    assert result["name"] == "Pancakes"
    assert result["ingredients"] == ["300g flour", "2 eggs"]


def test_scan_recipe_photos_sends_one_image_block_per_photo(monkeypatch):
    _use_llm(monkeypatch)
    payload = {"name": "Pancakes", "ingredients": []}
    with patch.object(
        recipe_ocr, "completion", return_value=_mock_completion(json.dumps(payload))
    ) as mocked_completion:
        recipe_ocr.scan_recipe_photos([b"photo-1", b"photo-2"])

    content = mocked_completion.call_args.kwargs["messages"][1]["content"]
    image_blocks = [c for c in content if c["type"] == "image_url"]
    assert len(image_blocks) == 2
    assert all(
        b["image_url"]["url"].startswith("data:image/jpeg;base64,")
        for b in image_blocks
    )


def test_scan_recipe_photos_returns_none_for_malformed_json(monkeypatch):
    _use_llm(monkeypatch)
    with patch.object(
        recipe_ocr, "completion", return_value=_mock_completion("not json")
    ):
        assert recipe_ocr.scan_recipe_photos([b"photo-bytes"]) is None


def test_scan_recipe_photos_returns_none_when_name_missing(monkeypatch):
    _use_llm(monkeypatch)
    payload = {"ingredients": ["300g flour"]}
    with patch.object(
        recipe_ocr, "completion", return_value=_mock_completion(json.dumps(payload))
    ):
        assert recipe_ocr.scan_recipe_photos([b"photo-bytes"]) is None


def test_translate_returns_translation(monkeypatch):
    _use_llm(monkeypatch)
    with patch.object(
        recipe_ocr,
        "completion",
        return_value=_mock_completion(json.dumps({"text": "Pfannkuchen"})),
    ) as mocked_completion:
        assert recipe_ocr.translate("Pancakes", "de") == "Pfannkuchen"

    systemMessage = mocked_completion.call_args.kwargs["messages"][0]["content"]
    assert "Deutsch" in systemMessage


def test_translate_skips_unknown_language_and_empty_text(monkeypatch):
    _use_llm(monkeypatch)
    with patch.object(recipe_ocr, "completion") as mocked_completion:
        assert recipe_ocr.translate("Pancakes", None) is None
        assert recipe_ocr.translate("Pancakes", "not-a-language") is None
        assert recipe_ocr.translate("   ", "de") is None

    mocked_completion.assert_not_called()


def test_translate_returns_none_on_failure(monkeypatch):
    _use_llm(monkeypatch)
    with patch.object(
        recipe_ocr, "completion", return_value=_mock_completion("not json")
    ):
        assert recipe_ocr.translate("Pancakes", "de") is None


def test_merge_ingredient_amounts_into_description_success(monkeypatch):
    _use_llm(monkeypatch)
    with patch.object(
        recipe_ocr,
        "completion",
        return_value=_mock_completion(
            json.dumps({"steps": ["Mix 300g flour with milk."]})
        ),
    ):
        result = recipe_ocr.merge_ingredient_amounts_into_description(
            "Mix flour with milk.", [{"name": "flour", "description": "300g"}]
        )

    assert result == "1. Mix 300g flour with milk."


def test_merge_ingredient_amounts_into_description_returns_none_on_failure(
    monkeypatch,
):
    _use_llm(monkeypatch)
    with patch.object(
        recipe_ocr, "completion", return_value=_mock_completion("not json")
    ):
        result = recipe_ocr.merge_ingredient_amounts_into_description(
            "Mix flour with milk.", [{"name": "flour", "description": "300g"}]
        )

    assert result is None


def test_merge_ingredient_amounts_into_description_returns_none_for_no_items():
    assert (
        recipe_ocr.merge_ingredient_amounts_into_description("Mix flour with milk.", [])
        is None
    )
