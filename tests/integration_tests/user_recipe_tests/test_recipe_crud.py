import inspect
import json
import os
import random
import tempfile
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from uuid import uuid4
from zipfile import ZipFile

import pytest
import sqlalchemy as sa
from bs4 import BeautifulSoup
from fastapi.testclient import TestClient
from httpx import Headers, Response
from pytest import MonkeyPatch
from recipe_scrapers._schemaorg import SchemaOrg
from recipe_scrapers.plugins import SchemaOrgFillPlugin
from slugify import slugify
from sqlalchemy.engine import Connection

import mealie.services.recipe.recipe_service as recipe_service_module
import mealie.services.scraper.recipe_scraper as recipe_scraper_module
from mealie.db.db_setup import engine
from mealie.db.models.recipe import RecipeModel
from mealie.pkgs.safehttp.fetch import FetchResult
from mealie.pkgs.safehttp.transport import AsyncSafeTransport
from mealie.schema.cookbook.cookbook import CookBookSave
from mealie.schema.labels.multi_purpose_label import MultiPurposeLabelSave
from mealie.schema.recipe.recipe import RecipeDraft, RecipeOut, RecipeSummary
from mealie.schema.recipe.recipe_ingredient import (
    IngredientFoodAliasCreate,
    IngredientFoodOut,
    IngredientFoodSave,
    IngredientUnitOut,
    IngredientUnitSave,
    RecipeIngredient,
)
from mealie.schema.recipe.recipe_notes import RecipeNote
from mealie.schema.recipe.recipe_organizers import (
    CategoryDraft,
    CategoryOut,
    CategorySave,
    TagDraft,
    TagSave,
    ToolDraft,
    ToolSave,
)
from mealie.services.recipe.recipe_data_service import RecipeDataService
from mealie.services.scraper.recipe_scraper import DEFAULT_SCRAPER_STRATEGIES
from mealie.services.scraper.scraper import ParserErrors
from tests import utils
from tests.utils import api_routes
from tests.utils.factories import random_int, random_string
from tests.utils.fixture_schemas import TestUser
from tests.utils.helpers import parse_sse_events
from tests.utils.recipe_data import get_recipe_test_cases

recipe_test_data = get_recipe_test_cases()


@pytest.fixture(scope="module")
def tempdir() -> Generator[str]:
    with tempfile.TemporaryDirectory() as td:
        yield td


def zip_recipe(tempdir: str, recipe: RecipeSummary) -> dict:
    return zip_recipe_data(tempdir, json.loads(recipe.model_dump_json()))


def zip_recipe_data(tempdir: str, recipe_data: dict) -> dict:
    with tempfile.NamedTemporaryFile(mode="w+", dir=tempdir, suffix=".json", delete=False) as data_file:
        json.dump(recipe_data, data_file)
        data_file.flush()

        zip_file = os.path.join(tempdir, "zipfile.zip")
        with ZipFile(zip_file, "w") as zf:
            zf.write(data_file.name)

        return {"archive": Path(zip_file).read_bytes()}


def get_init(html_path: Path):
    """
    Override the init method of the abstract scraper to return a bootstrapped init function that
    serves the html from the given path instead of calling the url.
    """

    def init_override(
        self,
        url,
        proxies: str | None = None,
        timeout: float | tuple | None = None,
        wild_mode: bool | None = False,
        **_,
    ):
        page_data = html_path.read_bytes()
        url = "https://test.example.com/"

        self.wild_mode = wild_mode
        self.soup = BeautifulSoup(page_data, "html.parser")
        self.url = url
        self.schema = SchemaOrg(page_data)

        # attach the SchemaOrgFill plugin
        if not hasattr(self.__class__, "plugins_initialized"):
            for name, _ in inspect.getmembers(self, inspect.ismethod):  # type: ignore
                current_method = getattr(self.__class__, name)
                current_method = SchemaOrgFillPlugin.run(current_method)
                setattr(self.__class__, name, current_method)
            self.__class__.plugins_initialized = True

    return init_override


def open_graph_override(html: str):
    async def get_html(self, url: str) -> str:
        return html

    return get_html


def test_create_by_url(
    api_client: TestClient,
    unique_user: TestUser,
    monkeypatch: MonkeyPatch,
):
    for recipe_data in recipe_test_data:
        # Prevent any real HTTP calls during scraping
        async def mock_resilient_fetch(url: str) -> FetchResult:
            return FetchResult(b"<html></html>", 200, url, Headers(), "utf-8")

        monkeypatch.setattr(recipe_scraper_module, "resilient_fetch", mock_resilient_fetch)

        # Override the get_html method of the RecipeScraperOpenGraph to return the test html
        for scraper_cls in DEFAULT_SCRAPER_STRATEGIES:
            monkeypatch.setattr(
                scraper_cls,
                "get_html",
                open_graph_override(recipe_data.html_file.read_text()),
            )

        # Skip AsyncSafeTransport requests
        async def return_empty_response(*args, **kwargs):
            return Response(200, content=b"")

        monkeypatch.setattr(
            AsyncSafeTransport,
            "handle_async_request",
            return_empty_response,
        )
        # Skip image downloader
        monkeypatch.setattr(
            RecipeDataService,
            "scrape_image",
            lambda *_: "TEST_IMAGE",
        )

        api_client.delete(api_routes.recipes_slug(recipe_data.expected_slug), headers=unique_user.token)

        response = api_client.post(
            api_routes.recipes_create_url,
            json={"url": recipe_data.url, "include_tags": recipe_data.include_tags},
            headers=unique_user.token,
        )

        assert response.status_code == 201
        assert json.loads(response.text) == recipe_data.expected_slug

        recipe = api_client.get(api_routes.recipes_slug(recipe_data.expected_slug), headers=unique_user.token)

        assert recipe.status_code == 200

        recipe_dict: dict = json.loads(recipe.text)

        assert recipe_dict["slug"] == recipe_data.expected_slug
        assert len(recipe_dict["recipeInstructions"]) == recipe_data.num_steps
        assert len(recipe_dict["recipeIngredient"]) == recipe_data.num_ingredients

        if not recipe_data.include_tags:
            return

        expected_tags = recipe_data.expected_tags or set()
        assert len(recipe_dict["tags"]) == len(expected_tags)

        for tag in recipe_dict["tags"]:
            assert tag["name"] in expected_tags


@pytest.mark.parametrize("use_json", [True, False])
def test_create_by_html_or_json(
    api_client: TestClient,
    unique_user: TestUser,
    monkeypatch: MonkeyPatch,
    use_json: bool,
):
    # Skip image downloader
    monkeypatch.setattr(
        RecipeDataService,
        "scrape_image",
        lambda *_: "TEST_IMAGE",
    )

    recipe_data = recipe_test_data[0]
    api_client.delete(api_routes.recipes_slug(recipe_data.expected_slug), headers=unique_user.token)

    data = recipe_data.html_file.read_text()
    if use_json:
        soup = BeautifulSoup(data, "lxml")
        ld_json_data = soup.find("script", type="application/ld+json")
        if ld_json_data:
            data = json.dumps(json.loads(ld_json_data.string))
        else:
            data = "{}"

    response = api_client.post(
        api_routes.recipes_create_html_or_json,
        json={"data": data, "include_tags": recipe_data.include_tags},
        headers=unique_user.token,
    )

    assert response.status_code == 201
    assert json.loads(response.text) == recipe_data.expected_slug

    recipe = api_client.get(api_routes.recipes_slug(recipe_data.expected_slug), headers=unique_user.token)

    assert recipe.status_code == 200

    recipe_dict: dict = json.loads(recipe.text)

    assert recipe_dict["slug"] == recipe_data.expected_slug
    assert len(recipe_dict["recipeInstructions"]) == recipe_data.num_steps
    assert len(recipe_dict["recipeIngredient"]) == recipe_data.num_ingredients

    if not recipe_data.include_tags:
        return

    expected_tags = recipe_data.expected_tags or set()
    assert len(recipe_dict["tags"]) == len(expected_tags)

    for tag in recipe_dict["tags"]:
        assert tag["name"] in expected_tags


@pytest.mark.parametrize("whitespace", [" ", "\t", "\n", " \n\t"])
def test_create_by_html_or_json_trims_surrounding_whitespace(
    api_client: TestClient,
    unique_user: TestUser,
    monkeypatch: MonkeyPatch,
    whitespace: str,
):
    monkeypatch.setattr(RecipeDataService, "scrape_image", lambda *_: "TEST_IMAGE")

    recipe_data = recipe_test_data[0]
    api_client.delete(api_routes.recipes_slug(recipe_data.expected_slug), headers=unique_user.token)

    soup = BeautifulSoup(recipe_data.html_file.read_text(), "lxml")
    ld_json_data = soup.find("script", type="application/ld+json")
    assert ld_json_data and ld_json_data.string
    data = json.dumps(json.loads(ld_json_data.string))

    response = api_client.post(
        api_routes.recipes_create_html_or_json,
        json={"data": f"{whitespace}{data}{whitespace}", "include_tags": recipe_data.include_tags},
        headers=unique_user.token,
    )

    assert response.status_code == 201, response.text
    assert json.loads(response.text) == recipe_data.expected_slug


def test_create_by_url_stream_done(
    api_client: TestClient,
    unique_user: TestUser,
    monkeypatch: MonkeyPatch,
):
    async def mock_resilient_fetch(url: str) -> FetchResult:
        return FetchResult(b"<html></html>", 200, url, Headers(), "utf-8")

    monkeypatch.setattr(recipe_scraper_module, "resilient_fetch", mock_resilient_fetch)

    recipe_data = recipe_test_data[0]
    for scraper_cls in DEFAULT_SCRAPER_STRATEGIES:
        monkeypatch.setattr(
            scraper_cls,
            "get_html",
            open_graph_override(recipe_data.html_file.read_text()),
        )

    async def return_empty_response(*args, **kwargs):
        return Response(200, content=b"")

    monkeypatch.setattr(AsyncSafeTransport, "handle_async_request", return_empty_response)

    image_recipe_ids: list[str] = []

    async def scrape_image(self: RecipeDataService, *_):
        image_recipe_ids.append(str(self.recipe_id))
        return "TEST_IMAGE"

    monkeypatch.setattr(RecipeDataService, "scrape_image", scrape_image)

    api_client.delete(api_routes.recipes_slug(recipe_data.expected_slug), headers=unique_user.token)

    response = api_client.post(
        api_routes.recipes_create_url_stream,
        json={"url": recipe_data.url, "include_tags": False},
        headers=unique_user.token,
    )

    assert response.status_code == 200
    events = parse_sse_events(response.text)
    event_types = [e["event"] for e in events]

    assert "done" in event_types
    done_event = next(e for e in events if e["event"] == "done")
    assert done_event["data"]["slug"] == recipe_data.expected_slug

    assert any(e["event"] == "progress" for e in events)

    recipe = api_client.get(api_routes.recipes_slug(recipe_data.expected_slug), headers=unique_user.token).json()
    assert image_recipe_ids == [recipe["id"]]


def test_create_by_url_stream_error(
    api_client: TestClient,
    unique_user: TestUser,
    monkeypatch: MonkeyPatch,
):
    async def raise_error(*args, **kwargs):
        raise Exception("Test scrape error")

    monkeypatch.setattr("mealie.routes.recipe.recipe_crud_routes.create_from_html", raise_error)

    response = api_client.post(
        api_routes.recipes_create_url_stream,
        json={"url": "https://example.com/recipe"},
        headers=unique_user.token,
    )

    assert response.status_code == 200
    events = parse_sse_events(response.text)
    event_types = [e["event"] for e in events]

    assert "error" in event_types


def test_create_by_html_or_json_stream_done(
    api_client: TestClient,
    unique_user: TestUser,
    monkeypatch: MonkeyPatch,
):
    monkeypatch.setattr(RecipeDataService, "scrape_image", lambda *_: "TEST_IMAGE")

    recipe_data = recipe_test_data[0]
    api_client.delete(api_routes.recipes_slug(recipe_data.expected_slug), headers=unique_user.token)

    response = api_client.post(
        api_routes.recipes_create_html_or_json_stream,
        json={"data": recipe_data.html_file.read_text(), "include_tags": False},
        headers=unique_user.token,
    )

    assert response.status_code == 200
    events = parse_sse_events(response.text)
    event_types = [e["event"] for e in events]

    assert "done" in event_types
    done_event = next(e for e in events if e["event"] == "done")
    assert done_event["data"]["slug"] == recipe_data.expected_slug

    assert any(e["event"] == "progress" for e in events)


def test_create_by_html_or_json_stream_error(
    api_client: TestClient,
    unique_user: TestUser,
    monkeypatch: MonkeyPatch,
):
    async def raise_error(*args, **kwargs):
        raise Exception("Test scrape error")

    monkeypatch.setattr("mealie.routes.recipe.recipe_crud_routes.create_from_html", raise_error)

    response = api_client.post(
        api_routes.recipes_create_html_or_json_stream,
        json={"data": "<html><body>test</body></html>"},
        headers=unique_user.token,
    )

    assert response.status_code == 200
    events = parse_sse_events(response.text)
    event_types = [e["event"] for e in events]

    assert "error" in event_types


@pytest.mark.parametrize(
    "data",
    [
        # valid JSON, but not tagged as a schema.org Recipe
        json.dumps({"name": "Test", "recipeIngredient": ["1 cup flour"], "recipeInstructions": [{"text": "Mix"}]}),
        # not valid JSON at all
        '{"name": "Test",,,}',
        # no recipe data whatsoever
        "<html><body>not a recipe</body></html>",
    ],
    ids=["missing-schema-declaration", "malformed-json", "no-recipe-data"],
)
def test_create_by_html_or_json_stream_invalid_data(api_client: TestClient, unique_user: TestUser, data: str):
    """Unparseable data must report an error to the client, rather than silently ending the stream"""

    response = api_client.post(
        api_routes.recipes_create_html_or_json_stream,
        json={"data": data},
        headers=unique_user.token,
    )

    assert response.status_code == 200
    events = parse_sse_events(response.text)

    error_events = [e for e in events if e["event"] == "error"]
    assert error_events
    assert error_events[0]["data"]["message"] == ParserErrors.BAD_RECIPE_DATA.value


