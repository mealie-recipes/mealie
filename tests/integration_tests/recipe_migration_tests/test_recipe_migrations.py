import json
import os
from dataclasses import dataclass, field
from gzip import GzipFile
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from slugify import slugify

from mealie.schema.group.group_migration import SupportedMigrations
from mealie.schema.recipe.recipe import RecipeOut
from mealie.schema.recipe.recipe_organizers import ToolSave
from mealie.schema.reports.reports import ReportEntryOut
from mealie.services.migrations import _migration_base
from mealie.services.migrations.utils import migration_helpers
from tests import data as test_data
from tests.utils import api_routes
from tests.utils.assertion_helpers import assert_deserialize
from tests.utils.factories import random_string
from tests.utils.fixture_schemas import TestUser


@dataclass
class MigrationTestData:
    typ: SupportedMigrations
    archive: Path
    search_slug: str

    times: tuple[int | None, int | None, int | None] | None = None
    """Expected (total, prep, perform) seconds, when the migrator produces structured times"""

    nutrition_filter: set[str] = field(default_factory=set)
    nutrition_entries: set[str] = field(
        default_factory=lambda: {
            "calories",
            "carbohydrateContent",
            "cholesterolContent",
            "fatContent",
            "fiberContent",
            "proteinContent",
            "saturatedFatContent",
            "sodiumContent",
            "sugarContent",
            "transFatContent",
            "unsaturatedFatContent",
        }
    )


test_cases = [
    MigrationTestData(
        typ=SupportedMigrations.nextcloud,
        archive=test_data.migrations_nextcloud,
        search_slug="skillet-shepherd-s-pie",
        times=(5100, 900, 4200),
        nutrition_filter={
            "transFatContent",
            "unsaturatedFatContent",
        },
    ),
    MigrationTestData(
        typ=SupportedMigrations.paprika,
        archive=test_data.migrations_paprika,
        search_slug="zucchini-kartoffel-frittata",
        nutrition_entries=set(),
    ),
    MigrationTestData(
        typ=SupportedMigrations.chowdown,
        archive=test_data.migrations_chowdown,
        search_slug="roasted-okra",
        nutrition_entries=set(),
    ),
    MigrationTestData(
        typ=SupportedMigrations.copymethat,
        archive=test_data.migrations_copymethat,
        search_slug="spam-zoodles",
        nutrition_entries=set(),
    ),
    MigrationTestData(
        typ=SupportedMigrations.mealie_alpha,
        archive=test_data.migrations_mealie,
        search_slug="old-fashioned-beef-stew",
        nutrition_filter={
            "cholesterolContent",
            "saturatedFatContent",
            "transFatContent",
            "unsaturatedFatContent",
        },
    ),
    MigrationTestData(
        typ=SupportedMigrations.tandoor,
        archive=test_data.migrations_tandoor,
        search_slug="texas-red-chili",
        times=(120, None, None),
        nutrition_entries=set(),
    ),
    MigrationTestData(
        typ=SupportedMigrations.plantoeat,
        archive=test_data.migrations_plantoeat,
        search_slug="test-recipe",
        nutrition_filter={
            "unsaturatedFatContent",
            "transFatContent",
        },
    ),
    MigrationTestData(
        typ=SupportedMigrations.plantoeat,
        archive=test_data.migrations_plantoeat_csv,
        search_slug="test-recipe",
        nutrition_filter={
            "unsaturatedFatContent",
            "transFatContent",
        },
    ),
    MigrationTestData(
        typ=SupportedMigrations.myrecipebox,
        archive=test_data.migrations_myrecipebox,
        search_slug="beef-cheese-piroshki",
        times=(6900, 5400, 1500),
        nutrition_filter={
            "cholesterolContent",
        },
    ),
    MigrationTestData(
        typ=SupportedMigrations.recipekeeper,
        archive=test_data.migrations_recipekeeper,
        search_slug="zucchini-bread",
        times=(None, 1800, 3600),
        nutrition_entries=set(),
    ),
    MigrationTestData(
        typ=SupportedMigrations.cookn,
        archive=test_data.migrations_cookn,
        search_slug="fresh-fruit-pizza",
        times=(None, None, None),
        nutrition_entries=set(),
    ),
]

test_ids = [
    "nextcloud_archive",
    "paprika_archive",
    "chowdown_archive",
    "copymethat_archive",
    "mealie_alpha_archive",
    "tandoor_archive",
    "plantoeat_archive",
    "plantoeat_csv",
    "myrecipebox_csv",
    "recipekeeper_archive",
    "cookn_archive",
]


