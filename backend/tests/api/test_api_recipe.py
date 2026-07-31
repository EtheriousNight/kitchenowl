import io
from unittest.mock import patch

from app.models import File, Household, RecipeSourceImage
from app.service.delete_unused import deleteUnusedFiles
from app.service.recipe_scraping import scrapePublic
from app.util.llm_json import AIError


def test_recipe_creation(
    user_client_with_household,
    household_id,
    recipe_name,
    recipe_description,
    recipe_yields,
    recipe_time,
):
    """Test creating a recipe"""
    # Create a recipe
    recipe_data = {
        "name": recipe_name,
        "description": recipe_description,
        "yields": recipe_yields,
        "time": recipe_time,
        "items": [],
    }

    response = user_client_with_household.post(
        f"/api/household/{household_id}/recipe", json=recipe_data
    )
    assert response.status_code == 200
    recipe = response.get_json()
    assert "id" in recipe
    recipe_id = recipe["id"]

    # Verify recipe was created correctly
    response = user_client_with_household.get(f"/api/recipe/{recipe_id}")
    assert response.status_code == 200
    recipe = response.get_json()
    assert recipe["name"] == recipe_name
    assert recipe["description"] == recipe_description
    assert recipe["yields"] == recipe_yields
    assert recipe["time"] == recipe_time


def test_recipe_with_items(user_client_with_household, household_id, recipe_with_items):
    """Test recipe with items"""
    recipe_id = recipe_with_items

    # Get recipe and verify it has items
    response = user_client_with_household.get(f"/api/recipe/{recipe_id}")
    assert response.status_code == 200
    recipe = response.get_json()
    assert len(recipe["items"]) == 1
    assert recipe["items"][0]["description"] == "2 pieces"


def test_recipe_update(user_client_with_household, recipe_with_items):
    """Test updating a recipe"""
    recipe_id = recipe_with_items

    # Update recipe
    updated_data = {
        "name": "Updated Recipe",
        "description": "Updated description",
        "yields": 6,
        "time": 45,
        "items": [],  # Remove all items
    }

    response = user_client_with_household.post(
        f"/api/recipe/{recipe_id}", json=updated_data
    )
    assert response.status_code == 200

    # Verify updates
    response = user_client_with_household.get(f"/api/recipe/{recipe_id}")
    assert response.status_code == 200
    recipe = response.get_json()
    assert recipe["name"] == "Updated Recipe"
    assert recipe["description"] == "Updated description"
    assert recipe["yields"] == 6
    assert recipe["time"] == 45
    assert len(recipe["items"]) == 0


def test_recipe_search(user_client_with_household, household_id, recipe_with_items):
    """Test searching for recipes"""
    response = user_client_with_household.get(
        f"/api/household/{household_id}/recipe/search?query=Test"
    )
    assert response.status_code == 200
    recipes = response.get_json()
    assert len(recipes) > 0
    assert any(r["id"] == recipe_with_items for r in recipes)


def test_recipe_deletion(user_client_with_household, recipe_with_items):
    """Test deleting a recipe"""
    recipe_id = recipe_with_items

    # Delete recipe
    response = user_client_with_household.delete(f"/api/recipe/{recipe_id}")
    assert response.status_code == 200

    # Verify deletion
    response = user_client_with_household.get(f"/api/recipe/{recipe_id}")
    assert response.status_code != 200  # Should not be found


def test_refine_description_requires_ai_configured(
    user_client_with_household, recipe_with_items
):
    with patch(
        "app.controller.recipe.recipe_controller.recipe_ocr.is_configured",
        return_value=False,
    ):
        response = user_client_with_household.post(
            f"/api/recipe/{recipe_with_items}/refine-description"
        )
    assert response.status_code == 503


def test_refine_description_requires_external_source(
    user_client_with_household, recipe_with_items
):
    with patch(
        "app.controller.recipe.recipe_controller.recipe_ocr.is_configured",
        return_value=True,
    ):
        response = user_client_with_household.post(
            f"/api/recipe/{recipe_with_items}/refine-description"
        )
    assert response.status_code == 400


