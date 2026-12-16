from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from mealie.db.models.recipe.ingredient import RecipeIngredientModel
from mealie.schema.recipe.recipe_ingredient import IngredientFoodSave
from tests.utils import api_routes
from tests.utils.fixture_schemas import TestUser


@pytest.fixture
def recipe_with_links(api_client: TestClient, unique_user: TestUser) -> tuple[str, dict]:
    headers = unique_user.token
    slug = api_client.post(api_routes.recipes, json={"name": f"fixture-{uuid4()}"}, headers=headers).json()
    url = api_routes.recipes_slug(slug)
    linked_slug = api_client.post(api_routes.recipes, json={"name": f"fixture-{uuid4()}"}, headers=headers).json()
    linked = api_client.get(api_routes.recipes_slug(linked_slug), headers=headers).json()
    recipe = api_client.get(url, headers=headers).json()
    ingredient_id, linked_id, note_id = (str(uuid4()) for _ in range(3))
    recipe["recipeIngredient"] = [
        {"referenceId": ingredient_id, "note": "2 cups rice", "substitutions": [{"note": "Use quinoa"}]},
        {"referenceId": linked_id, "referencedRecipe": {"id": linked["id"]}, "quantity": 1},
    ]
    recipe["notes"] = [{"referenceId": note_id, "title": "Tip", "text": "Rest before serving"}]
    recipe["recipeInstructions"] = [
        {
            "text": "Cook",
            "ingredientReferences": [{"referenceId": ingredient_id}],
            "noteReferences": [{"referenceId": note_id}],
        },
        {"text": "Serve", "ingredientReferences": [{"referenceId": linked_id}]},
    ]
    response = api_client.put(url, json=recipe, headers=headers)
    assert response.status_code == 200, response.text
    return url, api_client.get(url, headers=headers).json()


def payload(before: dict, **fields: object) -> dict:
    return {
        "expectedUpdatedAt": before["updatedAt"],
        "ingredients": [{"referenceId": before["recipeIngredient"][0]["referenceId"], **fields}],
    }


def test_update_preserves_steps_and_links(
    api_client: TestClient, unique_user: TestUser, recipe_with_links: tuple[str, dict]
) -> None:
    url, before = recipe_with_links
    headers = unique_user.token
    food = api_client.post(api_routes.foods, json={"name": f"fixture-{uuid4()}"}, headers=headers)
    assert food.status_code == 201
    request = payload(before, foodId=food.json()["id"], quantity=2, originalText="2 cups rice", note="")
    result = api_client.patch(f"{url}/ingredients", json=request, headers=headers)
    assert result.status_code == 200, result.text
    after = api_client.get(url, headers=headers).json()
    assert after["recipeInstructions"] == before["recipeInstructions"]
    assert all(step["ingredientReferences"] for step in after["recipeInstructions"])
    assert after["recipeInstructions"][0]["noteReferences"]
    assert after["recipeIngredient"][1] == before["recipeIngredient"][1]
    assert after["recipeIngredient"][1]["referencedRecipe"] is not None
    old, new = before["recipeIngredient"][0], after["recipeIngredient"][0]
    assert old["substitutions"] and new["substitutions"] == old["substitutions"]
    assert new["food"]["id"] == food.json()["id"]
    assert (new["quantity"], new["originalText"], new["note"]) == (2, "2 cups rice", "")
    changed = {"food", "quantity", "originalText", "note", "display"}
    assert {k: v for k, v in new.items() if k not in changed} == {k: v for k, v in old.items() if k not in changed}
    changed = {"recipeIngredient", "updatedAt", "dateUpdated"}
    assert {k: v for k, v in after.items() if k not in changed} == {k: v for k, v in before.items() if k not in changed}
    assert after["updatedAt"] != before["updatedAt"]
    assert api_client.patch(f"{url}/ingredients", json=request, headers=headers).status_code == 409
    assert api_client.get(url, headers=headers).json() == after


@pytest.mark.parametrize("invalid", ["unknown_line", "duplicate", "empty", "negative", "foreign_food", "unknown_unit"])
def test_invalid_batch_leaves_recipe_unchanged(
    api_client: TestClient, unique_user: TestUser, g2_user: TestUser, recipe_with_links: tuple[str, dict], invalid: str
) -> None:
    url, before = recipe_with_links
    request = payload(before, note="would change")
    line = request["ingredients"][0]
    match invalid:
        case "unknown_line":
            request["ingredients"].append({"referenceId": str(uuid4()), "note": "unknown"})
        case "duplicate":
            request["ingredients"].append(line.copy())
        case "empty":
            del line["note"]
        case "negative":
            line["quantity"] = -1
        case "foreign_food":
            foreign = g2_user.repos.ingredient_foods.create(
                IngredientFoodSave(name=f"fixture-{uuid4()}", group_id=g2_user.group_id)
            )
            line["foodId"] = str(foreign.id)
        case "unknown_unit":
            line["unitId"] = str(uuid4())
    assert api_client.patch(f"{url}/ingredients", json=request, headers=unique_user.token).status_code == 422
    assert api_client.get(url, headers=unique_user.token).json() == before


def test_rejects_other_household(
    api_client: TestClient, unique_user: TestUser, h2_user: TestUser, recipe_with_links: tuple[str, dict]
) -> None:
    url, before = recipe_with_links
    response = api_client.patch(f"{url}/ingredients", json=payload(before, note="forbidden"), headers=h2_user.token)
    assert response.status_code in (403, 404)
    assert api_client.get(url, headers=unique_user.token).json() == before


def test_failed_flush_rolls_back(
    api_client: TestClient, unique_user: TestUser, recipe_with_links: tuple[str, dict], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, before = recipe_with_links
    original_flush = Session.flush

    def fail_ingredient_flush(session: Session, objects: object = None) -> None:
        if any(isinstance(row, RecipeIngredientModel) for row in session.dirty):
            raise RuntimeError("fixture write failure")
        original_flush(session, objects)

    with monkeypatch.context() as patch:
        patch.setattr(Session, "flush", fail_ingredient_flush)
        with pytest.raises(RuntimeError, match="fixture write failure"):
            api_client.patch(f"{url}/ingredients", json=payload(before, note="fail"), headers=unique_user.token)
    assert api_client.get(url, headers=unique_user.token).json() == before
