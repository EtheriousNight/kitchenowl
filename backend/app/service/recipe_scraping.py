import re
from typing import Any
from recipe_scrapers import scrape_html
from recipe_scrapers._exceptions import SchemaOrgException
from recipe_scrapers.__version__ import __version__ as recipe_scrapers_version
from requests_hardened import Config, Manager
import requests
from app.config import FRONT_URL, app
from app.errors import ForbiddenRequest
from app.models.recipe import RecipeVisibility
from app.service import recipe_ocr
from app.service.ingredient_parsing import match_items_for_household, parseIngredients
from app.util.llm_json import AIError

from app.models import Recipe, Household

# taken from the recipe-scrapers library to circumvent anti-scraping measures that block requests with the default user agent
USER_AGENT = f"Mozilla/5.0 (compatible; Windows NT 10.0; Win64; x64; rv:{recipe_scrapers_version}) recipe-scrapers/{recipe_scrapers_version}"

request_manager = Manager(
    Config(
        default_timeout=(2, 10),
        never_redirect=False,
        ip_filter_enable=True,
        ip_filter_allow_loopback_ips=False,
        user_agent_override=USER_AGENT,
    )
)


def scrapePublic(
    url: str, html: str, household: Household, refine_with_ai: bool = True
) -> dict[str, Any] | None:
    try:
        scraper = scrape_html(html, url, supported_only=False)
    except Exception:
        return None
    recipe = Recipe()
    try:
        recipe.name = scraper.title().strip()[:128]
    except (
        NotImplementedError,
        ValueError,
        TypeError,
        AttributeError,
        SchemaOrgException,
    ):
        return None  # Unsupported if title cannot be scraped
    try:
        recipe.time = int(scraper.total_time())
    except (
        NotImplementedError,
        ValueError,
        TypeError,
        AttributeError,
        SchemaOrgException,
    ):
        pass
    try:
        recipe.cook_time = int(scraper.cook_time())
    except (
        NotImplementedError,
        ValueError,
        TypeError,
        AttributeError,
        SchemaOrgException,
    ):
        pass
    try:
        recipe.prep_time = int(scraper.prep_time())
    except (
        NotImplementedError,
        ValueError,
        TypeError,
        AttributeError,
        SchemaOrgException,
    ):
        pass
    try:
        yields = re.search(r"\d*", scraper.yields())
        if yields:
            recipe.yields = int(yields.group())
    except (
        NotImplementedError,
        ValueError,
        TypeError,
        AttributeError,
        SchemaOrgException,
    ):
        pass
    description = ""
    try:
        description = scraper.description() + "\n\n"
    except (
        NotImplementedError,
        ValueError,
        TypeError,
        AttributeError,
        SchemaOrgException,
    ):
        pass
    try:
        description = description + scraper.instructions()
    except (
        NotImplementedError,
        ValueError,
        TypeError,
        AttributeError,
        SchemaOrgException,
    ):
        pass
    recipe.description = description
    recipe.photo = scraper.image()
    recipe.source = url
    parsedIngredients = parseIngredients(scraper.ingredients(), household.language)
    items = match_items_for_household(household, parsedIngredients)

    # the scrape itself succeeded, so an unreachable AI must not fail the
    # request - it is reported alongside the plain result instead
    ai_warning = None
    if refine_with_ai and recipe_ocr.is_configured():
        try:
            translated = recipe_ocr.translate(recipe.name, household.language)
            if translated:
                recipe.name = translated.strip()[:128]
            merged = recipe_ocr.merge_ingredient_amounts_into_description(
                recipe.description,
                [
                    {"name": i.name, "description": i.description}
                    for i in parsedIngredients
                    if i.name
                ],
                household.language,
            )
            if merged:
                recipe.description = merged
            else:
                app.logger.warning(
                    "Recipe scraping: could not merge ingredient amounts into "
                    "the description, keeping the plain scraped description"
                )
        except AIError as e:
            ai_warning = e.reason
            app.logger.warning(f"Recipe scraping: AI refinement unavailable ({e})")
        except Exception as e:
            app.logger.warning(
                f"Recipe scraping: AI refinement failed ({e}), "
                "keeping the plain scraped recipe"
            )

    return {
        "recipe": recipe.obj_to_dict(),
        "items": items,
        "ai_warning": ai_warning,
    }


def scrapeLocal(recipe_id: int, household: Household):
    recipe = Recipe.find_by_id(recipe_id)
    if not recipe:
        return None
    if recipe.visibility == RecipeVisibility.PRIVATE:
        recipe.checkAuthorized()
    recipe.server_scrapes = recipe.server_scrapes + 1
    recipe.save()

    items = {}
    for ingredient in recipe.items:
        items[ingredient.item.name + " " + ingredient.description] = (
            ingredient.obj_to_item_dict()
        )

    return {
        "recipe": recipe.obj_to_dict()
        | {
            "id": None,
            "visibility": RecipeVisibility.PRIVATE,
            "source": "kitchenowl:///recipe/" + str(recipe.id),
        },
        "items": items,
    }


def scrapeKitchenOwl(
    original_url: str, api_url: str, recipe_id: int
) -> dict[str, Any] | None:
    res = requests.get(api_url + "/recipe/" + str(recipe_id))
    if res.status_code != requests.codes.ok:
        if res.status_code == requests.codes.unauthorized:
            raise ForbiddenRequest()
        return None

    recipe = res.json() | {
        "id": None,
        "visibility": RecipeVisibility.PRIVATE,
        "source": original_url,
    }
    if recipe["photo"] is not None:
        recipe["photo"] = api_url + "/upload/" + recipe["photo"]
    items = {}

    for ingredient in recipe["items"]:
        items[ingredient["name"] + " " + ingredient["description"]] = ingredient

    return {"recipe": recipe, "items": items}


def scrape(
    url: str, household: Household, refine_with_ai: bool = True
) -> dict[str, Any] | None:
    """Scrapes a recipe from a URL. `refine_with_ai` controls whether the title
    is translated into the household's language and ingredient amounts are
    woven into the instructions by AI right away - callers that only need the
    ingredients, or that refine themselves, should pass False to save those
    LLM calls.
    """
    localMatch = re.match(
        r"(kitchenowl:\/\/|"
        + re.escape((FRONT_URL or "").removesuffix("/"))
        + r")\/recipe\/(\d+)",
        url,
    )
    if localMatch:
        return scrapeLocal(int(localMatch.group(2)), household)

    kitchenowlMatch = re.match(
        r"((https?:\/\/)?app\.kitchenowl\.org|.+)\/recipe\/(\d+)", url
    )
    if kitchenowlMatch and url.startswith("https://app.kitchenowl.org/"):
        return scrapeKitchenOwl(
            url, "https://app.kitchenowl.org/api", int(kitchenowlMatch.group(3))
        )
    if "http" not in url:
        url = "http://" + url

    try:
        res = request_manager.send_request("GET", url)
    except Exception:
        return None
    if res.status_code != requests.codes.ok:
        return None

    if kitchenowlMatch and "<title>KitchenOwl</title>" in res.text:
        return scrapeKitchenOwl(
            url, kitchenowlMatch.group(1) + "/api", int(kitchenowlMatch.group(3))
        )

    return scrapePublic(url, res.text, household, refine_with_ai)
