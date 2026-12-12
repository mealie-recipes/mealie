from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from mealie.schema.cookbook.cookbook import CookBookSave
from mealie.schema.recipe.recipe import RecipeDraft, RecipeOut
from mealie.schema.recipe.recipe_ingredient import RecipeIngredient
from mealie.schema.recipe.recipe_notes import RecipeNote
from mealie.schema.recipe.recipe_step import RecipeStep
from mealie.services.recipe.recipe_pdf_service import RecipePdfRenderer, _is_rtl
from tests import data
from tests.utils import api_routes
from tests.utils.factories import random_string
from tests.utils.fixture_schemas import TestUser


def _pdf_titles_match(content: bytes, name: str) -> bool:
    # fpdf2 writes outline (bookmark) titles as uncompressed PDF strings, so recipe names show up
    # verbatim in the file when they are ASCII.
    return f"({name})".encode() in content


def _pdf_text(content: bytes) -> str:
    return "\n".join(page.extract_text() for page in PdfReader(BytesIO(content)).pages)


def _create_recipe(user: TestUser, name: str, extra_ingredients: int = 0) -> RecipeOut:
    extras = [RecipeIngredient(note=f"{i} tbsp sugar") for i in range(extra_ingredients)]
    return user.repos.recipes.create(
        RecipeDraft(
            user_id=user.user_id,
            group_id=user.group_id,
            household_id=user.household_id,
            name=name,
            description="Crème brûlée, ½ cup – Ελληνικά, Кириллица",
            recipe_ingredient=[
                RecipeIngredient(title="Base", note="2 cups cream"),
                RecipeIngredient(note="5 yolks"),
                *extras,
            ],
            recipe_instructions=[RecipeStep(title="Cook", summary="Heat", text="Heat the cream. " * 40)],
            notes=[RecipeNote(title="Tip", text="Make ahead.")],
        )
    )


def test_get_recipe_as_pdf(api_client: TestClient, unique_user: TestUser) -> None:
    recipe = _create_recipe(unique_user, random_string())

    response = api_client.get(api_routes.recipes_slug_exports_pdf(recipe.slug), headers=unique_user.token)

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert f'filename="{recipe.slug}.pdf"' in response.headers["content-disposition"]
    assert response.content.startswith(b"%PDF-")


def test_get_recipe_as_pdf_other_group_not_found(
    api_client: TestClient, unique_user: TestUser, g2_user: TestUser
) -> None:
    recipe = _create_recipe(g2_user, random_string())

    response = api_client.get(api_routes.recipes_slug_exports_pdf(recipe.slug), headers=unique_user.token)

    assert response.status_code == 404


def test_get_cookbook_as_pdf_only_includes_group_recipes(
    api_client: TestClient, unique_user: TestUser, g2_user: TestUser
) -> None:
    prefix = random_string(8)
    in_book = [f"{prefix}{random_string(6)}" for _ in range(3)]
    for name in in_book:
        _create_recipe(unique_user, name)
    not_in_book = _create_recipe(unique_user, random_string()).name
    other_group = _create_recipe(g2_user, f"{prefix}{random_string(6)}").name

    cookbook = _create_cookbook(unique_user, prefix)

    response = api_client.get(api_routes.households_cookbooks_item_id_pdf(cookbook.id), headers=unique_user.token)

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    for name in in_book:
        assert _pdf_titles_match(response.content, name)
    assert not _pdf_titles_match(response.content, not_in_book)
    assert not _pdf_titles_match(response.content, other_group)


def test_get_cookbook_as_pdf_other_group_not_found(
    api_client: TestClient, unique_user: TestUser, g2_user: TestUser
) -> None:
    cookbook = g2_user.repos.cookbooks.create(
        CookBookSave(name=random_string(), group_id=g2_user.group_id, household_id=g2_user.household_id)
    )

    response = api_client.get(api_routes.households_cookbooks_item_id_pdf(cookbook.id), headers=unique_user.token)

    assert response.status_code == 404


def _create_cookbook(user: TestUser, name_prefix: str) -> CookBookSave:
    return user.repos.cookbooks.create(
        CookBookSave(
            name=random_string(),
            group_id=user.group_id,
            household_id=user.household_id,
            query_filter_string=f'name LIKE "{name_prefix}%"',
        )
    )


