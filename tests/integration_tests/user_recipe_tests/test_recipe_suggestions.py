import random
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from mealie.db.models.recipe.recipe import RecipeModel
from mealie.schema.recipe.recipe import RecipeDraft, RecipeOut
from mealie.schema.recipe.recipe_ingredient import (
    IngredientFoodOut,
    IngredientFoodSave,
    IngredientFoodSubstitutionCreate,
    RecipeIngredient,
    RecipeIngredientSubstitution,
)
from mealie.schema.recipe.recipe_organizers import CategoryOut, ToolOut, ToolSave
from mealie.schema.recipe.recipe_settings import RecipeSettings
from tests.utils import api_routes
from tests.utils.factories import random_int, random_string
from tests.utils.fixture_schemas import TestUser


def create_food(user: TestUser, on_hand: bool = False):
    if on_hand:
        household = user.repos.households.get_by_slug_or_id(user.household_id)
        assert household
        households = [household.slug]
    else:
        households = []

    return user.repos.ingredient_foods.create(
        IngredientFoodSave(
            id=uuid4(), name=random_string(), group_id=user.group_id, households_with_ingredient_food=households
        )
    )


def create_tool(user: TestUser, on_hand: bool = False):
    if on_hand:
        household = user.repos.households.get_by_slug_or_id(user.household_id)
        assert household
        households = [household.slug]
    else:
        households = []

    return user.repos.tools.create(
        ToolSave(
            id=uuid4(), name=random_string(), group_id=user.group_id, on_hand=on_hand, households_with_tool=households
        )
    )


def create_recipe(
    user: TestUser,
    *,
    foods: list[IngredientFoodOut] | None = None,
    tools: list[ToolOut] | None = None,
    **kwargs,
):
    if foods:
        ingredients = [RecipeIngredient(food_id=food.id, food=food) for food in foods]
    else:
        ingredients = []

    recipe = user.repos.recipes.create(
        RecipeDraft(
            user_id=user.user_id,
            group_id=user.group_id,
            name=kwargs.pop("name", random_string()),
            recipe_ingredient=ingredients,
            tools=tools or [],
            settings=RecipeSettings(),
            **kwargs,
        )
    )

    return recipe


@pytest.fixture(scope="module", autouse=True)
def base_recipes(unique_user: TestUser, h2_user: TestUser):
    """Background recipes for the suggestion queries to filter out; no test asserts on them."""
    for user in [unique_user, h2_user]:
        for _ in range(10):
            create_recipe(
                user,
                foods=[create_food(user) for _ in range(random_int(5, 10))],
                tools=[create_tool(user) for _ in range(random_int(5, 10))],
            )


@pytest.mark.parametrize("filter_foods", [True, False])
@pytest.mark.parametrize("filter_tools", [True, False])
def test_suggestion_filter(api_client: TestClient, unique_user: TestUser, filter_foods: bool, filter_tools: bool):
    create_params: dict = {}
    api_params: dict = {"maxMissingFoods": 0, "maxMissingTools": 0, "limit": 10}
    if filter_foods:
        known_food = create_food(unique_user)
        create_params["foods"] = [known_food]
        api_params["foods"] = [str(known_food.id)]
    if filter_tools:
        known_tool = create_tool(unique_user)
        create_params["tools"] = [known_tool]
        api_params["tools"] = [str(known_tool.id)]
    if not filter_foods and not filter_tools:
        # this case has no filters, so it turns off the On Hand foods
        api_params["includeFoodsOnHand"] = False

    recipes = [create_recipe(unique_user, **create_params) for _ in range(3)]
    try:
        expected_recipe_ids = {str(recipe.id) for recipe in recipes if recipe.id}
        response = api_client.get(api_routes.recipes_suggestions, params=api_params, headers=unique_user.token)
        response.raise_for_status()
        data = response.json()

        if not filter_foods and not filter_tools:
            assert len(data["items"]) == 10
        else:
            assert len(data["items"]) == 3
            for item in data["items"]:
                assert item["recipe"]["id"] in expected_recipe_ids
                assert item["missingFoods"] == []
                assert item["missingTools"] == []
    finally:
        for recipe in recipes:
            unique_user.repos.recipes.delete(recipe.slug)


def test_food_suggestion_filter_with_max(api_client: TestClient, unique_user: TestUser):
    food_1, food_2, food_3, food_4 = (create_food(unique_user) for _ in range(4))
    recipe_exact = create_recipe(unique_user, foods=[food_1])
    recipe_missing_one = create_recipe(unique_user, foods=[food_1, food_2])
    recipe_missing_two = create_recipe(unique_user, foods=[food_1, food_2, food_3])
    recipe_missing_three = create_recipe(unique_user, foods=[food_1, food_2, food_3, food_4])

    try:
        response = api_client.get(
            api_routes.recipes_suggestions,
            params={"maxMissingFoods": 1, "includeFoodsOnHand": False, "foods": [str(food_1.id)]},
            headers=unique_user.token,
        )
        response.raise_for_status()
        data = response.json()
        fetched_recipe_ids = {item["recipe"]["id"] for item in data["items"]}
        assert set(fetched_recipe_ids) == {str(recipe_exact.id), str(recipe_missing_one.id)}
        for item in data["items"]:
            missing_food_ids = [food["id"] for food in item["missingFoods"]]
            if item["recipe"]["id"] == str(recipe_exact.id):
                assert missing_food_ids == []
            else:
                assert missing_food_ids == [str(food_2.id)]

    finally:
        for recipe in [recipe_exact, recipe_missing_one, recipe_missing_two, recipe_missing_three]:
            unique_user.repos.recipes.delete(recipe.slug)


