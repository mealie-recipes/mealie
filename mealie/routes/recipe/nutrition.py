from fastapi import APIRouter

from mealie.routes._base import BaseUserController, controller
from mealie.schema.recipe.recipe_nutrition_calculation import NutritionCalculationOut, NutritionCalculationRequest
from mealie.services.nutrition.nutrition_service import NutritionService

router = APIRouter(prefix="/nutrition")


@controller(router)
class RecipeNutritionController(BaseUserController):
    @router.post("/calculate", response_model=NutritionCalculationOut)
    def calculate(self, data: NutritionCalculationRequest):
        """Calculates the nutrition per serving from ingredients whose foods have nutrition data"""
        return NutritionService(self.repos).calculate(data.ingredients, data.servings)