def test_create_by_html_or_json_invalid_data(api_client: TestClient, unique_user: TestUser):
    response = api_client.post(
        api_routes.recipes_create_html_or_json,
        json={"data": json.dumps({"name": "Test"})},
        headers=unique_user.token,
    )

    assert response.status_code == 400
    assert response.json()["detail"]["message"] == ParserErrors.BAD_RECIPE_DATA.value


def test_create_recipe_from_zip(api_client: TestClient, unique_user: TestUser, tempdir: str):
    database = unique_user.repos
    recipe_name = random_string()
    recipe = RecipeDraft(
        id=uuid4(),
        user_id=unique_user.user_id,
        group_id=unique_user.group_id,
        name=recipe_name,
        slug=recipe_name,
    )

    r = api_client.post(api_routes.recipes_create_zip, files=zip_recipe(tempdir, recipe), headers=unique_user.token)
    assert r.status_code == 201

    fetched_recipe = database.recipes.get_by_slug(unique_user.group_id, recipe.slug)
    assert fetched_recipe


def test_create_recipe_from_zip_rejects_archive_over_size_limit(
    api_client: TestClient, unique_user: TestUser, tempdir: str, monkeypatch: MonkeyPatch
):
    monkeypatch.setattr(recipe_service_module, "MAX_RECIPE_ZIP_SIZE", 1024)
    recipe_name = random_string()
    recipe_data = {"name": recipe_name, "slug": recipe_name, "description": "0" * 2048}

    r = api_client.post(
        api_routes.recipes_create_zip, files=zip_recipe_data(tempdir, recipe_data), headers=unique_user.token
    )
    assert r.status_code == 413

    assert unique_user.repos.recipes.get_by_slug(unique_user.group_id, recipe_name) is None


def test_create_recipe_from_zip_reimport_into_same_instance(api_client: TestClient, unique_user: TestUser):
    """A recipe exported from this instance can be imported back into it.

    The export keeps the original id, which collides with the recipe it was exported from.
    """
    recipe_name = random_string()
    slug = api_client.post(api_routes.recipes, json={"name": recipe_name}, headers=unique_user.token).json()
    original = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token).json()

    export = api_client.get(
        api_routes.recipes_slug_exports(slug), params={"template_name": "zip"}, headers=unique_user.token
    )
    assert export.status_code == 200

    r = api_client.post(api_routes.recipes_create_zip, files={"archive": export.content}, headers=unique_user.token)
    assert r.status_code == 201

    imported = api_client.get(api_routes.recipes_slug(r.json()), headers=unique_user.token).json()
    assert imported["id"] != original["id"]

    # the recipe it was exported from is still there, untouched
    still_there = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token)
    assert still_there.status_code == 200
    assert still_there.json()["id"] == original["id"]


def test_create_recipe_from_zip_reimport_preserves_contents(api_client: TestClient, unique_user: TestUser):
    """Re-importing an export into the same instance keeps every part of the recipe."""
    category = api_client.post(
        api_routes.organizers_categories, json={"name": random_string()}, headers=unique_user.token
    ).json()
    tag = api_client.post(api_routes.organizers_tags, json={"name": random_string()}, headers=unique_user.token).json()
    tool = api_client.post(
        api_routes.organizers_tools, json={"name": random_string()}, headers=unique_user.token
    ).json()
    food = api_client.post(api_routes.foods, json={"name": random_string()}, headers=unique_user.token).json()
    substitute = api_client.post(api_routes.foods, json={"name": random_string()}, headers=unique_user.token).json()
    unit = api_client.post(api_routes.units, json={"name": random_string()}, headers=unique_user.token).json()

    slug = api_client.post(api_routes.recipes, json={"name": random_string()}, headers=unique_user.token).json()
    recipe = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token).json()

    reference_id = str(uuid4())
    note_reference_id = str(uuid4())
    recipe.update(
        {
            "description": "the description",
            "recipeYield": "4 servings",
            "recipeServings": 4,
            "recipeYieldQuantity": 4,
            "totalTime": "PT25M",
            "prepTime": "PT10M",
            "performTime": "PT15M",
            "orgURL": "https://example.com/original",
            "recipeCategory": [category],
            "tags": [tag],
            "tools": [tool],
            "rating": 4,
            "nutrition": {"calories": "350", "proteinContent": "25"},
            "notes": [{"title": "Tip", "text": "Rest before serving.", "referenceId": note_reference_id}],
            "extras": {"my_key": "my_value", "another_key": "another_value"},
            "settings": {
                "public": False,
                "showNutrition": True,
                "showAssets": True,
                "landscapeView": True,
                "disableComments": True,
                "locked": False,
            },
            "recipeIngredient": [
                {
                    "referenceId": reference_id,
                    "title": "For the sauce",
                    "quantity": 2,
                    "unit": unit,
                    "food": food,
                    "note": "warmed",
                    "isFood": True,
                    "substitutions": [
                        {"substituteFoodId": substitute["id"], "note": "in a pinch"},
                        {"note": "water and a bouillon cube"},
                    ],
                }
            ],
            "recipeInstructions": [
                {
                    "title": "Prep Work",
                    "summary": "Season the meat",
                    "text": "Season the beef.",
                    "ingredientReferences": [{"referenceId": reference_id}],
                    "noteReferences": [{"referenceId": note_reference_id}],
                }
            ],
        }
    )
    assert api_client.put(api_routes.recipes_slug(slug), json=recipe, headers=unique_user.token).status_code == 200
    original = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token).json()

    export = api_client.get(
        api_routes.recipes_slug_exports(slug), params={"template_name": "zip"}, headers=unique_user.token
    )
    r = api_client.post(api_routes.recipes_create_zip, files={"archive": export.content}, headers=unique_user.token)
    assert r.status_code == 201

    imported = api_client.get(api_routes.recipes_slug(r.json()), headers=unique_user.token).json()

    for field in [
        "description",
        "recipeYield",
        "recipeServings",
        "recipeYieldQuantity",
        "totalTime",
        "prepTime",
        "performTime",
        "rating",
        "orgURL",
        "extras",
        "nutrition",
    ]:
        assert imported[field] == original[field], field

    imported_settings = imported["settings"].copy()
    imported_settings["public"] = original["settings"]["public"]
    assert imported_settings == original["settings"]

    assert [c["name"] for c in imported["recipeCategory"]] == [category["name"]]
    assert [t["name"] for t in imported["tags"]] == [tag["name"]]
    assert [t["name"] for t in imported["tools"]] == [tool["name"]]
    assert [(n["title"], n["text"]) for n in imported["notes"]] == [("Tip", "Rest before serving.")]

    ingredient = imported["recipeIngredient"][0]
    assert ingredient["title"] == "For the sauce"
    assert ingredient["quantity"] == 2
    assert ingredient["unit"]["name"] == unit["name"]
    assert ingredient["food"]["name"] == food["name"]
    assert ingredient["note"] == "warmed"

    assert {(sub["substituteFoodId"], sub["note"]) for sub in ingredient["substitutions"]} == {
        (substitute["id"], "in a pinch"),
        (None, "water and a bouillon cube"),
    }

    step = imported["recipeInstructions"][0]
    assert (step["title"], step["summary"], step["text"]) == ("Prep Work", "Season the meat", "Season the beef.")
    assert [ref["referenceId"] for ref in step["ingredientReferences"]] == [ingredient["referenceId"]]
    assert [ref["referenceId"] for ref in step["noteReferences"]] == [imported["notes"][0]["referenceId"]]


def test_create_recipe_from_zip_keeps_unused_id(api_client: TestClient, unique_user: TestUser, tempdir: str):
    """An id that is not already in use is kept, so imports from elsewhere are unaffected."""
    recipe_id = uuid4()
    recipe_name = random_string()
    recipe = RecipeDraft(
        id=recipe_id,
        user_id=unique_user.user_id,
        group_id=unique_user.group_id,
        name=recipe_name,
        slug=recipe_name,
    )

    r = api_client.post(api_routes.recipes_create_zip, files=zip_recipe(tempdir, recipe), headers=unique_user.token)
    assert r.status_code == 201

    imported = api_client.get(api_routes.recipes_slug(r.json()), headers=unique_user.token).json()
    assert imported["id"] == str(recipe_id)


def test_create_recipe_from_zip_without_id(api_client: TestClient, unique_user: TestUser, tempdir: str):
    """A zip whose recipe has no id at all is imported as-is."""
    recipe_name = random_string()
    with tempfile.NamedTemporaryFile(mode="w+", dir=tempdir, suffix=".json", delete=False) as data_file:
        json.dump({"name": recipe_name, "slug": recipe_name}, data_file)
        data_file.flush()

        zip_file = os.path.join(tempdir, "no_id_zipfile.zip")
        with ZipFile(zip_file, "w") as zf:
            zf.write(data_file.name)

    r = api_client.post(
        api_routes.recipes_create_zip, files={"archive": Path(zip_file).read_bytes()}, headers=unique_user.token
    )
    assert r.status_code == 201


def test_create_recipe_from_zip_id_taken_in_another_group(
    api_client: TestClient, unique_user: TestUser, g2_user: TestUser, tempdir: str
):
    """Recipe ids are unique across groups, so a collision outside our own group must be handled."""
    recipe_name = random_string()
    other_slug = api_client.post(api_routes.recipes, json={"name": recipe_name}, headers=g2_user.token).json()
    other_recipe = api_client.get(api_routes.recipes_slug(other_slug), headers=g2_user.token).json()

    recipe = RecipeDraft(
        id=other_recipe["id"],
        user_id=unique_user.user_id,
        group_id=unique_user.group_id,
        name=recipe_name,
        slug=recipe_name,
    )
    r = api_client.post(api_routes.recipes_create_zip, files=zip_recipe(tempdir, recipe), headers=unique_user.token)
    assert r.status_code == 201

    imported = api_client.get(api_routes.recipes_slug(r.json()), headers=unique_user.token).json()
    assert imported["id"] != other_recipe["id"]

    # the other group's recipe is untouched
    still_there = api_client.get(api_routes.recipes_slug(other_slug), headers=g2_user.token)
    assert still_there.status_code == 200
    assert still_there.json()["id"] == other_recipe["id"]


def test_create_recipe_from_zip_tool_from_another_group(
    api_client: TestClient, unique_user: TestUser, g2_user: TestUser, tempdir: str
):
    """A tool id from another group must not move or rename that group's tool."""
    other_name = random_string()
    other_tool = g2_user.repos.tools.create(ToolSave(name=other_name, group_id=g2_user.group_id))

    recipe_name = random_string()
    recipe = RecipeDraft(
        id=uuid4(),
        user_id=unique_user.user_id,
        group_id=unique_user.group_id,
        name=recipe_name,
        slug=recipe_name,
        tools=[ToolDraft(id=other_tool.id, name=random_string(), slug=other_tool.slug)],
    )
    r = api_client.post(api_routes.recipes_create_zip, files=zip_recipe(tempdir, recipe), headers=unique_user.token)
    assert r.status_code == 201

    untouched = g2_user.repos.tools.get_one(other_tool.id)
    assert untouched
    assert str(untouched.group_id) == str(g2_user.group_id)
    assert untouched.name == other_name

    imported = api_client.get(api_routes.recipes_slug(r.json()), headers=unique_user.token).json()
    assert len(imported["tools"]) == 1
    assert imported["tools"][0]["id"] != str(other_tool.id)
    assert imported["tools"][0]["groupId"] == str(unique_user.group_id)


def test_create_recipe_from_zip_camel_case_organizers_from_another_group(
    api_client: TestClient, unique_user: TestUser, g2_user: TestUser, tempdir: str
):
    """camelCase input carries its own `groupId`, which must not link another group's organizers."""
    other_category = g2_user.repos.categories.create(CategorySave(name=random_string(), group_id=g2_user.group_id))
    other_tool = g2_user.repos.tools.create(ToolSave(name=random_string(), group_id=g2_user.group_id))

    recipe_name = random_string()
    recipe = RecipeDraft(
        id=uuid4(),
        user_id=unique_user.user_id,
        group_id=unique_user.group_id,
        name=recipe_name,
        slug=recipe_name,
        recipe_category=[
            CategoryDraft(
                id=other_category.id, group_id=g2_user.group_id, name=other_category.name, slug=other_category.slug
            )
        ],
        tools=[ToolDraft(id=other_tool.id, group_id=g2_user.group_id, name=other_tool.name, slug=other_tool.slug)],
    )
    recipe_data = json.loads(recipe.model_dump_json(by_alias=True))
    r = api_client.post(
        api_routes.recipes_create_zip, files=zip_recipe_data(tempdir, recipe_data), headers=unique_user.token
    )
    assert r.status_code == 201

    imported = api_client.get(api_routes.recipes_slug(r.json()), headers=unique_user.token).json()
    assert [c["groupId"] for c in imported["recipeCategory"]] == [str(unique_user.group_id)]
    assert [t["groupId"] for t in imported["tools"]] == [str(unique_user.group_id)]
    assert imported["recipeCategory"][0]["id"] != str(other_category.id)
    assert imported["tools"][0]["id"] != str(other_tool.id)


