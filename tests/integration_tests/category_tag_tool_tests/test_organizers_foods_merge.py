"""
Integration tests for:
- recipe_count field on GET /foods
- GET /foods/empty
- PUT /foods/merge
"""

from fastapi.testclient import TestClient

from mealie.schema.recipe.recipe_ingredient import IngredientFoodCreate, IngredientFoodSave
from tests.utils import api_routes
from tests.utils.factories import random_string
from tests.utils.fixture_schemas import TestUser


def _create_food(api_client: TestClient, user: TestUser) -> dict:
    data = IngredientFoodCreate(name=random_string(10)).model_dump(by_alias=True)
    response = api_client.post(api_routes.foods, json=data, headers=user.token)
    assert response.status_code == 201
    return response.json()


def _create_recipe(api_client: TestClient, user: TestUser) -> str:
    """Creates a recipe and returns its slug."""
    response = api_client.post(api_routes.recipes, json={"name": random_string(10)}, headers=user.token)
    assert response.status_code == 201
    return response.json()


def _set_recipe_foods(api_client: TestClient, user: TestUser, slug: str, foods: list[dict]) -> None:
    response = api_client.get(api_routes.recipes_slug(slug), headers=user.token)
    assert response.status_code == 200
    body = response.json()
    body["recipeIngredient"] = [{"quantity": 1, "food": food, "unit": None, "note": ""} for food in foods]
    response = api_client.put(api_routes.recipes_slug(slug), json=body, headers=user.token)
    assert response.status_code == 200


def _create_shopping_list(api_client: TestClient, user: TestUser) -> dict:
    response = api_client.post(
        api_routes.households_shopping_lists, json={"name": random_string(10)}, headers=user.token
    )
    assert response.status_code == 201
    return response.json()


def _create_shopping_list_item_with_food(api_client: TestClient, user: TestUser, list_id: str, food_id: str) -> dict:
    response = api_client.post(
        api_routes.households_shopping_items,
        json={"shoppingListId": list_id, "foodId": food_id, "note": random_string(10)},
        headers=user.token,
    )
    assert response.status_code == 201
    return response.json()["createdItems"][0]


# ---------------------------------------------------------------------------
# Foods — recipe_count
# ---------------------------------------------------------------------------


def test_food_list_includes_recipe_count_for_used_food(api_client: TestClient, unique_user: TestUser):
    food = _create_food(api_client, unique_user)
    slug = _create_recipe(api_client, unique_user)
    _set_recipe_foods(api_client, unique_user, slug, [food])

    response = api_client.get(api_routes.foods, headers=unique_user.token)
    assert response.status_code == 200
    items = response.json()["items"]
    match = next((f for f in items if f["id"] == food["id"]), None)
    assert match is not None
    assert match["recipeCount"] == 1

    api_client.delete(api_routes.recipes_slug(slug), headers=unique_user.token)
    api_client.delete(api_routes.foods_item_id(food["id"]), headers=unique_user.token)


def test_food_list_recipe_count_is_zero_for_unused_food(api_client: TestClient, unique_user: TestUser):
    food = _create_food(api_client, unique_user)

    response = api_client.get(api_routes.foods, headers=unique_user.token)
    assert response.status_code == 200
    items = response.json()["items"]
    match = next((f for f in items if f["id"] == food["id"]), None)
    assert match is not None
    assert match["recipeCount"] == 0

    api_client.delete(api_routes.foods_item_id(food["id"]), headers=unique_user.token)


# ---------------------------------------------------------------------------
# Foods — empty
# ---------------------------------------------------------------------------


def test_foods_empty_includes_unused_food_and_excludes_used_food(api_client: TestClient, unique_user: TestUser):
    unused_food = _create_food(api_client, unique_user)
    used_food = _create_food(api_client, unique_user)
    slug = _create_recipe(api_client, unique_user)
    _set_recipe_foods(api_client, unique_user, slug, [used_food])

    response = api_client.get(api_routes.foods_empty, headers=unique_user.token)
    assert response.status_code == 200
    ids = [f["id"] for f in response.json()]
    assert unused_food["id"] in ids
    assert used_food["id"] not in ids

    api_client.delete(api_routes.recipes_slug(slug), headers=unique_user.token)
    api_client.delete(api_routes.foods_item_id(unused_food["id"]), headers=unique_user.token)
    api_client.delete(api_routes.foods_item_id(used_food["id"]), headers=unique_user.token)


def test_foods_empty_excludes_food_still_on_shopping_list(api_client: TestClient, unique_user: TestUser):
    """
    A food with no recipe references but still referenced by a shopping list item must not be
    treated as "unused" — deleting it would violate the shopping_list_items_food_id_fkey
    constraint.
    """
    food = _create_food(api_client, unique_user)
    shopping_list = _create_shopping_list(api_client, unique_user)
    _create_shopping_list_item_with_food(api_client, unique_user, shopping_list["id"], food["id"])

    # simulating the "Delete Unused" UI flow: only foods returned by /foods/empty are ever
    # deleted, so a food still on a shopping list must be excluded from this list, otherwise
    # deleting it would violate the shopping_list_items_food_id_fkey constraint.
    response = api_client.get(api_routes.foods_empty, headers=unique_user.token)
    assert response.status_code == 200
    ids = [f["id"] for f in response.json()]
    assert food["id"] not in ids

    api_client.delete(api_routes.households_shopping_lists_item_id(shopping_list["id"]), headers=unique_user.token)
    api_client.delete(api_routes.foods_item_id(food["id"]), headers=unique_user.token)


