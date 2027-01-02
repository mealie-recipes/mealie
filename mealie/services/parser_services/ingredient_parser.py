from __future__ import annotations

import re
from dataclasses import dataclass, field
from fractions import Fraction
from itertools import zip_longest
from typing import TYPE_CHECKING

from pydantic import UUID4
from sqlalchemy.orm import Session

if TYPE_CHECKING:
    from ingredient_parser.dataclasses import IngredientAmount
    from ingredient_parser.dataclasses import ParsedIngredient as IngredientParserParsedIngredient

from mealie.core.root_logger import get_logger
from mealie.lang.providers import Translator
from mealie.schema.recipe import RecipeIngredient
from mealie.schema.recipe.recipe_ingredient import (
    IngredientConfidence,
    IngredientFoodCreate,
    IngredientFoodOut,
    IngredientUnitCreate,
    IngredientUnitOut,
    ParsedIngredient,
    RecipeIngredientSubstitution,
    RegisteredParser,
)

from . import brute
from ._base import ABCIngredientParser
from .parser_utils import extract_quantity_from_string, normalize_decimal_comma

logger = get_logger(__name__)


class BruteForceParser(ABCIngredientParser):
    """
    Brute force ingredient parser.
    """

    async def parse_one(self, ingredient_string: str) -> ParsedIngredient:
        bfi = brute.parse(ingredient_string, self)

        parsed_ingredient = ParsedIngredient(
            input=ingredient_string,
            ingredient=RecipeIngredient(
                original_text=ingredient_string,
                unit=IngredientUnitCreate(name=bfi.unit),
                food=IngredientFoodCreate(name=bfi.food),
                quantity=bfi.amount,
                note=bfi.note,
            ),
        )

        matched_ingredient = self.find_ingredient_match(parsed_ingredient)

        qty_conf = 1
        note_conf = 1

        unit_obj = matched_ingredient.ingredient.unit
        food_obj = matched_ingredient.ingredient.food

        unit_conf = 1 if bfi.unit is None or isinstance(unit_obj, IngredientUnitOut) else 0
        food_conf = 1 if bfi.food is None or isinstance(food_obj, IngredientFoodOut) else 0

        avg_conf = (qty_conf + unit_conf + food_conf + note_conf) / 4

        matched_ingredient.confidence = IngredientConfidence(
            average=avg_conf,
            quantity=qty_conf,
            unit=unit_conf,
            food=food_conf,
            comment=note_conf,
        )

        return matched_ingredient

    async def parse(self, ingredients: list[str]) -> list[ParsedIngredient]:
        return [await self.parse_one(ingredient) for ingredient in ingredients]


@dataclass
class _IngredientPart:
    qty: float = 0
    unit: str = ""
    food: str = ""
    extra_amounts: list[IngredientAmount] = field(default_factory=list)
    qty_conf: float = 0
    unit_conf: float = 0
    food_conf: float = 0

    @property
    def avg_conf(self) -> float:
        confs = [self.qty_conf, self.unit_conf, self.food_conf]
        return sum(confs) / len(confs)