@pytest.mark.parametrize("organizer", ["recipe_category", "tags", "tools"])
def test_create_recipe_from_zip_blank_organizer_from_another_group(
    api_client: TestClient, unique_user: TestUser, g2_user: TestUser, tempdir: str, organizer: str
):
    """An organizer with a blank name and slug cannot be resolved, so its foreign id must be dropped."""
    repo = {
        "recipe_category": g2_user.repos.categories,
        "tags": g2_user.repos.tags,
        "tools": g2_user.repos.tools,
    }[organizer]
    other_name = random_string()
    save_schema = ToolSave if organizer == "tools" else CategorySave
    other = repo.create(save_schema(name=other_name, group_id=g2_user.group_id))

    recipe_name = random_string()
    recipe_data = json.loads(
        RecipeDraft(
            id=uuid4(),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=recipe_name,
            slug=recipe_name,
        ).model_dump_json()
    )
    recipe_data[organizer] = [{"id": str(other.id), "name": "", "slug": ""}]
    api_client.post(
        api_routes.recipes_create_zip, files=zip_recipe_data(tempdir, recipe_data), headers=unique_user.token
    )

    untouched = repo.get_one(other.id)
    assert untouched
    assert str(untouched.group_id) == str(g2_user.group_id)
    assert untouched.name == other_name


def test_create_recipe_from_zip_keeps_own_tool(api_client: TestClient, unique_user: TestUser, tempdir: str):
    own_tool = unique_user.repos.tools.create(ToolSave(name=random_string(), group_id=unique_user.group_id))

    recipe_name = random_string()
    recipe = RecipeDraft(
        id=uuid4(),
        user_id=unique_user.user_id,
        group_id=unique_user.group_id,
        name=recipe_name,
        slug=recipe_name,
        tools=[ToolDraft(id=own_tool.id, name=own_tool.name, slug=own_tool.slug)],
    )
    r = api_client.post(api_routes.recipes_create_zip, files=zip_recipe(tempdir, recipe), headers=unique_user.token)
    assert r.status_code == 201

    imported = api_client.get(api_routes.recipes_slug(r.json()), headers=unique_user.token).json()
    assert [t["id"] for t in imported["tools"]] == [str(own_tool.id)]


def test_create_recipe_from_zip_subrecipe_from_another_group(
    api_client: TestClient, unique_user: TestUser, g2_user: TestUser, tempdir: str
):
    """A sub-recipe reference must not expose a recipe from another group."""
    other_slug = api_client.post(api_routes.recipes, json={"name": random_string()}, headers=g2_user.token).json()
    other_recipe = api_client.get(api_routes.recipes_slug(other_slug), headers=g2_user.token).json()

    recipe_name = random_string()
    recipe = RecipeDraft(
        id=uuid4(),
        user_id=unique_user.user_id,
        group_id=unique_user.group_id,
        name=recipe_name,
        slug=recipe_name,
        recipe_ingredient=[
            RecipeIngredient(
                note="",
                referenced_recipe=RecipeDraft(
                    id=other_recipe["id"], name=other_recipe["name"], slug=other_recipe["slug"]
                ),
            )
        ],
    )
    r = api_client.post(api_routes.recipes_create_zip, files=zip_recipe(tempdir, recipe), headers=unique_user.token)
    assert r.status_code == 201

    imported = api_client.get(api_routes.recipes_slug(r.json()), headers=unique_user.token).json()
    assert len(imported["recipeIngredient"]) == 1
    assert imported["recipeIngredient"][0]["referencedRecipe"] is None


def test_create_recipe_from_zip_keeps_own_subrecipe(api_client: TestClient, unique_user: TestUser, tempdir: str):
    own_slug = api_client.post(api_routes.recipes, json={"name": random_string()}, headers=unique_user.token).json()
    own_recipe = api_client.get(api_routes.recipes_slug(own_slug), headers=unique_user.token).json()

    recipe_name = random_string()
    recipe = RecipeDraft(
        id=uuid4(),
        user_id=unique_user.user_id,
        group_id=unique_user.group_id,
        name=recipe_name,
        slug=recipe_name,
        recipe_ingredient=[
            RecipeIngredient(
                note="",
                referenced_recipe=RecipeDraft(id=own_recipe["id"], name=own_recipe["name"], slug=own_recipe["slug"]),
            )
        ],
    )
    r = api_client.post(api_routes.recipes_create_zip, files=zip_recipe(tempdir, recipe), headers=unique_user.token)
    assert r.status_code == 201

    imported = api_client.get(api_routes.recipes_slug(r.json()), headers=unique_user.token).json()
    assert imported["recipeIngredient"][0]["referencedRecipe"]["id"] == own_recipe["id"]


def test_create_recipe_from_zip_preserves_extras(api_client: TestClient, unique_user: TestUser, tempdir: str):
    """Importing must not write its own keys into the recipe's free-form extras."""
    recipe_name = random_string()
    recipe = RecipeDraft(
        id=uuid4(),
        user_id=unique_user.user_id,
        group_id=unique_user.group_id,
        name=recipe_name,
        slug=recipe_name,
        extras={"my_key": "my_value"},
    )

    r = api_client.post(api_routes.recipes_create_zip, files=zip_recipe(tempdir, recipe), headers=unique_user.token)
    assert r.status_code == 201

    imported = api_client.get(api_routes.recipes_slug(r.json()), headers=unique_user.token).json()
    assert imported["extras"] == {"my_key": "my_value"}


def test_create_recipe_from_zip_invalid_group(api_client: TestClient, unique_user: TestUser, tempdir: str):
    database = unique_user.repos
    recipe_name = random_string()
    recipe = RecipeDraft(
        id=uuid4(),
        user_id=unique_user.user_id,
        group_id=uuid4(),
        name=recipe_name,
        slug=recipe_name,
    )

    r = api_client.post(api_routes.recipes_create_zip, files=zip_recipe(tempdir, recipe), headers=unique_user.token)
    assert r.status_code == 201

    fetched_recipe = database.recipes.get_by_slug(unique_user.group_id, recipe.slug)
    assert fetched_recipe

    # the group should always be set to the current user's group
    assert str(fetched_recipe.group_id) == str(unique_user.group_id)


def test_create_recipe_from_zip_invalid_user(api_client: TestClient, unique_user: TestUser, tempdir: str):
    database = unique_user.repos
    recipe_name = random_string()
    recipe = RecipeDraft(
        id=uuid4(),
        user_id=uuid4(),
        group_id=unique_user.group_id,
        name=recipe_name,
        slug=recipe_name,
    )

    r = api_client.post(api_routes.recipes_create_zip, files=zip_recipe(tempdir, recipe), headers=unique_user.token)
    assert r.status_code == 201

    fetched_recipe = database.recipes.get_by_slug(unique_user.group_id, recipe.slug)
    assert fetched_recipe

    # invalid users should default to the current user
    assert str(fetched_recipe.user_id) == str(unique_user.user_id)


def test_create_recipe_from_zip_existing_category(api_client: TestClient, unique_user: TestUser, tempdir: str):
    database = unique_user.repos
    categories = database.categories.create_many(
        [{"name": random_string(), "group_id": unique_user.group_id} for _ in range(random_int(5, 10))]
    )
    category = random.choice(categories)

    recipe_name = random_string()
    recipe = RecipeDraft(
        id=uuid4(),
        user_id=unique_user.user_id,
        group_id=unique_user.group_id,
        name=recipe_name,
        slug=recipe_name,
        recipe_category=[category],
    )

    r = api_client.post(api_routes.recipes_create_zip, files=zip_recipe(tempdir, recipe), headers=unique_user.token)
    assert r.status_code == 201

    fetched_recipe = database.recipes.get_by_slug(unique_user.group_id, recipe.slug)
    assert fetched_recipe
    assert fetched_recipe.recipe_category
    assert len(fetched_recipe.recipe_category) == 1
    assert str(fetched_recipe.recipe_category[0].id) == str(category.id)


def test_create_recipe_from_zip_existing_tag(api_client: TestClient, unique_user: TestUser, tempdir: str):
    database = unique_user.repos
    tags = database.tags.create_many(
        [{"name": random_string(), "group_id": unique_user.group_id} for _ in range(random_int(5, 10))]
    )
    tag = random.choice(tags)

    recipe_name = random_string()
    recipe = RecipeDraft(
        id=uuid4(),
        user_id=unique_user.user_id,
        group_id=unique_user.group_id,
        name=recipe_name,
        slug=recipe_name,
        tags=[tag],
    )

    r = api_client.post(api_routes.recipes_create_zip, files=zip_recipe(tempdir, recipe), headers=unique_user.token)
    assert r.status_code == 201

    fetched_recipe = database.recipes.get_by_slug(unique_user.group_id, recipe.slug)
    assert fetched_recipe
    assert fetched_recipe.tags
    assert len(fetched_recipe.tags) == 1
    assert str(fetched_recipe.tags[0].id) == str(tag.id)


def test_create_recipe_from_zip_existing_category_wrong_ids(
    api_client: TestClient, unique_user: TestUser, tempdir: str
):
    database = unique_user.repos
    categories = database.categories.create_many(
        [{"name": random_string(), "group_id": unique_user.group_id} for _ in range(random_int(5, 10))]
    )
    category = random.choice(categories)
    invalid_category = CategoryDraft(id=uuid4(), name=category.name, slug=category.slug)

    recipe_name = random_string()
    recipe = RecipeDraft(
        id=uuid4(),
        user_id=unique_user.user_id,
        group_id=unique_user.group_id,
        name=recipe_name,
        slug=recipe_name,
        recipe_category=[invalid_category],
    )

    r = api_client.post(api_routes.recipes_create_zip, files=zip_recipe(tempdir, recipe), headers=unique_user.token)
    assert r.status_code == 201

    fetched_recipe = database.recipes.get_by_slug(unique_user.group_id, recipe.slug)
    assert fetched_recipe
    assert fetched_recipe.recipe_category
    assert len(fetched_recipe.recipe_category) == 1
    assert str(fetched_recipe.recipe_category[0].id) == str(category.id)


def test_create_recipe_from_zip_existing_tag_wrong_ids(api_client: TestClient, unique_user: TestUser, tempdir: str):
    database = unique_user.repos
    tags = database.tags.create_many(
        [{"name": random_string(), "group_id": unique_user.group_id} for _ in range(random_int(5, 10))]
    )
    tag = random.choice(tags)
    invalid_tag = TagDraft(id=uuid4(), name=tag.name, slug=tag.slug)

    recipe_name = random_string()
    recipe = RecipeDraft(
        id=uuid4(),
        user_id=unique_user.user_id,
        group_id=unique_user.group_id,
        name=recipe_name,
        slug=recipe_name,
        tags=[invalid_tag],
    )

    r = api_client.post(api_routes.recipes_create_zip, files=zip_recipe(tempdir, recipe), headers=unique_user.token)
    assert r.status_code == 201

    fetched_recipe = database.recipes.get_by_slug(unique_user.group_id, recipe.slug)
    assert fetched_recipe
    assert fetched_recipe.tags
    assert len(fetched_recipe.tags) == 1
    assert str(fetched_recipe.tags[0].id) == str(tag.id)


def test_create_recipe_from_zip_invalid_category(api_client: TestClient, unique_user: TestUser, tempdir: str):
    database = unique_user.repos
    invalid_name = random_string()
    invalid_category = CategoryDraft(id=uuid4(), name=invalid_name, slug=invalid_name)

    recipe_name = random_string()
    recipe = RecipeDraft(
        id=uuid4(),
        user_id=unique_user.user_id,
        group_id=unique_user.group_id,
        name=recipe_name,
        slug=recipe_name,
        recipe_category=[invalid_category],
    )

    r = api_client.post(api_routes.recipes_create_zip, files=zip_recipe(tempdir, recipe), headers=unique_user.token)
    assert r.status_code == 201

    fetched_recipe = database.recipes.get_by_slug(unique_user.group_id, recipe.slug)
    assert fetched_recipe
    assert fetched_recipe.recipe_category
    assert len(fetched_recipe.recipe_category) == 1

    # a new category should be created
    assert fetched_recipe.recipe_category[0].name == invalid_name
    assert fetched_recipe.recipe_category[0].slug == invalid_name


def test_create_recipe_from_zip_invalid_tag(api_client: TestClient, unique_user: TestUser, tempdir: str):
    database = unique_user.repos
    invalid_name = random_string()
    invalid_tag = TagDraft(id=uuid4(), name=invalid_name, slug=invalid_name)

    recipe_name = random_string()
    recipe = RecipeDraft(
        id=uuid4(),
        user_id=unique_user.user_id,
        group_id=unique_user.group_id,
        name=recipe_name,
        slug=recipe_name,
        tags=[invalid_tag],
    )

    r = api_client.post(api_routes.recipes_create_zip, files=zip_recipe(tempdir, recipe), headers=unique_user.token)
    assert r.status_code == 201

    fetched_recipe = database.recipes.get_by_slug(unique_user.group_id, recipe.slug)
    assert fetched_recipe
    assert fetched_recipe.tags
    assert len(fetched_recipe.tags) == 1

    # a new tag should be created
    assert fetched_recipe.tags[0].name == invalid_name
    assert fetched_recipe.tags[0].slug == invalid_name


def test_create_recipe_from_zip_existing_food_and_unit_wrong_ids(
    api_client: TestClient, unique_user: TestUser, tempdir: str
):
    database = unique_user.repos
    food = database.ingredient_foods.create(IngredientFoodSave(name=random_string(), group_id=unique_user.group_id))
    unit = database.ingredient_units.create(IngredientUnitSave(name=random_string(), group_id=unique_user.group_id))
    invalid_food = IngredientFoodOut(id=uuid4(), name=food.name)
    invalid_unit = IngredientUnitOut(id=uuid4(), name=unit.name)

    recipe_name = random_string()
    recipe = RecipeDraft(
        id=uuid4(),
        user_id=unique_user.user_id,
        group_id=unique_user.group_id,
        name=recipe_name,
        slug=recipe_name,
        recipe_ingredient=[RecipeIngredient(note="", food=invalid_food, unit=invalid_unit, quantity=1)],
    )

    r = api_client.post(api_routes.recipes_create_zip, files=zip_recipe(tempdir, recipe), headers=unique_user.token)
    assert r.status_code == 201

    fetched_recipe = database.recipes.get_by_slug(unique_user.group_id, recipe.slug)
    assert fetched_recipe
    assert fetched_recipe.recipe_ingredient
    assert len(fetched_recipe.recipe_ingredient) == 1
    assert fetched_recipe.recipe_ingredient[0].food
    assert fetched_recipe.recipe_ingredient[0].unit
    assert str(fetched_recipe.recipe_ingredient[0].food.id) == str(food.id)
    assert str(fetched_recipe.recipe_ingredient[0].unit.id) == str(unit.id)


