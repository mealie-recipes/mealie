import json
from io import BytesIO
from typing import Any
from zipfile import ZipFile

from fastapi.testclient import TestClient

from mealie.schema.group.group_migration import SupportedMigrations
from mealie.schema.recipe.recipe import RecipeOut
from tests.utils import api_routes
from tests.utils.assertion_helpers import assert_deserialize
from tests.utils.factories import random_string
from tests.utils.fixture_schemas import TestUser

OUNCE = {"name": "ounce", "plural_name": "ounces"}


def _ingredient(food: str | None, amount: float = 0, unit: dict | None = None, **extra) -> dict[str, Any]:
    return {
        "food": {"name": food, "plural_name": None} if food else None,
        "unit": unit,
        "amount": amount,
        "note": "",
        "is_header": False,
        "no_amount": False,
    } | extra


def _step(instruction: str, *ingredients: dict, name: str = "", time: int = 0) -> dict[str, Any]:
    return {"name": name, "instruction": instruction, "ingredients": list(ingredients), "time": time}


def _migrate(api_client: TestClient, user: TestUser, *steps: dict, **attrs) -> RecipeOut:
    name = random_string()
    recipe = {"name": name, "description": "", "keywords": [], "steps": steps, "servings": 1, "servings_text": ""}

    recipe_zip, archive = BytesIO(), BytesIO()
    with ZipFile(recipe_zip, "w") as zf:
        zf.writestr("recipe.json", json.dumps(recipe | attrs))
    with ZipFile(archive, "w") as zf:
        zf.writestr("1.zip", recipe_zip.getvalue())

    response = api_client.post(
        api_routes.groups_migrations,
        data={"migration_type": SupportedMigrations.tandoor.value},
        files={"archive": archive.getvalue()},
        headers=user.token,
    )
    assert response.status_code == 200

    response = api_client.get(api_routes.groups_reports_item_id(response.json()["id"]), headers=user.token)
    assert [entry["success"] for entry in response.json()["entries"]] == [True]

    response = api_client.get(api_routes.recipes_slug(name.lower()), headers=user.token)
    return RecipeOut.model_validate(assert_deserialize(response))


def test_tandoor_keeps_structured_ingredients(api_client: TestClient, unique_user: TestUser) -> None:
    butter, salt = random_string(), random_string()
    recipe = _migrate(
        api_client,
        unique_user,
        _step("Melt", _ingredient(butter, 12, OUNCE, note="cubed"), _ingredient(salt, no_amount=True)),
        _step("Melt more", _ingredient(butter, 2.5, OUNCE)),
    )

    first, second, third = recipe.recipe_ingredient
    assert first.food and first.unit and third.food and third.unit
    assert (first.quantity, first.unit.name, first.food.name, first.note) == (12, "ounce", butter, "cubed")
    assert second.food
    assert (second.quantity, second.unit, second.food.name) == (None, None, salt)
    assert third.quantity == 2.5
    assert (third.food.id, third.unit.id) == (first.food.id, first.unit.id)


def test_tandoor_reuses_existing_foods_and_units(api_client: TestClient, unique_user: TestUser) -> None:
    food_name, unit_name = random_string(), random_string()
    food = api_client.post(api_routes.foods, json={"name": food_name}, headers=unique_user.token).json()
    unit = api_client.post(api_routes.units, json={"name": unit_name}, headers=unique_user.token).json()

    recipe = _migrate(
        api_client, unique_user, _step("Melt", _ingredient(food_name.upper(), 1, {"name": unit_name.upper()}))
    )

    ingredient = recipe.recipe_ingredient[0]
    assert ingredient.food and ingredient.unit
    assert (str(ingredient.food.id), str(ingredient.unit.id)) == (food["id"], unit["id"])


def test_tandoor_keeps_step_details(api_client: TestClient, unique_user: TestUser) -> None:
    recipe = _migrate(
        api_client,
        unique_user,
        _step("Stir until golden.", _ingredient("butter", 1), name="Brown the butter", time=5),
        _step("Leave it alone.", name="Rest"),
        _step("", name="Serve"),
    )

    first, second, third = recipe.recipe_instructions
    assert (first.summary, first.text, first.duration_seconds) == ("Brown the butter", "Stir until golden.", 300)
    assert [ref.reference_id for ref in first.ingredient_references] == [recipe.recipe_ingredient[0].reference_id]
    assert (second.summary, second.duration_seconds, second.ingredient_references) == ("Rest", None, [])
    assert third.text == "Serve"


def test_tandoor_renders_template_values(api_client: TestClient, unique_user: TestUser) -> None:
    recipe = _migrate(
        api_client,
        unique_user,
        _step(
            "Melt **{{ ingredients[1].amount }} {{ ingredients[1].unit }}** butter in {{scale(2)}} pans."
            " Add {{ ingredients[2] }} and {{ ingredients[9].amount }}.",
            _ingredient(None, note="Topping", is_header=True),
            _ingredient("butter", 12, OUNCE),
            _ingredient("sugar", 1, OUNCE, note="sifted"),
            name="Melt",
        ),
    )

    assert recipe.recipe_instructions[0].text == (
        "Melt **12 ounces** butter in 2 pans. Add 1 ounce sugar and {{ ingredients[9].amount }}."
    )
    assert [ingredient.title for ingredient in recipe.recipe_ingredient] == ["Topping", None]


def test_tandoor_keeps_servings(api_client: TestClient, unique_user: TestUser) -> None:
    recipe = _migrate(api_client, unique_user, _step("Bake"), servings=8)
    assert (recipe.recipe_servings, recipe.recipe_yield_quantity, recipe.recipe_yield) == (8, 0, "")

    recipe = _migrate(api_client, unique_user, _step("Bake"), servings=24, servings_text="cookies")
    assert (recipe.recipe_servings, recipe.recipe_yield_quantity, recipe.recipe_yield) == (0, 24, "cookies")