def test_tool_suggestion_filter_with_max(api_client: TestClient, unique_user: TestUser):
    tool_1, tool_2, tool_3, tool_4 = (create_tool(unique_user) for _ in range(4))
    recipe_exact = create_recipe(unique_user, tools=[tool_1])
    recipe_missing_one = create_recipe(unique_user, tools=[tool_1, tool_2])
    recipe_missing_two = create_recipe(unique_user, tools=[tool_1, tool_2, tool_3])
    recipe_missing_three = create_recipe(unique_user, tools=[tool_1, tool_2, tool_3, tool_4])

    try:
        response = api_client.get(
            api_routes.recipes_suggestions,
            params={"maxMissingTools": 1, "includeToolsOnHand": False, "tools": [str(tool_1.id)]},
            headers=unique_user.token,
        )
        response.raise_for_status()

        data = response.json()
        fetched_recipe_ids = {item["recipe"]["id"] for item in data["items"]}
        assert set(fetched_recipe_ids) == {str(recipe_exact.id), str(recipe_missing_one.id)}
        for item in data["items"]:
            missing_tool_ids = [tool["id"] for tool in item["missingTools"]]
            if item["recipe"]["id"] == str(recipe_exact.id):
                assert missing_tool_ids == []
            else:
                assert missing_tool_ids == [str(tool_2.id)]

    finally:
        for recipe in [recipe_exact, recipe_missing_one, recipe_missing_two, recipe_missing_three]:
            unique_user.repos.recipes.delete(recipe.slug)


def test_ignore_empty_food_filter(api_client: TestClient, unique_user: TestUser):
    known_tool = create_tool(unique_user)
    recipe = create_recipe(
        unique_user, foods=[create_food(unique_user) for _ in range(random_int(3, 5))], tools=[known_tool]
    )

    try:
        response = api_client.get(
            api_routes.recipes_suggestions,
            params={"maxMissingFoods": 0, "maxMissingTools": 0, "tools": [str(known_tool.id)]},
            headers=unique_user.token,
        )
        response.raise_for_status()

        data = response.json()
        assert len(data["items"]) == 1
        item = data["items"][0]
        assert item["recipe"]["id"] == str(recipe.id)
        assert item["missingFoods"] == []
        assert item["missingTools"] == []

    finally:
        unique_user.repos.recipes.delete(recipe.slug)


def test_ignore_empty_tool_filter(api_client: TestClient, unique_user: TestUser):
    known_food = create_food(unique_user)
    recipe = create_recipe(
        unique_user, foods=[known_food], tools=[create_tool(unique_user) for _ in range(random_int(3, 5))]
    )

    try:
        response = api_client.get(
            api_routes.recipes_suggestions,
            params={"maxMissingFoods": 0, "maxMissingTools": 0, "foods": [str(known_food.id)]},
            headers=unique_user.token,
        )
        response.raise_for_status()

        data = response.json()
        assert len(data["items"]) == 1
        item = data["items"][0]
        assert item["recipe"]["id"] == str(recipe.id)
        assert item["missingFoods"] == []
        assert item["missingTools"] == []

    finally:
        unique_user.repos.recipes.delete(recipe.slug)


@pytest.mark.parametrize("include_on_hand", [True, False])
def test_include_foods_on_hand(api_client: TestClient, unique_user: TestUser, include_on_hand: bool):
    on_hand_food = create_food(unique_user, on_hand=True)
    off_hand_food = create_food(unique_user, on_hand=False)
    recipe = create_recipe(unique_user, foods=[on_hand_food, off_hand_food])

    try:
        response = api_client.get(
            api_routes.recipes_suggestions,
            params={
                "maxMissingFoods": 0,
                "maxMissingTools": 0,
                "includeFoodsOnHand": include_on_hand,
                "foods": [str(off_hand_food.id)],
            },
            headers=unique_user.token,
        )
        response.raise_for_status()

        data = response.json()
        if not include_on_hand:
            assert len(data["items"]) == 0
        else:
            assert len(data["items"]) == 1
            item = data["items"][0]
            assert item["recipe"]["id"] == str(recipe.id)
            assert item["missingFoods"] == []

    finally:
        unique_user.repos.recipes.delete(recipe.slug)


