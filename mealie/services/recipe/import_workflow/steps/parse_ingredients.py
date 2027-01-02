from mealie.schema.recipe.recipe_ingredient import (
    IngredientFoodOut,
    IngredientFoodSave,
    IngredientUnitOut,
    IngredientUnitSave,
)
from mealie.services.parser_services.openai.parser import OpenAIParser

from ..base import WorkflowStep
from ..context import WorkflowContext


class ParseIngredientsStep(WorkflowStep):
    """Parse imported ingredient lines after translation, retaining their source and step links."""

    name = "parse-ingredients"
    required = False

    def should_run(self, ctx: WorkflowContext) -> bool:
        return bool(ctx.draft_recipe and ctx.draft_recipe.recipe_ingredient)

    async def run(self, ctx: WorkflowContext) -> None:
        recipe = ctx.draft_recipe
        group_id = ctx.repos.scoped_group_id
        if not recipe or not group_id:
            return

        ingredients = recipe.recipe_ingredient
        parser = OpenAIParser(group_id, ctx.repos.session, ctx.translator)
        parsed = await parser.parse([ingredient.display for ingredient in ingredients])
        if len(parsed) != len(ingredients):
            raise ValueError("Ingredient parser returned an unexpected number of ingredients")
        # Construct the complete replacement before mutating the recipe. A provider error
        # leaves the original lines intact through the workflow's optional-step handling.
        replacements = []
        foods: dict[str, IngredientFoodOut] = {}
        units: dict[str, IngredientUnitOut] = {}
        for original, result in zip(ingredients, parsed, strict=True):
            ingredient = result.ingredient
            if ingredient.food and not ingredient.food.id:
                key = ingredient.food.name.strip().casefold()
                if key not in foods:
                    foods[key] = ctx.repos.ingredient_foods.create(
                        IngredientFoodSave(**ingredient.food.model_dump(exclude={"id"}), group_id=group_id)
                    )
                ingredient.food = foods[key]
            if ingredient.unit and not ingredient.unit.id:
                key = ingredient.unit.name.strip().casefold()
                if key not in units:
                    units[key] = ctx.repos.ingredient_units.create(
                        IngredientUnitSave(**ingredient.unit.model_dump(exclude={"id"}), group_id=group_id)
                    )
                ingredient.unit = units[key]
            ingredient.title = original.title
            ingredient.reference_id = original.reference_id
            replacements.append(ingredient)
        recipe.recipe_ingredient = replacements