@pytest.mark.parametrize("mig", test_cases, ids=test_ids)
def test_recipe_migration(api_client: TestClient, unique_user_fn_scoped: TestUser, mig: MigrationTestData) -> None:
    unique_user = unique_user_fn_scoped
    payload = {
        "migration_type": mig.typ.value,
    }

    file_payload = {
        "archive": mig.archive.read_bytes(),
    }

    response = api_client.post(
        api_routes.groups_migrations,
        data=payload,
        files=file_payload,
        headers=unique_user.token,
    )

    assert response.status_code == 200

    report_id = response.json()["id"]

    # Validate Results
    response = api_client.get(api_routes.groups_reports_item_id(report_id), headers=unique_user.token)

    assert response.status_code == 200
    response_json = response.json()
    assert response_json["entries"]

    for item in response_json["entries"]:
        assert item["success"]

    # Validate Create Event
    params = {"orderBy": "created_at", "orderDirection": "desc"}
    response = api_client.get(api_routes.recipes, params=params, headers=unique_user.token)
    query_data = assert_deserialize(response)
    assert len(query_data["items"])

    recipe_id = query_data["items"][0]["id"]
    params = {"queryFilter": f"recipe_id={recipe_id}"}

    response = api_client.get(api_routes.recipes_timeline_events, params=params, headers=unique_user.token)
    query_data = assert_deserialize(response)
    events = query_data["items"]
    assert len(events)

    # Validate recipe content
    response = api_client.get(api_routes.recipes_slug(mig.search_slug), headers=unique_user.token)
    recipe = RecipeOut.model_validate(assert_deserialize(response))

    if mig.typ is SupportedMigrations.copymethat:
        response = api_client.get(
            api_routes.households_self_recipes_recipe_slug(mig.search_slug), headers=unique_user.token
        )
        assert response.status_code == 200
        assert response.json()["lastMade"]

    if mig.nutrition_entries:
        assert recipe.nutrition is not None
        nutrition = recipe.nutrition.model_dump(by_alias=True)

        for k in mig.nutrition_entries.difference(mig.nutrition_filter):
            assert k in nutrition and nutrition[k] is not None

    if mig.times is not None:
        assert (recipe.total_time_seconds, recipe.prep_time_seconds, recipe.perform_time_seconds) == mig.times
        assert (recipe.total_time, recipe.prep_time, recipe.perform_time) == (None, None, None)

    # TODO: validate other types of content


def test_plantoeat_rejects_invalid_file_type(api_client: TestClient, unique_user: TestUser) -> None:
    # Simulate uploading a binary file (e.g. PDF) that is neither ZIP nor CSV/TXT
    binary_content = bytes(range(256)) * 4  # arbitrary binary data that is not valid UTF-8
    payload = {"migration_type": SupportedMigrations.plantoeat.value}
    file_payload = {"archive": binary_content}

    response = api_client.post(
        api_routes.groups_migrations,
        data=payload,
        files=file_payload,
        headers=unique_user.token,
    )

    assert response.status_code == 200
    report_id = response.json()["id"]

    response = api_client.get(api_routes.groups_reports_item_id(report_id), headers=unique_user.token)
    assert response.status_code == 200
    report = response.json()
    assert report["entries"]
    assert not report["entries"][0]["success"]
    assert "ZIP" in report["entries"][0]["message"] or "CSV" in report["entries"][0]["message"]


def test_bad_mealie_alpha_data_is_ignored(api_client: TestClient, unique_user: TestUser):
    with TemporaryDirectory() as tmpdir:
        with ZipFile(test_data.migrations_mealie) as zf:
            zf.extractall(tmpdir)

        invalid_recipe_dir = os.path.join(tmpdir, "mealie_2021-Dec-08", "recipes", "invalid-recipe")
        os.makedirs(invalid_recipe_dir, exist_ok=True)
        invalid_json_path = os.path.join(invalid_recipe_dir, "invalid-recipe.json")
        try:
            with open(invalid_json_path, "w"):
                pass  # write nothing to the file, which is invalid JSON
        except Exception:
            raise Exception(os.listdir(tmpdir))  # noqa: B904

        modified_test_data = os.path.join(tmpdir, "modified-test-data.zip")
        with ZipFile(modified_test_data, "w") as zf:
            for root, _, files in os.walk(tmpdir):
                for file in files:
                    file_path = os.path.join(root, file)
                    zf.write(file_path, arcname=os.path.relpath(file_path, tmpdir))

        payload = {
            "migration_type": SupportedMigrations.mealie_alpha.value,
        }

        file_payload = {
            "archive": Path(modified_test_data).read_bytes(),
        }

        response = api_client.post(
            api_routes.groups_migrations,
            data=payload,
            files=file_payload,
            headers=unique_user.token,
        )

        assert response.status_code == 200
        report_id = response.json()["id"]

    # Validate Results
    response = api_client.get(api_routes.groups_reports_item_id(report_id), headers=unique_user.token)

    assert response.status_code == 200
    response_json = response.json()
    assert response_json["entries"]

    failed_item = None
    failed_item_count = 0
    for item in response_json["entries"]:
        if item["success"]:
            continue

        failed_item = item
        failed_item_count += 1

    assert failed_item
    assert failed_item_count == 1

    report_entry = ReportEntryOut.model_validate(failed_item)
    assert report_entry.message == "Failed to import invalid-recipe.json"
    assert report_entry.exception == "JSONDecodeError: Expecting value: line 1 column 1 (char 0)"


