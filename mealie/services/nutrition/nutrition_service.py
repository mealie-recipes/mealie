from statistics import fmean
from typing import cast

from pydantic import UUID4

from mealie.repos.repository_factory import AllRepositories
from mealie.schema.recipe.recipe_ingredient import (
    IngredientFoodNutritionOut,
    IngredientUnitCreate,
    IngredientUnitOut,
    RecipeIngredient,
    StandardizedUnitType,
)
from mealie.schema.recipe.recipe_nutrition import Nutrition
from mealie.schema.recipe.recipe_nutrition_calculation import (
    NutritionCalculationOut,
    NutritionSkippedIngredient,
    NutritionSkipReason,
)
from mealie.services._base_service import BaseService
from mealie.services.parser_services.parser_utils import UnitConverter

# FDC portion units that are volumes, mapped to their pint unit
PORTION_VOLUME_UNITS = {
    "cup": "cup",
    "cups": "cup",
    "tablespoon": "tablespoon",
    "tablespoons": "tablespoon",
    "tbsp": "tablespoon",
    "teaspoon": "teaspoon",
    "teaspoons": "teaspoon",
    "tsp": "teaspoon",
    "fl oz": "fluid_ounce",
    "fluid ounce": "fluid_ounce",
    "fluid ounces": "fluid_ounce",
    "ml": "milliliter",
    "milliliter": "milliliter",
    "milliliters": "milliliter",
    "liter": "liter",
    "liters": "liter",
    "pint": "pint",
    "pints": "pint",
    "quart": "quart",
    "quarts": "quart",
}

# FDC portion units that give the weight of one item, in order of preference
COUNT_PORTION_UNITS = ("medium", "each", "whole", "piece", "large", "small")

# Nutrition fields in milligrams or kilocalories, which are shown without decimals
WHOLE_NUMBER_NUTRIENTS = {"calories", "cholesterol_content", "sodium_content"}


class SkipIngredient(Exception):
    def __init__(self, reason: NutritionSkipReason) -> None:
        self.reason = reason
        super().__init__(reason)


def _portion_volume_unit(portion_unit: str) -> str | None:
    for name in sorted(PORTION_VOLUME_UNITS, key=len, reverse=True):
        if portion_unit == name or portion_unit.startswith(f"{name} "):
            return PORTION_VOLUME_UNITS[name]
    return None


def _format_value(name: str, value: float) -> str:
    rounded = round(value) if name in WHOLE_NUMBER_NUTRIENTS else round(value, 1)
    return str(int(rounded)) if float(rounded).is_integer() else str(rounded)