@pytest.mark.parametrize("include_on_hand", [True, False])
def test_include_tools_on_hand(api_client: TestClient, unique_user: TestUser, include_on_hand: bool):
    on_hand_tool = create_tool(unique_user, on_hand=True)
    off_hand_tool = create_tool(unique_user, on_hand=False)
    recipe = create_recipe(unique_user, tools=[on_hand_tool, off_hand_tool])

    try:
        response = api_client.get(
            api_routes.recipes_suggestions,
            params={
                "maxMissingFoods": 0,
                "maxMissingTools": 0,
                "includeToolsOnHand": include_on_hand,
                "tools": [str(off_hand_tool.id)],
            },
            headers=unique_user.token,
        )
        response.raise_for_status()

        data = response.json()
        if not include_on_hand:
            assert len(data["items"]) == 0
        else:
            assert len(data["items"]) == 1
            item = data["items"][0]
            assert item["recipe"]["id"] == str(recipe.id)
            assert item["missingTools"] == []

    finally:
        unique_user.repos.recipes.delete(recipe.slug)


def test_exclude_recipes_with_no_foods(api_client: TestClient, unique_user: TestUser):
    known_food = create_food(unique_user)
    recipe_with_foods = create_recipe(unique_user, foods=[known_food])
    recipe_without_foods = create_recipe(unique_user, foods=[])

    try:
        response = api_client.get(
            api_routes.recipes_suggestions,
            params={"maxMissingFoods": 0, "maxMissingTools": 0, "foods": [str(known_food.id)]},
            headers=unique_user.token,
        )
        response.raise_for_status()

        data = response.json()
        assert {item["recipe"]["id"] for item in data["items"]} == {str(recipe_with_foods.id)}
        for item in data["items"]:
            assert item["missingFoods"] == []

    finally:
        for recipe in [recipe_with_foods, recipe_without_foods]:
            unique_user.repos.recipes.delete(recipe.slug)


def test_include_recipes_with_no_tools(api_client: TestClient, unique_user: TestUser):
    known_tool = create_tool(unique_user)
    recipe_with_tools = create_recipe(unique_user, tools=[known_tool])
    recipe_without_tools = create_recipe(unique_user, tools=[])

    try:
        response = api_client.get(
            api_routes.recipes_suggestions,
            params={"maxMissingFoods": 0, "maxMissingTools": 0, "tools": [str(known_tool.id)]},
            headers=unique_user.token,
        )
        response.raise_for_status()

        data = response.json()
        assert {item["recipe"]["id"] for item in data["items"]} == {
            str(recipe_with_tools.id),
            str(recipe_without_tools.id),
        }
        for item in data["items"]:
            assert item["missingTools"] == []

    finally:
        for recipe in [recipe_with_tools, recipe_without_tools]:
            unique_user.repos.recipes.delete(recipe.slug)


def test_exclude_recipes_with_no_user_foods(api_client: TestClient, unique_user: TestUser):
    known_food = create_food(unique_user)
    food_on_hand = create_food(unique_user, on_hand=True)
    recipe_with_user_food = create_recipe(unique_user, foods=[known_food])
    recipe_with_on_hand_food = create_recipe(unique_user, foods=[food_on_hand])

    try:
        response = api_client.get(
            api_routes.recipes_suggestions,
            params={"maxMissingFoods": 10, "includeFoodsOnHand": True, "foods": [str(known_food.id)]},
            headers=unique_user.token,
        )
        response.raise_for_status()

        data = response.json()
        assert {item["recipe"]["id"] for item in data["items"]} == {str(recipe_with_user_food.id)}
        assert data["items"][0]["missingFoods"] == []

    finally:
        for recipe in [recipe_with_user_food, recipe_with_on_hand_food]:
            unique_user.repos.recipes.delete(recipe.slug)


