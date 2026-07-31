import re
from sqlalchemy import desc, func
from app.config import FRONT_URL
from app.errors import NotFoundRequest
from app.models import Household, RecipeItems, RecipeTags, RecipeSourceImage
from flask import jsonify, Blueprint, request
from flask_jwt_extended import current_user, jwt_required
from app import db
from app.helpers import validate_args, authorize_household
from app.models import Recipe, Item, Tag
from app.models.recipe import RecipeVisibility
from app.controller.upload.upload_controller import save_image_file
from app.service import recipe_ocr
from app.service.file_has_access_or_download import file_has_access_or_download
from app.service.ingredient_parsing import match_items_for_household, parseIngredients
from app.service.recipe_scraping import scrape
from app.util.filename_validator import allowed_file
from app.util.llm_json import AIError
from .schemas import (
    SearchByNameRequest,
    AddRecipe,
    SearchByTagRequest,
    UpdateRecipe,
    GetAllFilterRequest,
    ScrapeRecipe,
    SuggestionsRecipe,
)

recipe = Blueprint("recipe", __name__)
recipeHousehold = Blueprint("recipe", __name__)


def _sync_source_images(target: Recipe, filenames: list[str]):
    existing = {e.filename: e for e in target.source_images}
    for filename, con in existing.items():
        if filename not in filenames:
            con.delete()
    for position, filename in enumerate(filenames):
        if filename in existing:
            existing[filename].position = position
            existing[filename].save()
            continue
        resolved = file_has_access_or_download(filename)
        if not resolved:
            continue
        con = RecipeSourceImage(filename=resolved, position=position)
        con.recipe = target
        con.save()


@recipeHousehold.route("", methods=["GET"])
@jwt_required()
@authorize_household()
def getAllRecipes(household_id):
    return jsonify(
        [e.obj_to_full_dict() for e in Recipe.all_from_household_by_name(household_id)]
    )


@recipeHousehold.route("/newest/<int:page>", methods=["GET"])
@jwt_required()
def getNewesetPublicRecipesOfHousehold(household_id, page):
    return jsonify(
        [
            e.obj_to_public_dict()
            for e in Recipe.query.join(Recipe.household)
            .filter(
                Recipe.household_id == household_id,
                Recipe.visibility == RecipeVisibility.PUBLIC,
            )
            .order_by(desc(Recipe.id))
            .offset(page * 10)
            .limit(10)
            .all()
        ]
    )


@recipe.route("/<int:id>", methods=["GET"])
@jwt_required(optional=True)
def getRecipeById(id):
    recipe = Recipe.find_by_id(id)
    if not recipe:
        raise NotFoundRequest()
    if recipe.visibility == RecipeVisibility.PRIVATE:
        recipe.checkAuthorized()
        return jsonify(recipe.obj_to_full_dict())

    if recipe.isAuthorized():
        return jsonify(recipe.obj_to_full_dict())

    return jsonify(recipe.obj_to_public_dict())


@recipeHousehold.route("", methods=["POST"])
@jwt_required()
@authorize_household()
@validate_args(AddRecipe)
def addRecipe(args, household_id):
    recipe = Recipe()
    recipe.name = args["name"].strip()[:128]
    recipe.description = args["description"]
    recipe.household_id = household_id
    if "time" in args:
        recipe.time = args["time"]
    if "cook_time" in args:
        recipe.cook_time = args["cook_time"]
    if "prep_time" in args:
        recipe.prep_time = args["prep_time"]
    if "yields" in args:
        recipe.yields = args["yields"]
    if "source" in args:
        recipe.source = args["source"]
        localMatch = re.match(
            r"(kitchenowl:\/\/|"
            + re.escape((FRONT_URL or "").removesuffix("/"))
            + r")\/recipe\/(\d+)",
            recipe.source,
        )
        if localMatch:
            # Local recipe
            sourceRecipe = Recipe.find_by_id(int(localMatch.group(2)))
            if sourceRecipe:
                sourceRecipe.server_scrapes = sourceRecipe.server_scrapes + 1
                sourceRecipe.save()
    if "visibility" in args:
        recipe.visibility = RecipeVisibility(args["visibility"])
    if "photo" in args and args["photo"] != recipe.photo:
        recipe.photo = file_has_access_or_download(args["photo"], recipe.photo)
    if "server_curated" in args and current_user.admin:
        recipe.server_curated = args["server_curated"]
    recipe.save()
    if "items" in args:
        for recipeItem in args["items"]:
            item = Item.find_by_name(household_id, recipeItem["name"])
            if not item:
                item = Item.create_by_name(household_id, recipeItem["name"])
            con = RecipeItems(
                description=recipeItem["description"], optional=recipeItem["optional"]
            )
            con.item = item
            con.recipe = recipe
            con.save()
    if "tags" in args:
        for tagName in args["tags"]:
            tag = Tag.find_by_name(household_id, tagName)
            if not tag:
                tag = Tag.create_by_name(household_id, tagName)
            con = RecipeTags()
            con.tag = tag
            con.recipe = recipe
            con.save()
    if "source_images" in args:
        _sync_source_images(recipe, args["source_images"])
    return jsonify(recipe.obj_to_full_dict())


