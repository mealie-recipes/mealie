import httpx
import pytest

from mealie.core.config import get_app_settings
from mealie.schema.recipe.recipe_ingredient import (
    IngredientFoodPortion,
    IngredientFoodPortionSource,
    StandardizedUnitType,
)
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


def fdc_portion(amount: float, unit: str, gram_weight: float) -> IngredientFoodPortion:
    return IngredientFoodPortion(
        amount=amount, unit=unit, gram_weight=gram_weight, source=IngredientFoodPortionSource.fdc
    )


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
        fdc_portion(1, "cup", 160),
        fdc_portion(1, "medium", 110),
        fdc_portion(1, "slice", 14),
        fdc_portion(1, "tbsp", 10),
        fdc_portion(10, "rings", 60),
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
    assert nutrition.portions == [fdc_portion(2, "tbsp", 32)]


def fndds_portion(gram_weight: float, description: str) -> dict:
    """Survey (FNDDS) foods put a code in the modifier and the unit in the description"""
    return {"gramWeight": gram_weight, "modifier": "61238", "portionDescription": description}


@pytest.mark.parametrize(
    "portion, food_word, expected",
    [
        (
            {"amount": 1.0, "gramWeight": 240.0, "modifier": "", "measureUnit": {"name": "cup"}},
            "",
            fdc_portion(1, "cup", 240),
        ),
        (fndds_portion(45, "1 medium"), "", fdc_portion(1, "medium", 45)),
        (fndds_portion(120, "1/2 cup"), "", fdc_portion(0.5, "cup", 120)),
        (fndds_portion(56, "Quantity not specified"), "", None),
        ({"amount": 1.0, "gramWeight": 0, "modifier": "cup"}, "", None),
    ],
)
def test_parse_portion(portion: dict, food_word: str, expected: IngredientFoodPortion | None):
    assert parse_portion(portion, food_word) == expected


@pytest.mark.parametrize(
    "portion, expected",
    [
        (undetermined_portion(140, "cup, whole"), fdc_portion(1, "cup", 140)),
        (undetermined_portion(115, "cup, sliced"), fdc_portion(1, "cup", 115)),
        (undetermined_portion(10, "tbsp chopped"), fdc_portion(1, "tbsp", 10)),
        (undetermined_portion(5, "tsp packed"), fdc_portion(1, "tsp", 5)),
        (undetermined_portion(4, "teaspoons"), fdc_portion(1, "tsp", 4)),
        (undetermined_portion(243, "cup (4.86 large eggs)"), fdc_portion(1, "cup", 243)),
        (undetermined_portion(30, "fl oz"), fdc_portion(1, "fl oz", 30)),
        (fndds_portion(160, "1 cup, chopped"), fdc_portion(1, "cup", 160)),
        (fndds_portion(240, "1 1/2 cups"), fdc_portion(1.5, "cup", 240)),
        # the gram weight is for one serving, which is a quarter cup
        (fndds_portion(30, "1 serving (1/4 cup)"), fdc_portion(0.25, "cup", 30)),
        (
            {"amount": 1.0, "gramWeight": 152.0, "modifier": "", "measureUnit": {"name": "cup"}},
            fdc_portion(1, "cup", 152),
        ),
    ],
)
def test_parse_portion_volume(portion: dict, expected: IngredientFoodPortion):
    assert parse_portion(portion) == expected


@pytest.mark.parametrize(
    "portion, food_word, expected",
    [
        (undetermined_portion(84, 'fruit (2-3/8" dia)'), "lemons", fdc_portion(1, "piece", 84)),
        (undetermined_portion(50, "each"), "", fdc_portion(1, "piece", 50)),
        (undetermined_portion(200, "whole"), "", fdc_portion(1, "piece", 200)),
        (fndds_portion(150, "1 item"), "", fdc_portion(1, "piece", 150)),
        # Foundation foods name the portion after the food
        (
            {"amount": 1.0, "gramWeight": 143.0, "modifier": "Edible", "measureUnit": {"name": "Onion"}},
            "onions",
            fdc_portion(1, "piece", 143),
        ),
        (
            {"amount": 5.0, "gramWeight": 49.7, "modifier": "", "measureUnit": {"name": "tomatoes"}},
            "tomatoes",
            fdc_portion(5, "piece", 49.7),
        ),
        (
            {"amount": 1.0, "gramWeight": 50.3, "modifier": "whole", "measureUnit": {"name": "egg"}},
            "eggs",
            fdc_portion(1, "piece", 50.3),
        ),
        (undetermined_portion(213, "potato medium"), "potatoes", fdc_portion(1, "medium", 213)),
        (undetermined_portion(44, "medium"), "eggs", fdc_portion(1, "medium", 44)),
        # a portion that names something else stays as it is
        (undetermined_portion(14, "slice, thin"), "onions", fdc_portion(1, "slice", 14)),
        (undetermined_portion(142, "package (5 oz)", amount=5), "cheese", fdc_portion(5, "package", 142)),
    ],
)
def test_parse_portion_piece(portion: dict, food_word: str, expected: IngredientFoodPortion):
    assert parse_portion(portion, food_word) == expected


@pytest.mark.parametrize(
    "portion",
    [
        undetermined_portion(28.35, "oz"),
        undetermined_portion(453.6, "lb"),
        undetermined_portion(58, "NLEA serving"),
        {"amount": 1.0, "gramWeight": 140.0, "measureUnit": {"name": "RACC"}},
    ],
)
def test_parse_portion_ignores_servings_and_masses(portion: dict):
    assert parse_portion(portion, "lemons") is None


def test_parse_food_names_piece_portion_after_food_description():
    data = {
        "dataType": "Foundation",
        "description": "Bananas, ripe and slightly ripe, raw",
        "foodNutrients": [fdc_nutrient(2047, "kcal", 97.0)],
        "foodPortions": [{"amount": 1.0, "gramWeight": 115.0, "modifier": "Peeled", "measureUnit": {"name": "Banana"}}],
    }

    assert parse_food(data).portions == [fdc_portion(1, "piece", 115)]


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