def test_recipe_order(api_client: TestClient, unique_user: TestUser):
    user_food_1, user_food_2, other_food_1, other_food_2, other_food_3 = (create_food(unique_user) for _ in range(5))
    user_tool_1, other_tool_1, other_tool_2 = (create_tool(unique_user) for _ in range(3))
    food_on_hand = create_food(unique_user, on_hand=True)

    recipe_lambdas = [
        # No missing tools or foods
        (0, lambda: create_recipe(unique_user, tools=[user_tool_1], foods=[user_food_1])),
        # No missing tools, one missing food
        (1, lambda: create_recipe(unique_user, tools=[user_tool_1], foods=[user_food_1, other_food_1])),
        # One missing tool, no missing foods
        (2, lambda: create_recipe(unique_user, tools=[user_tool_1, other_tool_1], foods=[user_food_1])),
        # One missing tool, one missing food
        (3, lambda: create_recipe(unique_user, tools=[user_tool_1, other_tool_1], foods=[user_food_1, other_food_1])),
        # Two missing tools, two missing foods, two user foods
        (
            4,
            lambda: create_recipe(
                unique_user,
                tools=[user_tool_1, other_tool_1, other_tool_2],
                foods=[user_food_1, user_food_2, other_food_1, other_food_2],
            ),
        ),
        # Two missing tools, two missing foods, one user food
        (
            5,
            lambda: create_recipe(
                unique_user,
                tools=[user_tool_1, other_tool_1, other_tool_2],
                foods=[user_food_1, other_food_1, other_food_2],
            ),
        ),
        # Two missing tools, three missing foods, two user foods, don't include food on hand
        (
            6,
            lambda: create_recipe(
                unique_user,
                tools=[user_tool_1, other_tool_1, other_tool_2],
                foods=[user_food_1, user_food_2, other_food_1, other_food_2, other_food_3],
            ),
        ),
        # Two missing tools, three missing foods, one user food, include food on hand
        (
            7,
            lambda: create_recipe(
                unique_user,
                tools=[user_tool_1, other_tool_1, other_tool_2],
                foods=[food_on_hand, user_food_1, other_food_1, other_food_2, other_food_3],
            ),
        ),
    ]

    # create recipes in a random order
    random.shuffle(recipe_lambdas)
    recipe_tuples: list[tuple[int, RecipeOut]] = []
    for i, recipe_lambda in recipe_lambdas:
        recipe_tuples.append((i, recipe_lambda()))

    recipe_tuples.sort(key=lambda x: x[0])
    recipes = [recipe_tuple[1] for recipe_tuple in recipe_tuples]

    try:
        response = api_client.get(
            api_routes.recipes_suggestions,
            params={
                "maxMissingFoods": 3,
                "maxMissingTools": 3,
                "includeFoodsOnHand": True,
                "includeToolsOnHand": True,
                "limit": 10,
                "foods": [str(user_food_1.id), str(user_food_2.id)],
                "tools": [str(user_tool_1.id)],
            },
            headers=unique_user.token,
        )
        response.raise_for_status()

        data = response.json()
        assert len(data["items"]) == len(recipes)
        for i, (item, recipe) in enumerate(zip(data["items"], recipes, strict=True)):
            try:
                assert item["recipe"]["id"] == str(recipe.id)
            except AssertionError as e:
                raise AssertionError(f"Recipe in position {i} was incorrect") from e

    finally:
        for recipe in recipes:
            unique_user.repos.recipes.delete(recipe.slug)


def test_respect_user_sort(api_client: TestClient, unique_user: TestUser):
    known_food = create_food(unique_user)

    # Create recipes with names A, B, C, D out of order
    recipe_b = create_recipe(unique_user, foods=[known_food], name="B")
    recipe_c = create_recipe(unique_user, foods=[known_food, create_food(unique_user)], name="C")
    recipe_a = create_recipe(unique_user, foods=[known_food, create_food(unique_user)], name="A")
    recipe_d = create_recipe(unique_user, foods=[known_food, create_food(unique_user)], name="D")

    try:
        response = api_client.get(
            api_routes.recipes_suggestions,
            params={"maxMissingFoods": 1, "foods": [str(known_food.id)], "orderBy": "name", "orderDirection": "desc"},
            headers=unique_user.token,
        )
        response.raise_for_status()

        data = response.json()
        assert len(data["items"]) == 4

        # "B" should come first because it matches all foods, even though the user sort would put it last
        assert [item["recipe"]["name"] for item in data["items"]] == ["B", "D", "C", "A"]

    finally:
        for recipe in [recipe_a, recipe_b, recipe_c, recipe_d]:
            unique_user.repos.recipes.delete(recipe.slug)


def test_limit_param(api_client: TestClient, unique_user: TestUser):
    known_food = create_food(unique_user)
    limit = random_int(12, 20)
    recipes = [create_recipe(unique_user, foods=[known_food]) for _ in range(limit)]

    try:
        response = api_client.get(
            api_routes.recipes_suggestions,
            params={"maxMissingFoods": 0, "foods": [str(known_food.id)], "limit": limit},
            headers=unique_user.token,
        )
        response.raise_for_status()
        assert len(response.json()["items"]) == limit

    finally:
        for recipe in recipes:
            unique_user.repos.recipes.delete(recipe.slug)


def test_query_filter(api_client: TestClient, unique_user: TestUser):
    known_food = create_food(unique_user)
    recipes_with_prefix = [
        create_recipe(unique_user, foods=[known_food], name=f"MY_PREFIX{random_string()}") for _ in range(10)
    ]
    recipes_without_prefix = [
        create_recipe(unique_user, foods=[known_food], name=f"MY_OTHER_PREFIX{random_string()}") for _ in range(10)
    ]

    try:
        response = api_client.get(
            api_routes.recipes_suggestions,
            params={"maxMissingFoods": 0, "foods": [str(known_food.id)], "queryFilter": 'name LIKE "MY_PREFIX%"'},
            headers=unique_user.token,
        )
        response.raise_for_status()
        assert len(response.json()["items"]) == len(recipes_with_prefix)
        assert {item["recipe"]["id"] for item in response.json()["items"]} == {
            str(recipe.id) for recipe in recipes_with_prefix
        }

    finally:
        for recipe in recipes_with_prefix + recipes_without_prefix:
            unique_user.repos.recipes.delete(recipe.slug)


