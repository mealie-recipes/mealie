import pytest

from mealie.schema.recipe.recipe import RecipeDraft
from mealie.schema.recipe.recipe_ingredient import IngredientFoodCreate, RecipeIngredient
from mealie.services.recipe.recipe_pdf_service import RecipePdfRenderer


@pytest.mark.parametrize(
    "ingredient,expected",
    [
        (RecipeIngredient(quantity=1, referenced_recipe=RecipeDraft(name="Pizza Dough")), "1 Pizza Dough"),
        (RecipeIngredient(referenced_recipe=RecipeDraft(name="Pizza Dough")), "Pizza Dough"),
        (
            RecipeIngredient(quantity=1, note="chopped", referenced_recipe=RecipeDraft(name="Pizza Dough")),
            "1 Pizza Dough chopped",
        ),
        (
            RecipeIngredient(
                quantity=1, food=IngredientFoodCreate(name="flour"), referenced_recipe=RecipeDraft(name="Pizza Dough")
            ),
            "1 flour",
        ),
        (RecipeIngredient(quantity=2, note="eggs"), "2 eggs"),
    ],
)
def test_pdf_ingredient_text_includes_linked_recipe_name(ingredient: RecipeIngredient, expected: str):
    assert RecipePdfRenderer._ingredient_text(ingredient) == expected
