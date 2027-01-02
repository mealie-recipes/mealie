from statistics import fmean
from typing import cast

from pydantic import UUID4

from mealie.repos.repository_factory import AllRepositories
from mealie.schema.recipe.recipe_ingredient import (
    IngredientFoodNutritionOut,
    IngredientFoodPortion,
    IngredientFoodPortionSource,
    IngredientUnitCreate,
    IngredientUnitOut,
    RecipeIngredient,
    StandardizedUnitType,
)
from mealie.schema.recipe.recipe_nutrition import Nutrition
from mealie.schema.recipe.recipe_nutrition_calculation import (
    NutritionCalculationOut,
    NutritionIngredientReference,
    NutritionSkippedIngredient,
    NutritionSkipReason,
)
from mealie.services._base_service import BaseService
from mealie.services.parser_services.parser_utils import UnitConverter

# Portion units that are volumes, mapped to their pint unit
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
    "dl": "deciliter",
    "deciliter": "deciliter",
    "deciliters": "deciliter",
    "l": "liter",
    "liter": "liter",
    "liters": "liter",
    "pint": "pint",
    "pints": "pint",
    "quart": "quart",
    "quarts": "quart",
}

# Portion units that give the weight of one item, in order of preference
PIECE_PORTION_UNITS = ("piece", "each", "whole", "item", "fruit", "medium", "large", "small")

# Nutrition fields in milligrams or kilocalories, which are shown without decimals
WHOLE_NUMBER_NUTRIENTS = {"calories", "cholesterol_content", "sodium_content"}


class SkipIngredient(Exception):
    def __init__(self, reason: NutritionSkipReason) -> None:
        self.reason = reason
        super().__init__(reason)


class MissingAmount(Exception):
    pass


def _portion_volume_unit(portion_unit: str) -> str | None:
    portion_unit = portion_unit.strip().lower()
    for name in sorted(PORTION_VOLUME_UNITS, key=len, reverse=True):
        if portion_unit == name or portion_unit.startswith(f"{name} "):
            return PORTION_VOLUME_UNITS[name]
    return None


