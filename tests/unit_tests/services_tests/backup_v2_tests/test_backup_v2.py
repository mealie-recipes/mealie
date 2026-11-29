import statistics
import uuid
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

import tests.data as test_data
from mealie.core.config import get_app_settings
from mealie.db.db_setup import session_context
from mealie.db.models._model_utils.guid import GUID
from mealie.db.models.group import Group
from mealie.db.models.household.cookbook import CookBook
from mealie.db.models.household.household import Household
from mealie.db.models.household.household_to_recipe import HouseholdToRecipe
from mealie.db.models.household.mealplan import GroupMealPlanRules
from mealie.db.models.household.shopping_list import ShoppingList
from mealie.db.models.recipe.ingredient import IngredientFoodModel, IngredientUnitModel
from mealie.db.models.recipe.labels import MultiPurposeLabel
from mealie.db.models.recipe.recipe import RecipeModel
from mealie.db.models.recipe.tool import Tool
from mealie.db.models.server.mcp import McpAuthorizationCode, McpAuthorizationRequest, McpClient, McpGrant, McpToken
from mealie.db.models.users.user_to_recipe import UserToRecipe
from mealie.db.models.users.users import User
from mealie.services.backups_v2.alchemy_exporter import AlchemyExporter
from mealie.services.backups_v2.backup_file import BackupFile
from mealie.services.backups_v2.backup_v2 import BackupV2


def dict_sorter(d: dict) -> Any:
    possible_keys = {"created_at", "id"}

    return next((d[key] for key in possible_keys if d.get(key)), 1)


def test_database_backup():
    backup_v2 = BackupV2()
    path_to_backup = backup_v2.backup()

    assert path_to_backup.exists()

    backup = BackupFile(path_to_backup)

    with backup as contents:
        assert contents.validate()

    backup_v2.db_exporter.engine.dispose()


def test_database_restore():
    settings = get_app_settings()

    # Capture existing database snapshot
    original_exporter = AlchemyExporter(settings.DB_URL)
    snapshop_1 = original_exporter.dump()
    original_exporter.engine.dispose()

    # Create Backup
    backup_v2 = BackupV2(settings.DB_URL)
    path_to_backup = backup_v2.backup()

    assert path_to_backup.exists()
    backup_v2.restore(path_to_backup)

    new_exporter = AlchemyExporter(settings.DB_URL)
    snapshop_2 = new_exporter.dump()
    new_exporter.engine.dispose()

    for s1, s2 in zip(snapshop_1, snapshop_2, strict=False):
        assert snapshop_1[s1].sort(key=dict_sorter) == snapshop_2[s2].sort(key=dict_sorter)


def _add_mcp_records(client_id: str, timestamp: datetime) -> tuple[int, int, int, int, int]:
    record_hash = sha256(client_id.encode()).hexdigest()
    with session_context() as session:
        user = session.scalars(select(User).limit(1)).one()
        client = McpClient(client_id=client_id, metadata_json="{}")
        grant = McpGrant(
            client_id=client_id,
            user_id=user.id,
            household_id=user.household_id,
            scopes_json='["profile:read"]',
            revoked_at=timestamp,
        )
        session.add_all([client, grant])
        session.flush()
        request = McpAuthorizationRequest(
            request_hash=record_hash, client_id=client_id, params_json="{}", expires_at=timestamp
        )
        code = McpAuthorizationCode(
            code_hash=record_hash,
            grant_id=grant.id,
            client_id=client_id,
            params_json="{}",
            expires_at=timestamp,
            used_at=timestamp,
        )
        token = McpToken(
            token_hash=record_hash,
            grant_id=grant.id,
            family_id=uuid.uuid4().hex,
            kind="refresh",
            scopes_json='["profile:read"]',
            expires_at=timestamp,
            used_at=timestamp,
            revoked_at=timestamp,
        )
        session.add_all([request, code, token])
        session.flush()
        ids = (client.id, grant.id, request.id, code.id, token.id)
        session.commit()
        return ids


