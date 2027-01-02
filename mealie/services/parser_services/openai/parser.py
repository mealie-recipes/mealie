import json

from rapidfuzz import fuzz

from mealie.schema.openai.recipe_ingredient import OpenAIIngredient, OpenAIIngredients
from mealie.schema.recipe.recipe_ingredient import (
    IngredientConfidence,
    IngredientFoodCreate,
    IngredientUnitCreate,
    ParsedIngredient,
    RecipeIngredient,
    RecipeIngredientSubstitution,
)
from mealie.services.openai import OpenAIDataInjection, OpenAIService

from .._base import ABCIngredientParser
from ..parser_utils import extract_quantity_from_string


class OpenAIParser(ABCIngredientParser):
    def _calculate_qty_conf(self, original_text: str, parsed_qty: float | None) -> float:
        """Compares the extracted quantity to a brute-force parsed quantity."""

        expected_qty, _ = extract_quantity_from_string(original_text)
        parsed_qty = parsed_qty or 0
        if parsed_qty == expected_qty:
            return 1
        else:
            return 0

    def _calculate_note_conf(self, original_text: str, note: str | None) -> float:
        """
        Calculate confidence based on how many words in the note are found in the original text.
        Uses alphanumeric filtering and lowercasing to improve matching.
        """

        if not note:
            return 1

        note_words: list[str] = []
        for word in note.strip().lower().split():
            clean_word = "".join(filter(str.isalnum, word))
            if clean_word:
                note_words.append(clean_word)

        if not note_words:
            return 1

        original_words: list[str] = []
        for word in original_text.strip().lower().split():
            clean_word = "".join(filter(str.isalnum, word))
            if clean_word:
                original_words.append(clean_word)

        note_conf_sum = sum(1 for word in note_words if word in original_words)
        return note_conf_sum / len(note_words)

    def _calculate_overall_confidence(self, original_text: str, ing_text: str) -> float:
        """
        Calculate overall confidence based on fuzzy matching between the original text and the ingredient text.
        Uses token sort ratio to account for word order variations.
        """

        ratio = fuzz.token_sort_ratio(original_text, ing_text)
        return ratio / 100.0

    def _calculate_confidence(self, original_text: str, ing: RecipeIngredient) -> IngredientConfidence:
        qty_conf = self._calculate_qty_conf(original_text, ing.quantity)
        note_conf = self._calculate_note_conf(original_text, ing.note)

        # Not all ingredients will have a food and/or unit,
        # so if either is missing we fall back to overall confidence.
        overall_confidence = self._calculate_overall_confidence(original_text, ing.display)
        if ing.food:
            food_conf = 1.0
        else:
            food_conf = overall_confidence

        if ing.unit:
            unit_conf = 1.0
        else:
            unit_conf = overall_confidence

        return IngredientConfidence(
            average=(qty_conf + unit_conf + food_conf + note_conf) / 4,
            quantity=qty_conf,
            unit=unit_conf,
            food=food_conf,
            comment=note_conf,
        )

    def _convert_substitutes(
        self, substitutes: list[str], food: IngredientFoodCreate | None
    ) -> list[RecipeIngredientSubstitution]:
        """
        Resolves each alternative the model extracted to an existing food, keeping the raw text
        as a note when nothing matches.

        Unlike the ingredient's own food, a substitute cannot be invented here: the column holds
        a food id, and an id for a food that does not exist yet is dropped on save. The note
        fallback is what keeps the alternative from being lost either way.
        """

        ingredient_food = self.data_matcher.find_food_match(food) if food else None

        substitutions: list[RecipeIngredientSubstitution] = []
        for substitute in substitutes:
            substitute = substitute.strip()
            if not substitute:
                continue

            food_match = self.data_matcher.find_food_match(substitute)
            if not food_match:
                substitutions.append(RecipeIngredientSubstitution(note=substitute))
            elif not ingredient_food or food_match.id != ingredient_food.id:
                # an alternative that resolves back to the ingredient's own food says nothing
                substitutions.append(RecipeIngredientSubstitution(substitute_food_id=food_match.id))

        return substitutions

    def _convert_ingredient(self, original_text: str, openai_ing: OpenAIIngredient) -> ParsedIngredient:
        food = IngredientFoodCreate(name=openai_ing.food) if openai_ing.food else None
        ingredient = RecipeIngredient(
            original_text=original_text,
            quantity=openai_ing.quantity,
            unit=IngredientUnitCreate(name=openai_ing.unit) if openai_ing.unit else None,
            food=food,
            note=openai_ing.note,
            optional=openai_ing.optional,
            substitutions=self._convert_substitutes(openai_ing.substitutes, food),
        )

        parsed_ingredient = ParsedIngredient(
            input=original_text,
            confidence=self._calculate_confidence(original_text, ingredient),
            ingredient=ingredient,
        )

        return self.find_ingredient_match(parsed_ingredient)

    def _get_prompt(self, service: OpenAIService) -> str:
        if self.data_matcher.units_by_alias:
            data_injections = [
                OpenAIDataInjection(
                    description=(
                        "Below is a list of units found in the units database. While parsing, you should "
                        "reference this list when determining which part of the input is the unit. You may "
                        "find a unit in the input that does not exist in this list. This should not prevent "
                        "you from parsing that text as a unit."
                    ),
                    value=list(set(self.data_matcher.units_by_alias)),
                ),
            ]

        else:
            data_injections = None

        return service.get_prompt("recipes.parse-recipe-ingredients", data_injections=data_injections)

    async def _parse(self, ingredients: list[str]) -> OpenAIIngredients:
        service = OpenAIService(self.repos)
        prompt = self._get_prompt(service)

        response = await service.get_response(
            prompt, json.dumps(ingredients, separators=(",", ":")), response_schema=OpenAIIngredients
        )

        if not response:
            raise Exception("No response from OpenAI")

        return OpenAIIngredients(ingredients=response.ingredients)

    async def parse_one(self, ingredient_string: str) -> ParsedIngredient:
        items = await self.parse([ingredient_string])
        return items[0]

    async def parse(self, ingredients: list[str]) -> list[ParsedIngredient]:
        response = await self._parse(ingredients)
        if len(response.ingredients) != len(ingredients):
            raise ValueError(
                "OpenAI returned an unexpected number of ingredients. "
                f"Expected {len(ingredients)}, got {len(response.ingredients)}"
            )

        return [
            self._convert_ingredient(original_text, ing)
            for original_text, ing in zip(ingredients, response.ingredients, strict=True)
        ]
