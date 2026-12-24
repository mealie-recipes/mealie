import unicodedata
from abc import ABC, abstractmethod

from pydantic import UUID4, BaseModel
from sqlalchemy.orm import Session

from mealie.db.models.recipe.ingredient import IngredientFoodModel
from mealie.lang.providers import Translator
from mealie.repos.all_repositories import get_repositories
from mealie.repos.repository_factory import AllRepositories
from mealie.schema.recipe.recipe_ingredient import (
    IngredientFoodCreate,
    IngredientFoodOut,
    IngredientUnitCreate,
    IngredientUnitOut,
    ParsedIngredient,
)
from mealie.schema.response.pagination import PaginationQuery
from mealie.services.matching import find_match


class DataMatcher:
    @staticmethod
    def normalize_name(value: str) -> str:
        """Keep non-Latin names distinct when their Latin transliterations collide."""
        value = unicodedata.normalize("NFKC", value)
        if any(char.isalpha() and "LATIN" not in unicodedata.name(char, "") for char in value):
            return " ".join(value.casefold().split())
        return IngredientFoodModel.normalize(value)

    def __init__(
        self,
        repos: AllRepositories,
        food_fuzzy_match_threshold: int = 85,
        unit_fuzzy_match_threshold: int = 70,
    ) -> None:
        self.repos = repos

        self._food_fuzzy_match_threshold = food_fuzzy_match_threshold
        self._unit_fuzzy_match_threshold = unit_fuzzy_match_threshold

        self._foods_by_id: dict[UUID4, IngredientFoodOut] | None = None
        self._units_by_id: dict[UUID4, IngredientUnitOut] | None = None

        self._foods_by_alias: dict[str, IngredientFoodOut] | None = None
        self._units_by_alias: dict[str, IngredientUnitOut] | None = None

    @property
    def foods_by_id(self) -> dict[UUID4, IngredientFoodOut]:
        if self._foods_by_id is None:
            foods_repo = self.repos.ingredient_foods
            query = PaginationQuery(page=1, per_page=-1)
            all_foods = foods_repo.page_all(query).items
            self._foods_by_id = {food.id: food for food in all_foods}

        return self._foods_by_id

    @property
    def units_by_id(self) -> dict[UUID4, IngredientUnitOut]:
        if self._units_by_id is None:
            units_repo = self.repos.ingredient_units
            query = PaginationQuery(page=1, per_page=-1)
            all_units = units_repo.page_all(query).items
            self._units_by_id = {unit.id: unit for unit in all_units}

        return self._units_by_id

    @property
    def foods_by_alias(self) -> dict[str, IngredientFoodOut]:
        if self._foods_by_alias is None:
            foods_by_alias: dict[str, IngredientFoodOut] = {}
            for food in self.foods_by_id.values():
                if food.name:
                    foods_by_alias[self.normalize_name(food.name)] = food
                if food.plural_name:
                    foods_by_alias[self.normalize_name(food.plural_name)] = food

                for alias in food.aliases or []:
                    if alias.name:
                        foods_by_alias[self.normalize_name(alias.name)] = food

            self._foods_by_alias = foods_by_alias

        return self._foods_by_alias

    @property
    def units_by_alias(self) -> dict[str, IngredientUnitOut]:
        if self._units_by_alias is None:
            units_by_alias: dict[str, IngredientUnitOut] = {}
            for unit in self.units_by_id.values():
                if unit.name:
                    units_by_alias[self.normalize_name(unit.name)] = unit
                if unit.plural_name:
                    units_by_alias[self.normalize_name(unit.plural_name)] = unit
                if unit.abbreviation:
                    units_by_alias[self.normalize_name(unit.abbreviation)] = unit
                if unit.plural_abbreviation:
                    units_by_alias[self.normalize_name(unit.plural_abbreviation)] = unit

                for alias in unit.aliases or []:
                    if alias.name:
                        units_by_alias[self.normalize_name(alias.name)] = unit

            self._units_by_alias = units_by_alias

        return self._units_by_alias

    @classmethod
    def find_match[T: BaseModel](
        cls, match_value: str, *, store_map: dict[str, T], fuzzy_match_threshold: int = 0
    ) -> T | None:
        return find_match(match_value, store_map=store_map, fuzzy_match_threshold=fuzzy_match_threshold)

    def find_food_match(self, food: IngredientFoodOut | IngredientFoodCreate | str) -> IngredientFoodOut | None:
        if isinstance(food, IngredientFoodOut):
            return food

        food_name = food if isinstance(food, str) else food.name
        match_value = self.normalize_name(food_name)
        return self.find_match(
            match_value,
            store_map=self.foods_by_alias,
            fuzzy_match_threshold=self._food_fuzzy_match_threshold,
        )

    def find_unit_match(self, unit: IngredientUnitOut | IngredientUnitCreate | str) -> IngredientUnitOut | None:
        if isinstance(unit, IngredientUnitOut):
            return unit

        unit_name = unit if isinstance(unit, str) else unit.name
        match_value = self.normalize_name(unit_name)
        return self.find_match(
            match_value,
            store_map=self.units_by_alias,
            fuzzy_match_threshold=self._unit_fuzzy_match_threshold,
        )