def test_mcp_records_survive_backup_restore():
    client_id = str(uuid.uuid4())
    timestamp = datetime(2026, 11, 1, tzinfo=UTC).replace(tzinfo=None)
    ids = _add_mcp_records(client_id, timestamp)
    backup = BackupV2()
    try:
        backup.restore(backup.backup())
    finally:
        backup.db_exporter.engine.dispose()

    with session_context() as session:
        client = session.get(McpClient, ids[0])
        grant = session.get(McpGrant, ids[1])
        request = session.get(McpAuthorizationRequest, ids[2])
        code = session.get(McpAuthorizationCode, ids[3])
        token = session.get(McpToken, ids[4])
        assert client is not None and client.client_id == client_id
        assert grant is not None and grant.client_id == client_id and grant.revoked_at == timestamp
        assert request is not None and request.client_id == client_id and request.expires_at == timestamp
        assert code is not None and code.client_id == client_id and code.used_at == timestamp
        assert token is not None and token.used_at == token.revoked_at == timestamp

    new_ids = _add_mcp_records(str(uuid.uuid4()), timestamp)
    assert all(new_id > old_id for new_id, old_id in zip(new_ids, ids, strict=True))


def _5ab195a474eb_add_normalized_search_properties(session: Session):
    recipes = session.query(RecipeModel).all()

    for recipe in recipes:
        if recipe.name:
            assert recipe.name_normalized
        if recipe.description:
            assert recipe.description_normalized

        for ingredient in recipe.recipe_ingredient:
            if ingredient.note:
                assert ingredient.note_normalized
            if ingredient.original_text:
                assert ingredient.original_text_normalized


def _b04a08da2108_added_shopping_list_label_settings(session: Session):
    shopping_lists = session.query(ShoppingList).all()
    labels = session.query(MultiPurposeLabel).all()

    for shopping_list in shopping_lists:
        group_labels = [label for label in labels if label.group_id == shopping_list.group_id]
        assert len(shopping_list.label_settings) == len(group_labels)
        for label_setting, label in zip(
            sorted(shopping_list.label_settings, key=lambda x: x.label.id),
            sorted(group_labels, key=lambda x: x.id),
            strict=True,
        ):
            assert label_setting.label == label


def _04ac51cbe9a4_added_group_slug(session: Session):
    groups = session.query(Group).all()

    for group in groups:
        assert group.slug


def _0341b154f79a_added_normalized_unit_and_food_names(session: Session):
    foods = session.query(IngredientFoodModel).all()
    units = session.query(IngredientUnitModel).all()

    for food in foods:
        if food.name:
            assert food.name_normalized

    for unit in units:
        assert unit.name_normalized
        if unit.abbreviation:
            assert unit.abbreviation_normalized


def _d7c6efd2de42_migrate_favorites_and_ratings_to_user_ratings(session: Session):
    recipes = session.query(RecipeModel).all()

    users_by_group_id: dict[GUID, list[User]] = {}
    for recipe in recipes:
        users = users_by_group_id.get(recipe.group_id)
        if users is None:
            users = session.query(User).filter(User.group_id == recipe.group_id).all()
            users_by_group_id[recipe.group_id] = users

        user_to_recipes = session.query(UserToRecipe).filter(UserToRecipe.recipe_id == recipe.id).all()
        user_ratings = [x.rating for x in user_to_recipes if x.rating]
        assert recipe.rating == (statistics.mean(user_ratings) if user_ratings else None)


def _legacy_organizer_owner_ids(backup_path: Path) -> tuple[set[uuid.UUID], set[uuid.UUID]]:
    """Ids of the cookbooks and meal plan rules that had legacy organizer join rows in the backup itself."""
    with BackupFile(backup_path) as contents:
        tables = contents.read_tables()

    def owner_ids(table: str, column: str) -> set[uuid.UUID]:
        return {uuid.UUID(row[column]) for row in tables.get(table) or []}

    cookbook_ids = (
        owner_ids("cookbooks_to_categories", "cookbook_id")
        | owner_ids("cookbooks_to_tags", "cookbook_id")
        | owner_ids("cookbooks_to_tools", "cookbook_id")
    )
    rule_ids = owner_ids("plan_rules_to_categories", "group_plan_rule_id") | owner_ids(
        "plan_rules_to_tags", "plan_rule_id"
    )
    return cookbook_ids, rule_ids


def _86054b40fd06_added_query_filter_string_to_cookbook_and_mealplan(session: Session, backup_path: Path):
    cookbooks = session.query(CookBook).all()
    mealplan_rules = session.query(GroupMealPlanRules).all()
    legacy_cookbook_ids, legacy_rule_ids = _legacy_organizer_owner_ids(backup_path)

    # 3697d65c5f92 empties the category/tag/tool join tables once 86054b40fd06 has folded them into
    # query_filter_string, so the filter can no longer be rebuilt from these relationships.
    for cookbook in cookbooks:
        assert not cookbook.categories
        assert not cookbook.tags
        assert not cookbook.tools
        if cookbook.id in legacy_cookbook_ids:
            assert cookbook.query_filter_string

    for rule in mealplan_rules:
        assert not rule.categories
        assert not rule.tags
        if rule.id in legacy_rule_ids:
            assert rule.query_filter_string

        # plan_rules_to_households is left alone, so its part of the filter can still be rebuilt
        if rule.households:
            vals = ",".join([f'"{household.id}"' for household in rule.households])
            assert f"household_id IN [{vals}]" in rule.query_filter_string


