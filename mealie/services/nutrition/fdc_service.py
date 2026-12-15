import re
from typing import Any

import httpx

from mealie.pkgs import safehttp
from mealie.schema.recipe.recipe_ingredient import (
    IngredientFoodNutrient,
    IngredientFoodNutritionData,
    IngredientFoodPortion,
    StandardizedUnitType,
)
from mealie.services._base_service import BaseService

FDC_API_URL = "https://api.nal.usda.gov/fdc/v1"
FDC_TIMEOUT = 15

# For each `Nutrition` field: the unit that FDC and `Nutrition` both use, and the FDC nutrient IDs
# that can supply the value, in order of preference. The FDC data types do not all use the same IDs,
# e.g. Foundation foods give energy as 2047/2048 instead of 1008.
FDC_NUTRIENTS: dict[str, tuple[str, tuple[int, ...]]] = {
    "calories": ("kcal", (1008, 2048, 2047)),
    "carbohydrate_content": ("g", (1005, 1050)),
    "cholesterol_content": ("mg", (1253,)),
    "fat_content": ("g", (1004, 1085)),
    "fiber_content": ("g", (1079,)),
    "protein_content": ("g", (1003,)),
    "saturated_fat_content": ("g", (1258,)),
    "sodium_content": ("mg", (1093,)),
    "sugar_content": ("g", (2000, 1063)),
    "trans_fat_content": ("g", (1257,)),
}
FDC_UNSATURATED_FAT_IDS = (1292, 1293)
"""Monounsaturated and polyunsaturated fat, which add up to `unsaturated_fat_content`"""

_UNDETERMINED_MEASURE_UNITS = {"", "undetermined", "racc"}
_FDC_ID = re.compile(r"[0-9]{1,12}")
_PORTION_TEXT = re.compile(r"^\s*(?P<amount>\d+(?:\.\d+)?(?:/\d+)?)?\s*(?P<unit>[^,(]*)")


class FdcError(Exception):
    def __init__(self, message_key: str) -> None:
        self.message_key = message_key
        super().__init__(message_key)


class FdcNotConfiguredError(FdcError):
    def __init__(self) -> None:
        super().__init__("exceptions.fdc-not-configured")


class FdcFoodNotFoundError(FdcError):
    def __init__(self) -> None:
        super().__init__("exceptions.fdc-food-not-found")


class FdcRequestError(FdcError):
    def __init__(self) -> None:
        super().__init__("exceptions.fdc-request-failed")


class FdcNoNutritionDataError(FdcError):
    def __init__(self) -> None:
        super().__init__("exceptions.fdc-no-nutrition-data")


def _parse_amount(text: str | None) -> float | None:
    if not text:
        return None
    if "/" in text:
        numerator, denominator = text.split("/", 1)
        return float(numerator) / float(denominator) if float(denominator) else None
    return float(text)


def _parse_portion_text(text: str) -> tuple[float | None, str]:
    """Splits text such as "1 cup, chopped" or "medium (2-1/2" dia)" into an amount and a unit."""
    match = _PORTION_TEXT.match(text)
    if not match:
        return None, ""
    return _parse_amount(match.group("amount")), match.group("unit").strip().lower()


def parse_portion(data: dict[str, Any]) -> IngredientFoodPortion | None:
    """
    Converts an FDC food portion to an `IngredientFoodPortion`.

    The data types store the unit in different places: Foundation foods use `measureUnit`,
    SR Legacy foods use `modifier` (e.g. "cup, chopped"), and survey (FNDDS) foods use
    `portionDescription` (e.g. "1 medium") and put a numeric code in `modifier`.
    """
    gram_weight = data.get("gramWeight")
    if not gram_weight or gram_weight <= 0:
        return None

    amount = data.get("amount")
    unit = ""

    measure_unit = str((data.get("measureUnit") or {}).get("name") or "").strip().lower()
    modifier = str(data.get("modifier") or "").strip()
    description = str(data.get("portionDescription") or "").strip()

    if measure_unit not in _UNDETERMINED_MEASURE_UNITS:
        unit = measure_unit
    elif modifier and not modifier.isdigit():
        _, unit = _parse_portion_text(modifier)
    elif description:
        amount, unit = _parse_portion_text(description)

    if not unit or not amount or amount <= 0:
        return None

    return IngredientFoodPortion(amount=amount, unit=unit, gram_weight=gram_weight)


