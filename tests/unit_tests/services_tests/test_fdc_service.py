import httpx
import pytest

from mealie.core.config import get_app_settings
from mealie.schema.recipe.recipe_ingredient import IngredientFoodPortion, StandardizedUnitType
from mealie.services.nutrition.fdc_service import (
    FdcFoodNotFoundError,
    FdcNoNutritionDataError,
    FdcNotConfiguredError,
    FdcRequestError,
    FdcService,
    parse_food,
    parse_portion,
)


def fdc_nutrient(nutrient_id: int, unit: str, amount: float) -> dict:
    return {"type": "FoodNutrient", "nutrient": {"id": nutrient_id, "unitName": unit}, "amount": amount}


def undetermined_portion(gram_weight: float, modifier: str, amount: float = 1.0) -> dict:
    return {"amount": amount, "gramWeight": gram_weight, "modifier": modifier, "measureUnit": {"name": "undetermined"}}


# Trimmed from https://api.nal.usda.gov/fdc/v1/food/170000 ("Onions, raw", SR Legacy)
SR_LEGACY_ONION = {
    "fdcId": 170000,
    "dataType": "SR Legacy",
    "description": "Onions, raw",
    "foodNutrients": [
        {"type": "FoodNutrient", "nutrient": {"id": 2045, "name": "Proximates", "unitName": "g"}},
        fdc_nutrient(1008, "kcal", 40.0),
        fdc_nutrient(1062, "kJ", 166.0),
        fdc_nutrient(1003, "g", 1.1),
        fdc_nutrient(1004, "g", 0.1),
        fdc_nutrient(1005, "g", 9.34),
        fdc_nutrient(1079, "g", 1.7),
        fdc_nutrient(2000, "g", 4.24),
        fdc_nutrient(1093, "mg", 4.0),
        fdc_nutrient(1258, "g", 0.042),
        fdc_nutrient(1292, "g", 0.013),
        fdc_nutrient(1293, "g", 0.017),
        fdc_nutrient(1257, "g", 0.0),
        fdc_nutrient(1253, "mg", 0.0),
    ],
    "foodPortions": [
        undetermined_portion(160.0, "cup, chopped"),
        undetermined_portion(110.0, 'medium (2-1/2" dia)'),
        undetermined_portion(14.0, 'slice, medium (1/8" thick)'),
        undetermined_portion(10.0, "tbsp chopped"),
        undetermined_portion(60.0, "rings", amount=10.0),
    ],
}


def test_parse_food_sr_legacy():
    nutrition = parse_food(SR_LEGACY_ONION)

    assert nutrition.nutrient_basis == StandardizedUnitType.GRAM
    assert {n.name: n.value for n in nutrition.nutrients} == {
        "calories": 40.0,
        "carbohydrate_content": 9.34,
        "cholesterol_content": 0.0,
        "fat_content": 0.1,
        "fiber_content": 1.7,
        "protein_content": 1.1,
        "saturated_fat_content": 0.042,
        "sodium_content": 4.0,
        "sugar_content": 4.24,
        "trans_fat_content": 0.0,
        "unsaturated_fat_content": pytest.approx(0.03),
    }
    assert nutrition.portions == [
        IngredientFoodPortion(amount=1, unit="cup", gram_weight=160),
        IngredientFoodPortion(amount=1, unit="medium", gram_weight=110),
        IngredientFoodPortion(amount=1, unit="slice", gram_weight=14),
        IngredientFoodPortion(amount=1, unit="tbsp chopped", gram_weight=10),
        IngredientFoodPortion(amount=10, unit="rings", gram_weight=60),
    ]


def test_parse_food_foundation_uses_fallback_nutrient_ids():
    # Foundation foods give energy as 2047/2048 and can lack some nutrients
    data = {
        "dataType": "Foundation",
        "foodNutrients": [
            fdc_nutrient(2047, "kcal", 102.9),
            fdc_nutrient(2048, "kcal", 104.6),
            fdc_nutrient(1003, "g", 11.6),
            fdc_nutrient(1292, "g", 0.916),
        ],
        "foodPortions": [{"amount": 1.0, "gramWeight": 110.0, "measureUnit": {"name": "RACC"}}],
    }

    nutrition = parse_food(data)

    assert {n.name: n.value for n in nutrition.nutrients} == {
        "calories": 104.6,
        "protein_content": 11.6,
        "unsaturated_fat_content": 0.916,
    }
    assert nutrition.portions == []


def test_parse_food_branded_volume_serving_uses_milliliter_basis():
    data = {
        "dataType": "Branded",
        "servingSize": 240.0,
        "servingSizeUnit": "ml",
        "householdServingFullText": "1 cup",
        "foodNutrients": [fdc_nutrient(1008, "kcal", 62.0)],
    }

    nutrition = parse_food(data)

    assert nutrition.nutrient_basis == StandardizedUnitType.MILLILITER
    assert nutrition.portions == []