class ABCIngredientParser(ABC):
    """
    Abstract class for ingredient parsers.
    """

    def __init__(self, group_id: UUID4, session: Session, translator: Translator) -> None:
        self.group_id = group_id
        self.session = session
        self.data_matcher = DataMatcher(self.repos, self.food_fuzzy_match_threshold, self.unit_fuzzy_match_threshold)

        self.translator = translator
        self.t = self.translator.t

    @property
    def repos(self) -> AllRepositories:
        return get_repositories(self.session, group_id=self.group_id)

    @property
    def food_fuzzy_match_threshold(self) -> int:
        """Minimum threshold to fuzzy match against a database food search"""

        return 85

    @property
    def unit_fuzzy_match_threshold(self) -> int:
        """Minimum threshold to fuzzy match against a database unit search"""

        return 70

    @abstractmethod
    async def parse_one(self, ingredient_string: str) -> ParsedIngredient: ...

    @abstractmethod
    async def parse(self, ingredients: list[str]) -> list[ParsedIngredient]: ...

    def find_ingredient_match(self, ingredient: ParsedIngredient) -> ParsedIngredient:
        # Matching replaces the food with the database object, so keep the parsed name
        parsed_food_name = ingredient.ingredient.food.name if ingredient.ingredient.food else ""

        if ingredient.ingredient.food and (food_match := self.data_matcher.find_food_match(ingredient.ingredient.food)):
            ingredient.ingredient.food = food_match

        if ingredient.ingredient.unit and (unit_match := self.data_matcher.find_unit_match(ingredient.ingredient.unit)):
            ingredient.ingredient.unit = unit_match

        # Parser might have wrongly split a food into a unit and food.
        food_is_matched = bool(ingredient.ingredient.food and ingredient.ingredient.food.id)
        unit_is_matched = bool(ingredient.ingredient.unit and ingredient.ingredient.unit.id)
        unit_name = ingredient.ingredient.unit.name if ingredient.ingredient.unit else ""

        if not unit_is_matched and parsed_food_name and unit_name:
            whole_food_name = f"{unit_name} {parsed_food_name}"
            if food_is_matched:
                # e.g. "white wine" split into "white" + "wine": only an exact match may replace "wine"
                food_match = self.data_matcher.foods_by_alias.get(self.data_matcher.normalize_name(whole_food_name))
            else:
                food_match = self.data_matcher.find_food_match(whole_food_name)

            if food_match:
                ingredient.ingredient.food = food_match
                ingredient.ingredient.unit = None

        # Make sure empty foods/units are set to None
        if ingredient.ingredient.food and not ingredient.ingredient.food.name:
            ingredient.ingredient.food = None
        if ingredient.ingredient.unit and not ingredient.ingredient.unit.name:
            ingredient.ingredient.unit = None

        return ingredient