class NutritionService(BaseService):
    """Calculates recipe nutrition from the nutrition data of the ingredient foods."""

    def __init__(self, repos: AllRepositories) -> None:
        super().__init__()
        self.repos = repos
        self.converter = UnitConverter()
        self._foods: dict[UUID4, IngredientFoodNutritionOut | None] = {}

    def _get_food(self, food_id: UUID4) -> IngredientFoodNutritionOut | None:
        if food_id not in self._foods:
            food = self.repos.ingredient_foods.get_one(food_id, override_schema=IngredientFoodNutritionOut)
            self._foods[food_id] = cast(IngredientFoodNutritionOut | None, food)
        return self._foods[food_id]

    def _get_unit(self, ingredient: RecipeIngredient) -> IngredientUnitOut | IngredientUnitCreate | None:
        if ingredient.unit and ingredient.unit.id:
            return self.repos.ingredient_units.get_one(ingredient.unit.id) or ingredient.unit
        return ingredient.unit

    def _density(self, food: IngredientFoodNutritionOut) -> float | None:
        """Grams per milliliter, from the food portions that are volumes"""
        densities: list[float] = []
        for portion in food.portions:
            volume_unit = _portion_volume_unit(portion.unit)
            if volume_unit:
                milliliters, _ = self.converter.convert(portion.amount, volume_unit, StandardizedUnitType.MILLILITER)
                densities.append(portion.gram_weight / milliliters)
        return fmean(densities) if densities else None

    def _portion_weight(
        self, food: IngredientFoodNutritionOut, unit: IngredientUnitOut | IngredientUnitCreate | None
    ) -> float | None:
        """Grams per one of `unit`, or per one item if there is no unit"""
        if unit:
            names = [unit.name, unit.plural_name, unit.abbreviation, unit.plural_abbreviation]
            names += [alias.name for alias in unit.aliases]
            candidates = [{name.strip().lower() for name in names if name and name.strip()}]
        else:
            candidates = [{name} for name in COUNT_PORTION_UNITS]

        for portion_units in candidates:
            weights = [p.gram_weight / p.amount for p in food.portions if p.unit in portion_units]
            if weights:
                return fmean(weights)
        return None

    def _amount_in_basis(self, ingredient: RecipeIngredient, food: IngredientFoodNutritionOut) -> float:
        """The ingredient amount in the unit that the food nutrients use (grams or milliliters)"""
        basis = food.nutrient_basis or StandardizedUnitType.GRAM
        quantity = ingredient.quantity or 0
        if quantity <= 0:
            raise SkipIngredient(NutritionSkipReason.no_quantity)

        unit = self._get_unit(ingredient)
        if unit and unit.standard_unit and unit.standard_quantity:
            standard_quantity = quantity * unit.standard_quantity
            try:
                if self.converter.can_convert(unit.standard_unit, basis):
                    return self.converter.convert(standard_quantity, unit.standard_unit, basis)[0]

                density = self._density(food)
                if density is None:
                    raise SkipIngredient(NutritionSkipReason.no_portion_weight)

                if basis == StandardizedUnitType.GRAM:
                    milliliters, _ = self.converter.convert(
                        standard_quantity, unit.standard_unit, StandardizedUnitType.MILLILITER
                    )
                    return milliliters * density

                grams, _ = self.converter.convert(standard_quantity, unit.standard_unit, StandardizedUnitType.GRAM)
                return grams / density
            except SkipIngredient:
                raise
            except Exception as e:
                raise SkipIngredient(NutritionSkipReason.unit_not_convertible) from e

        portion_weight = self._portion_weight(food, unit)
        if portion_weight is None:
            reason = NutritionSkipReason.unit_not_convertible if unit else NutritionSkipReason.no_portion_weight
            raise SkipIngredient(reason)

        grams = quantity * portion_weight
        if basis == StandardizedUnitType.GRAM:
            return grams

        density = self._density(food)
        if density is None:
            raise SkipIngredient(NutritionSkipReason.no_portion_weight)
        return grams / density

    def _ingredient_nutrients(self, ingredient: RecipeIngredient) -> dict[str, float]:
        if ingredient.referenced_recipe:
            raise SkipIngredient(NutritionSkipReason.referenced_recipe)
        if not (ingredient.food and ingredient.food.id):
            raise SkipIngredient(NutritionSkipReason.no_food)

        food = self._get_food(ingredient.food.id)
        if not food:
            raise SkipIngredient(NutritionSkipReason.no_food)
        if not food.nutrients:
            raise SkipIngredient(NutritionSkipReason.no_nutrition_data)

        factor = self._amount_in_basis(ingredient, food) / 100
        return {nutrient.name: nutrient.value * factor for nutrient in food.nutrients}

    def calculate(self, ingredients: list[RecipeIngredient], servings: float | None) -> NutritionCalculationOut:
        """
        Adds up the nutrients of the ingredients and divides them by the servings.

        Skips ingredients that have no amount, no food with nutrition data, or an amount that
        cannot be converted to the unit of the food nutrients.
        """
        totals: dict[str, float] = {}
        skipped: list[NutritionSkippedIngredient] = []

        for ingredient in ingredients:
            display = ingredient.display or ingredient.note or ""
            if not (ingredient.food or ingredient.referenced_recipe or display.strip()):
                continue

            try:
                nutrients = self._ingredient_nutrients(ingredient)
            except SkipIngredient as e:
                skipped.append(
                    NutritionSkippedIngredient(reference_id=ingredient.reference_id, display=display, reason=e.reason)
                )
                continue

            for name, value in nutrients.items():
                totals[name] = totals.get(name, 0) + value

        servings = servings if servings and servings > 0 else 1
        nutrition = Nutrition.model_validate(
            {name: _format_value(name, value / servings) for name, value in totals.items()}
        )
        return NutritionCalculationOut(nutrition=nutrition, skipped_ingredients=skipped)
