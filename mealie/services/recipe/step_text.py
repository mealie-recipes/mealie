import re

from mealie.schema.recipe.recipe_ingredient import RecipeIngredient
from mealie.schema.recipe.recipe_step import RecipeStep

# Keep in sync with frontend/app/composables/recipes/use-step-text.ts
PLACEHOLDER = re.compile(r"\{([^{}\n]+)\}")
PORTION = re.compile(r"(.+):\s*(\d+(?:\.\d+)?)(?:/(\d+))?", re.ASCII)


def _ingredient_names(ingredient: RecipeIngredient) -> set[str]:
    names: list[str | None] = []
    if ingredient.food:
        names += [ingredient.food.name, ingredient.food.plural_name]
    if ingredient.referenced_recipe:
        names.append(ingredient.referenced_recipe.name)

    found = [name for name in names if name]
    if ingredient.note:
        found += [f"{name}, {ingredient.note}" for name in found]

    return {name.strip().lower() for name in found}


def _resolve_ingredient(name: str, ingredients: list[RecipeIngredient], step: RecipeStep) -> RecipeIngredient | None:
    search = name.strip().lower()
    matches = [ingredient for ingredient in ingredients if search in _ingredient_names(ingredient)]
    if len(matches) > 1:
        linked_ids = {ref.reference_id for ref in step.ingredient_references}
        matches = [ingredient for ingredient in matches if ingredient.reference_id in linked_ids]

    return matches[0] if len(matches) == 1 else None


def _parse_portion(numerator: str, denominator: str | None) -> float | None:
    divisor = int(denominator) if denominator else 1
    portion = float(numerator) / divisor if divisor else 0
    return portion if 0 < portion <= 1 else None


def _format_amount(ingredient: RecipeIngredient, portion: float) -> str:
    quantity = ingredient.quantity * portion if ingredient.quantity else ingredient.quantity
    amount = ingredient.model_copy(update={"quantity": quantity, "note": ""})._format_display()
    if not ingredient.food and ingredient.referenced_recipe:
        amount = f"{amount} {ingredient.referenced_recipe.name}".strip()

    return amount


def render_step_text(step: RecipeStep, ingredients: list[RecipeIngredient]) -> str:
    """
    Replaces `{flour}` with the ingredient's amount, and `{flour:1/2}` with that share of it.
    A placeholder that does not resolve to one amount stays as written.
    """

    def replace(match: re.Match[str]) -> str:
        placeholder, content = match[0], match[1]
        portion: float | None = 1

        ingredient = _resolve_ingredient(content, ingredients, step)
        if not ingredient:
            portion_match = PORTION.fullmatch(content)
            if not portion_match:
                return placeholder

            name, numerator, denominator = portion_match.groups()
            ingredient = _resolve_ingredient(name, ingredients, step)
            portion = _parse_portion(numerator, denominator)

        if not ingredient or not portion or (portion < 1 and not ingredient.quantity):
            return placeholder

        return _format_amount(ingredient, portion)

    return PLACEHOLDER.sub(replace, step.text)
