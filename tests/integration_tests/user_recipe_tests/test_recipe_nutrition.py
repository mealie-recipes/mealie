from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from mealie.core.config import get_app_settings
from mealie.schema.recipe.recipe_ingredient import (
    IngredientFoodNutritionOut,
    IngredientUnitAliasCreate,
    IngredientUnitOut,
    IngredientUnitSave,
    StandardizedUnitType,
)
from mealie.services.nutrition.fdc_service import FdcService
from tests.unit_tests.services_tests.test_fdc_service import SR_LEGACY_ONION, fdc_nutrient
from tests.utils import api_routes
from tests.utils.factories import random_string
from tests.utils.fixture_schemas import TestUser

BRANDED_MILK = {
    "fdcId": 2102008,
    "dataType": "Branded",
    "servingSize": 240.0,
    "servingSizeUnit": "ml",
    "foodNutrients": [fdc_nutrient(1008, "kcal", 62.0), fdc_nutrient(1003, "g", 3.33)],
}

FDC_FOODS = {"170000": SR_LEGACY_ONION, "2102008": BRANDED_MILK}


@pytest.fixture
def fdc_requests(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    """Enables FDC and answers its requests from `FDC_FOODS`"""
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        food = FDC_FOODS.get(request.url.path.rsplit("/", 1)[-1])
        return httpx.Response(200, json=food) if food else httpx.Response(404)

    monkeypatch.setattr(get_app_settings(), "FDC_API_KEY", "test-fdc-key")
    monkeypatch.setattr(FdcService, "_build_transport", lambda self: httpx.MockTransport(handler))
    return requests


def create_food(api_client: TestClient, user: TestUser, fdc_id: str | None = None) -> dict:
    data = {"name": random_string(), "fdcId": fdc_id}
    response = api_client.post(api_routes.foods, json=data, headers=user.token)
    assert response.status_code == 201
    return response.json()


def get_food_nutrition(user: TestUser, food_id: str) -> IngredientFoodNutritionOut:
    food = user.repos.ingredient_foods.get_one(food_id, override_schema=IngredientFoodNutritionOut)
    assert isinstance(food, IngredientFoodNutritionOut)
    return food


def test_app_info_shows_if_fdc_is_enabled(api_client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(get_app_settings(), "FDC_API_KEY", None)
    assert api_client.get(api_routes.app_about).json()["enableFdc"] is False

    monkeypatch.setattr(get_app_settings(), "FDC_API_KEY", "test-fdc-key")
    assert api_client.get(api_routes.app_about).json()["enableFdc"] is True


def test_create_food_with_fdc_id(api_client: TestClient, unique_user: TestUser, fdc_requests: list[httpx.Request]):
    food = create_food(api_client, unique_user, "170000")

    assert food["fdcId"] == "170000"
    nutrition = get_food_nutrition(unique_user, food["id"])
    assert nutrition.nutrient_basis == StandardizedUnitType.GRAM
    assert {n.name: n.value for n in nutrition.nutrients}["calories"] == 40
    assert len(nutrition.portions) == 5


def test_create_food_with_unknown_fdc_id_is_not_saved(
    api_client: TestClient, unique_user: TestUser, fdc_requests: list[httpx.Request]
):
    name = random_string()
    response = api_client.post(api_routes.foods, json={"name": name, "fdcId": "999"}, headers=unique_user.token)

    assert response.status_code == 400
    assert response.json()["detail"]["message"] == "No FoodData Central food has this ID"
    assert unique_user.repos.ingredient_foods.get_one(name, "name") is None


def test_create_food_with_fdc_id_when_fdc_is_not_configured(
    api_client: TestClient, unique_user: TestUser, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(get_app_settings(), "FDC_API_KEY", None)

    response = api_client.post(
        api_routes.foods, json={"name": random_string(), "fdcId": "170000"}, headers=unique_user.token
    )

    assert response.status_code == 400


def test_update_food_with_unknown_fdc_id_keeps_the_old_data(
    api_client: TestClient, unique_user: TestUser, fdc_requests: list[httpx.Request]
):
    food = create_food(api_client, unique_user, "170000")

    response = api_client.put(
        api_routes.foods_item_id(food["id"]), json=food | {"fdcId": "999"}, headers=unique_user.token
    )

    assert response.status_code == 400
    nutrition = get_food_nutrition(unique_user, food["id"])
    assert nutrition.fdc_id == "170000"
    assert len(nutrition.nutrients) == 11


def test_update_food_without_fdc_id_change_does_not_fetch(
    api_client: TestClient, unique_user: TestUser, fdc_requests: list[httpx.Request]
):
    food = create_food(api_client, unique_user, "170000")
    new_name = random_string()

    response = api_client.put(
        api_routes.foods_item_id(food["id"]), json=food | {"name": new_name}, headers=unique_user.token
    )

    assert response.status_code == 200
    assert response.json()["name"] == new_name
    assert len(fdc_requests) == 1
    assert len(get_food_nutrition(unique_user, food["id"]).nutrients) == 11


def test_update_food_fdc_id(api_client: TestClient, unique_user: TestUser, fdc_requests: list[httpx.Request]):
    food = create_food(api_client, unique_user, "170000")

    response = api_client.put(
        api_routes.foods_item_id(food["id"]), json=food | {"fdcId": "2102008"}, headers=unique_user.token
    )

    assert response.status_code == 200
    nutrition = get_food_nutrition(unique_user, food["id"])
    assert nutrition.nutrient_basis == StandardizedUnitType.MILLILITER
    assert {n.name: n.value for n in nutrition.nutrients} == {"calories": 62, "protein_content": 3.33}
    assert nutrition.portions == []


def test_remove_food_fdc_id_removes_nutrition(
    api_client: TestClient, unique_user: TestUser, fdc_requests: list[httpx.Request], monkeypatch: pytest.MonkeyPatch
):
    food = create_food(api_client, unique_user, "170000")
    # removing an FDC ID does not need FDC
    monkeypatch.setattr(get_app_settings(), "FDC_API_KEY", None)

    response = api_client.put(
        api_routes.foods_item_id(food["id"]), json=food | {"fdcId": ""}, headers=unique_user.token
    )

    assert response.status_code == 200
    assert response.json()["fdcId"] is None
    nutrition = get_food_nutrition(unique_user, food["id"])
    assert nutrition.nutrient_basis is None
    assert nutrition.nutrients == []
    assert nutrition.portions == []


def create_unit(
    user: TestUser,
    standard_unit: str | None = None,
    alias: str | None = None,
    name: str | None = None,
    abbreviation: str = "",
    counts_pieces: bool = False,
) -> dict:
    unit = user.repos.ingredient_units.create(
        IngredientUnitSave(
            name=name or random_string(),
            abbreviation=abbreviation,
            standard_unit=standard_unit,
            standard_quantity=1 if standard_unit else None,
            aliases=[IngredientUnitAliasCreate(name=alias)] if alias else [],
            counts_pieces=counts_pieces,
            group_id=user.group_id,
        )
    )
    assert isinstance(unit, IngredientUnitOut)
    return unit.model_dump(mode="json", by_alias=True)


def ingredient(quantity: float | None, unit: dict | None, food: dict | None, note: str = "") -> dict:
    return {"quantity": quantity, "unit": unit, "food": food, "note": note, "referenceId": str(uuid4())}


def calculate(api_client: TestClient, user: TestUser, ingredients: list[dict], servings: float | None = None) -> dict:
    response = api_client.post(
        api_routes.recipes_nutrition_calculate,
        json={"ingredients": ingredients, "servings": servings},
        headers=user.token,
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.parametrize(
    "quantity, standard_unit, unit_alias, food_fdc_id, expected_calories",
    [
        # mass units convert directly
        (200, StandardizedUnitType.GRAM, None, "170000", "80"),
        (1, StandardizedUnitType.KILOGRAM, None, "170000", "400"),
        # volume units use the density from the FDC volume portions (1 cup chopped is 160 g)
        (1, StandardizedUnitType.CUP, None, "170000", "64"),
        # no unit uses the weight of a medium item (110 g)
        (2, None, None, "170000", "88"),
        # a unit without a standard unit uses the FDC portion with the same name (a slice is 14 g)
        (2, None, "slice", "170000", "11"),
        # the milk nutrients are per 100 ml
        (250, StandardizedUnitType.MILLILITER, None, "2102008", "155"),
    ],
)
def test_calculate_nutrition(
    api_client: TestClient,
    unique_user: TestUser,
    fdc_requests: list[httpx.Request],
    quantity: float,
    standard_unit: str | None,
    unit_alias: str | None,
    food_fdc_id: str,
    expected_calories: str,
):
    food = create_food(api_client, unique_user, food_fdc_id)
    unit = create_unit(unique_user, standard_unit, unit_alias) if standard_unit or unit_alias else None

    result = calculate(api_client, unique_user, [ingredient(quantity, unit, food)])

    assert result["skippedIngredients"] == []
    assert result["nutrition"]["calories"] == expected_calories


def test_calculate_nutrition_per_serving(
    api_client: TestClient, unique_user: TestUser, fdc_requests: list[httpx.Request]
):
    onion = create_food(api_client, unique_user, "170000")
    gram = create_unit(unique_user, StandardizedUnitType.GRAM)

    result = calculate(
        api_client,
        unique_user,
        [ingredient(300, gram, onion), ingredient(100, gram, onion)],
        servings=4,
    )

    # 400 g of onion is 160 kcal and 37.36 g carbohydrates, divided by 4 servings
    nutrition = result["nutrition"]
    assert nutrition["calories"] == "40"
    assert nutrition["carbohydrateContent"] == "9.3"
    assert nutrition["sodiumContent"] == "4"
    assert nutrition["unsaturatedFatContent"] == "0"


def test_calculate_nutrition_skips_ingredients(
    api_client: TestClient, unique_user: TestUser, fdc_requests: list[httpx.Request]
):
    onion = create_food(api_client, unique_user, "170000")
    milk = create_food(api_client, unique_user, "2102008")
    food_without_fdc = create_food(api_client, unique_user)
    gram = create_unit(unique_user, StandardizedUnitType.GRAM)
    pinch = create_unit(unique_user)

    ingredients = [
        ingredient(100, gram, onion),
        ingredient(1, None, None, note="Bay leaf"),
        ingredient(100, gram, food_without_fdc),
        ingredient(1, pinch, onion),
        # the milk has no FDC portions, so there is no density to convert grams to milliliters
        ingredient(100, gram, milk),
        # empty rows are not listed
        ingredient(None, None, None),
    ]
    result = calculate(api_client, unique_user, ingredients)

    assert result["nutrition"]["calories"] == "40"
    assert [(i["referenceId"], i["reason"]) for i in result["skippedIngredients"]] == [
        (ingredients[1]["referenceId"], "no_food"),
        (ingredients[2]["referenceId"], "no_nutrition_data"),
        (ingredients[3]["referenceId"], "unit_not_convertible"),
        (ingredients[4]["referenceId"], "no_portion_weight"),
    ]
    assert result["skippedIngredients"][0]["display"] == "1 Bay leaf"
    assert result["ingredientsWithoutAmount"] == []


def test_calculate_nutrition_lists_ingredients_without_amount_apart(
    api_client: TestClient, unique_user: TestUser, fdc_requests: list[httpx.Request]
):
    onion = create_food(api_client, unique_user, "170000")
    gram = create_unit(unique_user, StandardizedUnitType.GRAM)
    ingredients = [
        ingredient(100, gram, onion),
        ingredient(None, None, None, note="Salt to taste"),
        ingredient(None, gram, onion),
        ingredient(0, gram, onion),
    ]

    result = calculate(api_client, unique_user, ingredients)

    assert result["nutrition"]["calories"] == "40"
    assert result["skippedIngredients"] == []
    assert [i["referenceId"] for i in result["ingredientsWithoutAmount"]] == [i["referenceId"] for i in ingredients[1:]]
    assert result["ingredientsWithoutAmount"][0]["display"] == "Salt to taste"


def test_calculate_nutrition_counts_foods_without_nutrition(
    api_client: TestClient, unique_user: TestUser, fdc_requests: list[httpx.Request]
):
    onion = create_food(api_client, unique_user, "170000")
    water = create_food(api_client, unique_user) | {"noNutrition": True}
    assert api_client.put(api_routes.foods_item_id(water["id"]), json=water, headers=unique_user.token).json()[
        "noNutrition"
    ]
    # the mark wins over nutrition data from FDC
    onion_without_nutrition = create_food(api_client, unique_user, "170000") | {"noNutrition": True}
    api_client.put(
        api_routes.foods_item_id(onion_without_nutrition["id"]), json=onion_without_nutrition, headers=unique_user.token
    )
    gram = create_unit(unique_user, StandardizedUnitType.GRAM)

    result = calculate(
        api_client,
        unique_user,
        [
            ingredient(100, gram, onion),
            ingredient(500, gram, water),
            ingredient(None, None, water),
            ingredient(100, gram, onion_without_nutrition),
        ],
    )

    assert result["nutrition"]["calories"] == "40"
    assert result["skippedIngredients"] == []
    assert result["ingredientsWithoutAmount"] == []


def set_portions(api_client: TestClient, user: TestUser, food_id: str, portions: list[dict]) -> dict:
    response = api_client.put(api_routes.foods_item_id_portions(food_id), json=portions, headers=user.token)
    assert response.status_code == 200
    return response.json()


def portion(amount: float, unit: str, gram_weight: float, source: str = "user") -> dict:
    return {"amount": amount, "unit": unit, "gramWeight": gram_weight, "source": source}


def test_get_food_nutrition(api_client: TestClient, unique_user: TestUser, fdc_requests: list[httpx.Request]):
    food = create_food(api_client, unique_user, "170000")

    response = api_client.get(api_routes.foods_item_id_nutrition(food["id"]), headers=unique_user.token)

    assert response.status_code == 200
    nutrition = response.json()
    assert nutrition["fdcId"] == "170000"
    assert nutrition["nutrientBasis"] == "gram"
    assert {n["name"]: n["value"] for n in nutrition["nutrients"]}["calories"] == 40
    assert nutrition["portions"][0] == portion(1, "cup", 160, "fdc")


def test_get_food_nutrition_of_other_group(
    api_client: TestClient, unique_user: TestUser, g2_user: TestUser, fdc_requests: list[httpx.Request]
):
    food = create_food(api_client, unique_user, "170000")

    response = api_client.get(api_routes.foods_item_id_nutrition(food["id"]), headers=g2_user.token)

    assert response.status_code == 404


def test_update_food_portions(api_client: TestClient, unique_user: TestUser, fdc_requests: list[httpx.Request]):
    food = create_food(api_client, unique_user, "170000")
    portions = [portion(1, "cup", 160, "fdc"), portion(1, " clove ", 5)]

    nutrition = set_portions(api_client, unique_user, food["id"], portions)

    assert nutrition["portions"] == [portion(1, "cup", 160, "fdc"), portion(1, "clove", 5)]
    assert len(nutrition["nutrients"]) == 11
    assert len(get_food_nutrition(unique_user, food["id"]).portions) == 2


@pytest.mark.parametrize(
    "invalid_portion",
    [portion(1, "cup", 0), portion(0, "cup", 100), portion(1, " ", 100), portion(1, "cup", 100, "other")],
)
def test_update_food_portions_rejects_invalid_portion(
    api_client: TestClient, unique_user: TestUser, fdc_requests: list[httpx.Request], invalid_portion: dict
):
    food = create_food(api_client, unique_user, "170000")

    response = api_client.put(
        api_routes.foods_item_id_portions(food["id"]), json=[invalid_portion], headers=unique_user.token
    )

    assert response.status_code == 422
    assert len(get_food_nutrition(unique_user, food["id"]).portions) == 5


def test_update_food_fdc_id_keeps_user_portions(
    api_client: TestClient, unique_user: TestUser, fdc_requests: list[httpx.Request]
):
    food = create_food(api_client, unique_user, "2102008")
    set_portions(api_client, unique_user, food["id"], [portion(1, "glass", 250)])

    api_client.put(api_routes.foods_item_id(food["id"]), json=food | {"fdcId": "170000"}, headers=unique_user.token)
    nutrition = get_food_nutrition(unique_user, food["id"])
    assert [(p.unit, p.source) for p in nutrition.portions] == [
        ("glass", "user"),
        ("cup", "fdc"),
        ("medium", "fdc"),
        ("slice", "fdc"),
        ("tbsp", "fdc"),
        ("rings", "fdc"),
    ]

    api_client.put(api_routes.foods_item_id(food["id"]), json=food | {"fdcId": None}, headers=unique_user.token)
    nutrition = get_food_nutrition(unique_user, food["id"])
    assert [(p.unit, p.source) for p in nutrition.portions] == [("glass", "user")]


@pytest.mark.parametrize(
    "unit_kwargs, quantity, expected_calories",
    [
        # a portion that has the name, the abbreviation, or an alias of the unit
        ({"name": "Clove"}, 2, "4"),
        ({"abbreviation": "clove"}, 2, "4"),
        ({"alias": "clove"}, 2, "4"),
        # a user portion with the name of the unit wins over the density (1 cup is 100 g, not 160 g)
        ({"name": "cup", "standard_unit": StandardizedUnitType.CUP}, 1, "40"),
        # a unit that counts pieces uses the piece portion of the user (50 g) over the medium one (110 g)
        ({"counts_pieces": True}, 2, "40"),
    ],
)
def test_calculate_nutrition_with_user_portions(
    api_client: TestClient,
    unique_user: TestUser,
    fdc_requests: list[httpx.Request],
    unit_kwargs: dict,
    quantity: float,
    expected_calories: str,
):
    food = create_food(api_client, unique_user, "170000")
    nutrition = get_food_nutrition(unique_user, food["id"])
    fdc_portions = [p.model_dump(mode="json", by_alias=True) for p in nutrition.portions]
    user_portions = [portion(1, "clove", 5), portion(1, "cup", 100), portion(1, "piece", 50)]
    set_portions(api_client, unique_user, food["id"], fdc_portions + user_portions)
    unit = create_unit(unique_user, **unit_kwargs)

    result = calculate(api_client, unique_user, [ingredient(quantity, unit, food)])

    assert result["skippedIngredients"] == []
    assert result["nutrition"]["calories"] == expected_calories


def test_calculate_nutrition_prefers_user_volume_portions_for_density(
    api_client: TestClient, unique_user: TestUser, fdc_requests: list[httpx.Request]
):
    food = create_food(api_client, unique_user, "170000")
    set_portions(api_client, unique_user, food["id"], [portion(1, "cup", 160, "fdc"), portion(1, "tbsp", 5)])
    milliliter = create_unit(unique_user, StandardizedUnitType.MILLILITER)

    # 1 tbsp is about 14.8 ml, so 148 ml weighs about 50 g
    result = calculate(api_client, unique_user, [ingredient(148, milliliter, food)])

    assert result["nutrition"]["calories"] == "20"


def test_calculate_nutrition_with_piece_units(
    api_client: TestClient, unique_user: TestUser, fdc_requests: list[httpx.Request]
):
    onion = create_food(api_client, unique_user, "170000")
    milk = create_food(api_client, unique_user, "2102008")
    piece = create_unit(unique_user, counts_pieces=True)
    other = create_unit(unique_user)

    result = calculate(
        api_client,
        unique_user,
        [ingredient(1, piece, onion), ingredient(1, other, onion), ingredient(1, piece, milk)],
    )

    # 1 medium onion is 110 g
    assert result["nutrition"]["calories"] == "44"
    assert [i["reason"] for i in result["skippedIngredients"]] == ["unit_not_convertible", "no_portion_weight"]


def test_unit_counts_pieces(api_client: TestClient, unique_user: TestUser):
    data = {"name": random_string(), "countsPieces": True}

    response = api_client.post(api_routes.units, json=data, headers=unique_user.token)

    assert response.status_code == 201
    assert response.json()["countsPieces"] is True
    unit = api_client.get(api_routes.units_item_id(response.json()["id"]), headers=unique_user.token).json()
    assert unit["countsPieces"] is True


def test_calculate_nutrition_ignores_foods_of_other_groups(
    api_client: TestClient, unique_user: TestUser, g2_user: TestUser, fdc_requests: list[httpx.Request]
):
    other_group_food = g2_user.repos.ingredient_foods.create(
        {
            "name": random_string(),
            "group_id": g2_user.group_id,
            "fdc_id": "170000",
            "nutrient_basis": StandardizedUnitType.GRAM,
            "nutrients": [{"name": "calories", "value": 40}],
        }
    ).model_dump(mode="json", by_alias=True)
    gram = create_unit(unique_user, StandardizedUnitType.GRAM)

    result = calculate(api_client, unique_user, [ingredient(100, gram, other_group_food)])

    assert result["nutrition"]["calories"] is None
    assert result["skippedIngredients"][0]["reason"] == "no_food"
