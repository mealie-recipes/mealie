import random

import pytest
from fastapi.testclient import TestClient

from mealie.schema.household.group_shopping_list import (
    ShoppingListAddRecipeParamsBulk,
    ShoppingListItemOut,
    ShoppingListItemUpdate,
    ShoppingListItemUpdateBulk,
    ShoppingListOut,
)
from mealie.schema.recipe.recipe import RecipeDraft, RecipeOut
from mealie.schema.recipe.recipe_ingredient import IngredientFoodSave, IngredientUnitSave, RecipeIngredient
from tests import utils
from tests.utils import api_routes
from tests.utils.assertion_helpers import assert_deserialize
from tests.utils.factories import random_int, random_string
from tests.utils.fixture_schemas import TestUser


def test_shopping_lists_get_all(api_client: TestClient, unique_user: TestUser, shopping_lists: list[ShoppingListOut]):
    response = api_client.get(api_routes.households_shopping_lists, headers=unique_user.token)
    assert response.status_code == 200
    all_lists = response.json()["items"]

    assert len(all_lists) == len(shopping_lists)

    known_ids = [str(model.id) for model in shopping_lists]

    for list_ in all_lists:
        assert list_["id"] in known_ids


def test_shopping_lists_create_one(api_client: TestClient, unique_user: TestUser):
    payload = {
        "name": random_string(10),
    }

    response = api_client.post(api_routes.households_shopping_lists, json=payload, headers=unique_user.token)
    response_list = utils.assert_deserialize(response, 201)

    assert response_list["name"] == payload["name"]
    assert response_list["groupId"] == str(unique_user.group_id)
    assert response_list["householdId"] == str(unique_user.household_id)
    assert response_list["userId"] == str(unique_user.user_id)


def test_shopping_lists_get_one(api_client: TestClient, unique_user: TestUser, shopping_lists: list[ShoppingListOut]):
    shopping_list = shopping_lists[0]

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(shopping_list.id),
        headers=unique_user.token,
    )
    assert response.status_code == 200

    response_list = response.json()

    assert response_list["id"] == str(shopping_list.id)
    assert response_list["name"] == shopping_list.name
    assert response_list["groupId"] == str(shopping_list.group_id)
    assert response_list["householdId"] == str(unique_user.household_id)
    assert response_list["userId"] == str(shopping_list.user_id)


def test_shopping_lists_update_one(
    api_client: TestClient, unique_user: TestUser, shopping_lists: list[ShoppingListOut]
):
    sample_list = random.choice(shopping_lists)

    payload = {
        "name": random_string(10),
        "id": str(sample_list.id),
        "groupId": str(sample_list.group_id),
        "householdId": str(sample_list.household_id),
        "userId": str(sample_list.user_id),
        "listItems": [],
    }

    response = api_client.put(
        api_routes.households_shopping_lists_item_id(sample_list.id),
        json=payload,
        headers=unique_user.token,
    )
    assert response.status_code == 200

    response_list = response.json()

    assert response_list["id"] == str(sample_list.id)
    assert response_list["name"] == payload["name"]
    assert response_list["groupId"] == str(sample_list.group_id)
    assert response_list["householdId"] == str(sample_list.household_id)
    assert response_list["userId"] == str(sample_list.user_id)


def test_shopping_lists_delete_one(
    api_client: TestClient, unique_user: TestUser, shopping_lists: list[ShoppingListOut]
):
    sample_list = random.choice(shopping_lists)

    response = api_client.delete(
        api_routes.households_shopping_lists_item_id(sample_list.id),
        headers=unique_user.token,
    )
    assert response.status_code == 200

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(sample_list.id),
        headers=unique_user.token,
    )
    assert response.status_code == 404


def test_shopping_lists_add_recipe(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_lists: list[ShoppingListOut],
    recipe_ingredient_only: RecipeOut,
):
    sample_list = random.choice(shopping_lists)
    recipe = recipe_ingredient_only

    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe_recipe_id(sample_list.id, recipe.id),
        headers=unique_user.token,
    )
    assert response.status_code == 200

    # get list and verify items against ingredients
    response = api_client.get(
        api_routes.households_shopping_lists_item_id(sample_list.id),
        headers=unique_user.token,
    )
    as_json = utils.assert_deserialize(response, 200)
    assert len(as_json["listItems"]) == len(recipe.recipe_ingredient)

    known_ingredients = {ingredient.note: ingredient for ingredient in recipe.recipe_ingredient}
    for item in as_json["listItems"]:
        assert item["note"] in known_ingredients

        ingredient = known_ingredients[item["note"]]
        assert item["quantity"] == (ingredient.quantity or 0)

    # check recipe reference was added with quantity 1
    refs = as_json["recipeReferences"]
    assert len(refs) == 1
    assert refs[0]["recipeId"] == str(recipe.id)
    assert refs[0]["recipeQuantity"] == 1

    # add the recipe again and check the resulting items
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe_recipe_id(sample_list.id, recipe.id),
        headers=unique_user.token,
    )
    assert response.status_code == 200

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(sample_list.id),
        headers=unique_user.token,
    )
    as_json = utils.assert_deserialize(response, 200)
    assert len(as_json["listItems"]) == len(recipe.recipe_ingredient)

    for item in as_json["listItems"]:
        assert item["note"] in known_ingredients

        ingredient = known_ingredients[item["note"]]
        assert item["quantity"] == (ingredient.quantity or 0) * 2

    refs = as_json["recipeReferences"]
    assert len(refs) == 1
    assert refs[0]["recipeId"] == str(recipe.id)
    assert refs[0]["recipeQuantity"] == 2


def test_shopping_lists_add_recipes(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_lists: list[ShoppingListOut],
    recipes_ingredient_only: list[RecipeOut],
):
    sample_list = random.choice(shopping_lists)
    recipes = recipes_ingredient_only
    all_ingredients = [ingredient for recipe in recipes for ingredient in recipe.recipe_ingredient]

    recipes_post_data = utils.jsonify(
        [ShoppingListAddRecipeParamsBulk(recipe_id=recipe.id).model_dump() for recipe in recipes]
    )
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(sample_list.id),
        json=recipes_post_data,
        headers=unique_user.token,
    )
    assert response.status_code == 200

    # get list and verify items against ingredients
    response = api_client.get(
        api_routes.households_shopping_lists_item_id(sample_list.id),
        headers=unique_user.token,
    )
    as_json = utils.assert_deserialize(response, 200)
    assert len(as_json["listItems"]) == len(all_ingredients)

    known_ingredients = {ingredient.note: ingredient for ingredient in all_ingredients}
    for item in as_json["listItems"]:
        assert item["note"] in known_ingredients

        ingredient = known_ingredients[item["note"]]
        assert item["quantity"] == (ingredient.quantity or 0)

    # check recipe reference was added with quantity 1
    refs = as_json["recipeReferences"]
    assert len(refs) == len(recipes)
    refs_by_id = {ref["recipeId"]: ref for ref in refs}
    for recipe in recipes:
        assert str(recipe.id) in refs_by_id
        assert refs_by_id[str(recipe.id)]["recipeQuantity"] == 1

    # add the recipes again and check the resulting items
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(sample_list.id),
        json=recipes_post_data,
        headers=unique_user.token,
    )
    assert response.status_code == 200

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(sample_list.id),
        headers=unique_user.token,
    )
    as_json = utils.assert_deserialize(response, 200)
    assert len(as_json["listItems"]) == len(all_ingredients)

    for item in as_json["listItems"]:
        assert item["note"] in known_ingredients

        ingredient = known_ingredients[item["note"]]
        assert item["quantity"] == (ingredient.quantity or 0) * 2

    refs = as_json["recipeReferences"]
    assert len(refs) == len(recipes)
    refs_by_id = {ref["recipeId"]: ref for ref in refs}
    for recipe in recipes:
        assert str(recipe.id) in refs_by_id
        assert refs_by_id[str(recipe.id)]["recipeQuantity"] == 2


