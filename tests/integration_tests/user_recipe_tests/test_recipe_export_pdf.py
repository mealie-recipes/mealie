from io import BytesIO

from fastapi.testclient import TestClient
from pypdf import PdfReader

from mealie.schema.cookbook.cookbook import CookBookSave
from mealie.schema.recipe.recipe import RecipeDraft, RecipeOut
from mealie.schema.recipe.recipe_ingredient import RecipeIngredient
from mealie.schema.recipe.recipe_notes import RecipeNote
from mealie.schema.recipe.recipe_step import RecipeStep
from tests import data
from tests.utils import api_routes
from tests.utils.factories import random_string
from tests.utils.fixture_schemas import TestUser


def _pdf_titles_match(content: bytes, name: str) -> bool:
    # fpdf2 writes outline (bookmark) titles as uncompressed PDF strings, so recipe names show up
    # verbatim in the file when they are ASCII.
    return f"({name})".encode() in content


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


def _extract_pdf_text_and_fonts(pdf_bytes: bytes) -> tuple[str, dict[str, str], list[str]]:
    reader = PdfReader(BytesIO(pdf_bytes))
    texts = [page.extract_text() for page in reader.pages]
    font_names: dict[str, str] = {}
    uris: list[str] = []
    for page in reader.pages:
        resources = page.get("/Resources", {})
        for key, font_obj in resources.get("/Font", {}).items():
            font_names[key] = str(font_obj.get_object().get("/BaseFont", ""))
        for annot in page.get("/Annots", []):
            action = annot.get_object().get("/A", {})
            if "/URI" in action:
                uris.append(str(action["/URI"]))
    return "\n".join(texts), font_names, uris


def test_get_recipe_as_pdf_renders_markdown(api_client: TestClient, unique_user: TestUser) -> None:
    recipe = unique_user.repos.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            household_id=unique_user.household_id,
            name=random_string(),
            description="A *silky* and **rich** custard",
            recipe_ingredient=[
                RecipeIngredient(note="2 cups *warm* cream"),
                RecipeIngredient(note="1 tsp **vanilla** extract"),
            ],
            recipe_instructions=[
                RecipeStep(
                    title="Prep",
                    summary="Use *gentle* heat",
                    text=(
                        "Whisk *example* and _underscore_ with **bold** and __double__ "
                        "and ***both***, keeping 2 * 3 = 6 and `raw_code` intact.\n\n"
                        "### Subheading\n"
                        "- First bullet\n"
                        "- Second bullet\n"
                        "1. First ordered\n"
                        "2. Second ordered\n\n"
                        "> Rest before serving\n\n"
                        "---\n\n"
                        "See [guide](https://example.com/recipe) or [ignore](javascript:alert(1))."
                    ),
                )
            ],
            notes=[RecipeNote(title="Chef note", text="Serve *chilled* with ~~old~~ **fresh** berries.")],
        )
    )

    response = api_client.get(api_routes.recipes_slug_exports_pdf(recipe.slug), headers=unique_user.token)

    assert response.status_code == 200
    assert response.content.startswith(b"%PDF-")

    extracted, font_names, uris = _extract_pdf_text_and_fonts(response.content)
    assert "*example*" not in extracted
    assert "*italics*" not in extracted
    assert "_underscore_" not in extracted
    assert "**bold**" not in extracted
    assert "__double__" not in extracted
    assert "***both***" not in extracted
    assert "*warm*" not in extracted
    assert "**vanilla**" not in extracted
    assert "*gentle*" not in extracted
    assert "*chilled*" not in extracted
    assert "~~old~~" not in extracted
    assert "`raw_code`" not in extracted

    assert "Whisk example and underscore with bold and double" in extracted
    assert "2 * 3 = 6" in extracted
    assert "raw_code" in extracted
    assert "Subheading" in extracted
    assert "First bullet" in extracted
    assert "First ordered" in extracted
    assert "Rest before serving" in extracted
    assert "Serve chilled with old fresh berries." in extracted
    assert "https://example.com/recipe" in uris
    assert not any("javascript:" in uri for uri in uris)
    assert any("NotoSansItalic" in name for name in font_names.values())
    assert any("NotoSansSemiBold" in name for name in font_names.values())


def test_get_cookbook_as_pdf_renders_description_markdown(api_client: TestClient, unique_user: TestUser) -> None:
    prefix = random_string(8)
    _create_recipe(unique_user, f"{prefix}{random_string(6)}")
    cookbook = unique_user.repos.cookbooks.create(
        CookBookSave(
            name=random_string(),
            description="Family *favorites* and **classics**",
            group_id=unique_user.group_id,
            household_id=unique_user.household_id,
            query_filter_string=f'name LIKE "{prefix}%"',
        )
    )

    response = api_client.get(api_routes.households_cookbooks_item_id_pdf(cookbook.id), headers=unique_user.token)

    assert response.status_code == 200
    extracted, _, _ = _extract_pdf_text_and_fonts(response.content)
    assert "*favorites*" not in extracted
    assert "**classics**" not in extracted
    assert "Family favorites and classics" in extracted


def test_get_recipe_as_pdf_switches_to_italic_font_only_for_emphasis(
    api_client: TestClient, unique_user: TestUser
) -> None:
    italic_recipe = unique_user.repos.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            household_id=unique_user.household_id,
            name=random_string(),
            recipe_instructions=[RecipeStep(title="", summary="", text="Use *example* here.")],
        )
    )
    plain_recipe = unique_user.repos.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            household_id=unique_user.household_id,
            name=random_string(),
            recipe_instructions=[RecipeStep(title="", summary="", text="Use 2 * 3 = 6 here.")],
        )
    )

    italic_res = api_client.get(api_routes.recipes_slug_exports_pdf(italic_recipe.slug), headers=unique_user.token)
    plain_res = api_client.get(api_routes.recipes_slug_exports_pdf(plain_recipe.slug), headers=unique_user.token)

    assert italic_res.status_code == 200
    assert plain_res.status_code == 200

    italic_text, italic_fonts, _ = _extract_pdf_text_and_fonts(italic_res.content)
    plain_text, plain_fonts, _ = _extract_pdf_text_and_fonts(plain_res.content)

    assert "Use example here." in italic_text
    assert "*example*" not in italic_text
    assert any("NotoSansItalic" in name for name in italic_fonts.values())

    assert "Use 2 * 3 = 6 here." in plain_text
    assert not any("NotoSansItalic" in name for name in plain_fonts.values())
