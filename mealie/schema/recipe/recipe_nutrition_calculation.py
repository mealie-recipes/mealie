from enum import StrEnum

from pydantic import UUID4

from mealie.schema._mealie import MealieModel
from mealie.schema._mealie.mealie_model import MealieOutModel

from .recipe_ingredient import RecipeIngredient
from .recipe_nutrition import Nutrition


class NutritionSkipReason(StrEnum):
    no_food = "no_food"
    no_nutrition_data = "no_nutrition_data"
    unit_not_convertible = "unit_not_convertible"
    """The unit has no standard unit, and no portion of the food uses the unit"""
    no_portion_weight = "no_portion_weight"
    """The amount is a volume or a count, and the food has no portion weight to convert it to a mass"""
    referenced_recipe = "referenced_recipe"


class NutritionCalculationRequest(MealieModel):
    ingredients: list[RecipeIngredient]
    servings: float | None = None


class NutritionIngredientReference(MealieOutModel):
    reference_id: UUID4
    display: str


class NutritionSkippedIngredient(NutritionIngredientReference):
    reason: NutritionSkipReason


class NutritionCalculationOut(MealieOutModel):
    nutrition: Nutrition
    """Values per serving"""
    skipped_ingredients: list[NutritionSkippedIngredient] = []
    """Ingredients with an amount that the calculation could not use"""
    ingredients_without_amount: list[NutritionIngredientReference] = []