def test_query_filter_last_made(
    api_client: TestClient, unique_user: TestUser, h2_user: TestUser, recipe_categories: list[CategoryOut]
):
    known_food = create_food(unique_user)
    category, other_category, _ = recipe_categories
    recent_recipe = create_recipe(unique_user, foods=[known_food], recipe_category=[category.model_dump()])
    older_recipe = create_recipe(unique_user, foods=[known_food], recipe_category=[category.model_dump()])
    unmade_recipe = create_recipe(unique_user, foods=[known_food], recipe_category=[category.model_dump()])
    other_recipe = create_recipe(unique_user, foods=[known_food], recipe_category=[other_category.model_dump()])

    now = datetime.now(UTC)
    recent_time = (now - timedelta(days=3)).isoformat()
    older_time = (now - timedelta(days=45)).isoformat()

    try:
        # Simulate legacy values that contradict the household's timestamps.
        unique_user.repos.session.execute(
            sa.update(RecipeModel).where(RecipeModel.id == recent_recipe.id).values(last_made=now - timedelta(days=62))
        )
        unique_user.repos.session.execute(
            sa.update(RecipeModel).where(RecipeModel.id == older_recipe.id).values(last_made=now - timedelta(days=3))
        )
        unique_user.repos.session.commit()

        response = api_client.patch(
            api_routes.recipes_slug_last_made(recent_recipe.slug),
            json={"timestamp": recent_time},
            headers=unique_user.token,
        )
        response.raise_for_status()

        response = api_client.patch(
            api_routes.recipes_slug_last_made(older_recipe.slug),
            json={"timestamp": older_time},
            headers=unique_user.token,
        )
        response.raise_for_status()

        # The older and never-made recipes must also match the requested category.
        response = api_client.get(
            api_routes.recipes_suggestions,
            params={
                "maxMissingFoods": 0,
                "foods": [str(known_food.id)],
                "queryFilter": f'recipe_category.id IN ["{category.id}"] AND last_made <= $NOW-30d',
            },
            headers=unique_user.token,
        )
        response.raise_for_status()
        assert {item["recipe"]["id"] for item in response.json()["items"]} == {
            str(older_recipe.id),
            str(unmade_recipe.id),
        }

        # Filter for recipes made within the last 10 days: should only include recent_recipe for unique_user
        response = api_client.get(
            api_routes.recipes_suggestions,
            params={
                "maxMissingFoods": 0,
                "foods": [str(known_food.id)],
                "queryFilter": "last_made >= $NOW-10d",
            },
            headers=unique_user.token,
        )
        response.raise_for_status()
        assert {item["recipe"]["id"] for item in response.json()["items"]} == {str(recent_recipe.id)}

        # Neither the first household's recent timestamp nor the recent legacy value applies here.
        response = api_client.get(
            api_routes.recipes_suggestions,
            params={
                "maxMissingFoods": 0,
                "foods": [str(known_food.id)],
                "queryFilter": "last_made >= $NOW-10d",
            },
            headers=h2_user.token,
        )
        response.raise_for_status()
        assert response.json()["items"] == []

    finally:
        for recipe in [recent_recipe, older_recipe, unmade_recipe, other_recipe]:
            unique_user.repos.recipes.delete(recipe.slug)


def test_include_cross_household_recipes(api_client: TestClient, unique_user: TestUser, h2_user: TestUser):
    known_food = create_food(unique_user)
    recipe = create_recipe(unique_user, foods=[known_food])
    other_recipe = create_recipe(h2_user, foods=[known_food])

    try:
        response = api_client.get(
            api_routes.recipes_suggestions,
            params={"maxMissingFoods": 0, "foods": [str(known_food.id)]},
            headers=h2_user.token,
        )
        response.raise_for_status()
        data = response.json()
        assert len(data["items"]) == 2
        assert {item["recipe"]["id"] for item in data["items"]} == {str(recipe.id), str(other_recipe.id)}

    finally:
        unique_user.repos.recipes.delete(recipe.slug)
        h2_user.repos.recipes.delete(other_recipe.slug)


def test_respect_cross_household_on_hand_food(api_client: TestClient, unique_user: TestUser, h2_user: TestUser):
    on_hand_food = create_food(unique_user, on_hand=True)  # only on-hand for unique_user
    other_food = create_food(unique_user)

    recipe = create_recipe(unique_user, foods=[on_hand_food, other_food])
    try:
        response = api_client.get(
            api_routes.recipes_suggestions,
            params={"maxMissingFoods": 0, "foods": [str(other_food.id)]},
            headers=unique_user.token,
        )
        response.raise_for_status()
        data = response.json()
        assert len(data["items"]) == 1
        assert data["items"][0]["recipe"]["id"] == str(recipe.id)

        response = api_client.get(
            api_routes.recipes_suggestions,
            params={"maxMissingFoods": 0, "foods": [str(other_food.id)]},
            headers=h2_user.token,
        )
        response.raise_for_status()
        data = response.json()
        assert len(data["items"]) == 0

    finally:
        unique_user.repos.recipes.delete(recipe.slug)