def test_refine_description_returns_preview_without_saving(
    user_client_with_household, recipe_with_items
):
    recipe_id = recipe_with_items
    user_client_with_household.post(
        f"/api/recipe/{recipe_id}",
        json={"source": "https://example.com/recipe"},
    )

    with (
        patch(
            "app.controller.recipe.recipe_controller.recipe_ocr.is_configured",
            return_value=True,
        ),
        patch(
            "app.controller.recipe.recipe_controller.scrape",
            return_value={"recipe": {}, "items": {"300g flour": None}},
        ),
        patch(
            "app.controller.recipe.recipe_controller.recipe_ocr"
            ".merge_ingredient_amounts_into_description",
            return_value="Mix 300g flour with milk.",
        ),
    ):
        response = user_client_with_household.post(
            f"/api/recipe/{recipe_id}/refine-description"
        )
    assert response.status_code == 200
    assert response.get_json()["description"] == "Mix 300g flour with milk."

    # Preview only - the recipe itself must remain untouched
    response = user_client_with_household.get(f"/api/recipe/{recipe_id}")
    assert response.get_json()["description"] != "Mix 300g flour with milk."


_RECIPE_HTML = """<html><head><script type="application/ld+json">
{"@context":"https://schema.org","@type":"Recipe","name":"Pancakes",
"recipeIngredient":["300g flour"],"recipeInstructions":"Mix it."}
</script></head><body></body></html>"""


def test_scrape_reports_ai_outage_as_warning_instead_of_failing(household_id):
    household = Household.find_by_id(household_id)

    with (
        patch(
            "app.service.recipe_scraping.recipe_ocr.is_configured", return_value=True
        ),
        patch(
            "app.service.recipe_scraping.recipe_ocr.translate",
            side_effect=AIError("credits", Exception("no credits left")),
        ),
    ):
        result = scrapePublic("https://example.com/recipe", _RECIPE_HTML, household)

    # the scrape itself worked, so it is returned - just unrefined and flagged
    assert result is not None
    assert result["recipe"]["name"] == "Pancakes"
    assert result["ai_warning"] == "credits"


def test_scan_recipe_photos_requires_ai_configured(
    user_client_with_household, household_id
):
    with patch(
        "app.controller.recipe.recipe_controller.recipe_ocr.is_configured",
        return_value=False,
    ):
        response = user_client_with_household.post(
            f"/api/household/{household_id}/recipe/scan-photos",
            data={"file": (io.BytesIO(b"fake-jpeg-bytes"), "photo.jpg")},
            content_type="multipart/form-data",
        )
    assert response.status_code == 503


def test_scan_recipe_photos_returns_422_when_unreadable(
    user_client_with_household, household_id
):
    with (
        patch(
            "app.controller.recipe.recipe_controller.recipe_ocr.is_configured",
            return_value=True,
        ),
        patch(
            "app.controller.recipe.recipe_controller.recipe_ocr.scan_recipe_photos",
            return_value=None,
        ),
    ):
        response = user_client_with_household.post(
            f"/api/household/{household_id}/recipe/scan-photos",
            data={"file": (io.BytesIO(b"fake-jpeg-bytes"), "photo.jpg")},
            content_type="multipart/form-data",
        )
    assert response.status_code == 422


def test_scan_recipe_photos_reports_ai_outage_as_503(
    user_client_with_household, household_id
):
    with (
        patch(
            "app.controller.recipe.recipe_controller.recipe_ocr.is_configured",
            return_value=True,
        ),
        patch(
            "app.controller.recipe.recipe_controller.recipe_ocr.scan_recipe_photos",
            side_effect=AIError("credits", Exception("no credits left")),
        ),
    ):
        response = user_client_with_household.post(
            f"/api/household/{household_id}/recipe/scan-photos",
            data={"file": (io.BytesIO(b"fake-jpeg-bytes"), "photo.jpg")},
            content_type="multipart/form-data",
        )
    # not 422 - the photos are fine, the provider isn't
    assert response.status_code == 503
    assert response.get_json()["reason"] == "credits"


def test_refine_description_reports_ai_outage_as_503(
    user_client_with_household, recipe_with_items
):
    recipe_id = recipe_with_items
    user_client_with_household.post(
        f"/api/recipe/{recipe_id}",
        json={"source": "https://example.com/recipe"},
    )

    with (
        patch(
            "app.controller.recipe.recipe_controller.recipe_ocr.is_configured",
            return_value=True,
        ),
        patch(
            "app.controller.recipe.recipe_controller.scrape",
            return_value={"recipe": {}, "items": {"300g flour": None}},
        ),
        patch(
            "app.controller.recipe.recipe_controller.recipe_ocr"
            ".merge_ingredient_amounts_into_description",
            side_effect=AIError("rate_limit", Exception("slow down")),
        ),
    ):
        response = user_client_with_household.post(
            f"/api/recipe/{recipe_id}/refine-description"
        )
    assert response.status_code == 503
    assert response.get_json()["reason"] == "rate_limit"