def test_create_recipe_from_zip_existing_food_alias(api_client: TestClient, unique_user: TestUser, tempdir: str):
    database = unique_user.repos
    alias_name = random_string()
    food = database.ingredient_foods.create(
        IngredientFoodSave(
            name=random_string(),
            group_id=unique_user.group_id,
            aliases=[IngredientFoodAliasCreate(name=alias_name)],
        )
    )
    invalid_food = IngredientFoodOut(id=uuid4(), name=alias_name)

    recipe_name = random_string()
    recipe = RecipeDraft(
        id=uuid4(),
        user_id=unique_user.user_id,
        group_id=unique_user.group_id,
        name=recipe_name,
        slug=recipe_name,
        recipe_ingredient=[RecipeIngredient(note="", food=invalid_food, quantity=1)],
    )

    r = api_client.post(api_routes.recipes_create_zip, files=zip_recipe(tempdir, recipe), headers=unique_user.token)
    assert r.status_code == 201

    fetched_recipe = database.recipes.get_by_slug(unique_user.group_id, recipe.slug)
    assert fetched_recipe
    assert fetched_recipe.recipe_ingredient
    assert fetched_recipe.recipe_ingredient[0].food
    assert str(fetched_recipe.recipe_ingredient[0].food.id) == str(food.id)


def test_create_recipe_from_zip_existing_unit_abbreviation(api_client: TestClient, unique_user: TestUser, tempdir: str):
    database = unique_user.repos
    abbreviation = random_string(5)
    unit = database.ingredient_units.create(
        IngredientUnitSave(
            name=random_string(),
            abbreviation=abbreviation,
            group_id=unique_user.group_id,
        )
    )
    invalid_unit = IngredientUnitOut(id=uuid4(), name=abbreviation)

    recipe_name = random_string()
    recipe = RecipeDraft(
        id=uuid4(),
        user_id=unique_user.user_id,
        group_id=unique_user.group_id,
        name=recipe_name,
        slug=recipe_name,
        recipe_ingredient=[RecipeIngredient(note="", unit=invalid_unit, quantity=1)],
    )

    r = api_client.post(api_routes.recipes_create_zip, files=zip_recipe(tempdir, recipe), headers=unique_user.token)
    assert r.status_code == 201

    fetched_recipe = database.recipes.get_by_slug(unique_user.group_id, recipe.slug)
    assert fetched_recipe
    assert fetched_recipe.recipe_ingredient
    assert fetched_recipe.recipe_ingredient[0].unit
    assert str(fetched_recipe.recipe_ingredient[0].unit.id) == str(unit.id)


def test_create_recipe_from_zip_invalid_food_and_unit(api_client: TestClient, unique_user: TestUser, tempdir: str):
    database = unique_user.repos
    food_name = random_string()
    unit_name = random_string()
    invalid_food = IngredientFoodOut(id=uuid4(), name=food_name)
    invalid_unit = IngredientUnitOut(id=uuid4(), name=unit_name)

    recipe_name = random_string()
    recipe = RecipeDraft(
        id=uuid4(),
        user_id=unique_user.user_id,
        group_id=unique_user.group_id,
        name=recipe_name,
        slug=recipe_name,
        recipe_ingredient=[
            RecipeIngredient(note="", food=invalid_food, unit=invalid_unit, quantity=1),
            RecipeIngredient(note="", food=IngredientFoodOut(id=uuid4(), name=food_name), quantity=2),
        ],
    )

    r = api_client.post(api_routes.recipes_create_zip, files=zip_recipe(tempdir, recipe), headers=unique_user.token)
    assert r.status_code == 201

    fetched_recipe = database.recipes.get_by_slug(unique_user.group_id, recipe.slug)
    assert fetched_recipe
    assert fetched_recipe.recipe_ingredient
    assert len(fetched_recipe.recipe_ingredient) == 2
    assert fetched_recipe.recipe_ingredient[0].food
    assert fetched_recipe.recipe_ingredient[0].unit
    assert fetched_recipe.recipe_ingredient[0].food.name == food_name
    assert fetched_recipe.recipe_ingredient[0].unit.name == unit_name
    assert str(fetched_recipe.recipe_ingredient[0].food.id) != str(invalid_food.id)
    assert str(fetched_recipe.recipe_ingredient[0].unit.id) != str(invalid_unit.id)
    # the same new food should be reused for the second ingredient
    assert fetched_recipe.recipe_ingredient[1].food
    assert str(fetched_recipe.recipe_ingredient[1].food.id) == str(fetched_recipe.recipe_ingredient[0].food.id)


def test_create_by_name_has_no_ingredients_or_steps(api_client: TestClient, unique_user: TestUser):
    response = api_client.post(api_routes.recipes, json={"name": random_string()}, headers=unique_user.token)
    assert response.status_code == 201
    slug = json.loads(response.text)

    response = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token)
    assert response.status_code == 200
    recipe = json.loads(response.text)

    assert recipe["recipeIngredient"] == []
    assert recipe["recipeInstructions"] == []


def test_read_update(
    api_client: TestClient,
    unique_user: TestUser,
    recipe_categories: list[CategoryOut],
):
    recipe_data = recipe_test_data[0]
    recipe_url = api_routes.recipes_slug(recipe_data.expected_slug)
    response = api_client.get(recipe_url, headers=unique_user.token)
    assert response.status_code == 200

    recipe = json.loads(response.text)

    test_notes = [
        {"title": "My Test Title1", "text": "My Test Text1"},
        {"title": "My Test Title2", "text": "My Test Text2"},
    ]

    recipe["notes"] = test_notes

    recipe["recipeCategory"] = [x.model_dump() for x in recipe_categories]

    response = api_client.put(recipe_url, json=utils.jsonify(recipe), headers=unique_user.token)

    assert response.status_code == 200
    assert json.loads(response.text).get("slug") == recipe_data.expected_slug

    response = api_client.get(recipe_url, headers=unique_user.token)
    assert response.status_code == 200
    recipe = json.loads(response.text)

    assert [{"title": n["title"], "text": n["text"]} for n in recipe["notes"]] == test_notes

    assert len(recipe["recipeCategory"]) == len(recipe_categories)

    test_name = [x.name for x in recipe_categories]
    for cats in zip(recipe["recipeCategory"], recipe_categories, strict=False):
        assert cats[0]["name"] in test_name


@pytest.mark.parametrize("use_patch", [True, False])
def test_update_many(api_client: TestClient, unique_user: TestUser, use_patch: bool):
    recipe_slugs = [random_string() for _ in range(3)]
    for slug in recipe_slugs:
        api_client.post(api_routes.recipes, json={"name": slug}, headers=unique_user.token)

    recipes_data: list[dict] = [
        json.loads(api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token).text)
        for slug in recipe_slugs
    ]

    new_slug_by_id = {r["id"]: random_string() for r in recipes_data}
    for recipe_data in recipes_data:
        recipe_data["name"] = new_slug_by_id[recipe_data["id"]]
        recipe_data["slug"] = new_slug_by_id[recipe_data["id"]]

    if use_patch:
        api_client_func = api_client.patch
    else:
        api_client_func = api_client.put
    response = api_client_func(api_routes.recipes, json=recipes_data, headers=unique_user.token)
    assert response.status_code == 200
    for updated_recipe_data in response.json():
        assert updated_recipe_data["slug"] == new_slug_by_id[updated_recipe_data["id"]]
        get_response = api_client.get(api_routes.recipes_slug(updated_recipe_data["slug"]), headers=unique_user.token)
        assert get_response.status_code == 200
        assert get_response.json()["slug"] == updated_recipe_data["slug"]


@pytest.mark.parametrize("use_patch", [True, False])
def test_concurrent_updates_dont_duplicate_children(api_client: TestClient, unique_user: TestUser, use_patch: bool):
    """https://github.com/mealie-recipes/mealie/issues/2808"""

    slug = random_string(10)
    response = api_client.post(api_routes.recipes, json={"name": slug}, headers=unique_user.token)
    assert response.status_code == 201

    recipe_url = api_routes.recipes_slug(slug)
    response = api_client.get(recipe_url, headers=unique_user.token)
    assert response.status_code == 200
    recipe = response.json()
    recipe["recipeIngredient"] = [{"note": f"Ingredient {i}", "referenceId": str(uuid4())} for i in range(3)]
    recipe["recipeInstructions"] = [{"text": f"Step {i}"} for i in range(2)]
    recipe["notes"] = [{"title": "Note 0", "text": "Text 0"}]

    response = api_client.put(recipe_url, json=recipe, headers=unique_user.token)
    assert response.status_code == 200
    recipe = response.json()
    ingredient_count = len(recipe["recipeIngredient"])
    instruction_count = len(recipe["recipeInstructions"])
    note_count = len(recipe["notes"])
    assert (ingredient_count, instruction_count, note_count) == (3, 2, 1)

    def update_request() -> Response:
        client = TestClient(api_client.app)
        try:
            if use_patch:
                return client.patch(recipe_url, json={"description": random_string()}, headers=unique_user.token)
            return client.put(recipe_url, json={**recipe, "description": random_string()}, headers=unique_user.token)
        finally:
            client.close()

    request_count = 10
    with ThreadPoolExecutor(max_workers=request_count) as executor:
        futures = [executor.submit(update_request) for _ in range(request_count)]
        for future in as_completed(futures):
            assert future.result().status_code == 200

    response = api_client.get(recipe_url, headers=unique_user.token)
    assert response.status_code == 200
    recipe = response.json()
    assert len(recipe["recipeIngredient"]) == ingredient_count
    assert len(recipe["recipeInstructions"]) == instruction_count
    assert len(recipe["notes"]) == note_count


def test_concurrent_patches_keep_every_change(api_client: TestClient, unique_user: TestUser):
    slug = random_string(10)
    response = api_client.post(api_routes.recipes, json={"name": slug}, headers=unique_user.token)
    assert response.status_code == 201

    recipe_url = api_routes.recipes_slug(slug)
    fields = ["description", "recipeYield", "orgURL", "totalTime", "prepTime", "performTime"]
    new_values = {field: random_string() for field in fields}

    def patch_request(field: str) -> Response:
        client = TestClient(api_client.app)
        try:
            return client.patch(recipe_url, json={field: new_values[field]}, headers=unique_user.token)
        finally:
            client.close()

    with ThreadPoolExecutor(max_workers=len(fields)) as executor:
        futures = [executor.submit(patch_request, field) for field in fields]
        for future in as_completed(futures):
            assert future.result().status_code == 200

    response = api_client.get(recipe_url, headers=unique_user.token)
    assert response.status_code == 200
    recipe = response.json()
    assert {field: recipe[field] for field in fields} == new_values


def _is_recipe_lock_sql(sql: str) -> bool:
    upper = sql.lstrip().upper()
    return ("SELECT RECIPES.ID" in upper and "FOR " in upper) or upper.startswith("UPDATE RECIPES SET UPDATE_AT=")


def test_concurrent_rename_and_patch_preserve_both_changes(api_client: TestClient, unique_user: TestUser):
    orig_slug = random_string(10)
    assert api_client.post(api_routes.recipes, json={"name": orig_slug}, headers=unique_user.token).status_code == 201

    orig_url = api_routes.recipes_slug(orig_slug)
    recipe = api_client.get(orig_url, headers=unique_user.token).json()
    recipe["recipeIngredient"] = [{"note": f"Ingredient {i}", "referenceId": str(uuid4())} for i in range(3)]
    recipe["recipeInstructions"] = [{"text": f"Step {i}"} for i in range(2)]
    recipe = api_client.put(orig_url, json=recipe, headers=unique_user.token).json()

    new_name = random_string(10)
    new_description = random_string(12)
    first_locked = Event()
    allow_first = Event()
    first_conn: Connection | None = None

    def before_execute(conn, _cursor, sql, _params, _context, _many) -> None:
        if first_locked.is_set() and conn is not first_conn and _is_recipe_lock_sql(sql):
            allow_first.set()

    def after_execute(conn, _cursor, sql, _params, _context, _many) -> None:
        nonlocal first_conn
        if not first_locked.is_set() and _is_recipe_lock_sql(sql):
            first_conn = conn
            first_locked.set()
            assert allow_first.wait(timeout=10)

    def send(method: str, payload: dict) -> Response:
        client = TestClient(api_client.app, raise_server_exceptions=False)
        try:
            return client.request(method, orig_url, json=payload, headers=unique_user.token)
        finally:
            client.close()

    sa.event.listen(engine, "before_cursor_execute", before_execute)
    sa.event.listen(engine, "after_cursor_execute", after_execute)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            try:
                rename_future = pool.submit(send, "PUT", {**recipe, "name": new_name})
                assert first_locked.wait(timeout=10)
                patch_future = pool.submit(send, "PATCH", {"description": new_description})
                rename_response = rename_future.result(timeout=20)
                patch_response = patch_future.result(timeout=20)
            finally:
                allow_first.set()
    finally:
        sa.event.remove(engine, "before_cursor_execute", before_execute)
        sa.event.remove(engine, "after_cursor_execute", after_execute)

    assert rename_response.status_code == 200, rename_response.text
    assert patch_response.status_code == 200, patch_response.text

    new_slug = rename_response.json()["slug"]
    assert new_slug != orig_slug
    final_response = api_client.get(api_routes.recipes_slug(new_slug), headers=unique_user.token)
    assert final_response.status_code == 200
    final_recipe = final_response.json()
    assert final_recipe["name"] == new_name
    assert final_recipe["description"] == new_description
    assert len(final_recipe["recipeIngredient"]) == 3
    assert len(final_recipe["recipeInstructions"]) == 2