@recipe.route("/<int:id>", methods=["POST"])
@jwt_required()
@validate_args(UpdateRecipe)
def updateRecipe(args, id):  # noqa: C901
    recipe = Recipe.find_by_id(id)
    if not recipe:
        raise NotFoundRequest()
    recipe.checkAuthorized()

    if "name" in args:
        recipe.name = args["name"].strip()[:128]
    if "description" in args:
        recipe.description = args["description"]
    if "time" in args:
        recipe.time = args["time"]
    if "cook_time" in args:
        recipe.cook_time = args["cook_time"]
    if "prep_time" in args:
        recipe.prep_time = args["prep_time"]
    if "yields" in args:
        recipe.yields = args["yields"]
    if "source" in args:
        recipe.source = args["source"]
    if "visibility" in args:
        recipe.visibility = RecipeVisibility(args["visibility"])
    if "photo" in args and args["photo"] != recipe.photo:
        recipe.photo = file_has_access_or_download(args["photo"], recipe.photo)
    if "server_curated" in args and current_user.admin:
        recipe.server_curated = args["server_curated"]
    recipe.save()
    if "items" in args:
        for con in recipe.items:
            item_names = [e["name"] for e in args["items"]]
            if con.item.name not in item_names:
                con.delete()
        for recipeItem in args["items"]:
            item = Item.find_by_name(recipe.household_id, recipeItem["name"])
            if not item:
                item = Item.create_by_name(recipe.household_id, recipeItem["name"])
            con = RecipeItems.find_by_ids(recipe.id, item.id)
            if con:
                if "description" in recipeItem:
                    con.description = recipeItem["description"]
                if "optional" in recipeItem:
                    con.optional = recipeItem["optional"]
            else:
                con = RecipeItems(
                    description=recipeItem["description"],
                    optional=recipeItem["optional"],
                )
            con.item = item
            con.recipe = recipe
            con.save()
    if "tags" in args:
        for con in recipe.tags:
            if con.tag.name not in args["tags"]:
                con.delete()
        for recipeTag in args["tags"]:
            tag = Tag.find_by_name(recipe.household_id, recipeTag)
            if not tag:
                tag = Tag.create_by_name(recipe.household_id, recipeTag)
            con = RecipeTags.find_by_ids(recipe.id, tag.id)
            if not con:
                con = RecipeTags()
                con.tag = tag
                con.recipe = recipe
                con.save()
    if "source_images" in args:
        _sync_source_images(recipe, args["source_images"])
    return jsonify(recipe.obj_to_full_dict())


@recipe.route("/<int:id>", methods=["DELETE"])
@jwt_required()
def deleteRecipeById(id):
    recipe = Recipe.find_by_id(id)
    if not recipe:
        raise NotFoundRequest()
    recipe.checkAuthorized()
    recipe.delete()
    return jsonify({"msg": "DONE"})