def test_scan_recipe_photos_creates_draft_with_source_images(
    user_client_with_household, household_id
):
    scanned = {
        "name": "Pancakes",
        "description": "Mix 300g flour with milk.",
        "ingredients": ["300g flour"],
    }
    with (
        patch(
            "app.controller.recipe.recipe_controller.recipe_ocr.is_configured",
            return_value=True,
        ),
        patch(
            "app.controller.recipe.recipe_controller.recipe_ocr.scan_recipe_photos",
            return_value=scanned,
        ),
    ):
        response = user_client_with_household.post(
            f"/api/household/{household_id}/recipe/scan-photos",
            data={"file": (io.BytesIO(b"fake-jpeg-bytes"), "photo.jpg")},
            content_type="multipart/form-data",
        )
    assert response.status_code == 200
    data = response.get_json()
    assert data["recipe"]["name"] == "Pancakes"
    assert len(data["recipe"]["source_images"]) == 1
    assert "300g flour" in data["items"]

    # The photo, once saved as a recipe's source_images, becomes retrievable
    filename = data["recipe"]["source_images"][0]
    response = user_client_with_household.get(f"/api/upload/{filename}")
    assert response.status_code == 200


def test_scan_recipe_photos_prefills_unmatched_ingredients(
    user_client_with_household, household_id
):
    scanned = {
        "name": "Pancakes",
        "description": "Mix 300g flour with milk.",
        "ingredients": ["300g flour"],
    }
    with (
        patch(
            "app.controller.recipe.recipe_controller.recipe_ocr.is_configured",
            return_value=True,
        ),
        patch(
            "app.controller.recipe.recipe_controller.recipe_ocr.scan_recipe_photos",
            return_value=scanned,
        ),
    ):
        response = user_client_with_household.post(
            f"/api/household/{household_id}/recipe/scan-photos",
            data={"file": (io.BytesIO(b"fake-jpeg-bytes"), "photo.jpg")},
            content_type="multipart/form-data",
        )
    assert response.status_code == 200

    # No item exists for it yet, so the parsed name/amount is offered instead
    # of nothing, ready to be created on save
    item = response.get_json()["items"]["300g flour"]
    assert item is not None
    assert item.get("id") is None
    assert item["name"].lower() == "flour"
    assert "300" in item["description"]

    response = user_client_with_household.post(
        f"/api/household/{household_id}/recipe",
        json={
            "name": "Pancakes",
            "description": scanned["description"],
            "items": [item],
        },
    )
    assert response.status_code == 200
    created = response.get_json()["items"]
    assert [e["name"].lower() for e in created] == ["flour"]
    assert created[0]["id"] is not None


def _upload_file(client) -> str:
    response = client.post(
        "/api/upload",
        data={"file": (io.BytesIO(b"fake-jpeg-bytes"), "photo.jpg")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 200
    return response.get_json()["filename"]


def test_add_recipe_attaches_source_images(user_client_with_household, household_id):
    filename = _upload_file(user_client_with_household)

    response = user_client_with_household.post(
        f"/api/household/{household_id}/recipe",
        json={
            "name": "Scanned pancakes",
            "description": "1. Mix 300g flour with milk.",
            "source_images": [filename],
        },
    )
    assert response.status_code == 200

    recipe_id = response.get_json()["id"]
    response = user_client_with_household.get(f"/api/recipe/{recipe_id}")
    assert response.get_json()["source_images"] == [filename]


def test_source_image_survives_cleanup_while_attached(
    user_client_with_household, recipe_with_items
):
    recipe_id = recipe_with_items
    filename = _upload_file(user_client_with_household)

    response = user_client_with_household.post(
        f"/api/recipe/{recipe_id}", json={"source_images": [filename]}
    )
    assert response.status_code == 200
    assert response.get_json()["source_images"] == [filename]

    assert deleteUnusedFiles() == 0
    assert File.find(filename) is not None

    # Removing it from source_images makes it eligible for cleanup again
    user_client_with_household.post(
        f"/api/recipe/{recipe_id}", json={"source_images": []}
    )
    assert deleteUnusedFiles() == 1
    assert File.find(filename) is None


def test_source_images_cascade_delete_with_recipe(
    user_client_with_household, recipe_with_items
):
    recipe_id = recipe_with_items
    filename = _upload_file(user_client_with_household)
    user_client_with_household.post(
        f"/api/recipe/{recipe_id}", json={"source_images": [filename]}
    )

    response = user_client_with_household.delete(f"/api/recipe/{recipe_id}")
    assert response.status_code == 200

    assert RecipeSourceImage.find_by_ids(recipe_id, filename) is None
    # The underlying file itself is left for the usual cleanup job to collect
    assert File.find(filename) is not None