def test_shopping_lists_add_nested_recipe_ingredients(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_lists: list[ShoppingListOut],
):
    """Test that adding a recipe with nested recipe ingredients flattens all ingredients (a -> b -> c)."""
    shopping_list = random.choice(shopping_lists)
    database = unique_user.repos

    # Create three food items for the base recipes
    food_c = database.ingredient_foods.create(
        IngredientFoodSave(
            name=random_string(10),
            group_id=unique_user.group_id,
        )
    )

    food_b = database.ingredient_foods.create(
        IngredientFoodSave(
            name=random_string(10),
            group_id=unique_user.group_id,
        )
    )

    food_a = database.ingredient_foods.create(
        IngredientFoodSave(
            name=random_string(10),
            group_id=unique_user.group_id,
        )
    )

    # Create recipe_c with a single food ingredient (base recipe)
    recipe_c: RecipeOut = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note=f"ingredient from recipe c - {food_c.name}", food=food_c, quantity=1),
            ],
        )
    )

    # Create recipe_b with its own food ingredient and a reference to recipe_c (c -> b)
    recipe_b: RecipeOut = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note=f"ingredient from recipe b - {food_b.name}", food=food_b, quantity=2),
                RecipeIngredient(note="nested recipe c", referenced_recipe=recipe_c),
            ],
        )
    )

    # Create recipe_a with its own food ingredient and a reference to recipe_b (b -> a, creating chain c -> b -> a)
    recipe_a: RecipeOut = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note=f"ingredient from recipe a - {food_a.name}", food=food_a, quantity=3),
                RecipeIngredient(note="nested recipe b", referenced_recipe=recipe_b),
            ],
        )
    )

    # Add recipe_a to the shopping list
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(shopping_list.id),
        json=utils.jsonify([ShoppingListAddRecipeParamsBulk(recipe_id=recipe_a.id).model_dump()]),
        headers=unique_user.token,
    )
    assert response.status_code == 200

    # Get the shopping list and verify all ingredients from a, b, and c are flattened
    response = api_client.get(
        api_routes.households_shopping_lists_item_id(shopping_list.id),
        headers=unique_user.token,
    )
    shopping_list_data = utils.assert_deserialize(response, 200)

    # Should have 3 items: one from recipe_a, one from recipe_b, and one from recipe_c
    assert len(shopping_list_data["listItems"]) == 3

    # Verify each ingredient is present with the correct quantity
    found_ingredients = {
        food_a.name: False,
        food_b.name: False,
        food_c.name: False,
    }

    for item in shopping_list_data["listItems"]:
        if food_a.name in item["note"]:
            assert item["quantity"] == 3
            found_ingredients[food_a.name] = True
        elif food_b.name in item["note"]:
            assert item["quantity"] == 2
            found_ingredients[food_b.name] = True
        elif food_c.name in item["note"]:
            assert item["quantity"] == 1
            found_ingredients[food_c.name] = True

    # Ensure all ingredients were found
    assert all(found_ingredients.values()), f"Missing ingredients: {found_ingredients}"

    # Verify recipe reference
    refs = shopping_list_data["recipeReferences"]
    assert len(refs) == 1
    assert refs[0]["recipeId"] == str(recipe_a.id)
    assert refs[0]["recipeQuantity"] == 1


@pytest.mark.parametrize("is_private_household", [True, False])
@pytest.mark.parametrize("household_lock_recipe_edits", [True, False])
def test_shopping_lists_add_cross_household_recipe(
    api_client: TestClient,
    unique_user: TestUser,
    h2_user: TestUser,
    shopping_lists: list[ShoppingListOut],
    is_private_household: bool,
    household_lock_recipe_edits: bool,
):
    sample_list = random.choice(shopping_lists)
    item_name = random_string(10)

    # set up household
    household = h2_user.repos.households.get_one(h2_user.household_id)
    assert household and household.preferences
    household.preferences.private_household = is_private_household
    household.preferences.lock_recipe_edits_from_other_households = household_lock_recipe_edits
    h2_user.repos.household_preferences.update(household.id, household.preferences)

    # set up recipe
    recipe = h2_user.repos.recipes.create(
        RecipeDraft(
            user_id=h2_user.user_id,
            group_id=h2_user.group_id,
            name=random_string(10),
            recipe_ingredient=[{"note": item_name, "quantity": 1}],
        )
    )

    # add recipe once
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe_recipe_id(sample_list.id, recipe.id),
        headers=unique_user.token,
    )
    assert response.status_code == 200
    response = api_client.get(
        api_routes.households_shopping_lists_item_id(sample_list.id),
        headers=unique_user.token,
    )
    as_json = utils.assert_deserialize(response, 200)
    assert len(as_json["listItems"]) == 1
    assert as_json["listItems"][0]["note"] == item_name
    assert as_json["listItems"][0]["quantity"] == 1

    # add recipe again
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe_recipe_id(sample_list.id, recipe.id),
        headers=unique_user.token,
    )
    assert response.status_code == 200
    response = api_client.get(
        api_routes.households_shopping_lists_item_id(sample_list.id),
        headers=unique_user.token,
    )
    as_json = utils.assert_deserialize(response, 200)
    assert len(as_json["listItems"]) == 1
    assert as_json["listItems"][0]["note"] == item_name
    assert as_json["listItems"][0]["quantity"] == 2


def test_shopping_lists_add_one_with_zero_quantity(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_lists: list[ShoppingListOut],
):
    shopping_list = random.choice(shopping_lists)

    # build a recipe that has some ingredients with a null quantity
    response = api_client.post(api_routes.recipes, json={"name": random_string()}, headers=unique_user.token)
    recipe_slug = utils.assert_deserialize(response, 201)

    response = api_client.get(f"{api_routes.recipes}/{recipe_slug}", headers=unique_user.token)
    recipe_data = utils.assert_deserialize(response, 200)

    ingredient_1 = {"quantity": random_int(1, 10), "note": random_string()}
    ingredient_2 = {"quantity": random_int(1, 10), "note": random_string()}
    ingredient_3_null_qty = {"quantity": None, "note": random_string()}

    recipe_data["recipeIngredient"] = [
        ingredient_1,
        ingredient_2,
        ingredient_3_null_qty,
    ]
    response = api_client.put(
        f"{api_routes.recipes}/{recipe_slug}",
        json=recipe_data,
        headers=unique_user.token,
    )
    utils.assert_deserialize(response, 200)

    recipe = RecipeOut.model_validate_json(
        api_client.get(f"{api_routes.recipes}/{recipe_slug}", headers=unique_user.token).content
    )
    assert recipe.id
    assert len(recipe.recipe_ingredient) == 3

    # add the recipe to the list and make sure there are three list items
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(shopping_list.id),
        json=utils.jsonify([ShoppingListAddRecipeParamsBulk(recipe_id=recipe.id).model_dump()]),
        headers=unique_user.token,
    )

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(shopping_list.id),
        headers=unique_user.token,
    )
    shopping_list_out = ShoppingListOut.model_validate(utils.assert_deserialize(response, 200))

    assert len(shopping_list_out.list_items) == 3

    found = False
    for item in shopping_list_out.list_items:
        if item.note != ingredient_3_null_qty["note"]:
            continue

        found = True
        assert item.quantity == 0

    assert found


def test_shopping_lists_add_custom_recipe_items(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_lists: list[ShoppingListOut],
    recipe_ingredient_only: RecipeOut,
):
    sample_list = random.choice(shopping_lists)
    recipe = recipe_ingredient_only

    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(sample_list.id),
        json=utils.jsonify([ShoppingListAddRecipeParamsBulk(recipe_id=recipe.id).model_dump()]),
        headers=unique_user.token,
    )
    assert response.status_code == 200

    custom_items = random.sample(recipe_ingredient_only.recipe_ingredient, k=3)
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(sample_list.id),
        json=utils.jsonify(
            [ShoppingListAddRecipeParamsBulk(recipe_id=recipe.id, recipe_ingredients=custom_items).model_dump()]
        ),
        headers=unique_user.token,
    )
    assert response.status_code == 200

    # get list and verify items against ingredients
    response = api_client.get(
        api_routes.households_shopping_lists_item_id(sample_list.id),
        headers=unique_user.token,
    )
    as_json = utils.assert_deserialize(response, 200)
    assert len(as_json["listItems"]) == len(recipe.recipe_ingredient)

    known_ingredients = {ingredient.note: ingredient for ingredient in recipe.recipe_ingredient}
    custom_ingredients = [ingredient.note for ingredient in custom_items]
    for item in as_json["listItems"]:
        assert item["note"] in known_ingredients

        ingredient = known_ingredients[item["note"]]
        if item["note"] in custom_ingredients:
            assert item["quantity"] == (ingredient.quantity * 2 if ingredient.quantity else 0)

        else:
            assert item["quantity"] == (ingredient.quantity or 0)

    # check recipe reference was added with quantity 2
    refs = as_json["recipeReferences"]
    assert len(refs) == 1
    assert refs[0]["recipeId"] == str(recipe.id)
    assert refs[0]["recipeQuantity"] == 2


