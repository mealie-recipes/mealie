import json

from mealie.core.root_logger import get_logger
from mealie.schema.openai.food_match import OpenAIFoodMatches
from mealie.schema.recipe.recipe_ingredient import IngredientFoodOut, ParsedIngredient
from mealie.services.openai import OpenAIService

from ._base import ABCIngredientParser

logger = get_logger(__name__)


class AIFoodMatcher:
    """
    Asks AI to match parsed foods that have no match in the database.

    Parsers compare the spelling of a food to the database, so they can't tell that
    "ground ginger" is "ginger powder". Only the foods they leave unmatched are sent to AI, all in
    one request. When every food has a match, there is no request.
    """

    PROMPT = "recipes.match-foods"

    def __init__(self, parser: ABCIngredientParser) -> None:
        self.parser = parser

    async def match(self, ingredients: list[ParsedIngredient]) -> None:
        """
        Sets the food on each unmatched ingredient that AI finds a match for, in place.

        An ingredient without a match is a normal parser result, so a failure here is logged and
        leaves the ingredients as they were parsed.
        """

        unmatched: dict[str, list[ParsedIngredient]] = {}
        for ingredient in ingredients:
            food = ingredient.ingredient.food
            if food and food.name and not isinstance(food, IngredientFoodOut):
                unmatched.setdefault(food.name, []).append(ingredient)

        if not unmatched:
            return

        settings = self.parser.repos.group_ai_provider_settings.get_one(self.parser.group_id)
        if not (settings and settings.match_foods_with_ai_enabled):
            return

        try:
            await self._match(unmatched)
        except Exception:
            logger.exception("Failed to match foods with AI, keeping the ingredients as parsed")

    async def _match(self, unmatched: dict[str, list[ParsedIngredient]]) -> None:
        foods = {food.name: food for food in self.parser.data_matcher.foods_by_id.values() if food.name}
        if not foods:
            return

        message = {
            "unmatched": [
                {"name": name, "lines": [ingredient.input for ingredient in ingredients]}
                for name, ingredients in unmatched.items()
            ],
            "foods": sorted(foods),
        }

        service = OpenAIService(self.parser.repos)
        response = await service.get_response(
            service.get_prompt(self.PROMPT),
            json.dumps(message, ensure_ascii=False, separators=(",", ":")),
            response_schema=OpenAIFoodMatches,
            reasoning_effort="low",
        )
        if not response:
            return

        for match in response.matches:
            food = foods.get(match.food or "")
            if not food:
                continue

            # a name that was not sent has no ingredients, so its match is ignored
            for ingredient in unmatched.get(match.name, []):
                ingredient.ingredient.food = food
                note = ingredient.ingredient.note or ""
                if match.dropped and match.dropped.lower() not in note.lower():
                    ingredient.ingredient.note = ", ".join(filter(None, [match.dropped, note]))
