import asyncio
import re
from dataclasses import dataclass
from typing import cast

import pytest
from pydantic import UUID4
from rapidfuzz import fuzz
from text_unidecode import unidecode

from mealie.db.db_setup import session_context
from mealie.lang.providers import get_locale_provider
from mealie.schema.recipe.recipe_ingredient import (
    IngredientFoodCreate,
    IngredientFoodOut,
    IngredientUnitCreate,
    IngredientUnitOut,
    RecipeIngredient,
)
from mealie.services.parser_services import RegisteredParser, get_parser
from mealie.services.parser_services.ingredient_parser import NLPParser
from mealie.services.parser_services.parser_utils import normalize_decimal_comma


@dataclass
class TestIngredient:
    input: str
    quantity: float
    unit: str
    food: str
    comments: str


def normalize(val: str) -> str:
    val = unidecode(val).lower().strip()
    val = re.sub(r"[^a-z0-9\s]", "", val)
    return val


@pytest.mark.parametrize(
    "test_ingredient",
    [
        TestIngredient("½ cup all-purpose flour", 0.5, "cup", "all-purpose flour", ""),
        TestIngredient("1 ½ teaspoons ground black pepper", 1.5, "teaspoon", "black pepper", "ground"),
        TestIngredient("⅔ cup unsweetened flaked coconut", 0.667, "cup", "unsweetened flaked coconut", ""),
        TestIngredient("⅓ cup panko bread crumbs", 0.333, "cup", "panko bread crumbs", ""),
        TestIngredient("1/8 cup all-purpose flour", 0.125, "cup", "all-purpose flour", ""),
        TestIngredient("1/32 cup all-purpose flour", 0.031, "cup", "all-purpose flour", ""),
        TestIngredient("1 1/2 cups chopped onion ", 1.5, "cup", "onion", "chopped"),
        TestIngredient(
            "2 pounds russet potatoes, peeled, and cut into 3/4-inch cubes  ",
            2,
            "pound",
            "russet potatoes",
            "peeled, and cut into ¾ inch cubes",
        ),
        TestIngredient("2 teaspoons salt (to taste) ", 2, "teaspoon", "salt", "to taste"),
        TestIngredient("1/2 cup", 0.5, "cup", "", ""),
    ],
)
def test_nlp_parser(unique_local_group_id: UUID4, test_ingredient: TestIngredient):
    with session_context() as session:
        parser = get_parser(RegisteredParser.nlp, unique_local_group_id, session, get_locale_provider())
        parsed = asyncio.run(parser.parse_one(test_ingredient.input))
        ing = parsed.ingredient

        assert ing.original_text == test_ingredient.input
        assert ing.quantity == pytest.approx(test_ingredient.quantity)
        if ing.unit:
            assert ing.unit.name == test_ingredient.unit
        else:
            assert not test_ingredient.unit
        if ing.food:
            assert ing.food.name == test_ingredient.food
        else:
            assert not test_ingredient.food
        if ing.note:
            assert ing.note == test_ingredient.comments
        else:
            assert not test_ingredient.comments


@pytest.mark.parametrize(
    ("source_str", "expected_str"),
    [
        (
            "2 teaspoon chopped fresh or dried rosemary",
            "2 teaspoon fresh rosemary or dried rosemary chopped",
        ),
        (
            "153 grams 00 flour (1 cup plus 1 tablespoon)",
            "153 gram 00 flour (1 cup, 1 tablespoon)",
        ),
        (
            "153 grams all-purpose flour (1 cup plus 1 tablespoon and 2 teaspoons)",
            "153 gram all-purpose flour or 1 cup plus 1 tablespoon and 2 teaspoons",
        ),
        (
            "2 cups chicken broth or beef broth",
            "2 cup chicken broth or beef broth",
        ),
        (
            "2 tablespoons (30ml) vegetable oil",
            "2 tablespoon vegetable oil (30 ml)",
        ),
        (
            "1 cup fresh basil or 2 tablespoons dried basil",
            "1 cup fresh basil or 2 tablespoons dried basil",
        ),
    ],
)
@pytest.mark.asyncio
async def test_nlp_parser_keeps_all_text(unique_local_group_id: UUID4, source_str: str, expected_str: str):
    with session_context() as session:
        parser = get_parser(RegisteredParser.nlp, unique_local_group_id, session, get_locale_provider())
        parsed = await parser.parse_one(source_str)

    ing = parsed.ingredient

    # alternatives ("or dried rosemary") are substitutions now rather than note text, so both
    # halves have to be read back to know nothing was dropped. this group has no foods, so every
    # alternative falls back to its own text instead of resolving to a food id
    parsed_text = " or ".join([ing.display, *(sub.note for sub in ing.substitutions if sub.note)])

    # The parser behavior may change slightly, so we check that it's pretty close rather than exact.
    # token_sort_ratio rather than ratio, since moving the alternatives out of the note reorders
    # the same words and this test is about none of them going missing
    score = fuzz.token_sort_ratio(parsed_text, expected_str)
    assert score >= 90, f"'{parsed_text}' does not sufficiently match expected '{expected_str}'"


