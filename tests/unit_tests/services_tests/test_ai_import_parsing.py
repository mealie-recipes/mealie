from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import pytest

from mealie.lang import get_locale_provider
from mealie.schema.openai.compiled_source import OpenAICompiledSource
from mealie.schema.openai.recipe import OpenAIRecipe, OpenAIRecipeIngredient, OpenAIRecipeInstruction
from mealie.schema.recipe.recipe import RecipeDraft
from mealie.schema.recipe.recipe_ingredient import (
    IngredientFoodCreate,
    IngredientFoodOut,
    IngredientUnitCreate,
    IngredientUnitOut,
    ParsedIngredient,
    RecipeIngredient,
)
from mealie.services.recipe.import_workflow.steps.build_recipe import BuildRecipeStep
from mealie.services.recipe.import_workflow.steps.parse_ingredients import ParseIngredientsStep
from mealie.services.recipe.import_workflow.workflow import RecipeImportWorkflow


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "food", "unit", "quantity"),
    [("1/2 cup flour", "flour", "cup", 0.5), ("1/2 כוס קמח", "קמח", "כוס", 0.5)],
)
async def test_import_parses_ingredients_without_losing_references(text: str, food: str, unit: str, quantity: float):
    ingredient = RecipeIngredient(title="Dough", note=text)
    recipe = RecipeDraft(name="Bread", recipe_ingredient=[ingredient])
    ctx = SimpleNamespace(
        draft_recipe=recipe,
        repos=SimpleNamespace(
            scoped_group_id=uuid4(),
            session=object(),
            ingredient_foods=SimpleNamespace(create=Mock(return_value=IngredientFoodOut(id=uuid4(), name=food))),
            ingredient_units=SimpleNamespace(create=Mock(return_value=IngredientUnitOut(id=uuid4(), name=unit))),
        ),
        translator=get_locale_provider("en-US"),
    )
    parsed = RecipeIngredient(
        quantity=quantity,
        food=IngredientFoodCreate(name=food),
        unit=IngredientUnitCreate(name=unit),
        original_text=text,
    )
    with patch("mealie.services.recipe.import_workflow.steps.parse_ingredients.OpenAIParser") as parser:
        parser.return_value.parse = AsyncMock(return_value=[ParsedIngredient(input=text, ingredient=parsed)])
        await ParseIngredientsStep().run(ctx)
    result = recipe.recipe_ingredient[0]
    assert result.quantity == quantity
    assert result.food.name == food
    assert result.unit.name == unit
    assert result.food.id is not None
    assert result.unit.id is not None
    assert ctx.repos.ingredient_foods.create.call_args.args[0].group_id == ctx.repos.scoped_group_id
    assert ctx.repos.ingredient_units.create.call_args.args[0].group_id == ctx.repos.scoped_group_id
    assert result.original_text == text
    assert result.title == "Dough"
    assert result.reference_id == ingredient.reference_id


@pytest.mark.asyncio
async def test_import_reuses_existing_foods_and_units():
    food = IngredientFoodOut(id=uuid4(), name="flour")
    unit = IngredientUnitOut(id=uuid4(), name="cup")
    original = RecipeIngredient(note="1/2 cup flour")
    ctx = SimpleNamespace(
        draft_recipe=RecipeDraft(name="Bread", recipe_ingredient=[original]),
        repos=SimpleNamespace(
            scoped_group_id=uuid4(), session=object(), ingredient_foods=Mock(), ingredient_units=Mock()
        ),
        translator=get_locale_provider("en-US"),
    )
    result = ParsedIngredient(input=original.note, ingredient=RecipeIngredient(quantity=0.5, food=food, unit=unit))
    with patch("mealie.services.recipe.import_workflow.steps.parse_ingredients.OpenAIParser") as parser:
        parser.return_value.parse = AsyncMock(return_value=[result])
        await ParseIngredientsStep().run(ctx)
    ctx.repos.ingredient_foods.create.assert_not_called()
    ctx.repos.ingredient_units.create.assert_not_called()
    assert ctx.draft_recipe.recipe_ingredient[0].food.id == food.id
    assert ctx.draft_recipe.recipe_ingredient[0].unit.id == unit.id


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [RuntimeError("Provider unavailable"), None])
async def test_import_preserves_original_lines_when_parsing_fails(failure: Exception | None):
    ingredient = RecipeIngredient(note="2 כוסות קמח")
    recipe = RecipeDraft(name="Bread", recipe_ingredient=[ingredient])
    ctx = SimpleNamespace(
        draft_recipe=recipe,
        repos=SimpleNamespace(scoped_group_id=uuid4(), session=object()),
        translator=get_locale_provider("en-US"),
    )
    with patch("mealie.services.recipe.import_workflow.steps.parse_ingredients.OpenAIParser") as parser:
        parser.return_value.parse = AsyncMock(side_effect=failure, return_value=[])
        result = await RecipeImportWorkflow(steps=[ParseIngredientsStep()]).run(ctx)
    assert result.outcomes["parse-ingredients"] == "failed"
    assert result.recipe.recipe_ingredient[0] == ingredient


@pytest.mark.asyncio
@pytest.mark.parametrize("correction_fails", [False, True])
async def test_build_retries_when_steps_are_missing(correction_fails: bool):
    incomplete = OpenAIRecipe(
        name="Bread", description="Mix and bake.", ingredients=[OpenAIRecipeIngredient(text="2 cups flour")]
    )
    complete = incomplete.model_copy(update={"instructions": [OpenAIRecipeInstruction(text="Mix and bake.")]})
    correction = RuntimeError("Provider unavailable") if correction_fails else complete
    ai = SimpleNamespace(get_prompt=lambda _: "prompt", get_response=AsyncMock(side_effect=[incomplete, correction]))
    ctx = SimpleNamespace(
        ai=ai,
        compiled_source=OpenAICompiledSource(contains_recipe=True, content="2 cups flour. Mix and bake."),
        translator=get_locale_provider("en-US"),
        user=None,
        household=None,
        input=SimpleNamespace(images=[], url=None),
        draft_recipe=None,
    )
    await BuildRecipeStep().run(ctx)
    assert ai.get_response.await_count == 2
    assert ctx.draft_recipe.recipe_ingredient[0].note == "2 cups flour"
    if not correction_fails:
        assert ctx.draft_recipe.recipe_instructions[0].text == "Mix and bake."
