import pytest

from mealie.services.migrations.utils.migration_helpers import servings_to_yield
from mealie.services.scraper import cleaner


@pytest.mark.parametrize(
    ["servings", "expected"],
    [
        (None, (0, 0, "")),
        ("", (0, 0, "")),
        ("0", (0, 0, "")),
        (4, (4, 0, "")),
        ("10", (10, 0, "")),
        ("1 1/2", (1.5, 0, "")),
        ("4-6", (4, 0, "")),
        ("Serves 4", (4, 0, "")),
        ("20 rolls", (0, 20, "rolls")),
    ],
)
def test_servings_to_yield(servings: str | int | None, expected: tuple[float, float, str]) -> None:
    assert cleaner.clean_yield(servings_to_yield(servings)) == expected