def test_respect_cross_household_on_hand_tool(api_client: TestClient, unique_user: TestUser, h2_user: TestUser):
    on_hand_tool = create_tool(unique_user, on_hand=True)  # only on-hand for unique_user
    other_tool = create_tool(unique_user)

    recipe = create_recipe(unique_user, tools=[on_hand_tool, other_tool])
    try:
        response = api_client.get(
            api_routes.recipes_suggestions,
            params={"maxMissingTools": 0, "tools": [str(other_tool.id)]},
            headers=unique_user.token,
        )
        response.raise_for_status()
        data = response.json()
        assert len(data["items"]) == 1
        assert data["items"][0]["recipe"]["id"] == str(recipe.id)

        response = api_client.get(
            api_routes.recipes_suggestions,
            params={"maxMissingTools": 0, "tools": [str(other_tool.id)]},
            headers=h2_user.token,
        )
        response.raise_for_status()
        data = response.json()
        assert len(data["items"]) == 0

    finally:
        unique_user.repos.recipes.delete(recipe.slug)


def set_food_substitutions(user: TestUser, food: IngredientFoodOut, substitutions: list) -> IngredientFoodOut:
    return user.repos.ingredient_foods.update(
        food.id,
        IngredientFoodSave(
            id=food.id,
            name=food.name,
            group_id=user.group_id,
            substitutions=substitutions,
        ),
    )


def create_recipe_with_ingredient_substitutions(user: TestUser, food: IngredientFoodOut, substitutions: list):
    return user.repos.recipes.create(
        RecipeDraft(
            user_id=user.user_id,
            group_id=user.group_id,
            name=random_string(),
            recipe_ingredient=[RecipeIngredient(food_id=food.id, food=food, substitutions=substitutions)],
            settings=RecipeSettings(),
        )
    )


def suggestion_items(api_client: TestClient, user: TestUser, food_ids: list[str], **overrides) -> list[dict]:
    params: dict = {
        "foods": food_ids,
        "includeFoodsOnHand": False,
        "includeToolsOnHand": False,
        "limit": 50,
    }
    params.update(overrides)

    response = api_client.get(api_routes.recipes_suggestions, params=params, headers=user.token)
    response.raise_for_status()
    return response.json()["items"]


@pytest.mark.parametrize("include_substitutions", [True, False])
def test_food_substitution_satisfies_a_recipe(
    api_client: TestClient, unique_user: TestUser, include_substitutions: bool
):
    """The recipe calls for stock, the user has broth, and `stock -> broth` bridges the two."""

    stock = create_food(unique_user)
    broth = create_food(unique_user)
    set_food_substitutions(unique_user, stock, [IngredientFoodSubstitutionCreate(substitute_food_id=broth.id)])

    recipe = create_recipe(unique_user, foods=[stock])
    try:
        items = suggestion_items(api_client, unique_user, [str(broth.id)], includeSubstitutions=include_substitutions)
        found = [item for item in items if item["recipe"]["id"] == str(recipe.id)]

        if not include_substitutions:
            assert found == []
            return

        assert len(found) == 1
        assert found[0]["missingFoods"] == []

        substituted = found[0]["substitutedFoods"]
        assert len(substituted) == 1
        assert substituted[0]["food"]["id"] == str(stock.id)
        assert substituted[0]["substituteFood"]["id"] == str(broth.id)
    finally:
        unique_user.repos.recipes.delete(recipe.slug)


def test_food_substitution_direction_is_not_reversed(api_client: TestClient, unique_user: TestUser):
    """
    `broth -> stock` says broth may be replaced by stock. It does not make a recipe calling for
    stock cookable with broth on hand. A symmetric fixture passes even when this is backwards.
    """

    stock = create_food(unique_user)
    broth = create_food(unique_user)
    set_food_substitutions(unique_user, broth, [IngredientFoodSubstitutionCreate(substitute_food_id=stock.id)])

    recipe = create_recipe(unique_user, foods=[stock])
    try:
        items = suggestion_items(api_client, unique_user, [str(broth.id)])
        assert [item for item in items if item["recipe"]["id"] == str(recipe.id)] == []
    finally:
        unique_user.repos.recipes.delete(recipe.slug)


