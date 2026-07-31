import base64
import json
from typing import Any, cast

from litellm import completion

from app.config import LLM_API_URL, LLM_MODEL, SUPPORTED_LANGUAGES
from app.util.llm_json import call_with_schema_fallback, parse_llm_json


def is_configured() -> bool:
    return bool(LLM_MODEL)


def _language_instruction(target_language: str | None) -> str:
    if target_language not in SUPPORTED_LANGUAGES:
        return ""
    language = SUPPORTED_LANGUAGES[target_language]
    return f" Translate all text in your response to {language}. Your target language is {language}. Respond in {language} from the start."


def _image_data_url(data: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(data).decode()


_RECIPE_SCAN_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "recipe_scan",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "steps": {"type": "array", "items": {"type": "string"}},
                "time": {"type": ["integer", "null"]},
                "cook_time": {"type": ["integer", "null"]},
                "prep_time": {"type": ["integer", "null"]},
                "yields": {"type": ["integer", "null"]},
                "ingredients": {"type": "array", "items": {"type": "string"}},
            },
            "required": [
                "name",
                "steps",
                "time",
                "cook_time",
                "prep_time",
                "yields",
                "ingredients",
            ],
            "additionalProperties": False,
        },
    },
}

_TRANSLATION_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "translation",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
            "additionalProperties": False,
        },
    },
}

_MERGE_DESCRIPTION_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "merged_description",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {"steps": {"type": "array", "items": {"type": "string"}}},
            "required": ["steps"],
            "additionalProperties": False,
        },
    },
}


def _steps_to_description(steps: list[Any]) -> str | None:
    if not steps or not all(isinstance(s, str) and s.strip() for s in steps):
        return None
    return "\n".join(f"{i + 1}. {s.strip()}" for i, s in enumerate(steps))


def scan_recipe_photos(
    images: list[bytes], target_language: str | None = None
) -> dict[str, Any] | None:
    """Sends one or more photos of a (possibly multi-page) cookbook recipe to a
    vision-capable LLM and asks it to transcribe them into a structured draft
    recipe, with ingredient amounts already woven into the instructions text
    since the model is writing that text fresh from the photos anyway.
    Returns None if the photos can't be read into a recipe.
    """
    systemMessage = (
        "You are a tool that transcribes photos of a recipe page (possibly "
        "several photos covering title, ingredients and instructions of the "
        "same recipe) into only JSON in the form of "
        '{"name": str, "steps": [str, ...], "time": int, "cook_time": int, '
        '"prep_time": int, "yields": int, "ingredients": [str, ...]}. '
        '"steps" is the instructions, split into cooking steps (one array '
        "entry per step, in order, without numbering or list markers - "
        "just the plain step text), with the amount of each ingredient "
        "(from the ingredient list) mentioned inline at the point that "
        "ingredient is used, instead of only in the ingredient list. "
        "Times are in minutes. "
        '"yields" is the number of servings/portions. "ingredients" is the '
        "raw ingredient list, one string per ingredient, exactly as written "
        '(e.g. "300g flour"). Omit fields you cannot read from the photos '
        "rather than guessing. Return only JSON and nothing else."
        + _language_instruction(target_language)
    )

    content: list[dict[str, Any]] = [
        {"type": "text", "text": "Transcribe this recipe."}
    ]
    for image in images:
        content.append(
            {"type": "image_url", "image_url": {"url": _image_data_url(image)}}
        )

    messages = [
        {"role": "system", "content": systemMessage},
        {"role": "user", "content": content},
    ]

    def call(response_format: dict[str, Any] | None) -> dict[str, Any] | None:
        response = completion(
            model=cast(str, LLM_MODEL),
            api_base=LLM_API_URL,
            messages=messages,
            response_format=response_format,
        )
        result = parse_llm_json(response.choices[0].message.content)
        if not isinstance(result, dict) or not result.get("name"):
            return None
        if not isinstance(result.get("ingredients", []), list):
            return None
        return result

    result = call_with_schema_fallback(
        "Recipe photo scan", _RECIPE_SCAN_RESPONSE_FORMAT, call
    )
    if result is None:
        return None

    steps = result.pop("steps", None)
    result["description"] = (
        _steps_to_description(steps) if isinstance(steps, list) else None
    ) or ""

    return result