@pytest.mark.parametrize("method", ["PUT", "PATCH"])
def test_concurrent_delete_while_waiting_on_lock_returns_404(
    api_client: TestClient, unique_user: TestUser, method: str
):
    slug = random_string(10)
    assert api_client.post(api_routes.recipes, json={"name": slug}, headers=unique_user.token).status_code == 201

    recipe_url = api_routes.recipes_slug(slug)
    recipe = api_client.get(recipe_url, headers=unique_user.token).json()
    payload = {"description": random_string()} if method == "PATCH" else {**recipe, "description": random_string()}

    delete_locked = Event()
    allow_delete = Event()
    delete_conn: Connection | None = None

    def before_execute(conn, _cursor, sql, _params, _context, _many) -> None:
        if delete_locked.is_set() and conn is not delete_conn and _is_recipe_lock_sql(sql):
            allow_delete.set()

    def after_execute(conn, _cursor, sql, _params, _context, _many) -> None:
        nonlocal delete_conn
        if not delete_locked.is_set() and sql.lstrip().upper().startswith("DELETE FROM RECIPES "):
            delete_conn = conn
            delete_locked.set()
            assert allow_delete.wait(timeout=10)

    def send(req_method: str, body: dict | None = None) -> Response:
        client = TestClient(api_client.app, raise_server_exceptions=False)
        try:
            return client.request(req_method, recipe_url, json=body, headers=unique_user.token)
        finally:
            client.close()

    sa.event.listen(engine, "before_cursor_execute", before_execute)
    sa.event.listen(engine, "after_cursor_execute", after_execute)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            try:
                delete_future = pool.submit(send, "DELETE")
                assert delete_locked.wait(timeout=10)
                update_future = pool.submit(send, method, payload)
                delete_response = delete_future.result(timeout=20)
                update_response = update_future.result(timeout=20)
            finally:
                allow_delete.set()
    finally:
        sa.event.remove(engine, "before_cursor_execute", before_execute)
        sa.event.remove(engine, "after_cursor_execute", after_execute)

    assert delete_response.status_code == 200, delete_response.text
    assert update_response.status_code == 404, update_response.text


def test_recipe_recursion_valid_linear_chain(api_client: TestClient, unique_user: TestUser):
    """Test that valid deep nesting without cycles is allowed (a -> b -> c)."""
    database = unique_user.repos

    food = database.ingredient_foods.create(
        IngredientFoodSave(
            name=random_string(10),
            group_id=unique_user.group_id,
        )
    )

    # Create recipe_c with just a food ingredient (base recipe)
    recipe_c: RecipeOut = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note="", food=food),
            ],
        )
    )

    # Create recipe_b that references recipe_c (c -> b)
    recipe_b = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note="", referenced_recipe=recipe_c),
            ],
        )
    )

    # Update recipe_a to reference recipe_b (b -> a, creating chain c -> b -> a)
    recipe_a: RecipeOut = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note="", food=food),
            ],
        )
    )

    recipe_url = api_routes.recipes_slug(recipe_a.slug)
    response = api_client.get(recipe_url, headers=unique_user.token)
    assert response.status_code == 200
    recipe_data = json.loads(response.text)

    recipe_data["recipeIngredient"].append(
        {
            "note": "",
            "referencedRecipe": {"id": str(recipe_b.id)},
        }
    )
    response = api_client.put(recipe_url, json=recipe_data, headers=unique_user.token)
    assert response.status_code == 200


def test_recipe_recursion_cycle_two_level(api_client: TestClient, unique_user: TestUser):
    """Test that two-level cycles (a -> b -> a) are detected and rejected."""
    database = unique_user.repos

    food = database.ingredient_foods.create(
        IngredientFoodSave(
            name=random_string(10),
            group_id=unique_user.group_id,
        )
    )

    # Create recipe_a
    recipe_a: RecipeOut = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note="", food=food),
            ],
        )
    )

    # Create recipe_b that references recipe_a (a -> b)
    recipe_b = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note="", referenced_recipe=recipe_a),
            ],
        )
    )

    # Try to update recipe_a to reference recipe_b, creating a cycle (b -> a)
    recipe_url = api_routes.recipes_slug(recipe_a.slug)
    response = api_client.get(recipe_url, headers=unique_user.token)
    assert response.status_code == 200
    recipe_data = json.loads(response.text)

    recipe_data["recipeIngredient"].append(
        {
            "note": "",
            "referencedRecipe": {"id": str(recipe_b.id)},
        }
    )
    response = api_client.put(recipe_url, json=recipe_data, headers=unique_user.token)
    assert response.status_code == 400
    assert "cannot reference itself" in response.text.lower()


def test_recipe_recursion_cycle_three_level(api_client: TestClient, unique_user: TestUser):
    """Test that three-level cycles (a -> b -> c -> a) are detected and rejected."""
    database = unique_user.repos

    food = database.ingredient_foods.create(
        IngredientFoodSave(
            name=random_string(10),
            group_id=unique_user.group_id,
        )
    )

    # Create recipe_a
    recipe_a: RecipeOut = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note="", food=food),
            ],
        )
    )

    # Create recipe_b that references recipe_a (a -> b)
    recipe_b = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note="", referenced_recipe=recipe_a),
            ],
        )
    )

    # Create recipe_c that references recipe_b (b -> c, creating chain a -> b -> c)
    recipe_c = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note="", referenced_recipe=recipe_b),
            ],
        )
    )

    # Try to update recipe_a to reference recipe_c, creating a cycle (c -> a)
    recipe_url = api_routes.recipes_slug(recipe_a.slug)
    response = api_client.get(recipe_url, headers=unique_user.token)
    assert response.status_code == 200
    recipe_data = json.loads(response.text)

    recipe_data["recipeIngredient"].append(
        {
            "note": "",
            "referencedRecipe": {"id": str(recipe_c.id)},
        }
    )
    response = api_client.put(recipe_url, json=recipe_data, headers=unique_user.token)
    assert response.status_code == 400
    assert "cannot reference itself" in response.text.lower()


def test_recipe_recursion_valid_branched_chain(api_client: TestClient, unique_user: TestUser):
    """Test that valid branched nesting without cycles is allowed (d -> b -> a, d -> c -> a)."""
    database = unique_user.repos

    food = database.ingredient_foods.create(
        IngredientFoodSave(
            name=random_string(10),
            group_id=unique_user.group_id,
        )
    )

    # Create recipe_a
    recipe_a: RecipeOut = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note="", food=food),
            ],
        )
    )

    # Create recipe_b
    recipe_b: RecipeOut = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note="", referenced_recipe=recipe_a),
            ],
        )
    )

    # Create recipe_c
    recipe_c: RecipeOut = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note="", referenced_recipe=recipe_a),
            ],
        )
    )

    # Create recipe_d to reference recipe_b and recipe_c
    recipe_d: RecipeOut = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note="", referenced_recipe=recipe_b),
                RecipeIngredient(note="", referenced_recipe=recipe_c),
            ],
        )
    )
    recipe_url = api_routes.recipes_slug(recipe_d.slug)
    response = api_client.get(recipe_url, headers=unique_user.token)
    assert response.status_code == 200
    recipe_data = json.loads(response.text)

    response = api_client.put(recipe_url, json=recipe_data, headers=unique_user.token)
    assert response.status_code == 200


def test_recipe_recursion_same_recipe_twice(api_client: TestClient, unique_user: TestUser):
    """Test that referencing the same recipe multiple times in one recipe is allowed.

    This tests the bug where using the same sub-recipe twice (e.g., a spice mix used
    in both marinade and vegetables) incorrectly triggered a cycle detection.
    """
    database = unique_user.repos

    food = database.ingredient_foods.create(
        IngredientFoodSave(
            name=random_string(10),
            group_id=unique_user.group_id,
        )
    )

    # Create a spice mix recipe
    sub_recipe = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note="", food=food),
            ],
        )
    )

    # Create a main recipe that uses the spice mix twice
    main_recipe = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note="For marinade", referenced_recipe=sub_recipe),
                RecipeIngredient(note="For vegetables", referenced_recipe=sub_recipe),
            ],
        )
    )

    # Verify we can fetch and update the recipe without errors
    recipe_url = api_routes.recipes_slug(main_recipe.slug)
    response = api_client.get(recipe_url, headers=unique_user.token)
    assert response.status_code == 200
    recipe_data = json.loads(response.text)

    # Verify both ingredients are present
    assert len(recipe_data["recipeIngredient"]) == 2
    assert recipe_data["recipeIngredient"][0]["note"] == "For marinade"
    assert recipe_data["recipeIngredient"][1]["note"] == "For vegetables"

    # Try to update the recipe - this should not fail with a recursion error
    response = api_client.put(recipe_url, json=recipe_data, headers=unique_user.token)
    assert response.status_code == 200


def test_recipe_reference_deleted(api_client: TestClient, unique_user: TestUser):
    """Test that when a referenced recipe is deleted, the parent recipe remains intact."""
    database = unique_user.repos

    food = database.ingredient_foods.create(
        IngredientFoodSave(
            name=random_string(10),
            group_id=unique_user.group_id,
        )
    )

    # Create recipe_b
    recipe_b: RecipeOut = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note="", food=food),
            ],
        )
    )

    # Create recipe_a that references recipe_b
    recipe_a = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note="ingredient 1", referenced_recipe=recipe_b),
                RecipeIngredient(note="ingredient 2", food=food),
            ],
        )
    )

    # Verify recipe_a has the reference to recipe_b
    recipe_a_url = api_routes.recipes_slug(recipe_a.slug)
    response = api_client.get(recipe_a_url, headers=unique_user.token)
    assert response.status_code == 200
    recipe_a_data = json.loads(response.text)
    assert len(recipe_a_data["recipeIngredient"]) == 2
    assert recipe_a_data["recipeIngredient"][0]["referencedRecipe"] is not None
    assert recipe_a_data["recipeIngredient"][0]["referencedRecipe"]["id"] == str(recipe_b.id)

    # Delete recipe_b
    recipe_b_url = api_routes.recipes_slug(recipe_b.slug)
    response = api_client.delete(recipe_b_url, headers=unique_user.token)
    assert response.status_code == 200

    # Verify recipe_b is deleted
    response = api_client.get(recipe_b_url, headers=unique_user.token)
    assert response.status_code == 404

    # Verify recipe_a still exists and can be retrieved
    response = api_client.get(recipe_a_url, headers=unique_user.token)
    assert response.status_code == 200
    recipe_a_data = json.loads(response.text)

    # The ingredient with the deleted reference should still exist but with no valid reference
    assert len(recipe_a_data["recipeIngredient"]) == 2
    assert recipe_a_data["recipeIngredient"][0]["note"] == "ingredient 1"
    assert recipe_a_data["recipeIngredient"][1]["note"] == "ingredient 2"
    # The referenced recipe should be None or not present since it was deleted
    assert recipe_a_data["recipeIngredient"][0]["referencedRecipe"] is None


def test_sub_recipe_resolves_within_same_group(api_client: TestClient, unique_user: TestUser, g2_user: TestUser):
    """
    Test that when two groups have recipes with the same slug, updating a recipe
    with a sub-recipe reference by slug correctly resolves to the current group's recipe.

    This prevents the MultipleResultsFound error when slugs are duplicated across groups.
    """
    # Create a recipe with the same slug in both groups
    shared_slug = random_string(10)

    # Create sub-recipe in group 1 (unique_user's group)
    sub_recipe_g1 = unique_user.repos.recipes.create(
        RecipeDraft(
            name=shared_slug,
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
        )
    )

    # Create sub-recipe in group 2 (g2_user's group) with the same name/slug
    sub_recipe_g2 = g2_user.repos.recipes.create(
        RecipeDraft(
            name=shared_slug,
            user_id=g2_user.user_id,
            group_id=g2_user.group_id,
        )
    )

    # Verify both recipes have the same slug but different IDs
    assert sub_recipe_g1.slug == sub_recipe_g2.slug
    assert sub_recipe_g1.id != sub_recipe_g2.id

    # Create a parent recipe in group 1
    parent_recipe = unique_user.repos.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
        )
    )

    # Get the parent recipe via API
    recipe_url = api_routes.recipes_slug(parent_recipe.slug)
    response = api_client.get(recipe_url, headers=unique_user.token)
    assert response.status_code == 200
    recipe_data = response.json()

    # Update the parent recipe to reference the sub-recipe BY SLUG (not ID)
    # This is the scenario that previously caused MultipleResultsFound
    recipe_data["recipeIngredient"] = [
        {
            "note": "Sub-recipe ingredient",
            "referencedRecipe": {"slug": shared_slug},
        }
    ]

    # This should succeed and resolve to group 1's sub-recipe
    response = api_client.put(recipe_url, json=recipe_data, headers=unique_user.token)
    assert response.status_code == 200

    # Verify the referenced recipe is the one from group 1, not group 2
    updated_recipe = response.json()
    assert len(updated_recipe["recipeIngredient"]) == 1
    referenced = updated_recipe["recipeIngredient"][0].get("referencedRecipe")
    assert referenced is not None
    assert referenced["id"] == str(sub_recipe_g1.id)


def test_sub_recipe_not_found_in_other_group(api_client: TestClient, unique_user: TestUser, g2_user: TestUser):
    """
    Test that referencing a sub-recipe that only exists in another group fails.
    """
    # Create a sub-recipe ONLY in group 2
    sub_recipe_slug = random_string(10)
    g2_user.repos.recipes.create(
        RecipeDraft(
            name=sub_recipe_slug,
            user_id=g2_user.user_id,
            group_id=g2_user.group_id,
        )
    )

    # Create a parent recipe in group 1
    parent_recipe = unique_user.repos.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
        )
    )

    # Get the parent recipe via API
    recipe_url = api_routes.recipes_slug(parent_recipe.slug)
    response = api_client.get(recipe_url, headers=unique_user.token)
    assert response.status_code == 200
    recipe_data = response.json()

    # Try to reference the sub-recipe from group 2 by slug
    recipe_data["recipeIngredient"] = [
        {
            "note": "Sub-recipe from other group",
            "referencedRecipe": {"slug": sub_recipe_slug},
        }
    ]

    # This should fail because the sub-recipe doesn't exist in group 1
    response = api_client.put(recipe_url, json=recipe_data, headers=unique_user.token)
    assert response.status_code == 404
    assert response.json()["detail"]["message"] == "No Entry Found"