def test_shopping_list_ref_removes_itself(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_list: ShoppingListOut,
    recipe_ingredient_only: RecipeOut,
):
    # add a recipe to a list, then check off all recipe items and make sure the recipe ref is deleted
    recipe = recipe_ingredient_only
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(shopping_list.id),
        json=utils.jsonify([ShoppingListAddRecipeParamsBulk(recipe_id=recipe.id).model_dump()]),
        headers=unique_user.token,
    )
    utils.assert_deserialize(response, 200)

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(shopping_list.id),
        headers=unique_user.token,
    )
    shopping_list_json = utils.assert_deserialize(response, 200)
    assert len(shopping_list_json["listItems"]) == len(recipe.recipe_ingredient)
    assert len(shopping_list_json["recipeReferences"]) == 1

    for item in shopping_list_json["listItems"]:
        item["checked"] = True

    response = api_client.put(
        api_routes.households_shopping_items,
        json=shopping_list_json["listItems"],
        headers=unique_user.token,
    )
    utils.assert_deserialize(response, 200)

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(shopping_list.id),
        headers=unique_user.token,
    )
    shopping_list_json = utils.assert_deserialize(response, 200)
    assert len(shopping_list_json["recipeReferences"]) == 0


def test_shopping_list_recipe_refs_restored_when_unchecked(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_list: ShoppingListOut,
    recipe_ingredient_only: RecipeOut,
):
    # add a recipe to a list twice and check off all of its items
    recipe = recipe_ingredient_only
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(shopping_list.id),
        json=utils.jsonify(
            [ShoppingListAddRecipeParamsBulk(recipe_id=recipe.id, recipe_increment_quantity=2).model_dump()]
        ),
        headers=unique_user.token,
    )
    utils.assert_deserialize(response, 200)

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(shopping_list.id),
        headers=unique_user.token,
    )
    shopping_list_json = utils.assert_deserialize(response, 200)
    for item in shopping_list_json["listItems"]:
        item["checked"] = True

    response = api_client.put(
        api_routes.households_shopping_items,
        json=shopping_list_json["listItems"],
        headers=unique_user.token,
    )
    utils.assert_deserialize(response, 200)

    # the list-level recipe ref is removed, but the checked items keep their recipe refs
    response = api_client.get(
        api_routes.households_shopping_lists_item_id(shopping_list.id),
        headers=unique_user.token,
    )
    shopping_list_json = utils.assert_deserialize(response, 200)
    assert len(shopping_list_json["recipeReferences"]) == 0
    assert len(shopping_list_json["listItems"]) == len(recipe.recipe_ingredient)
    for item in shopping_list_json["listItems"]:
        assert item["checked"]
        assert len(item["recipeReferences"]) == 1
        assert item["recipeReferences"][0]["recipeId"] == str(recipe.id)
        assert item["recipeReferences"][0]["recipeScale"] == 2

    # uncheck items one at a time; the list-level recipe ref should be restored once
    items_to_uncheck = shopping_list_json["listItems"][:2]
    for item in items_to_uncheck:
        item["checked"] = False
        response = api_client.put(
            api_routes.households_shopping_items_item_id(item["id"]),
            json=item,
            headers=unique_user.token,
        )
        utils.assert_deserialize(response, 200)

        response = api_client.get(
            api_routes.households_shopping_lists_item_id(shopping_list.id),
            headers=unique_user.token,
        )
        updated_list_json = utils.assert_deserialize(response, 200)
        refs = updated_list_json["recipeReferences"]
        assert len(refs) == 1
        assert refs[0]["recipeId"] == str(recipe.id)
        assert refs[0]["recipeQuantity"] == 2

        updated_item = next(i for i in updated_list_json["listItems"] if i["id"] == item["id"])
        assert not updated_item["checked"]
        assert len(updated_item["recipeReferences"]) == 1
        assert updated_item["recipeReferences"][0]["recipeId"] == str(recipe.id)

    # uncheck the rest of the items in a single request
    remaining_items = shopping_list_json["listItems"][2:]
    for item in remaining_items:
        item["checked"] = False

    response = api_client.put(
        api_routes.households_shopping_items,
        json=remaining_items,
        headers=unique_user.token,
    )
    utils.assert_deserialize(response, 200)

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(shopping_list.id),
        headers=unique_user.token,
    )
    shopping_list_json = utils.assert_deserialize(response, 200)
    refs = shopping_list_json["recipeReferences"]
    assert len(refs) == 1
    assert refs[0]["recipeId"] == str(recipe.id)
    assert refs[0]["recipeQuantity"] == 2
    for item in shopping_list_json["listItems"]:
        assert not item["checked"]
        assert item["recipeReferences"][0]["recipeScale"] == 2


def test_shopping_list_nested_recipe_refs_restored_when_unchecked(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_list: ShoppingListOut,
):
    database = unique_user.repos
    food_a, food_b = (
        database.ingredient_foods.create(IngredientFoodSave(name=random_string(10), group_id=unique_user.group_id))
        for _ in range(2)
    )
    recipe_b: RecipeOut = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[RecipeIngredient(note=food_b.name, food=food_b, quantity=2)],
        )
    )
    recipe_a: RecipeOut = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note=food_a.name, food=food_a, quantity=3),
                RecipeIngredient(note="nested recipe b", referenced_recipe=recipe_b),
            ],
        )
    )

    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(shopping_list.id),
        json=utils.jsonify([ShoppingListAddRecipeParamsBulk(recipe_id=recipe_a.id).model_dump()]),
        headers=unique_user.token,
    )
    utils.assert_deserialize(response, 200)

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(shopping_list.id),
        headers=unique_user.token,
    )
    shopping_list_json = utils.assert_deserialize(response, 200)
    assert len(shopping_list_json["listItems"]) == 2

    # check off and uncheck every item; only the recipe that was added to the list should be restored
    for checked in [True, False]:
        for item in shopping_list_json["listItems"]:
            item["checked"] = checked

        response = api_client.put(
            api_routes.households_shopping_items,
            json=shopping_list_json["listItems"],
            headers=unique_user.token,
        )
        utils.assert_deserialize(response, 200)

        response = api_client.get(
            api_routes.households_shopping_lists_item_id(shopping_list.id),
            headers=unique_user.token,
        )
        shopping_list_json = utils.assert_deserialize(response, 200)
        assert len(shopping_list_json["listItems"]) == 2
        for item in shopping_list_json["listItems"]:
            assert item["checked"] == checked
            assert len(item["recipeReferences"]) == 1

    refs = shopping_list_json["recipeReferences"]
    assert len(refs) == 1
    assert refs[0]["recipeId"] == str(recipe_a.id)
    assert refs[0]["recipeQuantity"] == 1


def test_shopping_list_remove_recipe_ignores_checked_items(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_list: ShoppingListOut,
    recipe_ingredient_only: RecipeOut,
):
    # add a recipe to a list twice and check off one of its items
    recipe = recipe_ingredient_only
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(shopping_list.id),
        json=utils.jsonify(
            [ShoppingListAddRecipeParamsBulk(recipe_id=recipe.id, recipe_increment_quantity=2).model_dump()]
        ),
        headers=unique_user.token,
    )
    utils.assert_deserialize(response, 200)

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(shopping_list.id),
        headers=unique_user.token,
    )
    shopping_list_json = utils.assert_deserialize(response, 200)
    checked_item = shopping_list_json["listItems"][0]
    checked_item["checked"] = True
    response = api_client.put(
        api_routes.households_shopping_items_item_id(checked_item["id"]),
        json=checked_item,
        headers=unique_user.token,
    )
    utils.assert_deserialize(response, 200)

    # remove one instance of the recipe; only the unchecked items should change
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe_recipe_id_delete(shopping_list.id, recipe.id),
        headers=unique_user.token,
    )
    utils.assert_deserialize(response, 200)

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(shopping_list.id),
        headers=unique_user.token,
    )
    shopping_list_json = utils.assert_deserialize(response, 200)
    assert len(shopping_list_json["listItems"]) == len(recipe.recipe_ingredient)
    for item in shopping_list_json["listItems"]:
        if item["id"] == checked_item["id"]:
            assert item["checked"]
            assert item["quantity"] == 2
            assert item["recipeReferences"][0]["recipeScale"] == 2
        else:
            assert not item["checked"]
            assert item["quantity"] == 1
            assert item["recipeReferences"][0]["recipeScale"] == 1

    refs = shopping_list_json["recipeReferences"]
    assert len(refs) == 1
    assert refs[0]["recipeQuantity"] == 1

    # unchecking the item brings back its recipe quantity
    checked_item = next(i for i in shopping_list_json["listItems"] if i["id"] == checked_item["id"])
    checked_item["checked"] = False
    response = api_client.put(
        api_routes.households_shopping_items_item_id(checked_item["id"]),
        json=checked_item,
        headers=unique_user.token,
    )
    utils.assert_deserialize(response, 200)

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(shopping_list.id),
        headers=unique_user.token,
    )
    shopping_list_json = utils.assert_deserialize(response, 200)
    refs = shopping_list_json["recipeReferences"]
    assert len(refs) == 1
    assert refs[0]["recipeId"] == str(recipe.id)
    assert refs[0]["recipeQuantity"] == 2