def _b9e516e2d3b3_add_household_to_recipe_last_made_household_to_foods_and_tools(session: Session):
    groups = session.query(Group).all()

    for group in groups:
        households = session.query(Household).filter(Household.group_id == group.id).all()
        household_ids = {household.id for household in households}
        recipes = session.query(RecipeModel).filter(RecipeModel.group_id == group.id).all()
        for recipe in recipes:
            for household in households:
                household_to_recipe = (
                    session.query(HouseholdToRecipe)
                    .filter(HouseholdToRecipe.recipe_id == recipe.id, HouseholdToRecipe.household_id == household.id)
                    .one_or_none()
                )

                if recipe.last_made:
                    assert household_to_recipe
                    assert household_to_recipe.last_made == recipe.last_made
                else:
                    assert not household_to_recipe

        foods = session.query(IngredientFoodModel).filter(IngredientFoodModel.group_id == group.id).all()
        for food in foods:
            if food.on_hand:
                assert {hh.id for hh in food.households_with_ingredient_food} == household_ids
            else:
                assert not food.households_with_ingredient_food

        tools = session.query(Tool).filter(Tool.group_id == group.id).all()
        for tool in tools:
            if tool.on_hand:
                assert {hh.id for hh in tool.households_with_tool} == household_ids
            else:
                assert not tool.households_with_tool


def _a39c7f1826e3_add_unit_standardization_fields(session: Session):
    groups = session.query(Group).all()

    for group in groups:
        # test_data.backup_version_1d9a002d7234_1 has a non-anonymized "pint" unit
        # and has not yet run the standardization migration.
        pint_units = (
            session.query(IngredientUnitModel)
            .filter(IngredientUnitModel.group_id == group.id, IngredientUnitModel.name == "pint")
            .all()
        )
        for unit in pint_units:
            assert unit.standard_quantity == 2
            assert unit.standard_unit == "cup"


def test_database_restore_data():
    """
    This tests real user backups to make sure the data is restored correctly. The data has been anonymized, but
    relationships and data types should be preserved.

    This test should verify all migrations that do some sort of database manipulation (e.g. populating a new column).
    If a new migration is added that does any sort of data manipulation, this test should be updated.
    """

    backup_paths = [
        test_data.backup_version_1d9a002d7234_1,
        test_data.backup_version_44e8d670719d_1,
        test_data.backup_version_44e8d670719d_2,
        test_data.backup_version_44e8d670719d_3,
        test_data.backup_version_44e8d670719d_4,
        test_data.backup_version_ba1e4a6cfe99_1,
        test_data.backup_version_bcfdad6b7355_1,
        test_data.backup_version_09aba125b57a_1,
        test_data.backup_version_86054b40fd06_1,
    ]

    migration_funcs = [
        _5ab195a474eb_add_normalized_search_properties,
        _b04a08da2108_added_shopping_list_label_settings,
        _04ac51cbe9a4_added_group_slug,
        _0341b154f79a_added_normalized_unit_and_food_names,
        _d7c6efd2de42_migrate_favorites_and_ratings_to_user_ratings,
        _b9e516e2d3b3_add_household_to_recipe_last_made_household_to_foods_and_tools,
        _a39c7f1826e3_add_unit_standardization_fields,
    ]

    settings = get_app_settings()
    backup_v2 = BackupV2(settings.DB_URL)

    backup_v2.directories.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    original_data_backup = backup_v2.backup()

    try:
        for backup_path in backup_paths:
            assert backup_path.exists()
            backup_v2.restore(backup_path)

            with session_context() as session:
                for migration_func in migration_funcs:
                    try:
                        migration_func(session)
                    except Exception as e:
                        session.rollback()
                        raise Exception(
                            f'Migration "{migration_func.__name__}" failed on backup "{backup_path}"'
                        ) from e

                try:
                    _86054b40fd06_added_query_filter_string_to_cookbook_and_mealplan(session, backup_path)
                except Exception as e:
                    session.rollback()
                    raise Exception(
                        f'Migration "_86054b40fd06_added_query_filter_string_to_cookbook_and_mealplan" '
                        f'failed on backup "{backup_path}"'
                    ) from e

    finally:
        backup_v2.restore(original_data_backup)