def parse_food(data: dict[str, Any]) -> IngredientFoodNutritionData:
    """Converts an FDC food to the nutrition data that Mealie stores for a food."""
    amounts: dict[int, float] = {}
    units: dict[int, str] = {}
    for food_nutrient in data.get("foodNutrients") or []:
        nutrient = food_nutrient.get("nutrient") or {}
        nutrient_id = nutrient.get("id")
        amount = food_nutrient.get("amount")
        if nutrient_id is None or amount is None:
            continue
        amounts[nutrient_id] = float(amount)
        units[nutrient_id] = str(nutrient.get("unitName") or "").lower()

    nutrients: list[IngredientFoodNutrient] = []
    for name, (unit, nutrient_ids) in FDC_NUTRIENTS.items():
        nutrient_id = next((i for i in nutrient_ids if i in amounts and units[i] == unit), None)
        if nutrient_id is not None:
            nutrients.append(IngredientFoodNutrient(name=name, value=amounts[nutrient_id]))

    unsaturated_fat = [amounts[i] for i in FDC_UNSATURATED_FAT_IDS if i in amounts and units[i] == "g"]
    if unsaturated_fat:
        nutrients.append(IngredientFoodNutrient(name="unsaturated_fat_content", value=sum(unsaturated_fat)))

    portions = [p for p in (parse_portion(portion) for portion in data.get("foodPortions") or []) if p]

    # Branded foods give their nutrients per 100 ml when the serving size is a volume
    serving_size_unit = str(data.get("servingSizeUnit") or "").lower()
    if serving_size_unit in ("ml", "mlt"):
        nutrient_basis = StandardizedUnitType.MILLILITER
    else:
        nutrient_basis = StandardizedUnitType.GRAM
        serving_size = data.get("servingSize")
        household_serving = str(data.get("householdServingFullText") or "")
        if serving_size and household_serving and serving_size_unit in ("g", "grm"):
            amount, unit = _parse_portion_text(household_serving)
            if amount and unit:
                portions.append(IngredientFoodPortion(amount=amount, unit=unit, gram_weight=serving_size))

    return IngredientFoodNutritionData(nutrient_basis=nutrient_basis, nutrients=nutrients, portions=portions)


class FdcService(BaseService):
    """Gets food data from the USDA FoodData Central API: https://fdc.nal.usda.gov/api-guide"""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        super().__init__()
        self._transport = transport

    def _build_transport(self) -> httpx.AsyncBaseTransport:
        if self._transport:
            return self._transport

        return safehttp.AsyncSafeTransport(
            log=self.logger,
            allow_hosts=self.settings.http_allow_list,
            deny_hosts=self.settings.http_disallow_list,
            timeout=FDC_TIMEOUT,
        )

    async def get_food_nutrition(self, fdc_id: str) -> IngredientFoodNutritionData:
        if not self.settings.FDC_API_KEY:
            raise FdcNotConfiguredError()
        if not _FDC_ID.fullmatch(fdc_id):
            raise FdcFoodNotFoundError()

        try:
            async with httpx.AsyncClient(
                transport=self._build_transport(),
                headers={"X-Api-Key": self.settings.FDC_API_KEY},
                timeout=FDC_TIMEOUT,
            ) as client:
                response = await client.get(f"{FDC_API_URL}/food/{fdc_id}")
        except Exception as e:
            self.logger.error(f"FDC request for food {fdc_id} failed: {e}")
            raise FdcRequestError() from e

        if response.status_code in (400, 404):
            raise FdcFoodNotFoundError()
        if response.status_code != 200:
            self.logger.error(f"FDC request for food {fdc_id} failed with status {response.status_code}")
            raise FdcRequestError()

        try:
            nutrition = parse_food(response.json())
        except Exception as e:
            self.logger.error(f"Unable to read FDC food {fdc_id}: {e}")
            raise FdcRequestError() from e

        if not nutrition.nutrients:
            raise FdcNoNutritionDataError()

        return nutrition