def test_nlp_parser_converts_extra_ingredients(
    unique_local_group_id: UUID4,
    parsed_ingredient_data: tuple[
        list[IngredientFoodOut], list[IngredientUnitOut]
    ],  # required so database is populated
):
    """
    An alternative naming a known food becomes a food substitution; anything else keeps its text,
    so an amount the substitution cannot carry is not silently dropped.
    """

    with session_context() as session:
        parser = cast(
            NLPParser, get_parser(RegisteredParser.nlp, unique_local_group_id, session, get_locale_provider())
        )

        substitutions = parser._convert_extra_ingredients(
            [
                RecipeIngredient(food=IngredientFoodCreate(name="onion")),
                RecipeIngredient(food=IngredientFoodCreate(name="unobtainium extract")),
                RecipeIngredient(
                    quantity=2,
                    unit=IngredientUnitCreate(name="cups"),
                    food=IngredientFoodCreate(name="onion"),
                ),
            ]
        )

        onion = parser.data_matcher.find_food_match("onion")
        assert onion

    assert len(substitutions) == 3

    assert substitutions[0].substitute_food_id == onion.id
    assert substitutions[0].note is None

    assert substitutions[1].substitute_food_id is None
    assert substitutions[1].note == "unobtainium extract"

    # the amount has nowhere to live on a substitution, so the whole thing stays as text
    assert substitutions[2].substitute_food_id is None
    assert substitutions[2].note and "onion" in substitutions[2].note


@pytest.mark.parametrize(
    "source_str,expected_extra_amounts",
    [
        ("3 tablespoons (42g) water, at room temperature", ["42 g"]),
        ("1 cup plus 2 tablespoons (134g) King Arthur Unbleached Bread Flour", ["2 tablespoons", "134 g"]),
    ],
)
@pytest.mark.asyncio
async def test_nlp_parser_unnamed_amounts_are_not_substitutions(
    unique_local_group_id: UUID4, source_str: str, expected_extra_amounts: list[str]
):
    """A second measurement with no food name belongs in the note, not in a substitution."""

    with session_context() as session:
        parser = get_parser(RegisteredParser.nlp, unique_local_group_id, session, get_locale_provider())
        parsed = await parser.parse_one(source_str)

    ing = parsed.ingredient
    assert not ing.substitutions

    note = ing.note or ""
    for amount_text in expected_extra_amounts:
        assert amount_text.replace(" ", "") in note.replace(" ", ""), f"'{amount_text}' missing from note '{note}'"


@pytest.mark.parametrize(
    "source_str",
    [
        "2 tbsp apple cider vinegar (30ml)",
        "2 cups water (480ml)",
    ],
)
@pytest.mark.asyncio
async def test_nlp_parser_extra_amount_note_confidence(unique_local_group_id: UUID4, source_str: str):
    """A note that holds only extra amounts must not score 0 and drag the average down."""

    with session_context() as session:
        parser = get_parser(RegisteredParser.nlp, unique_local_group_id, session, get_locale_provider())
        parsed = await parser.parse_one(source_str)

    assert parsed.ingredient.note
    assert parsed.confidence.comment is not None and parsed.confidence.comment > 0.85
    assert parsed.confidence.average is not None and parsed.confidence.average > 0.85


