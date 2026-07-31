from typing import Any, cast
import ingredient_parser
import ingredient_parser.dataclasses
from litellm import completion
import json

from app.config import SUPPORTED_LANGUAGES, LLM_MODEL, LLM_API_URL, app
from app.models import Household, Item
from app.util.llm_json import call_with_schema_fallback, parse_llm_json


class IngredientParsingResult:
    originalText: str | None = None
    name: str | None = None
    description: str | None = None

    def __init__(self, original_text, name, description):
        self.originalText = original_text
        self.name = name
        self.description = description

    def __str__(self):
        return f"{self.originalText} -> {self.name} ({self.description})"


def _is_group_heading(ingredient: str) -> bool:
    """Detects section headings some sites return inline with the ingredient
    list (e.g. "Für den Tofu:"), which aren't actual ingredients.
    """
    return ingredient.strip().endswith(":")


def _ingredients_response_format(count: int) -> dict[str, Any]:
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "ingredients_list",
            "strict": True,
            "schema": {
                "type": "object",
                "properties": {
                    "ingredients": {
                        "type": "array",
                        "minItems": count,
                        "maxItems": count,
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "description": {"type": "string"},
                            },
                            "required": ["name", "description"],
                            "additionalProperties": False,
                        },
                    }
                },
                "required": ["ingredients"],
                "additionalProperties": False,
            },
        },
    }


def _build_parsing_results(
    ingredients: list[str], llmResponse: list[dict[str, str]]
) -> list[IngredientParsingResult]:
    return [
        IngredientParsingResult(
            ingredients[i], llmResponse[i]["name"], llmResponse[i]["description"]
        )
        for i in range(len(ingredients))
    ]


def parseNLP(ingredients: list[str]) -> list[IngredientParsingResult]:
    def nlpAmountToDescription(
        amount: ingredient_parser.dataclasses.IngredientAmount
        | ingredient_parser.dataclasses.CompositeIngredientAmount,
    ) -> str:
        if isinstance(amount, ingredient_parser.dataclasses.CompositeIngredientAmount):
            return amount.text
        return f"{amount.quantity} {amount.unit}"

    def parseNLPSingle(ingredient: str) -> IngredientParsingResult:
        parsed = ingredient_parser.parse_ingredient(ingredient)
        if isinstance(parsed.name, list):
            name = parsed.name[0].text if parsed.name else None
        else:
            name = parsed.name.text
        description = (
            nlpAmountToDescription(parsed.amount[0]) if len(parsed.amount) > 0 else ""
        )
        # description = description + (" " if description else "") + (parsed.comment.text if parsed.comment else "") # Usually cooking instructions
        return IngredientParsingResult(ingredient, name, description)

    return [parseNLPSingle(e) for e in ingredients]


def parseLLM(
    ingredients: list[str], targetLanguageCode: str | None = None
) -> list[IngredientParsingResult] | None:
    systemMessage = """
You are a tool that returns only JSON in the form of [{"name": name, "description": description}, ...]. Split every string from the list into these two properties. You receive recipe ingredients and fill the name field with the singular name of the ingredient and everything else is the description. Translate the response into the specified language.

The name is the plain ingredient as it would be stocked in a kitchen. Words that only describe this particular ingredient (colour, variety, preparation, "vegan", "fresh", ...) belong in the description, not in the name. The description always starts with the amount, followed by those describing words.

For example in English:
Given: ["300g of Rice", "2 Chocolates", "1 red bell pepper", "2 vegan patties"] you return only:
[{"name": "Rice", "description": "300g"}, {"name": "Chocolate", "description": "2"}, {"name": "Bell pepper", "description": "1 red"}, {"name": "Patty", "description": "2 vegan"}]

Return only JSON and nothing else.
""" + (
        f"Translate the response to {SUPPORTED_LANGUAGES[targetLanguageCode]}. Translate the JSON content to {SUPPORTED_LANGUAGES[targetLanguageCode]}. Your target language is {SUPPORTED_LANGUAGES[targetLanguageCode]}. Respond in {SUPPORTED_LANGUAGES[targetLanguageCode]} from the start."
        if targetLanguageCode in SUPPORTED_LANGUAGES
        else ""
    )

    messages = [
        {
            "role": "system",
            "content": systemMessage,
        }
    ]

    userMessage: str = ""
    if targetLanguageCode in SUPPORTED_LANGUAGES:
        userMessage += f"Translate the response to {SUPPORTED_LANGUAGES[targetLanguageCode]}. Translate the JSON content to {SUPPORTED_LANGUAGES[targetLanguageCode]}. Your target language is {SUPPORTED_LANGUAGES[targetLanguageCode]}. Respond in {SUPPORTED_LANGUAGES[targetLanguageCode]} from the start."
        userMessage += "\n"

    userMessage += json.dumps(ingredients)
    messages.append(
        {
            "role": "user",
            "content": userMessage,
        }
    )

    def call(response_format: dict[str, Any] | None) -> list[dict[str, str]] | None:
        response = completion(
            model=cast(str, LLM_MODEL),
            api_base=LLM_API_URL,
            messages=messages,
            response_format=response_format,
        )
        result = parse_llm_json(response.choices[0].message.content)
        if response_format is not None and isinstance(result, dict):
            result = result.get("ingredients")
        if not isinstance(result, list):
            return None
        entries = cast(list[Any], result)
        if len(entries) != len(ingredients):
            return None
        if not all(
            isinstance(e, dict) and "name" in e and "description" in e for e in entries
        ):
            return None
        return cast(list[dict[str, str]], entries)

    llmResponse = call_with_schema_fallback(
        "Ingredient parsing", _ingredients_response_format(len(ingredients)), call
    )
    if llmResponse is None:
        return None

    return _build_parsing_results(ingredients, llmResponse)


def parseIngredients(
    ingredients: list[str],
    targetLanguageCode=None,
) -> list[IngredientParsingResult]:
    ingredients = [e for e in ingredients if not _is_group_heading(e)]
    if LLM_MODEL:
        try:
            return parseLLM(ingredients, targetLanguageCode) or parseNLP(ingredients)
        except Exception as e:
            # the rule-based parser still produces usable items, so this stays
            # a silent fallback - callers report AI outages from their own,
            # non-recoverable AI steps
            app.logger.warning(f"Error parsing ingredients ({e}), falling back to NLP")
    return parseNLP(ingredients)


def match_items_for_household(
    household: Household, parsed: list[IngredientParsingResult]
) -> dict[str, Any]:
    """Matches parsed ingredients against the household's existing items, keyed
    by the ingredient's original text - the shape recipe scraping/OCR review
    UIs expect so the user can confirm/change each match.

    Ingredients without an existing item are returned as an id-less item built
    from the parsed name and amount, so the review UI shows them preselected
    and saving the recipe creates them by name like any other new item.
    """
    items: dict[str, Any] = {}
    for ingredient in parsed:
        key = ingredient.originalText or ""
        name = ingredient.name if ingredient.name else key
        item = Item.find_name_starts_with(household.id, name)
        if item:
            items[key] = item.obj_to_dict() | {
                "description": ingredient.description,
                "optional": False,
            }
        else:
            items[key] = {
                "name": name,
                "description": ingredient.description or "",
                "optional": False,
            }
    return items