@recipe.route("/<int:id>/refine-description", methods=["POST"])
@jwt_required()
def refineRecipeDescription(id):
    recipe = Recipe.find_by_id(id)
    if not recipe:
        raise NotFoundRequest()
    recipe.checkAuthorized()

    if not recipe_ocr.is_configured():
        return jsonify({"msg": "AI is not configured"}), 503
    if not (recipe.source or "").startswith(("http://", "https://")):
        return jsonify({"msg": "Recipe has no external source to refine from"}), 400

    # only the ingredient amounts are needed here - the merge is done below
    # against the recipe's own description, not the freshly scraped one
    scraped = scrape(recipe.source, recipe.household, refine_with_ai=False)
    if not scraped:
        return jsonify({"msg": "Could not read the recipe source"}), 422

    items: list[dict[str, str | None]] = [
        {"name": matched["name"], "description": matched["description"]}
        for matched in scraped["items"].values()
        if matched
    ]

    try:
        newDescription = recipe_ocr.merge_ingredient_amounts_into_description(
            recipe.description, items, recipe.household.language
        )
    except AIError as e:
        return jsonify({"msg": "AI is unavailable", "reason": e.reason}), 503
    if not newDescription:
        return jsonify({"msg": "Could not refine the description"}), 422

    return jsonify({"description": newDescription})


@recipeHousehold.route("/search", methods=["GET"])
@jwt_required()
@authorize_household()
@validate_args(SearchByNameRequest)
def searchRecipeInHouseholdByName(args, household_id):
    if "only_ids" in args and args["only_ids"]:
        return jsonify([e.id for e in Recipe.search_name(args["query"], household_id)])
    return jsonify(
        [e.obj_to_full_dict() for e in Recipe.search_name(args["query"], household_id)]
    )


@recipeHousehold.route("/filter", methods=["POST"])
@jwt_required()
@authorize_household()
@validate_args(GetAllFilterRequest)
def getAllFiltered(args, household_id):
    return jsonify(
        [
            e.obj_to_full_dict()
            for e in Recipe.all_by_name_with_filter(household_id, args["filter"])
        ]
    )


@recipeHousehold.route("/scrape", methods=["GET", "POST"])
@jwt_required()
@authorize_household()
@validate_args(ScrapeRecipe)
def scrapeRecipe(args, household_id):
    household = Household.find_by_id(household_id)
    if not household:
        raise NotFoundRequest()

    res = scrape(args["url"], household)
    if res:
        return jsonify(res)
    return "Unsupported website", 400


@recipeHousehold.route("/scan-photos", methods=["POST"])
@jwt_required()
@authorize_household()
def scanRecipePhotos(household_id):
    household = Household.find_by_id(household_id)
    if not household:
        raise NotFoundRequest()

    if not recipe_ocr.is_configured():
        return jsonify({"msg": "AI is not configured"}), 503

    files = request.files.getlist("file")
    if not files:
        return jsonify({"msg": "missing files"}), 400
    for file in files:
        if not file.filename or not allowed_file(file.filename):
            return jsonify({"msg": "invalid file"}), 400
    images = [file.read() for file in files]

    try:
        result = recipe_ocr.scan_recipe_photos(images, household.language)
    except AIError as e:
        return jsonify({"msg": "AI is unavailable", "reason": e.reason}), 503
    if result is None:
        return jsonify({"msg": "Could not extract a recipe from the photos"}), 422

    draft = Recipe()
    draft.name = result["name"].strip()[:128]
    draft.description = result.get("description") or ""
    if result.get("time") is not None:
        draft.time = result["time"]
    if result.get("cook_time") is not None:
        draft.cook_time = result["cook_time"]
    if result.get("prep_time") is not None:
        draft.prep_time = result["prep_time"]
    if result.get("yields") is not None:
        draft.yields = result["yields"]

    parsedIngredients = parseIngredients(
        result.get("ingredients", []), household.language
    )
    items = match_items_for_household(household, parsedIngredients)

    source_images = []
    for file, data in zip(files, images):
        assert file.filename
        source_images.append(
            save_image_file(data, file.filename, current_user.id).filename
        )

    return jsonify(
        {
            "recipe": draft.obj_to_dict() | {"source_images": source_images},
            "items": items,
        }
    )


