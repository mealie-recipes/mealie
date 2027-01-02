import time
from io import BytesIO
from types import SimpleNamespace

import pytest
from pypdf import PdfReader

from mealie.lang.providers import get_locale_provider
from mealie.services.recipe.recipe_pdf_service import _LINK_RE, RecipePdfRenderer, _markdown_to_fpdf


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("*example*", "__example__"),
        ("_example_", "__example__"),
        ("**bold**", "**bold**"),
        ("__bold__", "**bold**"),
        ("***both***", "**__both__**"),
        ("**bold *and italic***", "**bold __and italic__**"),
        ("~~removed~~", "~~removed~~"),
        ("`code *not italic*`", "code *not italic*"),
        ("\\*literal\\*", "*literal*"),
        ("2 * 3 * 4", "2 * 3 * 4"),
        ("foo_bar_baz", "foo_bar_baz"),
        ("Cook 10--15 minutes", "Cook 10\\--15 minutes"),
        ("[Mealie](https://mealie.io/my_recipe)", "[Mealie](https://mealie.io/my_recipe)"),
        ("[click](javascript:alert(1))", "click"),
        ("## Prep Ahead", "**Prep Ahead**"),
        ("unmatched **bold", "unmatched \\**bold"),
    ],
)
def test_markdown_to_fpdf_converts_standard_markdown(source: str, expected: str) -> None:
    assert _markdown_to_fpdf(source) == expected


def test_markdown_to_fpdf_handles_long_unclosed_link_quickly() -> None:
    source = "[a](" + "x" * 5000
    start = time.perf_counter()
    result = _markdown_to_fpdf(source)
    elapsed = time.perf_counter() - start

    assert result == source
    assert elapsed < 1


@pytest.mark.parametrize(
    "source",
    [
        "[Dish](https://en.wikipedia.org/wiki/Pasta_(food))",
        "[Dish](https://example.com/(a)/b(c))",
    ],
)
def test_markdown_to_fpdf_keeps_links_with_balanced_parentheses(source: str) -> None:
    link = _LINK_RE.fullmatch(source)
    assert link is not None
    assert link.group(1) == "Dish"
    assert _markdown_to_fpdf(source) == source


def test_markdown_to_fpdf_does_not_match_empty_link() -> None:
    assert _LINK_RE.search("[empty]()") is None
    assert _markdown_to_fpdf("[empty]()") == "[empty]()"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("a\x00MD0\x00b", "aMD0b"),
        ("a\x00MD99\x00b", "aMD99b"),
        ("`code` \x00MD0\x00 and **bold\x00MD1\x00**", "code MD0 and **boldMD1**"),
        ("\x00", ""),
    ],
)
def test_markdown_to_fpdf_removes_literal_null_characters(source: str, expected: str) -> None:
    assert _markdown_to_fpdf(source) == expected


def _make_recipe(**overrides):
    defaults = {
        "id": "00000000-0000-0000-0000-000000000001",
        "name": "Markdown Test Recipe",
        "description": "A *delicious* and **hearty** soup.",
        "recipe_servings": 4,
        "recipe_yield_quantity": 0,
        "recipe_yield": "",
        "prep_time_seconds": None,
        "prep_time": None,
        "perform_time_seconds": None,
        "perform_time": None,
        "total_time_seconds": None,
        "total_time": None,
        "recipe_ingredient": [
            SimpleNamespace(title=None, display="2 cups *fresh* **basil**", original_text=None),
            SimpleNamespace(title=None, display="1 tbsp olive_oil (2 * 3 tsp)", original_text=None),
        ],
        "recipe_instructions": [
            SimpleNamespace(
                title=None,
                summary="Use *gentle* heat",
                text="Simmer for 10--15 minutes until *tender* and **fragrant**. See [guide](https://example.com/a_b).",
            ),
            SimpleNamespace(
                title=None,
                summary=None,
                text="Serve with:\n- *toasted* bread\n- **grated** cheese",
            ),
        ],
        "notes": [
            SimpleNamespace(
                title="Storage",
                text="## Tip\nKeep *chilled* for `3 * 24` hours or ***freeze***.",
            ),
        ],
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def test_recipe_pdf_renders_markdown_without_raw_delimiters() -> None:
    recipe = _make_recipe()
    renderer = RecipePdfRenderer(get_locale_provider("en-US"), include_images=False)
    renderer.render_recipe(recipe)

    pdf_bytes = bytes(renderer.pdf.output())
    reader = PdfReader(BytesIO(pdf_bytes))
    extracted = "\n".join(page.extract_text() or "" for page in reader.pages)

    assert "delicious" in extracted
    assert "hearty" in extracted
    assert "fresh basil" in extracted
    assert "olive_oil (2 * 3 tsp)" in extracted
    assert "gentle heat" in extracted
    assert "10--15 minutes until tender and fragrant." in extracted
    assert "toasted bread" in extracted
    assert "grated cheese" in extracted
    assert "3 * 24 hours or freeze." in extracted

    raw_markers = (
        "*delicious*",
        "**hearty**",
        "*fresh*",
        "**basil**",
        "*tender*",
        "**fragrant**",
        "*chilled*",
        "***freeze***",
    )
    for literal in raw_markers:
        assert literal not in extracted
    assert "## Tip" not in extracted
    assert "https://example.com/a_b" not in extracted

    resolved_fonts = set()
    for page in reader.pages:
        fonts = page.get("/Resources", {}).get("/Font", {})
        for ref in fonts.values():
            obj = ref.get_object()
            resolved_fonts.add(str(obj.get("/BaseFont", "")))

    assert any("Italic" in name for name in resolved_fonts)
    assert any("SemiBold" in name for name in resolved_fonts)