def test_recipekeeper_imports_categories_and_yield(api_client: TestClient, unique_user_fn_scoped: TestUser) -> None:
    """Recipe Keeper categories and yields were dropped by the migrator's snake_case alias keys."""
    unique_user = unique_user_fn_scoped

    response = api_client.post(
        api_routes.groups_migrations,
        data={"migration_type": SupportedMigrations.recipekeeper.value},
        files={"archive": test_data.migrations_recipekeeper.read_bytes()},
        headers=unique_user.token,
    )
    assert response.status_code == 200

    def get(slug: str) -> RecipeOut:
        return RecipeOut.model_validate(
            assert_deserialize(api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token))
        )

    # a bare number in recipeYield is a yield quantity
    recipe = get("zucchini-bread")
    assert [c.name for c in recipe.recipe_category or []] == ["Bread"]
    assert recipe.recipe_yield_quantity == 16

    # a number with a unit is a serving count
    recipe = get("baked-salmon-fillets-dijon")
    assert [c.name for c in recipe.recipe_category or []] == ["Fish"]
    assert recipe.recipe_servings == 4


def test_paprika_imports_notes(api_client: TestClient, unique_user_fn_scoped: TestUser) -> None:
    """Paprika exports carry recipe notes in a `notes` string, which must survive the import."""
    unique_user = unique_user_fn_scoped
    note_text = "Burnt brandy is brandy that has been flamed to burn off the alcohol."

    recipe_json = json.dumps(
        {
            "name": "Paprika Notes Test",
            "ingredients": "1 cup flour\n2 eggs",
            "directions": "Mix everything together.",
            "notes": note_text,
        }
    ).encode()

    archive = BytesIO()
    with ZipFile(archive, "w") as zip_file:
        gzipped = BytesIO()
        with GzipFile(fileobj=gzipped, mode="wb") as gz:
            gz.write(recipe_json)
        zip_file.writestr("paprika-notes-test.paprikarecipe", gzipped.getvalue())

    response = api_client.post(
        api_routes.groups_migrations,
        data={"migration_type": SupportedMigrations.paprika.value},
        files={"archive": archive.getvalue()},
        headers=unique_user.token,
    )
    assert response.status_code == 200

    response = api_client.get(api_routes.recipes_slug("paprika-notes-test"), headers=unique_user.token)
    recipe = RecipeOut.model_validate(assert_deserialize(response))

    assert recipe.notes
    assert recipe.notes[0].text == note_text


def _zip_bytes(files: dict[str, str]) -> bytes:
    archive = BytesIO()
    with ZipFile(archive, "w") as zip_file:
        for name, content in files.items():
            zip_file.writestr(name, content)
    return archive.getvalue()


def _run_migration(api_client: TestClient, user: TestUser, typ: SupportedMigrations, archive: bytes) -> dict:
    response = api_client.post(
        api_routes.groups_migrations,
        data={"migration_type": typ.value},
        files={"archive": archive},
        headers=user.token,
    )
    assert response.status_code == 200

    response = api_client.get(api_routes.groups_reports_item_id(response.json()["id"]), headers=user.token)
    return assert_deserialize(response)


