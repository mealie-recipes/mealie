from unittest.mock import Mock
from uuid import uuid4

import pytest

from mealie.schema.recipe.recipe_ingredient import IngredientFoodAlias, IngredientFoodOut, IngredientUnitOut
from mealie.services.parser_services._base import DataMatcher


def matcher_with_names(*names: str) -> DataMatcher:
    matcher = DataMatcher(Mock())
    matcher._foods_by_id = {food.id: food for food in [IngredientFoodOut(id=uuid4(), name=name) for name in names]}
    matcher._units_by_id = {unit.id: unit for unit in [IngredientUnitOut(id=uuid4(), name=name) for name in names]}
    return matcher


@pytest.mark.parametrize("method", ["find_food_match", "find_unit_match"])
def test_matcher_does_not_merge_distinct_non_latin_names(method: str) -> None:
    matcher = matcher_with_names("盐")
    assert getattr(matcher, method)("塩") is None


@pytest.mark.parametrize("method", ["find_food_match", "find_unit_match"])
def test_matcher_prefers_original_name_when_transliterations_collide(method: str) -> None:
    matcher = matcher_with_names("塩", "盐")
    assert getattr(matcher, method)("塩").name == "塩"
    assert getattr(matcher, method)("盐").name == "盐"


@pytest.mark.parametrize(("stored", "query"), [("café", "cafe"), ("Соль", "соль"), ("カップ", "ｶｯﾌﾟ")])
def test_matcher_preserves_case_accent_and_width_matching(stored: str, query: str) -> None:
    matcher = matcher_with_names(stored)
    assert matcher.find_food_match(query).name == stored
    assert matcher.find_unit_match(query).name == stored


def test_explicit_alias_can_link_names_from_different_languages() -> None:
    food = IngredientFoodOut(id=uuid4(), name="盐", aliases=[IngredientFoodAlias(name="塩")])
    matcher = DataMatcher(Mock())
    matcher._foods_by_id = {food.id: food}
    assert matcher.find_food_match("塩").id == food.id