class NLPParser(ABCIngredientParser):
    """
    Class for Ingredient Parser library
    """

    @classmethod
    def _extract_amount(cls, ingredient: IngredientParserParsedIngredient) -> IngredientAmount:
        from ingredient_parser.dataclasses import CompositeIngredientAmount, IngredientAmount

        if not (ingredient_amounts := ingredient.amount):
            return IngredientAmount(
                quantity=Fraction(0), quantity_max=Fraction(0), unit="", text="", confidence=0, starting_index=-1
            )

        ingredient_amount = ingredient_amounts[0]
        if isinstance(ingredient_amount, CompositeIngredientAmount):
            ingredient_amount = ingredient_amount.amounts[0]

        return ingredient_amount

    @classmethod
    def _extract_quantity(cls, ingredient_amount: IngredientAmount) -> tuple[float, float]:
        confidence = ingredient_amount.confidence

        if isinstance(ingredient_amount.quantity, str):
            qty = extract_quantity_from_string(ingredient_amount.quantity)[0]
        else:
            try:
                qty = float(ingredient_amount.quantity)
            except ValueError:
                qty = 0
                confidence = 0

        return qty, confidence

    @classmethod
    def _extract_unit(cls, ingredient_amount: IngredientAmount) -> tuple[str, float]:
        confidence = ingredient_amount.confidence
        unit = str(ingredient_amount.unit) if ingredient_amount.unit else ""
        return unit, confidence

    @classmethod
    def _extract_note(
        cls, ingredient: IngredientParserParsedIngredient, extra_amounts: list[IngredientAmount] | None = None
    ) -> tuple[str, float]:
        confidences: list[float] = []
        note_parts: list[str] = []

        if ingredient.size:
            note_parts.append(ingredient.size.text)
            confidences.append(ingredient.size.confidence)
        if ingredient.preparation:
            note_parts.append(ingredient.preparation.text)
            confidences.append(ingredient.preparation.confidence)
        if ingredient.comment:
            note_parts.append(ingredient.comment.text)
            confidences.append(ingredient.comment.confidence)
        if ingredient.purpose:
            note_parts.append(ingredient.purpose.text)
            confidences.append(ingredient.purpose.confidence)

        # extra amounts go into the note too, so their confidence counts toward it;
        # without this, a note of only extra amounts ("(30 ml)") scores 0
        if extra_amounts:
            confidences.extend(amount.confidence for amount in extra_amounts)

        # average confidence among all note parts
        confidence = sum(confidences) / len(confidences) if confidences else 0

        note = ", ".join(note_parts)
        note = note.replace("(", "").replace(")", "")

        # insert extra amounts to the front of the notes with parenthesis
        if extra_amounts:
            amt_part = "(" + ", ".join([amount.text for amount in extra_amounts]) + ")"
            note = " ".join(filter(None, [amt_part, note]))

        return note, confidence

    def _convert_extra_ingredients(
        self, extra_ingredients: list[RecipeIngredient]
    ) -> list[RecipeIngredientSubstitution]:
        """
        Turns the alternatives the parser found -- the second and later names in "stock or
        broth" -- into substitutions on the primary ingredient.

        A substitution holds a food and a note and nothing else, so an alternative carrying its
        own quantity or unit is kept as text instead: reducing it to a bare food reference would
        lose the "2 cups" in "1 cup stock or 2 cups broth". Converting between the two is out of
        scope. An alternative whose food matches nothing in the database falls back to text for
        the same reason the AI parser does -- the column holds a food id, and one that resolves
        to nothing is dropped on save.
        """

        substitutions: list[RecipeIngredientSubstitution] = []
        for extra in extra_ingredients:
            if extra.food and not extra.quantity and not extra.unit and not extra.note:
                if food_match := self.data_matcher.find_food_match(extra.food):
                    substitutions.append(RecipeIngredientSubstitution(substitute_food_id=food_match.id))
                    continue

            if extra.display:
                substitutions.append(RecipeIngredientSubstitution(note=extra.display))

        return substitutions

    def _extra_connectors(self, sentence: str, foods: list[str]) -> list[str]:
        """
        Return the connector ("and", "or", or "") before each food after the first.

        The connector is read from the original sentence between the end of the previous food
        name and the start of the next one. When a food name cannot be located in order (for
        example when alternatives share a word like "fresh or dried rosemary"), fall back to
        "or" so the existing alternative behavior is preserved.
        """
        fallback = ["or"] * max(len(foods) - 1, 0)
        lowered = sentence.lower()
        positions: list[tuple[int, int]] = []
        cursor = 0

        for food in foods:
            if not food:
                return fallback

            start = lowered.find(food.lower(), cursor)
            if start == -1:
                return fallback

            end = start + len(food)
            positions.append((start, end))
            cursor = end

        connectors: list[str] = []
        for (_, previous_end), (next_start, _) in zip(positions, positions[1:], strict=False):
            matches = re.findall(r"\b(and|or)\b", sentence[previous_end:next_start], re.IGNORECASE)
            connectors.append(matches[-1].lower() if matches else "")

        return connectors

    def _convert_ingredient(self, ingredient: IngredientParserParsedIngredient) -> ParsedIngredient:
        from ingredient_parser.dataclasses import CompositeIngredientAmount

        ing_parts: list[_IngredientPart] = []

        for amount, ing_name in zip_longest(ingredient.amount, ingredient.name, fillvalue=None):
            if amount and not ing_name and ing_parts:
                # an amount with no name is another measurement of the primary ingredient
                # (e.g. the "(42g)" in "3 tablespoons (42g) water"), not an alternative ingredient
                if isinstance(amount, CompositeIngredientAmount):
                    ing_parts[0].extra_amounts.extend(amount.amounts)
                else:
                    ing_parts[0].extra_amounts.append(amount)
                continue

            part = _IngredientPart()

            if amount:
                if isinstance(amount, CompositeIngredientAmount):
                    part.extra_amounts = list(amount.amounts[1:])
                    amount = amount.amounts[0]

                # the quantity holds only the lower value of a range, so the primary ingredient
                # keeps the full range text in its note
                if not ing_parts and amount.RANGE and amount.quantity_max != amount.quantity:
                    part.extra_amounts.insert(0, amount)

                part.qty, part.qty_conf = self._extract_quantity(amount)
                part.unit, part.unit_conf = self._extract_unit(amount)

            if ing_name:
                part.food = ing_name.text
                part.food_conf = ing_name.confidence

            ing_parts.append(part)

        note, note_conf = self._extract_note(ingredient, ing_parts[0].extra_amounts if ing_parts else None)

        # Safeguard in case the parser outputs nothing
        if not ing_parts:
            ing_parts.append(_IngredientPart())

        # average confidence for components which were parsed
        # uses ing_parts[0] since this is the primary ingredient
        primary = ing_parts[0]
        confidences: list[float] = []

        if primary.qty:
            confidences.append(primary.qty_conf)
        if primary.unit:
            confidences.append(primary.unit_conf)
        if primary.food:
            confidences.append(primary.food_conf)
        if note:
            confidences.append(note_conf)
        if len(ing_parts) > 1:
            confidences.extend([part.avg_conf for part in ing_parts[1:]])

        recipe_ingredients: list[RecipeIngredient] = []
        for i, part in enumerate(ing_parts):
            if not i:
                ing_note = note
            elif part.extra_amounts:
                # TODO: handle extra amounts when we add support for them
                # For now, just add them as a note ("and amt_1, and amt_2, and ...")
                ing_note = ", ".join(self.t("recipe.and-amount", amount=a.text) for a in part.extra_amounts)
            else:
                ing_note = None
            recipe_ingredients.append(
                RecipeIngredient(
                    quantity=part.qty,
                    unit=IngredientUnitCreate(name=part.unit) if part.unit else None,
                    food=IngredientFoodCreate(name=part.food) if part.food else None,
                    note=ing_note,
                )
            )

        primary_ingredient = recipe_ingredients[0]  # there will always be at least one recipe ingredient
        primary_ingredient.original_text = ingredient.sentence
        extra_ingredients = recipe_ingredients[1:] if len(recipe_ingredients) > 1 else []

        if extra_ingredients:
            connectors = self._extra_connectors(ingredient.sentence, [part.food for part in ing_parts])
            alternative_ingredients: list[RecipeIngredient] = []
            noted_ingredients: list[RecipeIngredient] = []
            alternatives_open = True

            for connector, extra in zip(connectors, extra_ingredients, strict=True):
                if connector == "or" and alternatives_open:
                    alternative_ingredients.append(extra)
                else:
                    alternatives_open = False
                    noted_ingredients.append(extra)

            if noted_ingredients:
                noted_parts = [self.t("recipe.and-amount", amount=extra.display) for extra in noted_ingredients]
                primary_ingredient.note = ", ".join(
                    [*noted_parts, primary_ingredient.note] if primary_ingredient.note else noted_parts
                )

            if alternative_ingredients:
                primary_ingredient.substitutions = self._convert_extra_ingredients(alternative_ingredients)

        parsed_ingredient = ParsedIngredient(
            input=ingredient.sentence,
            confidence=IngredientConfidence(
                average=(sum(confidences) / len(confidences)) if confidences else 0,
                quantity=primary.qty_conf,
                unit=primary.unit_conf,
                food=primary.food_conf,
                comment=note_conf,
            ),
            ingredient=primary_ingredient,
        )

        return self.find_ingredient_match(parsed_ingredient)

    async def parse_one(self, ingredient_string: str) -> ParsedIngredient:
        from ingredient_parser import parse_ingredient

        database_units = {}
        for ingredient_unit in self.data_matcher.units_by_id.values():
            if ingredient_unit.name:
                plural_name = ingredient_unit.plural_name or ingredient_unit.name
                database_units[plural_name] = ingredient_unit.name

            if ingredient_unit.abbreviation:
                plural_abbr = ingredient_unit.plural_abbreviation or ingredient_unit.abbreviation
                database_units[plural_abbr] = ingredient_unit.abbreviation

        parsed_ingredient = parse_ingredient(normalize_decimal_comma(ingredient_string), custom_units=database_units)
        parsed_ingredient.sentence = ingredient_string
        return self._convert_ingredient(parsed_ingredient)

    async def parse(self, ingredients: list[str]) -> list[ParsedIngredient]:
        return [await self.parse_one(ingredient) for ingredient in ingredients]


__registrar: dict[RegisteredParser, type[ABCIngredientParser]] = {
    RegisteredParser.nlp: NLPParser,
    RegisteredParser.brute: BruteForceParser,
}


def get_parser(
    parser: RegisteredParser, group_id: UUID4, session: Session, translator: Translator
) -> ABCIngredientParser:
    """
    get_parser returns an ingredient parser based on the string enum value
    passed in.
    """
    if parser == RegisteredParser.openai:
        from .openai import OpenAIParser

        return OpenAIParser(group_id, session, translator)
    return __registrar.get(parser, NLPParser)(group_id, session, translator)