def test_mealie_alpha_migration_cannot_reach_another_group(
    api_client: TestClient, unique_user_fn_scoped: TestUser, g2_user: TestUser
) -> None:
    """A tool id or sub-recipe slug from another group must not move that tool or expose that recipe."""
    unique_user = unique_user_fn_scoped
    other_tool_name = random_string()
    other_tool = g2_user.repos.tools.create(ToolSave(name=other_tool_name, group_id=g2_user.group_id))
    other_slug = api_client.post(api_routes.recipes, json={"name": random_string()}, headers=g2_user.token).json()

    slug = random_string().lower()
    recipe = {
        "name": slug,
        "slug": slug,
        "extras": {},
        "tags": [],
        "tools": [{"id": str(other_tool.id), "groupId": unique_user.group_id, "name": "owned", "slug": "owned"}],
        "recipeIngredient": [
            {"note": "x", "referencedRecipe": {"id": None, "name": "placeholder", "slug": other_slug, "extras": {}}}
        ],
    }
    archive = _zip_bytes({f"recipes/{slug}/{slug}.json": json.dumps(recipe)})
    _run_migration(api_client, unique_user, SupportedMigrations.mealie_alpha, archive)

    untouched = g2_user.repos.tools.get_one(other_tool.id)
    assert untouched
    assert str(untouched.group_id) == g2_user.group_id
    assert untouched.name == other_tool_name

    imported = assert_deserialize(api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token))
    assert [t["groupId"] for t in imported["tools"]] == [unique_user.group_id]
    assert imported["tools"][0]["id"] != str(other_tool.id)
    assert all(ing["referencedRecipe"] is None for ing in imported["recipeIngredient"])


def test_nextcloud_migration_cannot_take_over_another_groups_tool(
    api_client: TestClient, unique_user_fn_scoped: TestUser, g2_user: TestUser
) -> None:
    """Migrators that go through the scraper cleaner pass `tools` through, so they need the same check."""
    unique_user = unique_user_fn_scoped
    other_tool_name = random_string()
    other_tool = g2_user.repos.tools.create(ToolSave(name=other_tool_name, group_id=g2_user.group_id))

    name = random_string()
    recipe = {
        "name": name,
        "recipeIngredient": ["1 cup flour"],
        "recipeInstructions": ["Mix."],
        "tools": [{"id": str(other_tool.id), "groupId": unique_user.group_id, "name": "owned", "slug": "owned"}],
    }
    archive = _zip_bytes({f"{name}/recipe.json": json.dumps(recipe)})
    _run_migration(api_client, unique_user, SupportedMigrations.nextcloud, archive)

    untouched = g2_user.repos.tools.get_one(other_tool.id)
    assert untouched
    assert str(untouched.group_id) == g2_user.group_id
    assert untouched.name == other_tool_name


