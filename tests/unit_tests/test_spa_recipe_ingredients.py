import json

import pytest
from bs4 import BeautifulSoup

from mealie.routes import spa
from tests.utils.factories import build_recipe


def _recipe_jsonld(monkeypatch: pytest.MonkeyPatch, **attrs) -> dict:
    monkeypatch.setattr(spa, "__contents", "<html><head></head><body></body></html>")
    recipe = build_recipe(name="Test recipe", **attrs)

    soup = BeautifulSoup(spa.content_with_meta("home", recipe), "html.parser")
    script = soup.find("script", type="application/ld+json")
    assert script is not None
    return json.loads(script.text)


@pytest.mark.parametrize(
    "ingredient, expected",
    [
        (
            {
                "quantity": 2.5,
                "unit": {"name": "Deziliter", "abbreviation": "dl", "useAbbreviation": True},
                "food": {"name": "Milch"},
            },
            "2.5 dl Milch",
        ),
        (
            {
                "quantity": 200,
                "unit": {"name": "Gramm", "abbreviation": "g", "useAbbreviation": True},
                "food": {"name": "Lauch"},
                "note": "in feinen Streifen",
            },
            "200 g Lauch, in feinen Streifen",
        ),
        ({"quantity": 2, "food": {"name": "Ei"}}, "2 Ei"),
        ({"quantity": 0.5, "unit": {"name": "cup", "fraction": True}, "food": {"name": "milk"}}, "0.5 cup milk"),
        ({"quantity": 2, "unit": {"name": "cup", "pluralName": "cups"}, "food": {"name": "milk"}}, "2 cups milk"),
        (
            {
                "quantity": 2,
                "unit": {
                    "name": "tablespoon",
                    "abbreviation": "tbsp",
                    "pluralAbbreviation": "tbsps",
                    "useAbbreviation": True,
                },
            },
            "2 tbsps",
        ),
        ({"quantity": 1, "unit": {"name": "cup", "useAbbreviation": True}, "food": {"name": "milk"}}, "1 cup milk"),
        ({"food": {"name": "Pfeffer"}}, "Pfeffer"),
        ({"note": "salt to taste"}, "salt to taste"),
        ({}, ""),
    ],
)
def test_recipe_ingredient_jsonld(ingredient: dict, expected: str, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _recipe_jsonld(monkeypatch, recipe_ingredient=[ingredient])["recipeIngredient"] == [expected]


def test_recipe_instructions_jsonld_shows_ingredient_amounts(monkeypatch: pytest.MonkeyPatch) -> None:
    jsonld = _recipe_jsonld(
        monkeypatch,
        recipe_ingredient=[{"quantity": 4, "food": {"name": "egg", "pluralName": "eggs"}}],
        recipe_instructions=[{"text": "Beat {egg:1/2}"}],
    )
    assert jsonld["recipeInstructions"] == ["Beat 2 eggs"]