def test_get_large_cookbook_as_pdf(api_client: TestClient, unique_user: TestUser) -> None:
    # 30 recipes overflow the first contents page (28 rows), 8 ingredient rows switch to two columns,
    # and an uploaded image exercises the banner path.
    prefix = random_string(8)
    names = sorted(f"{prefix}{i:02d}" for i in range(30))
    recipes = [_create_recipe(unique_user, name, extra_ingredients=6) for name in names]

    response = api_client.put(
        api_routes.recipes_slug_image(recipes[0].slug),
        data={"extension": "jpg"},
        files={"image": data.images_test_image_1.read_bytes()},
        headers=unique_user.token,
    )
    assert response.status_code == 200

    cookbook = _create_cookbook(unique_user, prefix)
    response = api_client.get(api_routes.households_cookbooks_item_id_pdf(cookbook.id), headers=unique_user.token)

    assert response.status_code == 200
    assert response.content.startswith(b"%PDF-")
    assert _pdf_titles_match(response.content, names[0])
    assert _pdf_titles_match(response.content, names[-1])
    assert b"/Subtype /Image" in response.content


def test_get_empty_cookbook_as_pdf(api_client: TestClient, unique_user: TestUser) -> None:
    cookbook = _create_cookbook(unique_user, random_string(12))

    response = api_client.get(api_routes.households_cookbooks_item_id_pdf(cookbook.id), headers=unique_user.token)

    assert response.status_code == 200
    assert b"/Count 1" in response.content


def _create_hebrew_recipe(user: TestUser) -> RecipeOut:
    return user.repos.recipes.create(
        RecipeDraft(
            user_id=user.user_id,
            group_id=user.group_id,
            household_id=user.household_id,
            name=random_string(),
            description="קציצות תרד נפלאות",
            recipe_ingredient=[RecipeIngredient(title="מצרכים", note="3 ביצים ו-250 גרם תרד")],
            recipe_instructions=[RecipeStep(title="הכנה", text="מערבבים היטב ומטגנים עד להזהבה.")],
        )
    )


@pytest.mark.parametrize("locale_headers", [{}, {"Accept-Language": "he-IL"}])
def test_get_recipe_as_pdf_renders_hebrew(
    api_client: TestClient, unique_user: TestUser, locale_headers: dict[str, str]
) -> None:
    recipe = _create_hebrew_recipe(unique_user)

    response = api_client.get(
        api_routes.recipes_slug_exports_pdf(recipe.slug),
        headers={**unique_user.token, **locale_headers},
    )

    assert response.status_code == 200
    text = _pdf_text(response.content)
    for phrase in ("קציצות", "ביצים", "מערבבים"):
        assert phrase in text


def test_get_recipe_as_pdf_keeps_latin_text(api_client: TestClient, unique_user: TestUser) -> None:
    recipe = _create_recipe(unique_user, random_string())

    response = api_client.get(api_routes.recipes_slug_exports_pdf(recipe.slug), headers=unique_user.token)

    assert response.status_code == 200
    assert "Heat the cream" in _pdf_text(response.content)


@pytest.mark.parametrize(
    ("text", "fallback", "expected"),
    [
        ("שלום 123!!!", False, True),
        ("hello שלום hello", True, False),
        ("123...", True, True),
        ("abc אבג", False, False),
    ],
)
def test_pdf_direction_counts_strong_characters(text: str, fallback: bool, expected: bool) -> None:
    assert _is_rtl([text], fallback) is expected


def test_hebrew_recipe_uses_rtl_with_english_locale(
    api_client: TestClient, unique_user: TestUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    recipe = _create_hebrew_recipe(unique_user)
    directions: list[bool] = []
    original = RecipePdfRenderer._set_direction

    def record_direction(renderer: RecipePdfRenderer, rtl: bool) -> None:
        directions.append(rtl)
        original(renderer, rtl)

    monkeypatch.setattr(RecipePdfRenderer, "_set_direction", record_direction)
    response = api_client.get(api_routes.recipes_slug_exports_pdf(recipe.slug), headers=unique_user.token)

    assert response.status_code == 200
    assert directions == [True]
