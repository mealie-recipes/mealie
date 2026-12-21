import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from mealie.schema.recipe.recipe import MAX_DURATION_SECONDS, RecipeDraft
from mealie.schema.recipe.recipe_ingredient import IngredientFoodCreate, IngredientUnitCreate, RecipeIngredient
from mealie.schema.reports.reports import ReportEntryCreate

from ._migration_base import BaseMigrator
from .utils.migration_alias import MigrationAlias
from .utils.migration_helpers import extract_zip, migration_budget

TEMPLATE_VALUE = re.compile(
    r"\{\{\s*(?:ingredients\[(?P<index>\d+)\](?:\.(?P<field>amount|unit|food|note))?"
    r"|scale\((?P<number>\d+(?:\.\d+)?)\))\s*\}\}"
)
"""Matches `{{ ingredients[0] }}`, `{{ ingredients[0].amount }}` and `{{ scale(2) }}`"""


def _build_ingredient(ingredient_data: dict[str, Any]) -> RecipeIngredient:
    unit = ingredient_data.get("unit") or {}
    food = ingredient_data.get("food") or {}
    amount = 0 if ingredient_data.get("no_amount") else float(ingredient_data.get("amount") or 0)

    return RecipeIngredient(
        quantity=amount or None,
        unit=IngredientUnitCreate(name=unit["name"], plural_name=unit.get("plural_name")) if unit.get("name") else None,
        food=IngredientFoodCreate(name=food["name"], plural_name=food.get("plural_name")) if food.get("name") else None,
        note=ingredient_data.get("note") or "",
    )


def _render_template_values(instruction: str, ingredients: list[RecipeIngredient]) -> str:
    """Replaces the template values in a Tandoor instruction with the text that Tandoor shows for them"""

    def replace(match: re.Match[str]) -> str:
        if match["number"]:
            return RecipeIngredient(quantity=float(match["number"])).display

        index = int(match["index"])
        if index >= len(ingredients):
            return match[0]

        ingredient = ingredients[index]
        match match["field"]:
            case "amount":
                return ingredient._format_quantity_for_display() if ingredient.quantity else ""
            case "unit":
                return ingredient._format_unit_for_display()
            case "food":
                return ingredient.food.name if ingredient.food else ""
            case "note":
                return ingredient.note or ""
            case _:
                return ingredient.model_copy(update={"note": ""})._format_display()

    return TEMPLATE_VALUE.sub(replace, instruction)


def extract_instructions_and_ingredients(
    steps: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[RecipeIngredient]]:
    """Returns the instructions and ingredients for a recipe, with each instruction linked to its ingredients"""

    instructions: list[dict[str, Any]] = []
    ingredients: list[RecipeIngredient] = []
    for step in steps:
        name = (step.get("name") or "").strip()
        ingredients_data = step.get("ingredients") or []

        # headers count towards the index in a template value, so they stay in this list
        step_ingredients = [_build_ingredient(ingredient) for ingredient in ingredients_data]
        linked: list[RecipeIngredient] = []
        title = name
        for data, ingredient in zip(ingredients_data, step_ingredients, strict=True):
            if data.get("is_header"):
                title = ingredient.note or title
                continue

            ingredient.title, title = title or None, ""
            linked.append(ingredient)

        ingredients.extend(linked)

        text = _render_template_values(step.get("instruction") or "", step_ingredients)
        if not text.strip() and not name:
            continue

        instructions.append(
            {
                "text": text if text.strip() else name,
                "summary": name if text.strip() else "",
                "ingredientReferences": [{"referenceId": ingredient.reference_id} for ingredient in linked],
                "durationSeconds": min((step.get("time") or 0) * 60, MAX_DURATION_SECONDS),
            }
        )

    return instructions, ingredients


def parse_times(working_time: int, waiting_time: int) -> tuple[int, int]:
    """Returns the performTime and totalTime, in minutes"""

    return working_time, working_time + waiting_time


class TandoorMigrator(BaseMigrator):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)

        self.name = "tandoor"

        self.key_aliases = [
            MigrationAlias(key="tags", alias="keywords", func=lambda kws: [kw["name"] for kw in kws if kw.get("name")]),
            MigrationAlias(key="orgURL", alias="source_url", func=None),
        ]

    def _process_recipe_document(self, source_dir: Path, recipe_data: dict) -> RecipeDraft:
        recipe_data["recipeInstructions"], ingredients = extract_instructions_and_ingredients(
            recipe_data.pop("steps", [])
        )
        recipe_data["performTime"], recipe_data["totalTime"] = parse_times(
            recipe_data.pop("working_time", 0), recipe_data.pop("waiting_time", 0)
        )

        servings = recipe_data.pop("servings", 0) or 0
        servings_text = recipe_data.pop("servings_text", "") or ""

        try:
            recipe_image_path = next(source_dir.glob("image.*"))
            recipe_data["image"] = str(recipe_image_path)
        except StopIteration:
            pass

        # the cleaner reads ingredients and yields as plain text, so these are set after it runs
        recipe = self.clean_recipe_dictionary(recipe_data)
        recipe.recipe_ingredient = ingredients
        if servings_text:
            recipe.recipe_yield_quantity, recipe.recipe_yield = servings, servings_text
        else:
            recipe.recipe_servings = servings

        return recipe

    def _migrate(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            budget = migration_budget()
            extract_zip(self.archive, tmpdir, budget)

            source_dir = self.get_zip_base_path(Path(tmpdir))

            recipes: list[RecipeDraft] = []
            for i, recipe_zip_file in enumerate(source_dir.glob("*.zip")):
                try:
                    recipe_dir = str(source_dir.joinpath(f"recipe_{i + 1}"))
                    os.makedirs(recipe_dir)

                    extract_zip(recipe_zip_file, recipe_dir, budget)

                    recipe_source_dir = Path(recipe_dir)
                    try:
                        recipe_json_path = next(recipe_source_dir.glob("*.json"))
                    except StopIteration as e:
                        raise Exception("recipe.json not found") from e

                    with open(recipe_json_path) as f:
                        recipes.append(self._process_recipe_document(recipe_source_dir, json.load(f)))

                except Exception as e:
                    self.report_entries.append(
                        ReportEntryCreate(
                            report_id=self.report_id,
                            success=False,
                            message="Failed to parse recipe",
                            exception=f"{type(e).__name__}: {e}",
                        )
                    )

            results = self.import_recipes_to_database(recipes)
            recipe_lookup = {r.slug: r for r in recipes}
            for slug, recipe_id, status in results:
                if status and recipe_id:
                    try:
                        r = recipe_lookup.get(slug)
                        if not r or not r.image:
                            continue

                    except StopIteration:
                        continue

                    self.import_image(slug, r.image, recipe_id, extraction_root=source_dir)