@pytest.mark.parametrize("add_order", [(0, 1), (1, 0)])
@pytest.mark.parametrize("removed", [0, 1])
def test_shopping_list_remove_recipe_merged_across_units(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_list: ShoppingListOut,
    add_order: tuple[int, int],
    removed: int,
):
    database = unique_user.repos
    food = database.ingredient_foods.create(IngredientFoodSave(name=random_string(10), group_id=unique_user.group_id))
    units = [
        database.ingredient_units.create(
            IngredientUnitSave(
                name=random_string(10),
                group_id=unique_user.group_id,
                standard_quantity=standard_quantity,
                standard_unit="gram",
            )
        )
        for standard_quantity in (1, 1000)
    ]
    quantities = (500, 1)
    recipes = [
        database.recipes.create(
            RecipeDraft(
                name=random_string(10),
                user_id=unique_user.user_id,
                group_id=unique_user.group_id,
                recipe_ingredient=[RecipeIngredient(food=food, unit=unit, quantity=quantity)],
            )
        )
        for unit, quantity in zip(units, quantities, strict=True)
    ]

    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(shopping_list.id),
        json=utils.jsonify([ShoppingListAddRecipeParamsBulk(recipe_id=recipes[i].id).model_dump() for i in add_order]),
        headers=unique_user.token,
    )
    utils.assert_deserialize(response, 200)

    def remove_recipe(index: int) -> list[dict]:
        response = api_client.post(
            api_routes.households_shopping_lists_item_id_recipe_recipe_id_delete(shopping_list.id, recipes[index].id),
            headers=unique_user.token,
        )
        return utils.assert_deserialize(response, 200)["listItems"]

    # only the other recipe's share remains
    kept = 1 - removed
    items = remove_recipe(removed)
    assert len(items) == 1
    grams_per_unit = {str(unit.id): unit.standard_quantity for unit in units}
    quantity_in_grams = items[0]["quantity"] * grams_per_unit[items[0]["unitId"]]
    assert quantity_in_grams == pytest.approx((500, 1000)[kept])

    assert remove_recipe(kept) == []


@pytest.mark.parametrize("ingredient_order", [(0, 1), (1, 0)])
def test_shopping_list_add_recipe_merges_duplicate_food_across_units(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_list: ShoppingListOut,
    ingredient_order: tuple[int, int],
):
    database = unique_user.repos
    food = database.ingredient_foods.create(IngredientFoodSave(name=random_string(10), group_id=unique_user.group_id))
    units = [
        database.ingredient_units.create(
            IngredientUnitSave(
                name=random_string(10),
                group_id=unique_user.group_id,
                standard_quantity=standard_quantity,
                standard_unit="cup",
            )
        )
        for standard_quantity in (1, 2)
    ]
    ingredients = [RecipeIngredient(food=food, unit=unit, quantity=1) for unit in units]
    recipe: RecipeOut = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[ingredients[i] for i in ingredient_order],
        )
    )

    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(shopping_list.id),
        json=utils.jsonify([ShoppingListAddRecipeParamsBulk(recipe_id=recipe.id).model_dump()]),
        headers=unique_user.token,
    )
    utils.assert_deserialize(response, 200)

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(shopping_list.id),
        headers=unique_user.token,
    )
    items = utils.assert_deserialize(response, 200)["listItems"]
    assert len(items) == 1

    # 1 cup and 1 pint (2 cups) add up to 3 cups in both orders
    cups_per_unit = {str(unit.id): unit.standard_quantity for unit in units}
    assert items[0]["quantity"] * cups_per_unit[items[0]["unitId"]] == pytest.approx(3)
    refs = items[0]["recipeReferences"]
    assert len(refs) == 1
    assert refs[0]["recipeQuantity"] * cups_per_unit[items[0]["unitId"]] == pytest.approx(3)


def test_shopping_lists_add_recipe_with_merge(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_lists: list[ShoppingListOut],
):
    shopping_list = random.choice(shopping_lists)

    # build a recipe that has some ingredients more than once
    response = api_client.post(api_routes.recipes, json={"name": random_string()}, headers=unique_user.token)
    recipe_slug = utils.assert_deserialize(response, 201)

    response = api_client.get(f"{api_routes.recipes}/{recipe_slug}", headers=unique_user.token)
    recipe_data = utils.assert_deserialize(response, 200)

    ingredient_1 = {"quantity": random_int(1, 10), "note": random_string()}
    ingredient_2 = {"quantity": random_int(1, 10), "note": random_string()}
    ingredient_duplicate_1 = {"quantity": random_int(1, 10), "note": random_string()}
    ingredient_duplicate_2 = {
        "quantity": random_int(1, 10),
        "note": ingredient_duplicate_1["note"],
    }

    recipe_data["recipeIngredient"] = [
        ingredient_1,
        ingredient_2,
        ingredient_duplicate_1,
        ingredient_duplicate_2,
    ]
    response = api_client.put(
        f"{api_routes.recipes}/{recipe_slug}",
        json=recipe_data,
        headers=unique_user.token,
    )
    utils.assert_deserialize(response, 200)

    recipe = RecipeOut.model_validate_json(
        api_client.get(f"{api_routes.recipes}/{recipe_slug}", headers=unique_user.token).content
    )
    assert recipe.id
    assert len(recipe.recipe_ingredient) == 4

    # add the recipe to the list and make sure there are only three list items, and their quantities/refs are correct
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(shopping_list.id),
        json=utils.jsonify([ShoppingListAddRecipeParamsBulk(recipe_id=recipe.id).model_dump()]),
        headers=unique_user.token,
    )

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(shopping_list.id),
        headers=unique_user.token,
    )
    shopping_list_out = ShoppingListOut.model_validate(utils.assert_deserialize(response, 200))

    assert len(shopping_list_out.list_items) == 3

    found_item_1 = False
    found_item_2 = False
    found_duplicate_item = False
    for list_item in shopping_list_out.list_items:
        assert len(list_item.recipe_references) == 1

        ref = list_item.recipe_references[0]
        assert ref.recipe_scale == 1
        assert ref.recipe_quantity == list_item.quantity

        if list_item.note == ingredient_1["note"]:
            assert list_item.quantity == ingredient_1["quantity"]
            found_item_1 = True

        elif list_item.note == ingredient_2["note"]:
            assert list_item.quantity == ingredient_2["quantity"]
            found_item_2 = True

        elif list_item.note == ingredient_duplicate_1["note"]:
            combined_quantity = ingredient_duplicate_1["quantity"] + ingredient_duplicate_2["quantity"]  # type: ignore
            assert list_item.quantity == combined_quantity
            found_duplicate_item = True

    assert all([found_item_1, found_item_2, found_duplicate_item])