def test_migration_rejects_archive_over_size_limit(
    api_client: TestClient, unique_user: TestUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(migration_helpers, "MAX_EXTRACTED_ARCHIVE_SIZE", 1024)
    archive = _zip_bytes({"_recipes/big.md": "0" * 2048})

    report = _run_migration(api_client, unique_user, SupportedMigrations.chowdown, archive)

    assert report["status"] == "failure"
    assert [entry["message"] for entry in report["entries"]] == ["Archive is too large to import"]


def test_migration_rejects_file_over_size_limit(
    api_client: TestClient, unique_user: TestUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(migration_helpers, "MAX_EXTRACTED_FILE_SIZE", 1024)
    archive = _zip_bytes({"_recipes/big.md": "0" * 2048})

    report = _run_migration(api_client, unique_user, SupportedMigrations.chowdown, archive)

    assert report["status"] == "failure"
    assert [entry["message"] for entry in report["entries"]] == ["Archive is too large to import"]


def test_migration_rejects_archive_over_entry_limit(
    api_client: TestClient, unique_user: TestUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(migration_helpers, "MAX_ARCHIVE_ENTRIES", 2)
    archive = _zip_bytes({f"_recipes/{i}.md": "" for i in range(3)})

    report = _run_migration(api_client, unique_user, SupportedMigrations.chowdown, archive)

    assert report["status"] == "failure"
    assert [entry["message"] for entry in report["entries"]] == ["Archive is too large to import"]


@pytest.mark.parametrize(
    "typ",
    # My Recipe Box and Plan to Eat also read plain text files, and already finish their report for this archive
    [typ for typ in SupportedMigrations if typ not in (SupportedMigrations.myrecipebox, SupportedMigrations.plantoeat)],
)
def test_migration_reports_unreadable_archive(
    api_client: TestClient, unique_user: TestUser, typ: SupportedMigrations
) -> None:
    report = _run_migration(api_client, unique_user, typ, b"\xff\xfe not an archive")

    assert report["status"] == "failure"
    assert [entry["message"] for entry in report["entries"]] == ["Migration stopped because of an unexpected error"]
    assert report["entries"][0]["exception"]


def test_migration_keeps_entries_from_before_an_unexpected_error(
    api_client: TestClient, unique_user: TestUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_, **__) -> None:
        raise RuntimeError("disk is full")

    monkeypatch.setattr(_migration_base.BaseMigrator, "import_image", fail)
    archive = test_data.migrations_nextcloud.read_bytes()

    report = _run_migration(api_client, unique_user, SupportedMigrations.nextcloud, archive)

    assert report["status"] == "partial"
    assert any(entry["success"] for entry in report["entries"])
    assert [entry["exception"] for entry in report["entries"] if not entry["success"]] == ["RuntimeError: disk is full"]


def test_paprika_migration_rejects_recipe_over_size_limit(
    api_client: TestClient, unique_user: TestUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Paprika recipes are gzipped inside the zip, so the zip's own size check cannot see their real size."""
    monkeypatch.setattr(migration_helpers, "MAX_EXTRACTED_FILE_SIZE", 1024)
    recipe_json = json.dumps({"name": random_string(), "notes": "0" * 2048}).encode()

    archive = BytesIO()
    with ZipFile(archive, "w") as zip_file:
        gzipped = BytesIO()
        with GzipFile(fileobj=gzipped, mode="wb") as gz:
            gz.write(recipe_json)
        zip_file.writestr("big.paprikarecipe", gzipped.getvalue())

    report = _run_migration(api_client, unique_user, SupportedMigrations.paprika, archive.getvalue())

    assert report["status"] == "failure"
    assert [entry["message"] for entry in report["entries"]] == ["Archive is too large to import"]


def test_cookn_reimport_attaches_image_to_renamed_duplicate(
    api_client: TestClient, unique_user_fn_scoped: TestUser
) -> None:
    """A second import renames duplicates, so the migrator must find the image by the saved slug."""
    unique_user = unique_user_fn_scoped
    archive = test_data.migrations_cookn.read_bytes()

    for _ in range(2):
        report = _run_migration(api_client, unique_user, SupportedMigrations.cookn, archive)
        assert all(entry["success"] for entry in report["entries"])

    for slug in ("fresh-fruit-pizza", "fresh-fruit-pizza-1"):
        response = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token)
        assert RecipeOut.model_validate(assert_deserialize(response)).image


@pytest.mark.parametrize(
    ("typ", "archive", "slug"),
    [
        (SupportedMigrations.nextcloud, test_data.migrations_nextcloud, "air-fryer-shrimp"),
        (SupportedMigrations.myrecipebox, test_data.migrations_myrecipebox, "beef-cheese-piroshki"),
        (SupportedMigrations.plantoeat, test_data.migrations_plantoeat, "test-recipe"),
    ],
    ids=["nextcloud", "myrecipebox", "plantoeat"],
)
def test_reimport_attaches_image_to_renamed_duplicate(
    api_client: TestClient,
    unique_user_fn_scoped: TestUser,
    monkeypatch: pytest.MonkeyPatch,
    typ: SupportedMigrations,
    archive: Path,
    slug: str,
) -> None:
    """A second import renames duplicates, so an image can't be looked up by the slug the source name would get."""

    async def fake_scrape_image(image_url: str, recipe_id: UUID) -> Path:
        return Path("original.webp")

    # some sources only contain image URLs, and tests must not download them
    monkeypatch.setattr(_migration_base, "scrape_image", fake_scrape_image)

    unique_user = unique_user_fn_scoped
    for _ in range(2):
        report = _run_migration(api_client, unique_user, typ, archive.read_bytes())
        assert all(entry["success"] for entry in report["entries"])

    for recipe_slug in (slug, f"{slug}-1"):
        response = api_client.get(api_routes.recipes_slug(recipe_slug), headers=unique_user.token)
        assert RecipeOut.model_validate(assert_deserialize(response)).image


def test_mealie_alpha_reimport_copies_files_to_renamed_duplicate(
    api_client: TestClient, unique_user_fn_scoped: TestUser
) -> None:
    unique_user = unique_user_fn_scoped
    name = random_string()
    slug = slugify(name)
    recipe = {"name": name, "slug": slug, "tags": [], "categories": [], "extras": {}}
    archive = _zip_bytes(
        {
            f"export/recipes/{slug}/{slug}.json": json.dumps(recipe),
            f"export/recipes/{slug}/assets/note.txt": "kept",
        }
    )

    for _ in range(2):
        report = _run_migration(api_client, unique_user, SupportedMigrations.mealie_alpha, archive)
        assert all(entry["success"] for entry in report["entries"])

    for recipe_slug in (slug, f"{slug}-1"):
        response = api_client.get(api_routes.recipes_slug(recipe_slug), headers=unique_user.token)
        recipe_id = UUID(assert_deserialize(response)["id"])
        assert (RecipeOut.directory_from_id(recipe_id) / "assets" / "note.txt").read_text() == "kept"
