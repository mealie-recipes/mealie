import pytest

from mealie.lang.providers import _load_factory, get_locale_config, get_locale_provider


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, "en-US"),
        ("", "en-US"),
        ("*", "en-US"),
        ("da-DK", "da-DK"),
        ("da-dk", "da-DK"),
        ("da_DK", "da-DK"),
        ("da-DK,da;q=0.9,en;q=0.8", "da-DK"),
        ("en-GB,en;q=0.9", "en-GB"),
        ("en-US;q=0.5,da-DK;q=0.9", "da-DK"),
        ("da-DK;q=0,fr-FR;q=0.8", "fr-FR"),
        ("es-MX,es;q=0.9,en;q=0.8", "es-ES"),
        ("da", "da-DK"),
        ("xx-YY,zz;q=0.5", "en-US"),
        ("../../etc/passwd", "en-US"),
        ("da-DK;q=invalid,de-DE;q=0.7", "de-DE"),
    ],
)
def test_resolve_locale_handles_accept_language_headers(header: str | None, expected: str) -> None:
    factory = _load_factory()
    assert factory.resolve_locale(header) == expected


def test_get_locale_provider_translates_pdf_headings_for_weighted_header() -> None:
    translator = get_locale_provider("da-DK,da;q=0.9,en;q=0.8")
    assert translator.t("recipe.servings-text.servings") == "Portioner"
    assert translator.t("recipe.servings-text.yield") == "Mængde"
    assert translator.t("recipe.pdf.ingredients") == "Ingredienser"
    assert translator.t("recipe.pdf.instructions") == "Instruktioner"
    assert translator.t("recipe.pdf.notes") == "Noter"


def test_get_locale_provider_falls_back_to_en_us_for_none_and_unknown() -> None:
    for header in (None, "xx-YY"):
        translator = get_locale_provider(header)
        assert translator.t("recipe.pdf.ingredients") == "Ingredients"
        assert translator.t("recipe.pdf.instructions") == "Instructions"


def test_get_locale_config_resolves_accept_language_header() -> None:
    assert get_locale_config("da-DK,da;q=0.9,en;q=0.8").key == "da-DK"
    assert get_locale_config("es-MX,es;q=0.9").key == "es-ES"
    assert get_locale_config(None).key == "en-US"


def test_locale_helpers_called_without_arguments_use_en_us() -> None:
    assert get_locale_provider().t("recipe.pdf.ingredients") == "Ingredients"
    assert get_locale_config().key == "en-US"