def test_shopping_lists_add_recipes_with_merge(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_lists: list[ShoppingListOut],
):
    shopping_list = random.choice(shopping_lists)

    # build two recipes that share an ingredient
    recipes: list[RecipeOut] = []
    common_note = random_string()
    for _ in range(2):
        response = api_client.post(api_routes.recipes, json={"name": random_string()}, headers=unique_user.token)
        recipe_slug = utils.assert_deserialize(response, 201)

        response = api_client.get(f"{api_routes.recipes}/{recipe_slug}", headers=unique_user.token)
        recipe_data = utils.assert_deserialize(response, 200)

        ingredient_unique = {"quantity": 1, "note": random_string()}
        ingredient_duplicate = {"quantity": 1, "note": common_note}

        recipe_data["recipeIngredient"] = [ingredient_unique, ingredient_duplicate]
        response = api_client.put(
            f"{api_routes.recipes}/{recipe_slug}",
            json=recipe_data,
            headers=unique_user.token,
        )
        utils.assert_deserialize(response, 200)

        recipe = RecipeOut.model_validate_json(
            api_client.get(f"{api_routes.recipes}/{recipe_slug}", headers=unique_user.token).content
        )
        assert recipe.id
        assert len(recipe.recipe_ingredient) == 2
        recipes.append(recipe)

    # add the recipes to the list and make sure there are only five list items, and their quantities/refs are correct
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(shopping_list.id),
        json=utils.jsonify([ShoppingListAddRecipeParamsBulk(recipe_id=recipe.id).model_dump() for recipe in recipes]),
        headers=unique_user.token,
    )

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(shopping_list.id),
        headers=unique_user.token,
    )
    shopping_list_out = ShoppingListOut.model_validate(utils.assert_deserialize(response, 200))

    assert len(shopping_list_out.list_items) == 3

    found_recipe_1_item = False
    found_recipe_2_item = False
    found_duplicate_item = False
    for list_item in shopping_list_out.list_items:
        if list_item.note == common_note:
            assert list_item.quantity == 2
            assert len(list_item.recipe_references) == 2
            assert {ref.recipe_id for ref in list_item.recipe_references} == {recipe.id for recipe in recipes}
            found_duplicate_item = True

        else:
            assert len(list_item.recipe_references) == 1
            assert list_item.quantity == 1
            if list_item.note == recipes[0].recipe_ingredient[0].note:
                assert list_item.recipe_references[0].recipe_id == recipes[0].id
                found_recipe_1_item = True
            elif list_item.note == recipes[1].recipe_ingredient[0].note:
                assert list_item.recipe_references[0].recipe_id == recipes[1].id
                found_recipe_2_item = True
            else:
                raise Exception("Unexpected item")

        for ref in list_item.recipe_references:
            assert ref.recipe_scale == 1
            assert ref.recipe_quantity == 1

    assert all([found_recipe_1_item, found_recipe_2_item, found_duplicate_item])


def test_shopping_list_add_recipe_scale(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_lists: list[ShoppingListOut],
    recipe_ingredient_only: RecipeOut,
):
    sample_list = random.choice(shopping_lists)
    recipe = recipe_ingredient_only

    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(sample_list.id),
        json=utils.jsonify([ShoppingListAddRecipeParamsBulk(recipe_id=recipe.id).model_dump()]),
        headers=unique_user.token,
    )

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(sample_list.id),
        headers=unique_user.token,
    )
    as_json = utils.assert_deserialize(response, 200)

    assert len(as_json["recipeReferences"]) == 1
    assert as_json["recipeReferences"][0]["recipeQuantity"] == 1

    for item in as_json["listItems"]:
        assert item["quantity"] == 1
        refs = item["recipeReferences"]

        # only one reference per item
        assert len(refs) == 1

        # base recipe quantity is 1
        assert refs[0]["recipeQuantity"] == 1

        # scale was unspecified, which defaults to 1
        assert refs[0]["recipeScale"] == 1

    recipe_scale = round(random.uniform(1, 10), 5)
    payload = utils.jsonify(
        [ShoppingListAddRecipeParamsBulk(recipe_id=recipe.id, recipe_increment_quantity=recipe_scale).model_dump()]
    )

    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(sample_list.id),
        headers=unique_user.token,
        json=payload,
    )

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(sample_list.id),
        headers=unique_user.token,
    )
    as_json = utils.assert_deserialize(response, 200)

    assert len(as_json["recipeReferences"]) == 1
    assert as_json["recipeReferences"][0]["recipeQuantity"] == 1 + recipe_scale

    for item in as_json["listItems"]:
        assert item["quantity"] == 1 + recipe_scale
        refs = item["recipeReferences"]

        assert len(refs) == 1
        assert refs[0]["recipeQuantity"] == 1
        assert refs[0]["recipeScale"] == 1 + recipe_scale


def test_shopping_list_add_recipe_scale_merges_duplicate_foods(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_list: ShoppingListOut,
):
    database = unique_user.repos
    food = database.ingredient_foods.create(IngredientFoodSave(name=random_string(10), group_id=unique_user.group_id))
    recipe: RecipeOut = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note="batter", food=food, quantity=1),
                RecipeIngredient(note="topping", food=food, quantity=2),
            ],
        )
    )

    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(shopping_list.id),
        json=utils.jsonify(
            [ShoppingListAddRecipeParamsBulk(recipe_id=recipe.id, recipe_increment_quantity=2).model_dump()]
        ),
        headers=unique_user.token,
    )
    utils.assert_deserialize(response, 200)

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(shopping_list.id),
        headers=unique_user.token,
    )
    as_json = utils.assert_deserialize(response, 200)

    assert len(as_json["listItems"]) == 1
    item = as_json["listItems"][0]

    # both lines are scaled before they are combined
    assert item["quantity"] == 6
    refs = item["recipeReferences"]
    assert len(refs) == 1
    assert refs[0]["recipeQuantity"] == 3
    assert refs[0]["recipeScale"] == 2


def test_shopping_lists_remove_recipe(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_lists: list[ShoppingListOut],
    recipe_ingredient_only: RecipeOut,
):
    sample_list = random.choice(shopping_lists)
    recipe = recipe_ingredient_only

    # add two instances of the recipe
    payload = utils.jsonify(
        [ShoppingListAddRecipeParamsBulk(recipe_id=recipe.id, recipe_increment_quantity=2).model_dump()]
    )
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(sample_list.id),
        json=payload,
        headers=unique_user.token,
    )
    assert response.status_code == 200

    # remove one instance of the recipe
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe_recipe_id_delete(sample_list.id, recipe.id),
        headers=unique_user.token,
    )
    assert response.status_code == 200

    # get list and verify items against ingredients
    response = api_client.get(
        api_routes.households_shopping_lists_item_id(sample_list.id),
        headers=unique_user.token,
    )
    as_json = utils.assert_deserialize(response, 200)
    assert len(as_json["listItems"]) == len(recipe.recipe_ingredient)

    known_ingredients = {ingredient.note: ingredient for ingredient in recipe.recipe_ingredient}
    for item in as_json["listItems"]:
        assert item["note"] in known_ingredients

        ingredient = known_ingredients[item["note"]]
        assert item["quantity"] == (ingredient.quantity or 0)

    # check recipe reference was reduced to 1
    refs = as_json["recipeReferences"]
    assert len(refs) == 1
    assert refs[0]["recipeId"] == str(recipe.id)
    assert refs[0]["recipeQuantity"] == 1

    # remove the recipe again and check if the list is empty
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe_recipe_id_delete(sample_list.id, recipe.id),
        headers=unique_user.token,
    )
    assert response.status_code == 200

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(sample_list.id),
        headers=unique_user.token,
    )
    as_json = utils.assert_deserialize(response, 200)
    assert len(as_json["listItems"]) == 0
    assert len(as_json["recipeReferences"]) == 0


def _create_nested_recipes(user: TestUser, sauce_quantity: float = 1) -> tuple[RecipeOut, RecipeOut, RecipeOut]:
    """Creates pasta -> sauce -> oil. Pasta and oil both use garlic, so they share an item on the list."""

    def create(ingredients: list[RecipeIngredient]) -> RecipeOut:
        return user.repos.recipes.create(
            RecipeDraft(
                name=random_string(10),
                user_id=user.user_id,
                group_id=user.group_id,
                recipe_ingredient=ingredients,
            )
        )

    oil = create([RecipeIngredient(note="garlic", quantity=2)])
    sauce = create([RecipeIngredient(note="milk", quantity=1), RecipeIngredient(referenced_recipe=oil, quantity=2)])
    pasta = create(
        [
            RecipeIngredient(note="flour", quantity=100),
            RecipeIngredient(note="garlic", quantity=1),
            RecipeIngredient(referenced_recipe=sauce, quantity=sauce_quantity),
        ]
    )
    return pasta, sauce, oil


