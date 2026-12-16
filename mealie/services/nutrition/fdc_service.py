import re
from typing import Any

import httpx

from mealie.pkgs import safehttp
from mealie.schema.recipe.recipe_ingredient import (
    IngredientFoodNutrient,
    IngredientFoodNutritionData,
    IngredientFoodPortion,
    IngredientFoodPortionSource,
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

_FDC_ID = re.compile(r"[0-9]{1,12}")
_AMOUNT = r"\d+(?:\.\d+)?(?:\s+\d+/\d+|/\d+)?"
_LEADING_AMOUNT = re.compile(rf"^\s*(?P<amount>{_AMOUNT})\s*")

# The volume units that FDC uses in portion text, mapped to the name that Mealie stores
_VOLUME_UNITS = {
    "cup": "cup",
    "cups": "cup",
    "tablespoon": "tbsp",
    "tablespoons": "tbsp",
    "tbsp": "tbsp",
    "teaspoon": "tsp",
    "teaspoons": "tsp",
    "tsp": "tsp",
    "fl oz": "fl oz",
    "fluid ounce": "fl oz",
    "fluid ounces": "fl oz",
}
_VOLUME_IN_TEXT = re.compile(
    rf"(?:(?P<amount>{_AMOUNT})\s*)?\b(?P<unit>{'|'.join(sorted(_VOLUME_UNITS, key=len, reverse=True))})\b"
)

# Portion text that names one whole item. FDC also names it after the food, e.g. "onion".
_PIECE_WORDS = {"each", "piece", "pieces", "item", "items", "fruit", "fruits", "whole"}
_SIZE_WORDS = ("small", "medium", "large")
PIECE_UNIT = "piece"

# Portions that do not help to weigh a recipe amount: a serving size, or a mass that Mealie converts itself
_IGNORED_PORTIONS = {"", "undetermined", "racc", "nlea serving", "quantity not specified"}
_MASS_UNITS = {"oz", "ounce", "ounces", "lb", "lbs", "pound", "pounds", "g", "gram", "grams", "kg"}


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
    """Reads "2", "0.5", "1/2", or "1 1/2" """
    if not text:
        return None
    total = 0.0
    for part in text.split():
        if "/" in part:
            numerator, denominator = part.split("/", 1)
            if not float(denominator):
                return None
            total += float(numerator) / float(denominator)
        else:
            total += float(part)
    return total


def _word_forms(word: str) -> set[str]:
    forms = {word}
    if word.endswith("es"):
        forms.add(word[:-2])
    if word.endswith("s"):
        forms.add(word[:-1])
    return forms


def _food_word(description: str) -> str:
    """The first word of an FDC food description, e.g. "onions" for "Onions, yellow, raw" """
    words = description.split(",", 1)[0].lower().split()
    return words[0] if words else ""


def _portion_from_text(
    amount: float | None, text: str, gram_weight: float, food_word: str
) -> IngredientFoodPortion | None:
    """
    Converts FDC portion text, such as "cup, chopped", "1 serving (1/4 cup)", "medium (2-1/2" dia)",
    or "Onion", to a portion that recipe amounts can match.

    Volumes get the unit name that Mealie uses (`cup`, `tbsp`, `tsp`, `fl oz`). Text that names one
    whole item, or names the food itself, gets the unit `piece`, or the size word if the text has one.
    """
    text = text.strip().lower()
    match = _LEADING_AMOUNT.match(text)
    if match:
        amount = amount or _parse_amount(match.group("amount"))
        text = text[match.end() :]

    unit = ""
    volume = _VOLUME_IN_TEXT.search(text)
    if volume:
        unit = _VOLUME_UNITS[volume.group("unit")]
        # In text such as "serving (1/4 cup)", the volume amount applies to the full portion
        if volume.group("amount") and volume.start() > 0:
            amount = _parse_amount(volume.group("amount"))
    else:
        head = re.split(r"[,(]", text, maxsplit=1)[0].strip()
        words = head.split()
        if head in _IGNORED_PORTIONS or (words and words[0] in _MASS_UNITS):
            return None

        food_forms = _word_forms(food_word) if food_word else set()
        if any(w in _PIECE_WORDS or _word_forms(w) & food_forms for w in words):
            unit = next((w for w in words if w in _SIZE_WORDS), PIECE_UNIT)
        else:
            unit = head

    if not unit or not amount or amount <= 0:
        return None

    return IngredientFoodPortion(
        amount=amount, unit=unit, gram_weight=gram_weight, source=IngredientFoodPortionSource.fdc
    )


def parse_portion(data: dict[str, Any], food_word: str = "") -> IngredientFoodPortion | None:
    """
    Converts an FDC food portion to an `IngredientFoodPortion`.

    The data types store the unit in different places: Foundation foods use `measureUnit`,
    SR Legacy foods use `modifier` (e.g. "cup, chopped"), and survey (FNDDS) foods use
    `portionDescription` (e.g. "1 medium") and put a numeric code in `modifier`.
    """
    gram_weight = data.get("gramWeight")
    if not gram_weight or gram_weight <= 0:
        return None

    measure_unit = str((data.get("measureUnit") or {}).get("name") or "").strip()
    modifier = str(data.get("modifier") or "").strip()
    description = str(data.get("portionDescription") or "").strip()

    if measure_unit.lower() not in _IGNORED_PORTIONS:
        text = measure_unit
    elif modifier and not modifier.isdigit():
        text = modifier
    else:
        text = description

    return _portion_from_text(data.get("amount"), text, gram_weight, food_word)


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

    food_word = _food_word(str(data.get("description") or ""))
    portions = [p for p in (parse_portion(portion, food_word) for portion in data.get("foodPortions") or []) if p]

    # Branded foods give their nutrients per 100 ml when the serving size is a volume
    serving_size_unit = str(data.get("servingSizeUnit") or "").lower()
    if serving_size_unit in ("ml", "mlt"):
        nutrient_basis = StandardizedUnitType.MILLILITER
    else:
        nutrient_basis = StandardizedUnitType.GRAM
        serving_size = data.get("servingSize")
        household_serving = str(data.get("householdServingFullText") or "")
        if serving_size and household_serving and serving_size_unit in ("g", "grm"):
            portion = _portion_from_text(None, household_serving, serving_size, food_word)
            if portion:
                portions.append(portion)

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