def _unit_names(unit: IngredientUnitOut | IngredientUnitCreate) -> set[str]:
    names = [unit.name, unit.plural_name, unit.abbreviation, unit.plural_abbreviation]
    names += [alias.name for alias in unit.aliases]
    return {name.strip().lower() for name in names if name and name.strip()}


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

    @staticmethod
    def _preferred(portions: list[IngredientFoodPortion]) -> list[IngredientFoodPortion]:
        """The portions that a user added or changed, if there are any, else all of them"""
        user_portions = [p for p in portions if p.source == IngredientFoodPortionSource.user]
        return user_portions or portions

    def _density(self, food: IngredientFoodNutritionOut) -> float | None:
        """Grams per milliliter, from the food portions that are volumes"""
        densities: list[float] = []
        for portion in self._preferred([p for p in food.portions if _portion_volume_unit(p.unit)]):
            volume_unit = _portion_volume_unit(portion.unit)
            if volume_unit:
                milliliters, _ = self.converter.convert(portion.amount, volume_unit, StandardizedUnitType.MILLILITER)
                densities.append(portion.gram_weight / milliliters)
        return fmean(densities) if densities else None

    def _portion_weight(self, food: IngredientFoodNutritionOut, names: set[str]) -> float | None:
        """Grams per one of the portion unit with one of `names`"""
        matches = self._preferred([p for p in food.portions if p.unit.strip().lower() in names])
        return fmean(p.gram_weight / p.amount for p in matches) if matches else None

    def _piece_weight(self, food: IngredientFoodNutritionOut) -> float | None:
        """Grams per one item of the food"""
        for name in PIECE_PORTION_UNITS:
            weight = self._portion_weight(food, {name})
            if weight is not None:
                return weight
        return None

    def _grams_in_basis(self, grams: float, food: IngredientFoodNutritionOut, basis: StandardizedUnitType) -> float:
        if basis == StandardizedUnitType.GRAM:
            return grams

        density = self._density(food)
        if density is None:
            raise SkipIngredient(NutritionSkipReason.no_portion_weight)
        return grams / density

    def _standard_amount_in_basis(
        self, quantity: float, standard_unit: str, food: IngredientFoodNutritionOut, basis: StandardizedUnitType
    ) -> float:
        try:
            if self.converter.can_convert(standard_unit, basis):
                return self.converter.convert(quantity, standard_unit, basis)[0]

            density = self._density(food)
            if density is None:
                raise SkipIngredient(NutritionSkipReason.no_portion_weight)

            if basis == StandardizedUnitType.GRAM:
                milliliters, _ = self.converter.convert(quantity, standard_unit, StandardizedUnitType.MILLILITER)
                return milliliters * density

            grams, _ = self.converter.convert(quantity, standard_unit, StandardizedUnitType.GRAM)
            return grams / density
        except SkipIngredient:
            raise
        except Exception as e:
            raise SkipIngredient(NutritionSkipReason.unit_not_convertible) from e

    def _amount_in_basis(self, ingredient: RecipeIngredient, food: IngredientFoodNutritionOut) -> float:
        """
        The ingredient amount in the unit that the food nutrients use (grams or milliliters).

        A food portion with the name, plural name, abbreviation, or an alias of the unit comes first.
        An amount without a unit, or with a unit that counts pieces, uses the piece weight of the food.
        Other units convert through their standard unit.
        """
        basis = food.nutrient_basis or StandardizedUnitType.GRAM
        quantity = ingredient.quantity or 0
        unit = self._get_unit(ingredient)

        if unit:
            weight = self._portion_weight(food, _unit_names(unit))
            if weight is not None:
                return self._grams_in_basis(quantity * weight, food, basis)

        if not unit or unit.counts_pieces:
            weight = self._piece_weight(food)
            if weight is None:
                raise SkipIngredient(NutritionSkipReason.no_portion_weight)
            return self._grams_in_basis(quantity * weight, food, basis)

        if not (unit.standard_unit and unit.standard_quantity):
            raise SkipIngredient(NutritionSkipReason.unit_not_convertible)
        return self._standard_amount_in_basis(quantity * unit.standard_quantity, unit.standard_unit, food, basis)

    def _ingredient_nutrients(self, ingredient: RecipeIngredient) -> dict[str, float]:
        if ingredient.referenced_recipe:
            raise SkipIngredient(NutritionSkipReason.referenced_recipe)

        food = self._get_food(ingredient.food.id) if ingredient.food and ingredient.food.id else None
        if food and food.no_nutrition:
            return {}
        if (ingredient.quantity or 0) <= 0:
            raise MissingAmount()
        if not food:
            raise SkipIngredient(NutritionSkipReason.no_food)
        if not food.nutrients:
            raise SkipIngredient(NutritionSkipReason.no_nutrition_data)

        factor = self._amount_in_basis(ingredient, food) / 100
        return {nutrient.name: nutrient.value * factor for nutrient in food.nutrients}

    def calculate(self, ingredients: list[RecipeIngredient], servings: float | None) -> NutritionCalculationOut:
        """
        Adds up the nutrients of the ingredients and divides them by the servings.

        Skips ingredients that have no food with nutrition data, or an amount that cannot be
        converted to the unit of the food nutrients. Foods marked as `no_nutrition` add nothing.
        Ingredients without an amount are listed apart from the skipped ones.
        """
        totals: dict[str, float] = {}
        skipped: list[NutritionSkippedIngredient] = []
        without_amount: list[NutritionIngredientReference] = []

        for ingredient in ingredients:
            display = ingredient.display or ingredient.note or ""
            if not (ingredient.food or ingredient.referenced_recipe or display.strip()):
                continue

            try:
                nutrients = self._ingredient_nutrients(ingredient)
            except MissingAmount:
                without_amount.append(
                    NutritionIngredientReference(reference_id=ingredient.reference_id, display=display)
                )
                continue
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
        return NutritionCalculationOut(
            nutrition=nutrition, skipped_ingredients=skipped, ingredients_without_amount=without_amount
        )
