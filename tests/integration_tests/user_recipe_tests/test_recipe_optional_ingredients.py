from io import BytesIO

from fastapi.testclient import TestClient
from pypdf import PdfReader

from mealie.schema.recipe.recipe import RecipeDraft
from mealie.schema.recipe.recipe_ingredient import IngredientFoodSave, RecipeIngredient
from tests.utils import api_routes
from tests.utils.factories import random_string
from tests.utils.fixture_schemas import TestUser


def test_optional_ingredient_persists_across_update_and_duplicate(api_client: TestClient, unique_user: TestUser):
    food_req = unique_user.repos.ingredient_foods.create(
        IngredientFoodSave(name=random_string(), group_id=unique_user.group_id)
    )
    food_opt = unique_user.repos.ingredient_foods.create(
        IngredientFoodSave(name=random_string(), group_id=unique_user.group_id)
    )

    recipe = unique_user.repos.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            household_id=unique_user.household_id,
            name=random_string(),
            recipe_ingredient=[
                RecipeIngredient(quantity=1, food=food_req, optional=False),
                RecipeIngredient(quantity=2, food=food_opt, optional=True),
            ],
        )
    )
    dup_slug: str | None = None
    try:
        # Read via API
        get_resp = api_client.get(api_routes.recipes_slug(recipe.slug), headers=unique_user.token)
        assert get_resp.status_code == 200
        ingredients = get_resp.json()["recipeIngredient"]
        assert [ing["optional"] for ing in ingredients] == [False, True]

        # Toggle via PUT update
        body = get_resp.json()
        body["recipeIngredient"][0]["optional"] = True
        body["recipeIngredient"][1]["optional"] = False
        put_resp = api_client.put(api_routes.recipes_slug(recipe.slug), json=body, headers=unique_user.token)
        assert put_resp.status_code == 200
        assert [ing["optional"] for ing in put_resp.json()["recipeIngredient"]] == [True, False]

        # Duplicate preserves optional flags
        dup_resp = api_client.post(
            api_routes.recipes_slug_duplicate(recipe.slug),
            json={"name": random_string()},
            headers=unique_user.token,
        )
        assert dup_resp.status_code == 201
        dup_slug = dup_resp.json()["slug"]
        assert [ing["optional"] for ing in dup_resp.json()["recipeIngredient"]] == [True, False]
    finally:
        unique_user.repos.recipes.delete(recipe.slug)
        if dup_slug:
            unique_user.repos.recipes.delete(dup_slug)


def test_optional_ingredient_marked_in_pdf_export(api_client: TestClient, unique_user: TestUser):
    recipe = unique_user.repos.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            household_id=unique_user.household_id,
            name=random_string(),
            recipe_ingredient=[
                RecipeIngredient(note="1 cup rice", optional=False),
                RecipeIngredient(note="1 tbsp sesame seeds", optional=True),
            ],
        )
    )
    try:
        resp = api_client.get(api_routes.recipes_slug_exports_pdf(recipe.slug), headers=unique_user.token)
        assert resp.status_code == 200
        text = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(resp.content)).pages)
        assert "1 tbsp sesame seeds (optional)" in text
        assert "1 cup rice (optional)" not in text
    finally:
        unique_user.repos.recipes.delete(recipe.slug)