class _NestedRecipeList:
    def __init__(self, api_client: TestClient, user: TestUser, list_id) -> None:
        self.api_client = api_client
        self.user = user
        self.list_id = list_id

    def add(self, *recipes: RecipeOut, own_ingredients_only: bool = False) -> None:
        """The dialog in the UI sends each nested recipe as a separate entry with only its own ingredients"""
        params = [ShoppingListAddRecipeParamsBulk(recipe_id=recipe.id) for recipe in recipes]
        if own_ingredients_only:
            for param, recipe in zip(params, recipes, strict=True):
                param.recipe_ingredients = [ing for ing in recipe.recipe_ingredient if not ing.referenced_recipe]

        response = self.api_client.post(
            api_routes.households_shopping_lists_item_id_recipe(self.list_id),
            json=utils.jsonify([param.model_dump() for param in params]),
            headers=self.user.token,
        )
        utils.assert_deserialize(response, 200)

    def remove(self, recipe: RecipeOut, quantity: float = 1) -> None:
        response = self.api_client.post(
            api_routes.households_shopping_lists_item_id_recipe_recipe_id_delete(self.list_id, recipe.id),
            json={"recipeDecrementQuantity": quantity},
            headers=self.user.token,
        )
        utils.assert_deserialize(response, 200)

    def quantities(self) -> dict[str, float]:
        response = self.api_client.get(
            api_routes.households_shopping_lists_item_id(self.list_id), headers=self.user.token
        )
        return {item["note"]: item["quantity"] for item in utils.assert_deserialize(response, 200)["listItems"]}


@pytest.fixture()
def nested_recipe_list(
    api_client: TestClient, unique_user: TestUser, shopping_lists: list[ShoppingListOut]
) -> _NestedRecipeList:
    return _NestedRecipeList(api_client, unique_user, random.choice(shopping_lists).id)


def test_shopping_lists_remove_recipe_with_nested_recipes(unique_user: TestUser, nested_recipe_list: _NestedRecipeList):
    """https://github.com/mealie-recipes/mealie/issues/9536"""
    pasta, _, _ = _create_nested_recipes(unique_user)

    nested_recipe_list.add(pasta)
    nested_recipe_list.add(pasta)
    assert nested_recipe_list.quantities() == {"flour": 200, "garlic": 10, "milk": 2}

    nested_recipe_list.remove(pasta)
    assert nested_recipe_list.quantities() == {"flour": 100, "garlic": 5, "milk": 1}

    nested_recipe_list.remove(pasta)
    assert nested_recipe_list.quantities() == {}


@pytest.mark.parametrize("own_ingredients_only", [True, False])
def test_shopping_lists_remove_recipe_keeps_nested_recipe_added_separately(
    unique_user: TestUser, nested_recipe_list: _NestedRecipeList, own_ingredients_only: bool
):
    pasta, sauce, oil = _create_nested_recipes(unique_user)
    separate_recipes = [sauce, oil] if own_ingredients_only else [sauce]

    nested_recipe_list.add(*separate_recipes, own_ingredients_only=own_ingredients_only)
    expected = nested_recipe_list.quantities()

    # the "+" and "-" buttons on the shopping list page
    nested_recipe_list.add(pasta)
    nested_recipe_list.remove(pasta)
    assert nested_recipe_list.quantities() == expected

    # the dialog, when the user clears the ingredients of the nested recipes
    nested_recipe_list.add(pasta, own_ingredients_only=True)
    nested_recipe_list.remove(pasta)
    assert nested_recipe_list.quantities() == expected


def test_shopping_lists_remove_recipe_added_from_dialog(unique_user: TestUser, nested_recipe_list: _NestedRecipeList):
    pasta, sauce, oil = _create_nested_recipes(unique_user)

    # the dialog puts the nested recipes on the list in their own right, so they stay when the user removes the parent
    nested_recipe_list.add(pasta, sauce, oil, own_ingredients_only=True)
    nested_recipe_list.add(pasta)
    nested_recipe_list.remove(pasta)
    assert nested_recipe_list.quantities() == {"flour": 100, "garlic": 3, "milk": 1}

    nested_recipe_list.remove(pasta)
    assert nested_recipe_list.quantities() == {"garlic": 2, "milk": 1}


def test_shopping_lists_remove_recipe_keeps_nested_recipe_of_other_recipe(
    unique_user: TestUser, nested_recipe_list: _NestedRecipeList
):
    pasta, sauce, _ = _create_nested_recipes(unique_user)
    lasagna = unique_user.repos.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note="cheese", quantity=1),
                RecipeIngredient(referenced_recipe=sauce, quantity=1),
            ],
        )
    )

    nested_recipe_list.add(lasagna)
    nested_recipe_list.add(pasta)

    # more than the list has, which must not remove the sauce of the other recipe
    nested_recipe_list.remove(pasta, quantity=5)
    assert nested_recipe_list.quantities() == {"cheese": 1, "garlic": 4, "milk": 1}


def test_shopping_lists_remove_recipe_with_fractional_nested_recipe(
    unique_user: TestUser, nested_recipe_list: _NestedRecipeList
):
    pasta, _, _ = _create_nested_recipes(unique_user, sauce_quantity=0.1)

    for _ in range(3):
        nested_recipe_list.add(pasta)
    for _ in range(3):
        nested_recipe_list.remove(pasta)

    assert nested_recipe_list.quantities() == {}


def test_shopping_lists_remove_recipe_multiple_quantity(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_lists: list[ShoppingListOut],
    recipe_ingredient_only: RecipeOut,
):
    sample_list = random.choice(shopping_lists)
    recipe = recipe_ingredient_only

    for _ in range(3):
        response = api_client.post(
            api_routes.households_shopping_lists_item_id_recipe(sample_list.id),
            json=utils.jsonify([ShoppingListAddRecipeParamsBulk(recipe_id=recipe.id).model_dump()]),
            headers=unique_user.token,
        )
        assert response.status_code == 200

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(sample_list.id),
        headers=unique_user.token,
    )
    as_json = utils.assert_deserialize(response, 200)

    assert len(as_json["listItems"]) == len(recipe.recipe_ingredient)

    known_ingredients = [ingredient.note for ingredient in recipe.recipe_ingredient]

    for item in as_json["listItems"]:
        assert item["note"] in known_ingredients

    # Remove Recipe
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe_recipe_id_delete(sample_list.id, recipe.id),
        headers=unique_user.token,
    )

    # Get List and Check for Ingredients
    response = api_client.get(
        api_routes.households_shopping_lists_item_id(sample_list.id),
        headers=unique_user.token,
    )
    as_json = utils.assert_deserialize(response, 200)

    # All Items Should Still Exists
    assert len(as_json["listItems"]) == len(recipe.recipe_ingredient)

    # Quantity Should Equal 2 Start with 3 remove 1)
    for item in as_json["listItems"]:
        assert item["quantity"] == 2.0

    refs = as_json["recipeReferences"]
    assert len(refs) == 1
    assert refs[0]["recipeId"] == str(recipe.id)


def test_shopping_list_remove_recipe_scale(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_lists: list[ShoppingListOut],
    recipe_ingredient_only: RecipeOut,
):
    sample_list = random.choice(shopping_lists)
    recipe = recipe_ingredient_only

    recipe_initital_scale = 100
    payload = utils.jsonify(
        [
            ShoppingListAddRecipeParamsBulk(
                recipe_id=recipe.id, recipe_increment_quantity=recipe_initital_scale
            ).model_dump()
        ]
    )

    # first add a bunch of quantity to the list
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(sample_list.id),
        headers=unique_user.token,
        json=payload,
    )

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(sample_list.id),
        headers=unique_user.token,
    )
    as_json = utils.assert_deserialize(response, 200)

    assert len(as_json["recipeReferences"]) == 1
    assert as_json["recipeReferences"][0]["recipeQuantity"] == recipe_initital_scale

    for item in as_json["listItems"]:
        assert item["quantity"] == recipe_initital_scale
        refs = item["recipeReferences"]

        assert len(refs) == 1
        assert refs[0]["recipeQuantity"] == 1
        assert refs[0]["recipeScale"] == recipe_initital_scale

    recipe_decrement_scale = round(random.uniform(10, 90), 5)
    payload = {"recipeDecrementQuantity": recipe_decrement_scale}
    recipe_expected_scale = recipe_initital_scale - recipe_decrement_scale

    # remove some of the recipes
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe_recipe_id_delete(sample_list.id, recipe.id),
        headers=unique_user.token,
        json=payload,
    )

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(sample_list.id),
        headers=unique_user.token,
    )
    as_json = utils.assert_deserialize(response, 200)

    assert len(as_json["recipeReferences"]) == 1
    assert as_json["recipeReferences"][0]["recipeQuantity"] == recipe_expected_scale

    for item in as_json["listItems"]:
        assert item["quantity"] == recipe_expected_scale
        refs = item["recipeReferences"]

        assert len(refs) == 1
        assert refs[0]["recipeQuantity"] == 1
        assert refs[0]["recipeScale"] == recipe_expected_scale