def test_update_with_non_existent_ingredient_references(api_client: TestClient, unique_user: TestUser):
    """Test that the non-existent ingredient references are removed"""

    database = unique_user.repos

    # Create a food
    food = database.ingredient_foods.create(
        IngredientFoodSave(
            name=random_string(10),
            group_id=unique_user.group_id,
        )
    )

    # Create a recipe_a
    recipe_a: RecipeOut = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note="", food=food),
            ],
        )
    )

    recipe_url = api_routes.recipes_slug(recipe_a.slug)
    response = api_client.get(recipe_url, headers=unique_user.token)
    assert response.status_code == 200
    recipe_data = json.loads(response.text)

    """
        Updating the recipe with some references of non-exisitent ingredient(s),
        mimicking the behaviour observed from the screen
    """
    food_ingredient_ref_id = recipe_data["recipeIngredient"][0]["referenceId"]
    recipe_data["recipeInstructions"].append(
        {
            "title": "Step One",
            "text": "Mash the Peas to form a paste.",
            "ingredientReferences": [
                {"referenceId": food_ingredient_ref_id},
                {"referenceId": "5fb334fe-00b7-43d6-bb75-355977852543"},
            ],
        }
    )

    # Call the put API end point
    response = api_client.put(recipe_url, json=recipe_data, headers=unique_user.token)
    assert response.status_code == 200
    recipe_data = json.loads(response.text)

    """
        Assert the result to verify that the resulting recipe instruction has reference
        to only valid id i.e. food_ingredient_ref_id
    """
    step_one_ingr_refs = recipe_data["recipeInstructions"][0]["ingredientReferences"]
    assert len(step_one_ingr_refs) == 1
    assert step_one_ingr_refs[0]["referenceId"] == food_ingredient_ref_id


def test_duplicate(api_client: TestClient, unique_user: TestUser):
    recipe_data = recipe_test_data[0]

    # Initial get of the original recipe
    original_recipe_url = api_routes.recipes_slug(recipe_data.expected_slug)
    response = api_client.get(original_recipe_url, headers=unique_user.token)
    assert response.status_code == 200
    initial_recipe = json.loads(response.text)

    # Duplicate the recipe
    recipe_duplicate_url = api_routes.recipes_slug_duplicate(recipe_data.expected_slug)
    response = api_client.post(
        recipe_duplicate_url,
        headers=unique_user.token,
        json={
            "name": "Test Duplicate",
        },
    )
    assert response.status_code == 201

    duplicate_recipe = json.loads(response.text)
    assert duplicate_recipe["id"] != initial_recipe["id"]
    assert duplicate_recipe["slug"].startswith("test-duplicate")
    assert duplicate_recipe["name"].startswith("Test Duplicate")

    # Image should be copied (if it exists)
    assert (
        duplicate_recipe["image"] is None
        and initial_recipe["image"] is None
        or duplicate_recipe["image"] != initial_recipe["image"]
    )

    # Number of steps should be the same, but the text may have changed (link replacements)
    assert len(duplicate_recipe["recipeInstructions"]) == len(initial_recipe["recipeInstructions"])

    # Ingredients should have the same texts, but different ids
    assert duplicate_recipe["recipeIngredient"] != initial_recipe["recipeIngredient"]
    assert [i["note"] for i in duplicate_recipe["recipeIngredient"]] == [
        i["note"] for i in initial_recipe["recipeIngredient"]
    ]

    previous_categories = initial_recipe["recipeCategory"]
    assert duplicate_recipe["recipeCategory"] == previous_categories

    # Edit the duplicated recipe to make sure it doesn't affect the original
    dup_notes = duplicate_recipe["notes"] or []
    dup_notes.append({"title": "Test", "text": "Test"})
    duplicate_recipe["notes"] = dup_notes
    duplicate_recipe["recipeIngredient"][0]["note"] = "Different Ingredient"
    new_recipe_url = api_routes.recipes_slug(duplicate_recipe.get("slug"))
    response = api_client.put(new_recipe_url, json=duplicate_recipe, headers=unique_user.token)
    assert response.status_code == 200
    edited_recipe = json.loads(response.text)

    # reload original
    response = api_client.get(original_recipe_url, headers=unique_user.token)
    assert response.status_code == 200
    original_recipe = json.loads(response.text)

    def note_text(notes):
        return [{"title": n["title"], "text": n["text"]} for n in notes or []]

    assert note_text(edited_recipe["notes"]) == note_text(dup_notes)
    assert note_text(original_recipe.get("notes")) != note_text(edited_recipe.get("notes"))
    assert original_recipe.get("recipeCategory") == previous_categories

    # Make sure ingredient edits don't affect the original
    original_ingredients = original_recipe.get("recipeIngredient")
    edited_ingredients = edited_recipe.get("recipeIngredient")

    assert len(original_ingredients) == len(edited_ingredients)

    assert original_ingredients[0]["note"] != edited_ingredients[0]["note"]
    assert edited_ingredients[0]["note"] == "Different Ingredient"
    assert original_ingredients[0]["referenceId"] != edited_ingredients[1]["referenceId"]

    for i in range(1, len(original_ingredients)):
        assert original_ingredients[i]["referenceId"] != edited_ingredients[i]["referenceId"]

        def copy_info(ing):
            return {k: v for k, v in ing.items() if k != "referenceId"}

        assert copy_info(original_ingredients[i]) == copy_info(edited_ingredients[i])


# This needs to happen after test_duplicate,
# otherwise that one will run into problems with comparing the instruction/ingredient lists
def test_update_with_empty_relationship(
    api_client: TestClient,
    unique_user: TestUser,
):
    recipe_data = recipe_test_data[0]
    recipe_url = api_routes.recipes_slug(recipe_data.expected_slug)
    response = api_client.get(recipe_url, headers=unique_user.token)
    assert response.status_code == 200

    recipe = json.loads(response.text)

    recipe["recipeInstructions"] = []
    recipe["recipeIngredient"] = []

    response = api_client.put(recipe_url, json=utils.jsonify(recipe), headers=unique_user.token)

    assert response.status_code == 200
    assert json.loads(response.text).get("slug") == recipe_data.expected_slug

    response = api_client.get(recipe_url, headers=unique_user.token)
    assert response.status_code == 200
    recipe = json.loads(response.text)

    assert recipe["recipeInstructions"] == []
    assert recipe["recipeIngredient"] == []


def test_rename(api_client: TestClient, unique_user: TestUser):
    recipe_data = recipe_test_data[0]
    recipe_url = api_routes.recipes_slug(recipe_data.expected_slug)
    response = api_client.get(recipe_url, headers=unique_user.token)
    assert response.status_code == 200

    recipe = json.loads(response.text)
    new_name = recipe.get("name") + "-rename"
    new_slug = slugify(new_name)
    recipe["name"] = new_name

    response = api_client.put(recipe_url, json=recipe, headers=unique_user.token)

    assert response.status_code == 200
    assert json.loads(response.text).get("slug") == new_slug

    recipe_data.expected_slug = new_slug


def test_remove_notes(api_client: TestClient, unique_user: TestUser):
    # create recipe
    recipe_create_url = api_routes.recipes
    recipe_create_data = {"name": random_string()}
    response = api_client.post(recipe_create_url, headers=unique_user.token, json=recipe_create_data)
    assert response.status_code == 201
    recipe_slug: str = response.json()

    # get recipe and add a note
    recipe_url = api_routes.recipes_slug(recipe_slug)
    response = api_client.get(recipe_url, headers=unique_user.token)
    assert response.status_code == 200

    recipe = json.loads(response.text)
    recipe["notes"] = [RecipeNote(title=random_string(), text=random_string()).model_dump(mode="json")]
    response = api_client.put(recipe_url, json=recipe, headers=unique_user.token)
    assert response.status_code == 200

    # get recipe and remove the note
    response = api_client.get(recipe_url, headers=unique_user.token)
    assert response.status_code == 200

    recipe = json.loads(response.text)
    assert len(recipe.get("notes", [])) == 1
    recipe["notes"] = []
    response = api_client.put(recipe_url, json=recipe, headers=unique_user.token)
    assert response.status_code == 200

    # verify the note is removed
    response = api_client.get(recipe_url, headers=unique_user.token)
    assert response.status_code == 200

    recipe = json.loads(response.text)
    assert len(recipe.get("notes", [])) == 0


def test_delete(api_client: TestClient, unique_user: TestUser):
    recipe_data = recipe_test_data[0]
    response = api_client.delete(api_routes.recipes_slug(recipe_data.expected_slug), headers=unique_user.token)
    assert response.status_code == 200


def test_update_missing_name_returns_error_not_500(api_client: TestClient, unique_user: TestUser):
    """A PUT body without a name used to blank the name out and fail with a 500."""
    name = random_string()
    api_client.post(api_routes.recipes, json={"name": name}, headers=unique_user.token)

    response = api_client.put(
        api_routes.recipes_slug(name),
        json={"recipeIngredient": [{"quantity": 2.0, "note": random_string()}]},
        headers=unique_user.token,
    )
    assert response.status_code == 422

    # the recipe is left untouched
    get_response = api_client.get(api_routes.recipes_slug(name), headers=unique_user.token)
    assert get_response.status_code == 200
    assert get_response.json()["name"] == name


def test_patch_without_name_still_updates(api_client: TestClient, unique_user: TestUser):
    """PATCH is the partial-update verb, so a body without a name must keep working."""
    name = random_string()
    api_client.post(api_routes.recipes, json={"name": name}, headers=unique_user.token)

    note = random_string()
    response = api_client.patch(
        api_routes.recipes_slug(name),
        json={"recipeIngredient": [{"quantity": 2.0, "note": note}]},
        headers=unique_user.token,
    )
    assert response.status_code == 200

    recipe = api_client.get(api_routes.recipes_slug(name), headers=unique_user.token).json()
    assert recipe["name"] == name
    assert recipe["recipeIngredient"][0]["note"] == note


def test_recipe_crud_404(api_client: TestClient, unique_user: TestUser):
    response = api_client.put(api_routes.recipes_slug("test"), json={"test": "stest"}, headers=unique_user.token)
    assert response.status_code == 404

    response = api_client.get(api_routes.recipes_slug("test"), headers=unique_user.token)
    assert response.status_code == 404

    response = api_client.delete(api_routes.recipes_slug("test"), headers=unique_user.token)
    assert response.status_code == 404

    response = api_client.patch(api_routes.recipes_slug("test"), json={"test": "stest"}, headers=unique_user.token)
    assert response.status_code == 404


def test_patch_recipe_after_name_changes_without_slug_update(api_client: TestClient, unique_user: TestUser):
    original_name = "Nourish Bowls (Zuppa Copycat)"
    translated_name = "Bols nourrissants (copie de Zuppa)"

    response = api_client.post(api_routes.recipes, json={"name": original_name}, headers=unique_user.token)
    assert response.status_code == 201
    original_slug = response.json()

    session = unique_user.repos.session
    recipe = session.query(RecipeModel).filter(RecipeModel.slug == original_slug).one()
    recipe.name = translated_name
    session.commit()

    response = api_client.get(api_routes.recipes_slug(original_slug), headers=unique_user.token)
    assert response.status_code == 200

    recipe_payload = response.json()
    assert recipe_payload["name"] == translated_name
    assert recipe_payload["slug"] == original_slug

    response = api_client.patch(
        api_routes.recipes_slug(original_slug),
        json={"description": "Translated without changing the stored slug"},
        headers=unique_user.token,
    )
    assert response.status_code == 200

    patched_recipe = response.json()
    assert patched_recipe["slug"] == original_slug
    assert patched_recipe["description"] == "Translated without changing the stored slug"


def test_patch_recipe_instructions_without_ingredient_references(api_client: TestClient, unique_user: TestUser):
    response = api_client.post(
        api_routes.recipes,
        json={"name": "Patch instructions without refs"},
        headers=unique_user.token,
    )
    assert response.status_code == 201
    slug = response.json()

    response = api_client.patch(
        api_routes.recipes_slug(slug),
        json={"recipeInstructions": [{"text": "Step one."}, {"text": "Step two."}]},
        headers=unique_user.token,
    )
    assert response.status_code == 200

    response = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token)
    assert response.status_code == 200
    recipe = response.json()
    assert [step["text"] for step in recipe["recipeInstructions"]] == ["Step one.", "Step two."]
    assert all(step["ingredientReferences"] == [] for step in recipe["recipeInstructions"])


@pytest.mark.parametrize(
    ("organizer_field", "organizer_route"),
    [
        ("tags", "organizers_tags"),
        ("recipeCategory", "organizers_categories"),
        ("tools", "organizers_tools"),
    ],
)
def test_patch_reuses_existing_organizer_sent_as_string(
    api_client: TestClient, unique_user: TestUser, organizer_field: str, organizer_route: str
):
    """Regression for #8589: PATCH with a non-empty string organizer list must not 400.

    After the organizer already exists, a later PATCH that sends it again as a plain string (or as
    `{name, slug}` without an id) used to try another insert, hit the slug uniqueness constraint,
    and return HTTP 400 "Recipe already exists".
    """
    first = random_string()
    second = random_string()
    first_slug = api_client.post(api_routes.recipes, json={"name": first}, headers=unique_user.token).json()
    second_slug = api_client.post(api_routes.recipes, json={"name": second}, headers=unique_user.token).json()

    response = api_client.patch(
        api_routes.recipes_slug(first_slug), json={organizer_field: ["Vegetarian"]}, headers=unique_user.token
    )
    assert response.status_code == 200
    assert [item["name"] for item in response.json()[organizer_field]] == ["Vegetarian"]

    response = api_client.patch(
        api_routes.recipes_slug(first_slug), json={organizer_field: ["Vegetarian"]}, headers=unique_user.token
    )
    assert response.status_code == 200
    assert [item["name"] for item in response.json()[organizer_field]] == ["Vegetarian"]

    response = api_client.patch(
        api_routes.recipes_slug(second_slug),
        json={organizer_field: [{"name": "Vegetarian", "slug": "vegetarian"}]},
        headers=unique_user.token,
    )
    assert response.status_code == 200
    assert [item["name"] for item in response.json()[organizer_field]] == ["Vegetarian"]

    organizers = api_client.get(getattr(api_routes, organizer_route), headers=unique_user.token).json()["items"]
    matching = [item for item in organizers if item["slug"] == "vegetarian"]
    assert len(matching) == 1, matching