def test_foods_empty_excludes_food_used_as_recipe_substitute(api_client: TestClient, unique_user: TestUser):
    """
    A food that a recipe only offers as a substitute is still in use: deleting it cascades to the
    recipe's substitution.
    """
    substitute = _create_food(api_client, unique_user)
    slug = _create_recipe(api_client, unique_user)
    recipe = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token).json()
    recipe["recipeIngredient"] = [{"note": "stock", "substitutions": [{"substituteFoodId": substitute["id"]}]}]
    response = api_client.put(api_routes.recipes_slug(slug), json=recipe, headers=unique_user.token)
    assert response.status_code == 200

    response = api_client.get(api_routes.foods_empty, headers=unique_user.token)
    assert response.status_code == 200
    assert substitute["id"] not in [f["id"] for f in response.json()]

    # once the recipe is gone nothing uses the food anymore
    api_client.delete(api_routes.recipes_slug(slug), headers=unique_user.token)
    response = api_client.get(api_routes.foods_empty, headers=unique_user.token)
    assert substitute["id"] in [f["id"] for f in response.json()]

    api_client.delete(api_routes.foods_item_id(substitute["id"]), headers=unique_user.token)


def test_foods_empty_excludes_food_used_as_food_substitute(api_client: TestClient, unique_user: TestUser):
    substitute = _create_food(api_client, unique_user)
    response = api_client.post(
        api_routes.foods,
        json={"name": random_string(10), "substitutions": [{"substituteFoodId": substitute["id"]}]},
        headers=unique_user.token,
    )
    assert response.status_code == 201
    food = response.json()

    response = api_client.get(api_routes.foods_empty, headers=unique_user.token)
    assert response.status_code == 200
    ids = [f["id"] for f in response.json()]
    assert substitute["id"] not in ids
    # offering a substitute does not make a food used
    assert food["id"] in ids

    api_client.delete(api_routes.foods_item_id(food["id"]), headers=unique_user.token)
    api_client.delete(api_routes.foods_item_id(substitute["id"]), headers=unique_user.token)


def test_foods_empty_excludes_unused_food_from_other_group(
    api_client: TestClient, unique_user: TestUser, g2_user: TestUser
):
    own_food = _create_food(api_client, unique_user)
    # created through the repo rather than the API: g2_user is created by an admin without the
    # organize permission, and this test is only about what /empty returns
    other_group_food = g2_user.repos.ingredient_foods.create(
        IngredientFoodSave(name=random_string(10), group_id=g2_user.group_id)
    )

    response = api_client.get(api_routes.foods_empty, headers=unique_user.token)
    assert response.status_code == 200
    ids = [item["id"] for item in response.json()]
    assert own_food["id"] in ids
    assert str(other_group_food.id) not in ids

    api_client.delete(api_routes.foods_item_id(own_food["id"]), headers=unique_user.token)
    g2_user.repos.ingredient_foods.delete(other_group_food.id)


# ---------------------------------------------------------------------------
# Foods — merge
# ---------------------------------------------------------------------------


def test_food_merge_moves_ingredients_to_target(api_client: TestClient, unique_user: TestUser):
    from_food = _create_food(api_client, unique_user)
    to_food = _create_food(api_client, unique_user)

    slug1 = _create_recipe(api_client, unique_user)
    slug2 = _create_recipe(api_client, unique_user)
    _set_recipe_foods(api_client, unique_user, slug1, [from_food])
    _set_recipe_foods(api_client, unique_user, slug2, [to_food])

    response = api_client.put(
        api_routes.foods_merge,
        json={"fromFood": from_food["id"], "toFood": to_food["id"]},
        headers=unique_user.token,
    )
    assert response.status_code == 200

    # from_food must be deleted
    assert api_client.get(api_routes.foods_item_id(from_food["id"]), headers=unique_user.token).status_code == 404

    to_food_after = api_client.get(api_routes.foods_item_id(to_food["id"]), headers=unique_user.token).json()
    assert to_food_after["recipeCount"] == 2

    for slug in (slug1, slug2):
        recipe = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token).json()
        food_ids = [ing["food"]["id"] for ing in recipe["recipeIngredient"]]
        assert to_food["id"] in food_ids
        assert from_food["id"] not in food_ids

    api_client.delete(api_routes.recipes_slug(slug1), headers=unique_user.token)
    api_client.delete(api_routes.recipes_slug(slug2), headers=unique_user.token)
    api_client.delete(api_routes.foods_item_id(to_food["id"]), headers=unique_user.token)