def test_recipe_decrement_max(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_lists: list[ShoppingListOut],
    recipe_ingredient_only: RecipeOut,
):
    sample_list = random.choice(shopping_lists)
    recipe = recipe_ingredient_only

    recipe_scale = 10
    payload = utils.jsonify(
        [ShoppingListAddRecipeParamsBulk(recipe_id=recipe.id, recipe_increment_quantity=recipe_scale).model_dump()]
    )

    # first add a bunch of quantity to the list
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(sample_list.id),
        headers=unique_user.token,
        json=payload,
    )

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(sample_list.id),
        headers=unique_user.token,
    )
    as_json = utils.assert_deserialize(response, 200)

    assert len(as_json["recipeReferences"]) == 1
    assert as_json["recipeReferences"][0]["recipeQuantity"] == recipe_scale

    for item in as_json["listItems"]:
        assert item["quantity"] == recipe_scale
        refs = item["recipeReferences"]

        assert len(refs) == 1
        assert refs[0]["recipeQuantity"] == 1
        assert refs[0]["recipeScale"] == recipe_scale

    # next add a little bit more of one item
    item_additional_quantity = random_int(1, 10)
    item_json = random.choice(as_json["listItems"])
    item_json["quantity"] += item_additional_quantity

    response = api_client.put(
        api_routes.households_shopping_items_item_id(item_json["id"]),
        json=item_json,
        headers=unique_user.token,
    )
    as_json = utils.assert_deserialize(response, 200)
    item_json = as_json["updatedItems"][0]
    assert item_json["quantity"] == recipe_scale + item_additional_quantity

    # now remove way too many instances of the recipe
    payload = {"recipeDecrementQuantity": recipe_scale * 100}
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe_recipe_id_delete(sample_list.id, recipe.id),
        headers=unique_user.token,
        json=payload,
    )

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(sample_list.id),
        headers=unique_user.token,
    )
    as_json = utils.assert_deserialize(response, 200)

    # check that only the original recipe quantity and its reference were removed, not the additional quantity
    assert len(as_json["recipeReferences"]) == 0
    assert len(as_json["listItems"]) == 1

    item = as_json["listItems"][0]
    assert item["quantity"] == item_additional_quantity
    assert len(item["recipeReferences"]) == 0


def test_recipe_manipulation_with_zero_quantities(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_lists: list[ShoppingListOut],
):
    shopping_list = random.choice(shopping_lists)

    # create a recipe with one item that has a quantity of zero
    response = api_client.post(api_routes.recipes, json={"name": random_string()}, headers=unique_user.token)
    recipe_slug = utils.assert_deserialize(response, 201)

    response = api_client.get(f"{api_routes.recipes}/{recipe_slug}", headers=unique_user.token)
    recipe_data = utils.assert_deserialize(response, 200)

    note_with_zero_quantity = random_string()
    recipe_data["recipeIngredient"] = [
        {"quantity": random_int(1, 10), "note": random_string()},
        {"quantity": random_int(1, 10), "note": random_string()},
        {"quantity": random_int(1, 10), "note": random_string()},
        {"quantity": 0, "note": note_with_zero_quantity},
    ]

    response = api_client.put(
        f"{api_routes.recipes}/{recipe_slug}",
        json=recipe_data,
        headers=unique_user.token,
    )
    utils.assert_deserialize(response, 200)

    recipe = RecipeOut.model_validate_json(
        api_client.get(f"{api_routes.recipes}/{recipe_slug}", headers=unique_user.token).content
    )
    assert recipe.id
    assert len(recipe.recipe_ingredient) == 4

    # add the recipe to the list twice and make sure the quantity is still zero
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(shopping_list.id),
        json=utils.jsonify([ShoppingListAddRecipeParamsBulk(recipe_id=recipe.id).model_dump()]),
        headers=unique_user.token,
    )
    utils.assert_deserialize(response, 200)

    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(shopping_list.id),
        json=utils.jsonify([ShoppingListAddRecipeParamsBulk(recipe_id=recipe.id).model_dump()]),
        headers=unique_user.token,
    )
    utils.assert_deserialize(response, 200)

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(shopping_list.id),
        headers=unique_user.token,
    )
    updated_list = ShoppingListOut.model_validate_json(response.content)
    assert len(updated_list.list_items) == 4

    found = False
    for item in updated_list.list_items:
        if item.note != note_with_zero_quantity:
            continue

        assert item.quantity == 0

        recipe_ref = item.recipe_references[0]
        assert recipe_ref.recipe_scale == 2

        found = True
        break

    if not found:
        raise Exception("Did not find item with no quantity in shopping list")

    # remove the recipe once and make sure the item is still on the list
    api_client.post(
        api_routes.households_shopping_lists_item_id_recipe_recipe_id_delete(shopping_list.id, recipe.id),
        headers=unique_user.token,
    )

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(shopping_list.id),
        headers=unique_user.token,
    )
    updated_list = ShoppingListOut.model_validate_json(response.content)
    assert len(updated_list.list_items) == 4

    found = False
    for item in updated_list.list_items:
        if item.note != note_with_zero_quantity:
            continue

        assert item.quantity == 0

        recipe_ref = item.recipe_references[0]
        assert recipe_ref.recipe_scale == 1

        found = True
        break

    if not found:
        raise Exception("Did not find item with no quantity in shopping list")

    # remove the recipe one more time and make sure the item is gone and the list is empty
    api_client.post(
        api_routes.households_shopping_lists_item_id_recipe_recipe_id_delete(shopping_list.id, recipe.id),
        headers=unique_user.token,
    )

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(shopping_list.id),
        headers=unique_user.token,
    )
    updated_list = ShoppingListOut.model_validate_json(response.content)
    assert len(updated_list.list_items) == 0


def test_shopping_list_extras(
    api_client: TestClient,
    unique_user: TestUser,
):
    key_str_1 = random_string()
    val_str_1 = random_string()

    key_str_2 = random_string()
    val_str_2 = random_string()

    # create a list with extras
    new_list_data: dict = {"name": random_string()}
    new_list_data["extras"] = {key_str_1: val_str_1}

    response = api_client.post(api_routes.households_shopping_lists, json=new_list_data, headers=unique_user.token)
    list_as_json = utils.assert_deserialize(response, 201)

    # make sure the extra persists
    extras = list_as_json["extras"]
    assert key_str_1 in extras
    assert extras[key_str_1] == val_str_1

    # add more extras to the list
    list_as_json["extras"][key_str_2] = val_str_2

    response = api_client.put(
        api_routes.households_shopping_lists_item_id(list_as_json["id"]),
        json=list_as_json,
        headers=unique_user.token,
    )
    list_as_json = utils.assert_deserialize(response, 200)

    # make sure both the new extra and original extra persist
    extras = list_as_json["extras"]
    assert key_str_1 in extras
    assert key_str_2 in extras
    assert extras[key_str_1] == val_str_1
    assert extras[key_str_2] == val_str_2


def test_modify_shopping_list_items_updates_shopping_list(
    api_client: TestClient, unique_user: TestUser, shopping_lists: list[ShoppingListOut]
):
    shopping_list = random.choice(shopping_lists)
    last_update_at = shopping_list.updated_at
    assert last_update_at

    # Create
    new_item_data = {"note": random_string(), "shopping_list_id": str(shopping_list.id)}
    response = api_client.post(api_routes.households_shopping_items, json=new_item_data, headers=unique_user.token)
    data = assert_deserialize(response, 201)
    updated_list = ShoppingListOut.model_validate_json(
        api_client.get(
            api_routes.households_shopping_lists_item_id(shopping_list.id), headers=unique_user.token
        ).content
    )
    assert updated_list and updated_list.updated_at
    assert updated_list.updated_at > last_update_at
    last_update_at = updated_list.updated_at

    list_item_id = data["createdItems"][0]["id"]
    list_item = ShoppingListItemOut.model_validate_json(
        api_client.get(api_routes.households_shopping_items_item_id(list_item_id), headers=unique_user.token).content
    )
    assert list_item

    # Update
    list_item.note = random_string()
    response = api_client.put(
        api_routes.households_shopping_items_item_id(list_item_id),
        json=utils.jsonify(list_item.cast(ShoppingListItemUpdate).model_dump()),
        headers=unique_user.token,
    )
    assert response.status_code == 200
    updated_list = ShoppingListOut.model_validate_json(
        api_client.get(
            api_routes.households_shopping_lists_item_id(shopping_list.id), headers=unique_user.token
        ).content
    )
    assert updated_list and updated_list.updated_at
    assert updated_list.updated_at > last_update_at
    last_update_at = updated_list.updated_at

    # Delete
    response = api_client.delete(
        api_routes.households_shopping_items_item_id(list_item_id),
        headers=unique_user.token,
    )
    assert response.status_code == 200
    updated_list = ShoppingListOut.model_validate_json(
        api_client.get(
            api_routes.households_shopping_lists_item_id(shopping_list.id), headers=unique_user.token
        ).content
    )
    assert updated_list and updated_list.updated_at
    assert updated_list.updated_at > last_update_at