def translate(text: str, target_language: str | None) -> str | None:
    """Translates a short piece of text (e.g. a scraped recipe title) into the
    household's language so it matches the ingredients and instructions, which
    are translated by the AI already. Returns None if the text is empty, the
    language is unknown or the translation failed, so the caller can keep the
    original.
    """
    if not text.strip() or target_language not in SUPPORTED_LANGUAGES:
        return None

    language = SUPPORTED_LANGUAGES[target_language]
    systemMessage = (
        "You are a tool that translates a recipe title into "
        f"{language}. You receive JSON in the form of "
        '{"text": str} and return only JSON in the form of {"text": str} '
        f"with the translation. If the text already is {language}, return it "
        "unchanged. Translate only - do not add, explain or reformat "
        "anything. Return only JSON and nothing else."
    )

    messages = [
        {"role": "system", "content": systemMessage},
        {"role": "user", "content": json.dumps({"text": text})},
    ]

    def call(response_format: dict[str, Any] | None) -> str | None:
        response = completion(
            model=cast(str, LLM_MODEL),
            api_base=LLM_API_URL,
            messages=messages,
            response_format=response_format,
        )
        result = parse_llm_json(response.choices[0].message.content)
        translated = result.get("text") if isinstance(result, dict) else None
        if not isinstance(translated, str) or not translated.strip():
            return None
        return translated.strip()

    return call_with_schema_fallback("Translation", _TRANSLATION_RESPONSE_FORMAT, call)


def merge_ingredient_amounts_into_description(
    description: str,
    items: list[dict[str, str | None]],
    target_language: str | None = None,
) -> str | None:
    """Rewrites a recipe's instructions text so the amount of each ingredient
    is mentioned inline at the point it's used, using the amounts already on
    file for that recipe (e.g. from the ingredient list). Returns None if the
    rewrite failed, so the caller can keep the original description.
    """
    if not items:
        return None

    systemMessage = (
        "You are a tool that splits recipe instructions into a list of "
        "cooking steps. Treat each paragraph of the original instructions "
        "as one step; do not split, merge, or drop any step or detail - "
        "every piece of information in the original instructions must "
        "still be present somewhere in the result. Within each step, "
        "mention the amount of each ingredient inline, at the point that "
        "ingredient is used, using the amounts given to you - do not "
        "invent amounts for ingredients you weren't given one for. "
        "Otherwise keep the wording as close to the original as "
        "possible; only rephrase where needed to fit in the amount or to "
        "stay grammatically correct. Do not number the steps yourself and "
        "do not include any list markers - just return the plain step "
        "text for each step, one array entry per step, in order. For "
        'example, given the instructions "Peel and dice the onion. Fry '
        'until golden." and the ingredient {"name": "onion", "amount": '
        '"1"}, you return: {"steps": ["Peel and dice 1 onion.", "Fry '
        'until golden."]}. You receive JSON in the form of '
        '{"description": str, "ingredients": [{"name": str, "amount": str}, ...]} '
        'and return only JSON in the form of {"steps": [str, ...]}. '
        "Return only JSON and nothing else." + _language_instruction(target_language)
    )

    userMessage = json.dumps(
        {
            "description": description,
            "ingredients": [
                {"name": item["name"], "amount": item["description"]}
                for item in items
                if item.get("description")
            ],
        }
    )

    messages = [
        {"role": "system", "content": systemMessage},
        {"role": "user", "content": userMessage},
    ]

    def call(response_format: dict[str, Any] | None) -> str | None:
        response = completion(
            model=cast(str, LLM_MODEL),
            api_base=LLM_API_URL,
            messages=messages,
            response_format=response_format,
        )
        result = parse_llm_json(response.choices[0].message.content)
        steps = result.get("steps") if isinstance(result, dict) else None
        return _steps_to_description(steps) if isinstance(steps, list) else None

    return call_with_schema_fallback(
        "Description refinement", _MERGE_DESCRIPTION_RESPONSE_FORMAT, call
    )
