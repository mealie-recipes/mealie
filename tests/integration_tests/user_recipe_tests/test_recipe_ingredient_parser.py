import pytest
from fastapi.testclient import TestClient

from tests.utils import api_routes
from tests.utils.fixture_schemas import TestUser


@pytest.fixture()
def ounce(api_client: TestClient, unique_user: TestUser):
    response = api_client.post(api_routes.units, json={"name": "ounce"}, headers=unique_user.token)
    assert response.status_code == 201
    unit = response.json()

    yield unit

    api_client.delete(api_routes.units_item_id(unit["id"]), headers=unique_user.token)


@pytest.mark.parametrize(
    "ingredient, food, note",
    [
        pytest.param("Milk, 1 ounce", "Milk", "1 ounce", id="unit is the last token"),
        pytest.param("Milk, 1 ounce (cold)", "Milk, 1 ounce", "cold", id="unit followed by parentheses"),
    ],
)
def test_parse_ingredient_keeps_text_when_unit_is_last(
    api_client: TestClient, unique_user: TestUser, ounce: dict, ingredient: str, food: str, note: str
):
    response = api_client.post(
        api_routes.parser_ingredient,
        json={"parser": "brute", "ingredient": ingredient},
        headers=unique_user.token,
    )
    assert response.status_code == 200

    parsed = response.json()
    assert parsed["input"] == ingredient
    assert parsed["ingredient"]["food"]["name"] == food
    assert parsed["ingredient"]["note"] == note


def test_parse_ingredients_returns_every_ingredient_when_unit_is_last(
    api_client: TestClient, unique_user: TestUser, ounce: dict
):
    ingredients = ["1 ounce milk", "Milk, 1 ounce"]
    response = api_client.post(
        api_routes.parser_ingredients,
        json={"parser": "brute", "ingredients": ingredients},
        headers=unique_user.token,
    )
    assert response.status_code == 200

    parsed = response.json()
    assert [item["input"] for item in parsed] == ingredients

    first, second = (item["ingredient"] for item in parsed)
    assert first["quantity"] == 1
    assert first["unit"]["id"] == ounce["id"]
    assert first["food"]["name"] == "milk"
    assert second["food"]["name"] == "Milk"
    assert second["note"] == "1 ounce"