def test_bulk_modify_shopping_list_items_updates_shopping_list(
    api_client: TestClient, unique_user: TestUser, shopping_lists: list[ShoppingListOut]
):
    shopping_list = random.choice(shopping_lists)
    last_update_at = shopping_list.updated_at
    assert last_update_at

    # Create
    new_item_data = [
        {"note": random_string(), "shopping_list_id": str(shopping_list.id)} for _ in range(random_int(3, 5))
    ]
    response = api_client.post(
        api_routes.households_shopping_items_create_bulk,
        json=new_item_data,
        headers=unique_user.token,
    )
    data = assert_deserialize(response, 201)
    updated_list = ShoppingListOut.model_validate_json(
        api_client.get(
            api_routes.households_shopping_lists_item_id(shopping_list.id), headers=unique_user.token
        ).content
    )
    assert updated_list and updated_list.updated_at
    assert updated_list.updated_at > last_update_at
    last_update_at = updated_list.updated_at

    # Update
    list_item_ids = [item["id"] for item in data["createdItems"]]
    list_items: list[ShoppingListItemOut] = []
    for list_item_id in list_item_ids:
        list_item = ShoppingListItemOut.model_validate_json(
            api_client.get(
                api_routes.households_shopping_items_item_id(list_item_id), headers=unique_user.token
            ).content
        )
        assert list_item
        assert list_item
        list_item.note = random_string()
        list_items.append(list_item)

    payload = [utils.jsonify(list_item.cast(ShoppingListItemUpdateBulk).model_dump()) for list_item in list_items]
    response = api_client.put(api_routes.households_shopping_items, json=payload, headers=unique_user.token)
    assert response.status_code == 200
    updated_list = ShoppingListOut.model_validate_json(
        api_client.get(
            api_routes.households_shopping_lists_item_id(shopping_list.id), headers=unique_user.token
        ).content
    )
    assert updated_list and updated_list.updated_at
    assert updated_list.updated_at > last_update_at
    last_update_at = updated_list.updated_at

    # Delete
    response = api_client.delete(
        api_routes.households_shopping_items,
        params={"ids": [str(list_item.id) for list_item in list_items]},
        headers=unique_user.token,
    )
    assert response.status_code == 200
    updated_list = ShoppingListOut.model_validate_json(
        api_client.get(
            api_routes.households_shopping_lists_item_id(shopping_list.id), headers=unique_user.token
        ).content
    )
    assert updated_list and updated_list.updated_at
    assert updated_list.updated_at > last_update_at


def test_shopping_lists_add_recipe_on_hand_food(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_lists: list[ShoppingListOut],
):
    shopping_list = random.choice(shopping_lists)
    database = unique_user.repos

    household = database.households.get_by_slug_or_id(unique_user.household_id)
    assert household
    on_hand_food = database.ingredient_foods.create(
        IngredientFoodSave(
            name=random_string(10),
            group_id=unique_user.group_id,
            households_with_ingredient_food=[household.slug],
        )
    )
    other_food = database.ingredient_foods.create(
        IngredientFoodSave(name=random_string(10), group_id=unique_user.group_id)
    )
    recipe: RecipeOut = database.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            recipe_ingredient=[
                RecipeIngredient(note=random_string(10), food=on_hand_food, quantity=1),
                RecipeIngredient(note=random_string(10), food=other_food, quantity=1),
            ],
        )
    )

    # without explicit ingredients, on hand foods are left off the list
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(shopping_list.id),
        json=utils.jsonify([ShoppingListAddRecipeParamsBulk(recipe_id=recipe.id).model_dump()]),
        headers=unique_user.token,
    )
    assert response.status_code == 200

    response = api_client.get(api_routes.households_shopping_lists_item_id(shopping_list.id), headers=unique_user.token)
    as_json = utils.assert_deserialize(response, 200)
    assert len(as_json["listItems"]) == 1
    assert as_json["listItems"][0]["foodId"] == str(other_food.id)

    # explicitly selected ingredients are added even if the food is on hand
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(shopping_list.id),
        json=utils.jsonify(
            [
                ShoppingListAddRecipeParamsBulk(
                    recipe_id=recipe.id, recipe_ingredients=recipe.recipe_ingredient
                ).model_dump()
            ]
        ),
        headers=unique_user.token,
    )
    assert response.status_code == 200

    response = api_client.get(api_routes.households_shopping_lists_item_id(shopping_list.id), headers=unique_user.token)
    as_json = utils.assert_deserialize(response, 200)
    food_ids = {item["foodId"] for item in as_json["listItems"]}
    assert food_ids == {str(on_hand_food.id), str(other_food.id)}


def test_shopping_lists_add_recipe_from_other_group_is_rejected(
    api_client: TestClient,
    unique_user: TestUser,
    g2_user: TestUser,
    shopping_lists: list[ShoppingListOut],
):
    foreign_recipe = g2_user.repos.recipes.create(
        RecipeDraft(
            user_id=g2_user.user_id,
            group_id=g2_user.group_id,
            name=random_string(10),
            recipe_ingredient=[RecipeIngredient(quantity=1, note="Ingredient 1")],
        )
    )
    target_list = shopping_lists[0]

    payload = [
        {
            "recipeId": str(foreign_recipe.id),
            "recipeIncrementQuantity": 1,
            "recipeIngredients": [{"quantity": 1, "note": "Ingredient 1"}],
        }
    ]
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(target_list.id),
        json=payload,
        headers=unique_user.token,
    )
    assert response.status_code == 404

    response = api_client.get(
        api_routes.households_shopping_lists_item_id(target_list.id),
        headers=unique_user.token,
    )
    persisted = utils.assert_deserialize(response, 200)
    assert persisted["recipeReferences"] == []
    assert persisted["listItems"] == []


@pytest.mark.parametrize("use_bulk_route", [False, True])
def test_shopping_list_item_update_without_recipe_refs_keeps_them(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_list: ShoppingListOut,
    recipe_ingredient_only: RecipeOut,
    use_bulk_route: bool,
):
    recipe = recipe_ingredient_only
    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(shopping_list.id),
        json=utils.jsonify([ShoppingListAddRecipeParamsBulk(recipe_id=recipe.id).model_dump()]),
        headers=unique_user.token,
    )
    shopping_list_json = utils.assert_deserialize(response, 200)
    item = shopping_list_json["listItems"][0]

    def update_item(checked: bool, **kwargs) -> dict:
        body = {key: item[key] for key in ("shoppingListId", "quantity", "note", "foodId")}
        body.update(checked=checked, **kwargs)
        if use_bulk_route:
            response = api_client.put(
                api_routes.households_shopping_items, json=[{**body, "id": item["id"]}], headers=unique_user.token
            )
        else:
            response = api_client.put(
                api_routes.households_shopping_items_item_id(item["id"]), json=body, headers=unique_user.token
            )
        return utils.assert_deserialize(response, 200)["updatedItems"][0]

    # check and uncheck the item without sending its recipe refs
    for checked in (True, False):
        refs = update_item(checked)["recipeReferences"]
        assert [(ref["recipeId"], ref["recipeQuantity"], ref["recipeScale"]) for ref in refs] == [
            (ref["recipeId"], ref["recipeQuantity"], ref["recipeScale"]) for ref in item["recipeReferences"]
        ]

    response = api_client.get(api_routes.households_shopping_lists_item_id(shopping_list.id), headers=unique_user.token)
    shopping_list_json = utils.assert_deserialize(response, 200)
    assert [ref["recipeId"] for ref in shopping_list_json["recipeReferences"]] == [str(recipe.id)]

    # an explicit empty list still clears the refs
    assert update_item(False, recipeReferences=[])["recipeReferences"] == []
