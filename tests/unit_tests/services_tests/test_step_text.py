import json
from pathlib import Path

import pytest

from mealie.schema.recipe.recipe import RecipeDraft
from mealie.schema.recipe.recipe_ingredient import RecipeIngredient
from mealie.schema.recipe.recipe_step import IngredientReferences, RecipeStep
from mealie.services.recipe.step_text import render_step_text

# Shared with frontend/app/composables/recipes/__tests__/use-step-text.test.ts
SHARED = json.loads((Path(__file__).parents[2] / "data" / "step_text_cases.json").read_text())
INGREDIENTS = [RecipeIngredient.model_validate(ingredient) for ingredient in SHARED["ingredients"]]


@pytest.mark.parametrize("case", SHARED["cases"], ids=lambda case: case["text"])
def test_render_step_text(case: dict) -> None:
    references = [IngredientReferences(reference_id=reference_id) for reference_id in case["linked"]]
    step = RecipeStep(text=case["text"], ingredient_references=references)
    assert render_step_text(step, INGREDIENTS) == case["expected"]


def test_render_step_text_linked_recipe() -> None:
    stock = RecipeIngredient(quantity=2, referenced_recipe=RecipeDraft(name="Chicken Stock"))
    assert render_step_text(RecipeStep(text="Pour in {chicken stock}"), [stock]) == "Pour in 2 Chicken Stock"