def test_recipe_level_substitution_satisfies_a_recipe(api_client: TestClient, unique_user: TestUser):
    chicken = create_food(unique_user)
    pork = create_food(unique_user)

    recipe = create_recipe_with_ingredient_substitutions(
        unique_user, chicken, [RecipeIngredientSubstitution(substitute_food_id=pork.id)]
    )
    try:
        items = suggestion_items(api_client, unique_user, [str(pork.id)])
        found = [item for item in items if item["recipe"]["id"] == str(recipe.id)]

        assert len(found) == 1
        assert found[0]["missingFoods"] == []
        assert found[0]["substitutedFoods"][0]["food"]["id"] == str(chicken.id)
        assert found[0]["substitutedFoods"][0]["substituteFood"]["id"] == str(pork.id)
    finally:
        unique_user.repos.recipes.delete(recipe.slug)


def test_note_only_substitution_does_not_suppress_a_food_bearing_one(api_client: TestClient, unique_user: TestUser):
    """
    A note-only substitution has no food to match against. It must be ignored without swallowing
    the food-bearing ones on the same food -- the failure mode a NULL in a NOT IN set produces.
    """

    stock = create_food(unique_user)
    broth = create_food(unique_user)
    set_food_substitutions(
        unique_user,
        stock,
        [
            IngredientFoodSubstitutionCreate(note="water and a bouillon cube"),
            IngredientFoodSubstitutionCreate(substitute_food_id=broth.id),
        ],
    )

    recipe = create_recipe(unique_user, foods=[stock])
    try:
        items = suggestion_items(api_client, unique_user, [str(broth.id)])
        found = [item for item in items if item["recipe"]["id"] == str(recipe.id)]

        assert len(found) == 1
        assert found[0]["substitutedFoods"][0]["substituteFood"]["id"] == str(broth.id)
    finally:
        unique_user.repos.recipes.delete(recipe.slug)


def test_note_only_substitution_alone_never_satisfies(api_client: TestClient, unique_user: TestUser):
    stock = create_food(unique_user)
    other = create_food(unique_user)
    set_food_substitutions(unique_user, stock, [IngredientFoodSubstitutionCreate(note="water and a bouillon cube")])

    recipe = create_recipe(unique_user, foods=[stock])
    try:
        items = suggestion_items(api_client, unique_user, [str(other.id)])
        assert [item for item in items if item["recipe"]["id"] == str(recipe.id)] == []
    finally:
        unique_user.repos.recipes.delete(recipe.slug)


def test_exact_matches_outrank_substitute_matches(api_client: TestClient, unique_user: TestUser):
    """A recipe cookable as written should sort above one that needs a swap."""

    broth = create_food(unique_user)
    stock = create_food(unique_user)
    set_food_substitutions(unique_user, stock, [IngredientFoodSubstitutionCreate(substitute_food_id=broth.id)])

    exact_recipe = create_recipe(unique_user, foods=[broth])
    substituted_recipe = create_recipe(unique_user, foods=[stock])
    try:
        items = suggestion_items(api_client, unique_user, [str(broth.id)])
        ranked = [
            item["recipe"]["id"]
            for item in items
            if item["recipe"]["id"] in {str(exact_recipe.id), str(substituted_recipe.id)}
        ]

        assert ranked == [str(exact_recipe.id), str(substituted_recipe.id)]
    finally:
        for recipe in [exact_recipe, substituted_recipe]:
            unique_user.repos.recipes.delete(recipe.slug)


def nothing_picked_suggestions(api_client: TestClient, user: TestUser, **overrides) -> dict[str, dict]:
    """Get the suggestions for a search with no foods and no tools. Return them by recipe ID."""

    params: dict = {"includeFoodsOnHand": True, "includeToolsOnHand": False, "limit": 50}
    params.update(overrides)

    response = api_client.get(api_routes.recipes_suggestions, params=params, headers=user.token)
    response.raise_for_status()
    return {item["recipe"]["id"]: item for item in response.json()["items"]}


def test_nothing_picked_suggests_from_on_hand_foods(api_client: TestClient, unique_user: TestUser):
    on_hand_food = create_food(unique_user, on_hand=True)
    off_hand_food = create_food(unique_user)
    ready_recipe = create_recipe(unique_user, foods=[on_hand_food])
    almost_recipe = create_recipe(unique_user, foods=[on_hand_food, off_hand_food])

    try:
        items = nothing_picked_suggestions(api_client, unique_user, maxMissingFoods=0)
        assert str(ready_recipe.id) in items
        assert items[str(ready_recipe.id)]["missingFoods"] == []
        assert str(almost_recipe.id) not in items

        items = nothing_picked_suggestions(api_client, unique_user, maxMissingFoods=1)
        assert str(ready_recipe.id) in items
        missing = items[str(almost_recipe.id)]["missingFoods"]
        assert [food["id"] for food in missing] == [str(off_hand_food.id)]
    finally:
        for recipe in [ready_recipe, almost_recipe]:
            unique_user.repos.recipes.delete(recipe.slug)