@recipe.route("/discover", methods=["GET"])
@jwt_required()
@validate_args(SuggestionsRecipe)
def suggestedRecipes(args):
    queryFilter = [Recipe.visibility == RecipeVisibility.PUBLIC]

    if "language" in args:
        queryFilter.append(Household.language == args["language"])

    tags = (
        RecipeTags.query.join(RecipeTags.tag)
        .join(RecipeTags.recipe)
        .join(Recipe.household)
        .with_entities(Tag.name, func.count().label("count"))
        .filter(*queryFilter)
        .group_by(Tag.name)
        .order_by(desc("count"))
        .limit(10)
        .all()
    )

    return jsonify(
        {
            "popular_tags": [e.name for e in tags],
            "curated": [
                e.obj_to_public_dict()
                for e in Recipe.query.join(Recipe.household)
                .filter(*queryFilter)
                .filter(Recipe.server_curated)
                .order_by(desc(Recipe.id))
                .limit(10)
                .all()
            ],
            "popular": [
                e.obj_to_public_dict()
                for e in Recipe.query.join(Recipe.household)
                .filter(*queryFilter)
                .order_by(
                    desc(Recipe.server_scrapes), Recipe.server_curated, desc(Recipe.id)
                )
                .limit(10)
                .all()
            ],
            "newest": [
                e.obj_to_public_dict()
                for e in Recipe.query.join(Recipe.household)
                .filter(*queryFilter)
                .order_by(desc(Recipe.id))
                .limit(10)
                .all()
            ],
        }
    )


@recipe.route("/discover/curated/<int:page>", methods=["GET"])
@jwt_required()
@validate_args(SuggestionsRecipe)
def curatedRecipes(args, page):
    queryFilter = [Recipe.visibility == RecipeVisibility.PUBLIC]

    if "language" in args:
        queryFilter.append(Household.language == args["language"])

    return jsonify(
        [
            e.obj_to_public_dict()
            for e in Recipe.query.join(Recipe.household)
            .filter(*queryFilter)
            .filter(Recipe.server_curated)
            .order_by(desc(Recipe.id))
            .offset(page * 10)
            .limit(10)
            .all()
        ]
    )


@recipe.route("/discover/popular/<int:page>", methods=["GET"])
@jwt_required()
@validate_args(SuggestionsRecipe)
def popularRecipes(args, page):
    queryFilter = [Recipe.visibility == RecipeVisibility.PUBLIC]

    if "language" in args:
        queryFilter.append(Household.language == args["language"])

    return jsonify(
        [
            e.obj_to_public_dict()
            for e in Recipe.query.join(Recipe.household)
            .filter(*queryFilter)
            .order_by(
                desc(Recipe.server_scrapes), Recipe.server_curated, desc(Recipe.id)
            )
            .offset(page * 10)
            .limit(10)
            .all()
        ]
    )


@recipe.route("/discover/newest/<int:page>", methods=["GET"])
@jwt_required()
@validate_args(SuggestionsRecipe)
def newestRecipes(args, page):
    queryFilter = [Recipe.visibility == RecipeVisibility.PUBLIC]

    if "language" in args:
        queryFilter.append(Household.language == args["language"])

    return jsonify(
        [
            e.obj_to_public_dict()
            for e in Recipe.query.join(Recipe.household)
            .filter(*queryFilter)
            .order_by(desc(Recipe.id))
            .offset(page * 10)
            .limit(10)
            .all()
        ]
    )


@recipe.route("/search", methods=["GET"])
@jwt_required()
@validate_args(SearchByNameRequest)
def searchAllRecipeByName(args):
    if "only_ids" in args and args["only_ids"]:
        return jsonify(
            [
                e.id
                for e in Recipe.search_name(
                    args["query"],
                    page=args["page"],
                    language=args["language"] if "language" in args else None,
                )
            ]
        )
    return jsonify(
        [
            e.obj_to_full_dict()
            for e in Recipe.search_name(
                args["query"],
                page=args["page"],
                language=args["language"] if "language" in args else None,
            )
        ]
    )


@recipe.route("/search-tag", methods=["GET"])
@jwt_required()
@validate_args(SearchByTagRequest)
def searchAllRecipeByTag(args):
    query = Recipe.query.filter(
        Recipe.visibility == RecipeVisibility.PUBLIC,
        Recipe.tags.any(
            RecipeTags.tag_id.in_(
                db.session.query(Tag.id)
                .filter(Tag.name == args["tag"])
                .scalar_subquery()
            )
        ),
    )
    if "language" in args:
        query = query.join(Recipe.household).filter(
            Household.language == args["language"]
        )

    return jsonify(
        [
            e.obj_to_full_dict()
            for e in query.order_by(Recipe.name)
            .offset(args["page"] * 10)
            .limit(10)
            .all()
        ]
    )