@pytest.mark.parametrize(
    ("organizer_field", "organizer_route"),
    [
        ("tags", "organizers_tags"),
        ("recipeCategory", "organizers_categories"),
        ("tools", "organizers_tools"),
    ],
)
def test_patch_reuses_organizer_with_colliding_slug(
    api_client: TestClient, unique_user: TestUser, organizer_field: str, organizer_route: str
):
    """An organizer name that slugifies onto an existing one must resolve, not fail.

    Organizers are unique per group by slug, not by name, so "Veggie!" and "Veggie" name the same
    row. Resolving by name alone missed the existing row and the insert then violated the slug
    constraint, which surfaced as a misleading "Recipe already exists".
    """
    first = random_string()
    second = random_string()
    first_slug = api_client.post(api_routes.recipes, json={"name": first}, headers=unique_user.token).json()
    second_slug = api_client.post(api_routes.recipes, json={"name": second}, headers=unique_user.token).json()

    response = api_client.patch(
        api_routes.recipes_slug(first_slug), json={organizer_field: ["Quick Serve"]}, headers=unique_user.token
    )
    assert response.status_code == 200
    assert [item["name"] for item in response.json()[organizer_field]] == ["Quick Serve"]

    response = api_client.patch(
        api_routes.recipes_slug(second_slug), json={organizer_field: ["Quick Serve!"]}, headers=unique_user.token
    )
    assert response.status_code == 200
    # resolves to the existing organizer, keeping its canonical name
    assert [item["name"] for item in response.json()[organizer_field]] == ["Quick Serve"]

    organizers = api_client.get(getattr(api_routes, organizer_route), headers=unique_user.token).json()["items"]
    matching = [item for item in organizers if item["slug"] == "quick-serve"]
    assert len(matching) == 1, matching


def test_patch_organizer_new_name_still_created(api_client: TestClient, unique_user: TestUser):
    """The slug lookup must not stop genuinely new organizers from being created."""
    name = random_string()
    slug = api_client.post(api_routes.recipes, json={"name": name}, headers=unique_user.token).json()

    response = api_client.patch(
        api_routes.recipes_slug(slug), json={"tags": ["Weeknight Batch Cooking"]}, headers=unique_user.token
    )

    assert response.status_code == 200
    assert [tag["name"] for tag in response.json()["tags"]] == ["Weeknight Batch Cooking"]


@pytest.mark.skipif(
    os.environ.get("DB_ENGINE") == "postgres", reason="Postgres lower() folds Greek, so both names resolve to one row"
)
@pytest.mark.parametrize(
    ("organizer_field", "organizer_route"),
    [
        ("tags", "organizers_tags"),
        ("recipeCategory", "organizers_categories"),
        ("tools", "organizers_tools"),
    ],
)
def test_patch_organizer_name_and_slug_match_different_rows(
    api_client: TestClient, unique_user: TestUser, organizer_field: str, organizer_route: str
):
    """A name match and a slug match on different rows must not raise.

    On SQLite `lower()` folds ASCII only, so it leaves "Ξηροί καρποί" alone while Python's
    `str.lower()` yields "ξηροί καρποί". Patching "Ξηροί καρποί" therefore name-matches the
    "ξηροί καρποί" row and slug-matches its own "kseroi-karpoi" row, so a single combined
    predicate matches two rows and `scalar_one_or_none()` raises `MultipleResultsFound`, turning
    the request into a 500. Name wins, which is what the docstring promises.

    Postgres' `lower()` folds Greek as well, so there the second PATCH already resolves to the
    first row and the two rows this test needs never exist; the collision is SQLite-only.
    """
    first = random_string()
    second = random_string()
    first_slug = api_client.post(api_routes.recipes, json={"name": first}, headers=unique_user.token).json()
    second_slug = api_client.post(api_routes.recipes, json={"name": second}, headers=unique_user.token).json()

    assert (
        api_client.patch(
            api_routes.recipes_slug(first_slug), json={organizer_field: ["Ξηροί καρποί"]}, headers=unique_user.token
        ).status_code
        == 200
    )
    assert (
        api_client.patch(
            api_routes.recipes_slug(second_slug), json={organizer_field: ["ξηροί καρποί"]}, headers=unique_user.token
        ).status_code
        == 200
    )

    response = api_client.patch(
        api_routes.recipes_slug(first_slug), json={organizer_field: ["Ξηροί καρποί"]}, headers=unique_user.token
    )

    # the name match wins over the slug match, as it does for the pre-existing nightly behaviour
    assert response.status_code == 200
    assert [item["name"] for item in response.json()[organizer_field]] == ["ξηροί καρποί"]

    organizers = api_client.get(getattr(api_routes, organizer_route), headers=unique_user.token).json()["items"]
    matching = [item for item in organizers if "καρποί" in item["name"]]
    assert len(matching) == 2, matching


@pytest.mark.parametrize(
    ("organizer_field", "organizer_route"),
    [
        ("tags", "organizers_tags"),
        ("recipeCategory", "organizers_categories"),
        ("tools", "organizers_tools"),
    ],
)
def test_patch_does_not_resolve_organizer_on_empty_slug(
    api_client: TestClient, unique_user: TestUser, organizer_field: str, organizer_route: str
):
    """An organizer name that slugifies to nothing must not match another empty-slug organizer.

    Every emoji- or punctuation-only name produces the empty slug, so matching on it would let any
    such name resolve to any other -- tagging a recipe with "🔥" would reuse an existing "🍕". The
    insert is left to fail the constraint instead, which is the 400 this returned before.
    """
    first = random_string()
    second = random_string()
    first_slug = api_client.post(api_routes.recipes, json={"name": first}, headers=unique_user.token).json()
    second_slug = api_client.post(api_routes.recipes, json={"name": second}, headers=unique_user.token).json()

    assert (
        api_client.patch(
            api_routes.recipes_slug(first_slug), json={organizer_field: ["🍕"]}, headers=unique_user.token
        ).status_code
        == 200
    )

    # "🔥" also slugifies to "", so it must not silently resolve to the "🍕" above
    response = api_client.patch(
        api_routes.recipes_slug(second_slug), json={organizer_field: ["🔥"]}, headers=unique_user.token
    )
    assert response.status_code == 400

    organizers = api_client.get(getattr(api_routes, organizer_route), headers=unique_user.token).json()["items"]
    assert [item["name"] for item in organizers if item["slug"] == ""] == ["🍕"]


def test_patch_organizer_slug_match_is_scoped_to_group(
    api_client: TestClient, unique_user: TestUser, g2_user: TestUser
):
    """A same-slug organizer in another group must not be reused."""
    first_slug = api_client.post(api_routes.recipes, json={"name": random_string()}, headers=unique_user.token).json()
    second_slug = api_client.post(api_routes.recipes, json={"name": random_string()}, headers=g2_user.token).json()

    assert (
        api_client.patch(
            api_routes.recipes_slug(first_slug), json={"tags": ["Group Scoped"]}, headers=unique_user.token
        ).status_code
        == 200
    )
    assert (
        api_client.patch(
            api_routes.recipes_slug(second_slug), json={"tags": ["Group Scoped"]}, headers=g2_user.token
        ).status_code
        == 200
    )

    first_group = api_client.get(api_routes.organizers_tags, headers=unique_user.token).json()["items"]
    second_group = api_client.get(api_routes.organizers_tags, headers=g2_user.token).json()["items"]

    first_tag = next(item for item in first_group if item["name"] == "Group Scoped")
    second_tag = next(item for item in second_group if item["name"] == "Group Scoped")
    assert first_tag["id"] != second_tag["id"]


def test_put_recipe_name_change_updates_slug(api_client: TestClient, unique_user: TestUser):
    original_name = "Original Recipe Name"
    renamed_name = "Renamed Recipe Name"

    response = api_client.post(api_routes.recipes, json={"name": original_name}, headers=unique_user.token)
    assert response.status_code == 201
    original_slug = response.json()

    response = api_client.get(api_routes.recipes_slug(original_slug), headers=unique_user.token)
    assert response.status_code == 200

    recipe_payload = response.json()
    recipe_payload["name"] = renamed_name

    response = api_client.put(api_routes.recipes_slug(original_slug), json=recipe_payload, headers=unique_user.token)
    assert response.status_code == 200

    renamed_recipe = response.json()
    assert renamed_recipe["slug"] == slugify(renamed_name)
    assert renamed_recipe["name"] == renamed_name


def test_create_recipe_same_name(api_client: TestClient, unique_user: TestUser):
    slug = random_string(10)

    response = api_client.post(api_routes.recipes, json={"name": slug}, headers=unique_user.token)
    assert response.status_code == 201
    assert json.loads(response.text) == slug

    response = api_client.post(api_routes.recipes, json={"name": slug}, headers=unique_user.token)
    assert response.status_code == 201
    assert json.loads(response.text) == f"{slug}-1"


def test_create_recipe_more_than_ten_times(api_client: TestClient, unique_user: TestUser) -> None:
    slug = random_string(10)

    for i in range(12):
        response = api_client.post(api_routes.recipes, json={"name": slug}, headers=unique_user.token)
        assert response.status_code == 201
        assert response.json() == (slug if i == 0 else f"{slug}-{i}")

    response = api_client.get(api_routes.recipes_slug(f"{slug}-11"), headers=unique_user.token)
    assert response.status_code == 200
    assert response.json()["name"] == f"{slug} (11)"


def test_create_recipe_duplicate_names_across_households(
    api_client: TestClient, unique_user: TestUser, h2_user: TestUser, g2_user: TestUser
) -> None:
    name = random_string(10)
    for i in range(11):
        response = api_client.post(api_routes.recipes, json={"name": name}, headers=h2_user.token)
        assert response.status_code == 201
        assert response.json() == (name if i == 0 else f"{name}-{i}")

    response = api_client.post(api_routes.recipes, json={"name": name}, headers=unique_user.token)
    assert response.status_code == 201
    assert response.json() == f"{name}-11"

    # A different group can reuse both the original slug and its numbered variants.
    for expected_slug in (name, f"{name}-1"):
        response = api_client.post(api_routes.recipes, json={"name": name}, headers=g2_user.token)
        assert response.status_code == 201
        assert response.json() == expected_slug


def test_create_recipe_reuses_available_name_suffix(api_client: TestClient, unique_user: TestUser) -> None:
    name = random_string(10)
    for recipe_name in (name, f"{name} (1)", f"{name} (3)"):
        response = api_client.post(api_routes.recipes, json={"name": recipe_name}, headers=unique_user.token)
        assert response.status_code == 201

    response = api_client.post(api_routes.recipes, json={"name": name}, headers=unique_user.token)
    assert response.status_code == 201
    assert response.json() == f"{name}-2"


def test_create_recipe_duplicate_long_name(api_client: TestClient, unique_user: TestUser) -> None:
    name = random_string(250)
    for expected_slug in (name, f"{name[:248]}-1", f"{name[:248]}-2"):
        response = api_client.post(api_routes.recipes, json={"name": name}, headers=unique_user.token)
        assert response.status_code == 201
        assert response.json() == expected_slug


def test_delete_recipe_same_name(api_client: TestClient, unique_user: utils.TestUser, g2_user: utils.TestUser):
    slug = random_string(10)

    # Create recipe for both users
    for user in (unique_user, g2_user):
        response = api_client.post(api_routes.recipes, json={"name": slug}, headers=user.token)
        assert response.status_code == 201
        assert json.loads(response.text) == slug

    # Delete recipe for user 1
    response = api_client.delete(api_routes.recipes_slug(slug), headers=unique_user.token)
    assert response.status_code == 200

    # Ensure recipe for user 2 still exists
    response = api_client.get(api_routes.recipes_slug(slug), headers=g2_user.token)
    assert response.status_code == 200

    # Make sure recipe for user 1 doesn't exist
    response = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token)
    response = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token)
    assert response.status_code == 404


def test_get_recipe_by_slug_or_id(api_client: TestClient, unique_user: utils.TestUser):
    slugs = [random_string(10) for _ in range(3)]

    # Create recipes
    for slug in slugs:
        response = api_client.post(api_routes.recipes, json={"name": slug}, headers=unique_user.token)
        assert response.status_code == 201
        assert json.loads(response.text) == slug

    # Get recipes by slug
    recipe_ids = []
    for slug in slugs:
        response = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token)
        assert response.status_code == 200
        recipe_data = response.json()
        assert recipe_data["slug"] == slug
        recipe_ids.append(recipe_data["id"])

    # Get recipes by id
    for recipe_id, slug in zip(recipe_ids, slugs, strict=True):
        response = api_client.get(api_routes.recipes_slug(recipe_id), headers=unique_user.token)
        assert response.status_code == 200
        recipe_data = response.json()
        assert recipe_data["slug"] == slug
        assert recipe_data["id"] == recipe_id