@pytest.mark.parametrize(
    ("source_str", "expected_optional", "expected_note"),
    [
        ("1 cup cilantro, optional", True, ""),
        ("2 tbsp butter (optional)", True, ""),
        ("2 to 3 tbsp butter (optional)", True, "(2-3 tbsps)"),
        ("1/4 cup parsley, chopped (optional)", True, "chopped"),
        ("salt (optional, for garnish)", True, "for garnish"),
        ("optional: 1 tsp chili flakes", True, ""),
        ("1 cup walnuts, optionally toasted", False, "optionally toasted"),
        ("2 teaspoons salt (to taste)", False, "to taste"),
        ("1 cup grated cheese, plus optional extra for serving", False, "grated, plus optional extra for serving"),
        ("1 cup cheddar, with optional toppings: bacon, chives", False, "with optional toppings: bacon, chives"),
    ],
)
@pytest.mark.asyncio
async def test_nlp_parser_optional_ingredients(
    unique_local_group_id: UUID4, source_str: str, expected_optional: bool, expected_note: str
):
    with session_context() as session:
        parser = get_parser(RegisteredParser.nlp, unique_local_group_id, session, get_locale_provider())
        parsed = await parser.parse_one(source_str)

    assert parsed.ingredient.optional is expected_optional
    assert (parsed.ingredient.note or "") == expected_note


@pytest.mark.parametrize(
    ("comment", "expected_optional", "expected_cleaned"),
    [
        ("optional", True, ""),
        ("(optional)", True, ""),
        ("optional:", True, ""),
        ("optional: for garnish", True, "for garnish"),
        ("for garnish, optional", True, "for garnish"),
        ("for garnish (optional)", True, "for garnish"),
        ("(or 2 cups (500 ml) water), optional", True, "(or 2 cups (500 ml) water)"),
        ("non-optional", False, "non-optional"),
        ("plus optional extra for serving", False, "plus optional extra for serving"),
    ],
)
def test_nlp_parser_strip_optional_comment(comment: str, expected_optional: bool, expected_cleaned: str):
    assert NLPParser._strip_optional_comment(comment) == (expected_optional, expected_cleaned)


@pytest.mark.parametrize(
    "input, expected",
    [
        ("1,5 kg Äpfel", "1.5 kg Äpfel"),
        ("0,25 l Milch", "0.25 l Milch"),
        ("0,5 TL Kreuzkümmel", "0.5 TL Kreuzkümmel"),
        ("1,5-2 kg Mehl", "1.5-2 kg Mehl"),
        ("1,5kg Äpfel", "1.5kg Äpfel"),
        ("1,000 g flour", "1,000 g flour"),
        ("1,250,000 g flour", "1,250,000 g flour"),
        ("1.5 kg apples", "1.5 kg apples"),
        ("2 eggs, 3 tbsp sugar", "2 eggs, 3 tbsp sugar"),
        ("sugar,2 tbsp", "sugar,2 tbsp"),
        ("A1,5 sauce", "A1,5 sauce"),
    ],
)
def test_normalize_decimal_comma(input: str, expected: str) -> None:
    assert normalize_decimal_comma(input) == expected


@pytest.mark.parametrize(
    "source_str, quantity, food",
    [
        ("1,5 kg Äpfel", 1.5, "Äpfel"),
        ("0,25 l Milch", 0.25, "Milch"),
        ("1.5 kg apples", 1.5, "apples"),
    ],
)
def test_nlp_parser_decimal_comma(unique_local_group_id: UUID4, source_str: str, quantity: float, food: str) -> None:
    with session_context() as session:
        parser = get_parser(RegisteredParser.nlp, unique_local_group_id, session, get_locale_provider())
        parsed = asyncio.run(parser.parse_one(source_str))

    assert parsed.input == source_str
    assert parsed.ingredient.original_text == source_str
    assert parsed.ingredient.quantity == pytest.approx(quantity)
    assert parsed.ingredient.unit
    assert parsed.ingredient.food
    assert parsed.ingredient.food.name == food


@pytest.mark.parametrize(
    ("source_str", "expected_quantity", "expected_note"),
    [
        ("2 to 3 tbsp butter", 2, "(2-3 tbsps)"),
        ("2-3 cloves garlic", 2, "(2-3 cloves)"),
        ("4-6 slices bacon", 4, "(4-6 slices)"),
        ("2 to 3 tbsp butter, softened", 2, "(2-3 tbsps) softened"),
        ("2-2 cups flour", 2, None),
        ("2 cups flour", 2, None),
        ("2 teaspoons salt (to taste)", 2, "to taste"),
    ],
)
@pytest.mark.asyncio
async def test_nlp_parser_keeps_quantity_range(
    unique_local_group_id: UUID4, source_str: str, expected_quantity: float, expected_note: str | None
):
    """The upper value of a range has no field, so the range text goes in the note."""

    with session_context() as session:
        parser = get_parser(RegisteredParser.nlp, unique_local_group_id, session, get_locale_provider())
        parsed = await parser.parse_one(source_str)

    assert parsed.ingredient.quantity == pytest.approx(expected_quantity)
    assert (parsed.ingredient.note or None) == expected_note