def test_nothing_picked_excludes_recipes_using_no_on_hand_food(api_client: TestClient, unique_user: TestUser):
    """An ingredient without a food is never missing. Without this rule, such recipes show first."""

    create_food(unique_user, on_hand=True)  # the search needs one or more On Hand foods
    recipe_without_foods = create_recipe(unique_user, foods=[])
    recipe_without_on_hand_foods = create_recipe(unique_user, foods=[create_food(unique_user)])

    try:
        items = nothing_picked_suggestions(api_client, unique_user, maxMissingFoods=10)
        assert str(recipe_without_foods.id) not in items
        assert str(recipe_without_on_hand_foods.id) not in items
    finally:
        for recipe in [recipe_without_foods, recipe_without_on_hand_foods]:
            unique_user.repos.recipes.delete(recipe.slug)


def test_nothing_picked_counts_on_hand_substitutes(api_client: TestClient, unique_user: TestUser):
    """The recipe needs stock. The household has broth. The substitution `stock -> broth` supplies the stock."""

    stock = create_food(unique_user)
    broth = create_food(unique_user, on_hand=True)
    set_food_substitutions(unique_user, stock, [IngredientFoodSubstitutionCreate(substitute_food_id=broth.id)])
    recipe = create_recipe(unique_user, foods=[stock])

    try:
        items = nothing_picked_suggestions(api_client, unique_user, maxMissingFoods=0, includeSubstitutions=True)
        item = items[str(recipe.id)]
        assert item["missingFoods"] == []
        assert [sub["substituteFood"]["id"] for sub in item["substitutedFoods"]] == [str(broth.id)]
    finally:
        unique_user.repos.recipes.delete(recipe.slug)


def test_nothing_picked_ignores_other_households_on_hand(
    api_client: TestClient, unique_user: TestUser, h2_user: TestUser
):
    other_households_food = create_food(h2_user, on_hand=True)
    recipe = create_recipe(unique_user, foods=[other_households_food])

    try:
        items = nothing_picked_suggestions(api_client, unique_user, maxMissingFoods=0)
        assert str(recipe.id) not in items
    finally:
        unique_user.repos.recipes.delete(recipe.slug)


def test_optional_ingredient_ignored_by_default_and_toggleable(api_client: TestClient, unique_user: TestUser):
    required_food = create_food(unique_user)
    optional_food = create_food(unique_user)
    recipe = unique_user.repos.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            household_id=unique_user.household_id,
            name=random_string(),
            recipe_ingredient=[
                RecipeIngredient(quantity=1, food=required_food),
                RecipeIngredient(quantity=1, food=optional_food, optional=True),
            ],
        )
    )

    try:
        # Default ignoreOptionalIngredients=True: missing optional food does not penalize recipe
        items = suggestion_items(api_client, unique_user, [str(required_food.id)], maxMissingFoods=0)
        found = [item for item in items if item["recipe"]["id"] == str(recipe.id)]
        assert len(found) == 1
        assert found[0]["missingFoods"] == []

        # Searching for the optional food still finds the recipe
        items_by_optional = suggestion_items(api_client, unique_user, [str(optional_food.id)], maxMissingFoods=1)
        found_by_optional = [item for item in items_by_optional if item["recipe"]["id"] == str(recipe.id)]
        assert len(found_by_optional) == 1
        assert [f["id"] for f in found_by_optional[0]["missingFoods"]] == [str(required_food.id)]

        # ignoreOptionalIngredients=False counts the optional food as missing
        items_strict = suggestion_items(
            api_client, unique_user, [str(required_food.id)], maxMissingFoods=0, ignoreOptionalIngredients=False
        )
        assert [item for item in items_strict if item["recipe"]["id"] == str(recipe.id)] == []

        items_strict_allow_one = suggestion_items(
            api_client, unique_user, [str(required_food.id)], maxMissingFoods=1, ignoreOptionalIngredients=False
        )
        found_strict = [item for item in items_strict_allow_one if item["recipe"]["id"] == str(recipe.id)]
        assert len(found_strict) == 1
        assert [f["id"] for f in found_strict[0]["missingFoods"]] == [str(optional_food.id)]
    finally:
        unique_user.repos.recipes.delete(recipe.slug)


def test_duplicate_food_optional_and_required_still_reported_missing(api_client: TestClient, unique_user: TestUser):
    have_food = create_food(unique_user)
    dual_food = create_food(unique_user)
    recipe = unique_user.repos.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            household_id=unique_user.household_id,
            name=random_string(),
            recipe_ingredient=[
                RecipeIngredient(quantity=1, food=have_food),
                RecipeIngredient(quantity=1, food=dual_food, optional=True),
                RecipeIngredient(quantity=1, food=dual_food, optional=False),
            ],
        )
    )

    try:
        items = suggestion_items(api_client, unique_user, [str(have_food.id)], maxMissingFoods=1)
        found = [item for item in items if item["recipe"]["id"] == str(recipe.id)]
        assert len(found) == 1
        assert [f["id"] for f in found[0]["missingFoods"]] == [str(dual_food.id)]
    finally:
        unique_user.repos.recipes.delete(recipe.slug)