def test_get_recipe_ingredient_missing_reference_id(api_client: TestClient, unique_user: utils.TestUser):
    slug = random_string()
    response = api_client.post(api_routes.recipes, json={"name": slug}, headers=unique_user.token)
    assert response.status_code == 201
    recipe_data = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token).json()
    recipe_data["recipeIngredient"] = [{"note": random_string()}]
    response = api_client.put(api_routes.recipes_slug(slug), json=recipe_data, headers=unique_user.token)
    assert response.status_code == 200

    # Manually edit the database to remove the reference id from the ingredient
    session = unique_user.repos.session
    recipe = session.query(RecipeModel).filter(RecipeModel.slug == slug).first()
    recipe.recipe_ingredient[0].reference_id = None
    session.commit()

    # Make sure we can fetch the recipe and generate a new reference id
    response = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token)
    assert response.status_code == 200
    recipe_data = response.json()
    assert len(recipe_data["recipeIngredient"]) == 1
    assert recipe_data["recipeIngredient"][0].get("referenceId")


@pytest.mark.parametrize("organizer_type", ["tags", "categories", "tools"])
def test_get_recipes_organizer_filter(api_client: TestClient, unique_user: utils.TestUser, organizer_type: str):
    database = unique_user.repos

    # create recipes with different organizers
    tags = database.tags.create_many([TagSave(name=random_string(), group_id=unique_user.group_id) for _ in range(3)])
    categories = database.categories.create_many(
        [CategorySave(name=random_string(), group_id=unique_user.group_id) for _ in range(3)]
    )
    tools = database.tools.create_many(
        [ToolSave(name=random_string(), group_id=unique_user.group_id) for _ in range(3)]
    )

    new_recipes_data: list[dict] = []
    for i in range(40):
        name = random_string()
        new_recipes_data.append(
            RecipeDraft(
                id=uuid4(),
                user_id=unique_user.user_id,
                group_id=unique_user.group_id,
                name=name,
                slug=name,
                tags=[random.choice(tags)] if i % 2 else [],
                recipe_category=[random.choice(categories)] if i % 2 else [],
                tools=[random.choice(tools)] if i % 2 else [],
            )
        )

    recipes = database.recipes.create_many(new_recipes_data)  # type: ignore

    # get recipes by organizer
    if organizer_type == "tags":
        organizer = random.choice(tags)
        expected_recipe_ids = {
            str(recipe.id) for recipe in recipes if organizer.id in [tag.id for tag in recipe.tags or []]
        }
    elif organizer_type == "categories":
        organizer = random.choice(categories)
        expected_recipe_ids = {
            str(recipe.id)
            for recipe in recipes
            if organizer.id in [category.id for category in recipe.recipe_category or []]
        }
    elif organizer_type == "tools":
        organizer = random.choice(tools)
        expected_recipe_ids = {
            str(recipe.id) for recipe in recipes if organizer.id in [tool.id for tool in recipe.tools or []]
        }
    else:
        raise ValueError(f"Unknown organizer type: {organizer_type}")

    query_params = {organizer_type: str(organizer.id)}
    response = api_client.get(api_routes.recipes, params=query_params, headers=unique_user.token)
    assert response.status_code == 200

    response_json = response.json()
    assert len(response_json["items"]) == len(expected_recipe_ids)
    fetched_recipes_ids = [recipe["id"] for recipe in response_json["items"]]
    assert set(fetched_recipes_ids) == expected_recipe_ids


def test_get_random_order(api_client: TestClient, unique_user: utils.TestUser):
    # Create more recipes for stable random ordering
    slugs = [random_string(10) for _ in range(7)]
    for slug in slugs:
        response = api_client.post(api_routes.recipes, json={"name": slug}, headers=unique_user.token)
        assert response.status_code == 201
        assert json.loads(response.text) == slug

    goodparams: dict[str, int | str] = {"page": 1, "perPage": -1, "orderBy": "random", "paginationSeed": "abcdefg"}
    response = api_client.get(api_routes.recipes, params=goodparams, headers=unique_user.token)
    assert response.status_code == 200

    seed1_params: dict[str, int | str] = {"page": 1, "perPage": -1, "orderBy": "random", "paginationSeed": "abcdefg"}
    seed2_params: dict[str, int | str] = {"page": 1, "perPage": -1, "orderBy": "random", "paginationSeed": "gfedcba"}
    data1 = api_client.get(api_routes.recipes, params=seed1_params, headers=unique_user.token).json()
    data2 = api_client.get(api_routes.recipes, params=seed2_params, headers=unique_user.token).json()
    data1_new = api_client.get(api_routes.recipes, params=seed1_params, headers=unique_user.token).json()
    assert data1["items"][0]["slug"] != data2["items"][0]["slug"]  # new seed -> new order
    assert data1["items"][0]["slug"] == data1_new["items"][0]["slug"]  # same seed -> same order

    badparams: dict[str, int | str] = {"page": 1, "perPage": -1, "orderBy": "random"}
    response = api_client.get(api_routes.recipes, params=badparams, headers=unique_user.token)
    assert response.status_code == 422


def test_get_cookbook_recipes(api_client: TestClient, unique_user: utils.TestUser):
    tag = unique_user.repos.tags.create(TagSave(name=random_string(), group_id=unique_user.group_id))
    cookbook_recipes = unique_user.repos.recipes.create_many(
        [
            RecipeDraft(
                user_id=unique_user.user_id,
                group_id=unique_user.group_id,
                name=random_string(),
                tags=[tag],
            )
            for _ in range(3)
        ]
    )
    other_recipes = unique_user.repos.recipes.create_many(
        [
            RecipeDraft(
                user_id=unique_user.user_id,
                group_id=unique_user.group_id,
                name=random_string(),
            )
            for _ in range(3)
        ]
    )

    cookbook = unique_user.repos.cookbooks.create(
        CookBookSave(
            name=random_string(),
            group_id=unique_user.group_id,
            household_id=unique_user.household_id,
            query_filter_string=f'tags.id IN ["{tag.id}"]',
        )
    )

    response = api_client.get(api_routes.recipes, params={"cookbook": cookbook.slug}, headers=unique_user.token)
    assert response.status_code == 200
    recipes = [RecipeDraft.model_validate(data) for data in response.json()["items"]]

    fetched_recipe_ids = {recipe.id for recipe in recipes}
    for recipe in cookbook_recipes:
        assert recipe.id in fetched_recipe_ids
    for recipe in other_recipes:
        assert recipe.id not in fetched_recipe_ids


def test_get_cookbook_recipes_by_food_label(api_client: TestClient, unique_user: utils.TestUser):
    label = unique_user.repos.group_multi_purpose_labels.create(
        MultiPurposeLabelSave(name=random_string(), group_id=unique_user.group_id)
    )
    food = unique_user.repos.ingredient_foods.create(
        IngredientFoodSave(name=random_string(), group_id=unique_user.group_id, label_id=label.id)
    )
    cookbook_recipes = unique_user.repos.recipes.create_many(
        [
            RecipeDraft(
                user_id=unique_user.user_id,
                group_id=unique_user.group_id,
                name=random_string(),
                recipe_ingredient=[RecipeIngredient(food=food)],
            )
            for _ in range(3)
        ]
    )
    other_recipes = unique_user.repos.recipes.create_many(
        [
            RecipeDraft(
                user_id=unique_user.user_id,
                group_id=unique_user.group_id,
                name=random_string(),
            )
            for _ in range(3)
        ]
    )

    cookbook = unique_user.repos.cookbooks.create(
        CookBookSave(
            name=random_string(),
            group_id=unique_user.group_id,
            household_id=unique_user.household_id,
            query_filter_string=f'recipe_ingredient.food.label_id IN ["{label.id}"]',
        )
    )

    response = api_client.get(api_routes.recipes, params={"cookbook": cookbook.slug}, headers=unique_user.token)
    assert response.status_code == 200
    recipes = [RecipeDraft.model_validate(data) for data in response.json()["items"]]

    fetched_recipe_ids = {recipe.id for recipe in recipes}
    for recipe in cookbook_recipes:
        assert recipe.id in fetched_recipe_ids
    for recipe in other_recipes:
        assert recipe.id not in fetched_recipe_ids


def test_get_cookbook_recipes_not_made_recently(api_client: TestClient, unique_user: TestUser, h2_user: TestUser):
    """
    A "not made recently" cookbook filters on last_made with a relative date.

    last_made is the date of the user's own household, so a recipe another household
    cooked recently still counts as not made recently here. A recipe that was never
    made counts as made long ago.
    """

    def create_recipe() -> RecipeOut:
        response = api_client.post(api_routes.recipes, json={"name": random_string()}, headers=unique_user.token)
        assert response.status_code == 201
        recipe = unique_user.repos.recipes.get_one(response.json())
        assert recipe
        return recipe

    def mark_made(recipe: RecipeOut, when: datetime, token: dict) -> None:
        response = api_client.patch(
            api_routes.recipes_slug_last_made(recipe.slug),
            json={"timestamp": when.isoformat()},
            headers=token,
        )
        assert response.status_code == 200

    now = datetime.now(tz=UTC)
    made_recently = create_recipe()
    made_long_ago = create_recipe()
    never_made = create_recipe()
    made_recently_by_other_household = create_recipe()

    mark_made(made_recently, now - timedelta(days=3), unique_user.token)
    mark_made(made_long_ago, now - timedelta(days=90), unique_user.token)
    mark_made(made_recently_by_other_household, now - timedelta(days=3), h2_user.token)

    cookbook = unique_user.repos.cookbooks.create(
        CookBookSave(
            name=random_string(),
            group_id=unique_user.group_id,
            household_id=unique_user.household_id,
            query_filter_string='last_made <= "$NOW-30d"',
        )
    )

    response = api_client.get(api_routes.recipes, params={"cookbook": cookbook.slug}, headers=unique_user.token)
    assert response.status_code == 200
    fetched_recipe_ids = {item["id"] for item in response.json()["items"]}

    assert str(made_long_ago.id) in fetched_recipe_ids
    assert str(never_made.id) in fetched_recipe_ids
    assert str(made_recently_by_other_household.id) in fetched_recipe_ids
    assert str(made_recently.id) not in fetched_recipe_ids


def test_create_recipe_with_extremely_long_slug(api_client: TestClient, unique_user: TestUser):
    """Test creating a recipe with an extremely long name that would generate a very long slug.
    This reproduces the issue where long slugs cause 500 internal server errors.
    """
    # Create a recipe name that's extremely long like the one in the GitHub issue
    long_recipe_name = "giallozafferano-on-instagram-il-piatto-vincente-di-simone-barlaam-medaglia-d-oro-e-d-argento-a-parigi-2024-paccheri-tricolore-se-ve-li-siete-persi-dovete-assolutamente-rimediare-lulugargari-ingredienti-paccheri-320-gr-spinacini-500-gr-nocciole-50-gr-ricotta-350-gr-olio-evo-q-b-limone-non-trattato-con-buccia-edibile-q-b-menta-q-b-peperoncino-fresco-q-b-10-pomodorini-ciliegino-preparazione-saltiamo-gli-spinaci-in-padella-lasciamo-raffreddare-e-frulliamo-insieme-a-ricotta-olio-sale-pepe-e-peperoncino-fresco-cuociamo-la-pasta-al-dente-e-mantechiamo-fuori-dal-fuoco-con-la-crema-tostiamo-a-parte-noci-o-nocciole-e-frulliamo-con-scorza-di-limone-impiattiamo-i-paccheri-con-qualche-spinacino-fresco-ciuffetti-di-ricotta-pomodorini-tagliati-in-4-e-la-polvere-di-nocciole-e-limone-buon-appetito-dmtc-pr-finp-nuotoparalimpico-giallozafferano-ricette-olimpiadi-paralimpiadi-atleti-simonebarlaam-cucina-paccheri-pasta-spinaci"  # noqa: E501

    # Create the recipe
    response = api_client.post(api_routes.recipes, json={"name": long_recipe_name}, headers=unique_user.token)
    assert response.status_code == 201
    created_slug = json.loads(response.text)

    assert created_slug is not None
    assert len(created_slug) > 0

    new_name = "Pasta"
    response = api_client.patch(
        api_routes.recipes_slug(created_slug), json={"name": new_name}, headers=unique_user.token
    )

    assert response.status_code == 200

    updated_recipe = json.loads(response.text)
    assert updated_recipe["name"] == new_name
    assert updated_recipe["slug"] == slugify(new_name)


def test_create_recipe_slug_not_empty(api_client: TestClient, unique_user: TestUser):
    recipe_name = "---"  # will result in an empty slug

    response = api_client.post(api_routes.recipes, json={"name": recipe_name}, headers=unique_user.token)
    assert response.status_code == 400


def test_create_recipe_slug_length_validation(api_client: TestClient, unique_user: TestUser):
    """Test that recipe slugs are properly truncated to a reasonable length."""
    very_long_name = "A" * 500  # 500 character name

    response = api_client.post(api_routes.recipes, json={"name": very_long_name}, headers=unique_user.token)
    assert response.status_code == 201

    created_slug = json.loads(response.text)

    # The slug should be truncated to a reasonable length
    # Using 250 characters as a reasonable limit, leaving room for collision suffixes
    assert len(created_slug) <= 250

    assert created_slug is not None
    assert len(created_slug) > 0

    response = api_client.get(api_routes.recipes_slug(created_slug), headers=unique_user.token)
    assert response.status_code == 200


@pytest.mark.parametrize("include_organizers", [False, True])
def test_create_json_ld_persists_tools(
    api_client: TestClient, unique_user: TestUser, monkeypatch: MonkeyPatch, include_organizers: bool
):
    monkeypatch.setattr(RecipeDataService, "scrape_image", lambda *_: "TEST_IMAGE")
    data = {
        "@context": "https://schema.org",
        "@type": "Recipe",
        "name": "Equipment import regression",
        "recipeIngredient": ["1 apple"],
        "recipeInstructions": ["Slice the apple."],
        "tool": ["Equipment 1"],
    }
    response = api_client.post(
        api_routes.recipes_create_html_or_json,
        json={"data": json.dumps(data), "include_tags": include_organizers, "include_categories": include_organizers},
        headers=unique_user.token,
    )
    assert response.status_code == 201
    recipe = api_client.get(api_routes.recipes_slug(response.json()), headers=unique_user.token)
    assert recipe.status_code == 200
    assert [tool["name"] for tool in recipe.json()["tools"]] == ["Equipment 1"]