def test_parse_food_branded_mass_serving_adds_household_portion():
    data = {
        "dataType": "Branded",
        "servingSize": 32.0,
        "servingSizeUnit": "g",
        "householdServingFullText": "2 tbsp",
        "foodNutrients": [fdc_nutrient(1008, "kcal", 588.0)],
    }

    nutrition = parse_food(data)

    assert nutrition.nutrient_basis == StandardizedUnitType.GRAM
    assert nutrition.portions == [IngredientFoodPortion(amount=2, unit="tbsp", gram_weight=32)]


@pytest.mark.parametrize(
    "portion, expected",
    [
        (
            {"amount": 1.0, "gramWeight": 240.0, "modifier": "", "measureUnit": {"name": "cup"}},
            IngredientFoodPortion(amount=1, unit="cup", gram_weight=240),
        ),
        (
            # survey (FNDDS) foods put a code in the modifier and the unit in the description
            {
                "gramWeight": 45,
                "modifier": "61238",
                "portionDescription": "1 medium",
                "measureUnit": {"name": "undetermined"},
            },
            IngredientFoodPortion(amount=1, unit="medium", gram_weight=45),
        ),
        (
            {
                "gramWeight": 120,
                "modifier": "1",
                "portionDescription": "1/2 cup",
                "measureUnit": {"name": "undetermined"},
            },
            IngredientFoodPortion(amount=0.5, unit="cup", gram_weight=120),
        ),
        ({"gramWeight": 56, "modifier": "90000", "portionDescription": "Quantity not specified"}, None),
        ({"amount": 1.0, "gramWeight": 0, "modifier": "cup"}, None),
    ],
)
def test_parse_portion(portion: dict, expected: IngredientFoodPortion | None):
    assert parse_portion(portion) == expected


@pytest.fixture
def fdc_api_key(monkeypatch: pytest.MonkeyPatch) -> str:
    api_key = "test-fdc-key"
    monkeypatch.setattr(get_app_settings(), "FDC_API_KEY", api_key)
    return api_key


def fdc_service(handler) -> FdcService:
    return FdcService(transport=httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_get_food_nutrition(fdc_api_key: str):
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=SR_LEGACY_ONION)

    nutrition = await fdc_service(handler).get_food_nutrition("170000")

    assert len(nutrition.nutrients) == 11
    assert len(requests) == 1
    assert requests[0].url == "https://api.nal.usda.gov/fdc/v1/food/170000"
    # the key goes in a header, so it does not show up in logged URLs
    assert requests[0].headers["X-Api-Key"] == fdc_api_key


@pytest.mark.asyncio
async def test_get_food_nutrition_not_configured(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(get_app_settings(), "FDC_API_KEY", None)

    with pytest.raises(FdcNotConfiguredError):
        await fdc_service(lambda _: httpx.Response(200, json=SR_LEGACY_ONION)).get_food_nutrition("170000")


@pytest.mark.asyncio
@pytest.mark.parametrize("fdc_id", ["abc", "170000/../../foods", "-1", "", "\u0663", "1" * 13])
async def test_get_food_nutrition_rejects_invalid_id(fdc_api_key: str, fdc_id: str):
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected")

    with pytest.raises(FdcFoodNotFoundError):
        await fdc_service(handler).get_food_nutrition(fdc_id)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status_code, error",
    [
        (404, FdcFoodNotFoundError),
        (400, FdcFoodNotFoundError),
        (403, FdcRequestError),
        (429, FdcRequestError),
        (500, FdcRequestError),
    ],
)
async def test_get_food_nutrition_error_status(fdc_api_key: str, status_code: int, error: type[Exception]):
    with pytest.raises(error):
        await fdc_service(lambda _: httpx.Response(status_code)).get_food_nutrition("170000")


@pytest.mark.asyncio
async def test_get_food_nutrition_connection_error(fdc_api_key: str):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    with pytest.raises(FdcRequestError):
        await fdc_service(handler).get_food_nutrition("170000")


@pytest.mark.asyncio
async def test_get_food_nutrition_invalid_json(fdc_api_key: str):
    with pytest.raises(FdcRequestError):
        await fdc_service(lambda _: httpx.Response(200, text="<html>")).get_food_nutrition("170000")


@pytest.mark.asyncio
async def test_get_food_nutrition_without_nutrients(fdc_api_key: str):
    data = {"dataType": "SR Legacy", "foodNutrients": [fdc_nutrient(1062, "kJ", 166.0)]}

    with pytest.raises(FdcNoNutritionDataError):
        await fdc_service(lambda _: httpx.Response(200, json=data)).get_food_nutrition("170000")
