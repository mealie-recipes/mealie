from uuid import UUID

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import NoResultFound
from sqlalchemy.orm import Session

from mealie.repos.all_repositories import AllRepositories, get_repositories
from mealie.schema.household.group_shopping_list import ShoppingListItemCreate, ShoppingListSave
from mealie.schema.recipe.recipe import RecipeDraft, RecipeOut
from mealie.schema.recipe.recipe_ingredient import IngredientUnitAliasCreate, IngredientUnitSave, RecipeIngredient
from mealie.schema.response.pagination import PaginationQuery
from mealie.schema.user.user import GroupBase
from tests.utils.factories import random_int, random_string
from tests.utils.fixture_schemas import TestUser


@pytest.fixture()
def unique_local_group_id(unfiltered_database: AllRepositories) -> str:
    return str(unfiltered_database.groups.create(GroupBase(name=random_string())).id)


@pytest.fixture()
def unique_db(session: Session, unique_local_group_id: str) -> AllRepositories:
    return get_repositories(session, group_id=unique_local_group_id)


def test_unit_merger(unique_user: TestUser):
    database = unique_user.repos
    recipe: RecipeOut | None = None
    slug1 = random_string(10)

    unit_1 = database.ingredient_units.create(
        IngredientUnitSave(
            name=random_string(10),
            group_id=unique_user.group_id,
        )
    )

    unit_2 = database.ingredient_units.create(
        IngredientUnitSave(
            name=random_string(10),
            group_id=unique_user.group_id,
        )
    )

    recipe = database.recipes.create(
        RecipeDraft(
            name=slug1,
            user_id=unique_user.user_id,
            group_id=UUID(unique_user.group_id),
            recipe_ingredient=[
                RecipeIngredient(note="", unit=unit_1),  # type: ignore
                RecipeIngredient(note="", unit=unit_2),  # type: ignore
            ],
        )  # type: ignore
    )

    # Santiy check make sure recipe got created

    assert recipe.id is not None

    for ing in recipe.recipe_ingredient:
        assert ing.unit.id in [unit_1.id, unit_2.id]  # type: ignore

    database.ingredient_units.merge(unit_2.id, unit_1.id)

    recipe = database.recipes.get_one(recipe.slug)
    assert recipe

    for ingredient in recipe.recipe_ingredient:
        assert ingredient.unit.id == unit_1.id  # type: ignore


@pytest.mark.parametrize("standard_field", ["name", "plural_name", "abbreviation", "plural_abbreviation"])
@pytest.mark.parametrize("use_bulk", [True, False])
def test_auto_inject_standardization(unique_db: AllRepositories, standard_field: str, use_bulk: bool):
    unit_in = IngredientUnitSave(name=random_string(), group_id=unique_db.group_id).model_dump()
    unit_in[standard_field] = "gallon"

    if use_bulk:
        out_many = unique_db.ingredient_units.create_many([unit_in])
        assert len(out_many) == 1
        unit_out = out_many[0]
    else:
        unit_out = unique_db.ingredient_units.create(unit_in)

    assert unit_out.standard_unit == "cup"
    assert unit_out.standard_quantity == 16


def test_dont_auto_inject_random(unique_db: AllRepositories):
    unit_in = IngredientUnitSave(name=random_string(), group_id=unique_db.group_id)
    unit_out = unique_db.ingredient_units.create(unit_in)

    assert unit_out.standard_quantity is None
    assert unit_out.standard_unit is None


def test_centiliter_standardization(unique_db: AllRepositories):
    unit_in = IngredientUnitSave(name="cl", group_id=unique_db.group_id)
    unit_out = unique_db.ingredient_units.create(unit_in)

    assert unit_out.standard_unit == "milliliter"
    assert unit_out.standard_quantity == 10


def test_deciliter_standardization(unique_db: AllRepositories):
    unit_in = {"name": "dl", "abbreviation": "", "group_id": unique_db.group_id}
    unit_out = unique_db.ingredient_units.create(unit_in)

    assert unit_out.standard_unit == "milliliter"
    assert unit_out.standard_quantity == 100


def test_auto_inject_other_language(unique_db: AllRepositories):
    # Inject custom unit map
    GALLON = random_string()
    unique_db.ingredient_units._standardized_unit_map = {GALLON: "gallon"}

    # Create unit with translated value
    unit_in = IngredientUnitSave(name=GALLON, group_id=unique_db.group_id)
    unit_out = unique_db.ingredient_units.create(unit_in)

    assert unit_out.standard_unit == "cup"
    assert unit_out.standard_quantity == 16


@pytest.mark.parametrize("name", ["custom-mealie-unit", "gallon"])
def test_user_standardization(unique_db: AllRepositories, name: str):
    unit_in = IngredientUnitSave(
        name=name,
        group_id=unique_db.group_id,
        standard_quantity=random_int(1, 10),
        standard_unit=random_string(),
    )
    unit_out = unique_db.ingredient_units.create(unit_in)

    assert unit_out.standard_quantity == unit_in.standard_quantity
    assert unit_out.standard_unit == unit_in.standard_unit


def test_ignore_incomplete_standardization(unique_db: AllRepositories):
    unit_in = IngredientUnitSave(
        name=random_string(),
        group_id=unique_db.group_id,
        standard_quantity=random_int(1, 10),
        standard_unit=None,
    )
    unit_out = unique_db.ingredient_units.create(unit_in)

    assert unit_out.standard_quantity is None
    assert unit_out.standard_unit is None

    unit_in = IngredientUnitSave(
        name=random_string(),
        group_id=unique_db.group_id,
        standard_quantity=None,
        standard_unit=random_string(),
    )
    unit_out = unique_db.ingredient_units.create(unit_in)

    assert unit_out.standard_quantity is None
    assert unit_out.standard_unit is None


def test_unit_merger_with_shopping_list_reference(unique_user: TestUser):
    """Merging a unit that a shopping list item points at should move the reference, not fail."""
    database = unique_user.repos

    unit_1 = database.ingredient_units.create(IngredientUnitSave(name=random_string(10), group_id=unique_user.group_id))
    unit_2 = database.ingredient_units.create(IngredientUnitSave(name=random_string(10), group_id=unique_user.group_id))

    shopping_list = database.group_shopping_lists.create(
        ShoppingListSave(
            name=random_string(10),
            group_id=unique_user.group_id,
            user_id=unique_user.user_id,
        )
    )

    item = database.group_shopping_list_item.create(
        ShoppingListItemCreate(
            shopping_list_id=shopping_list.id,
            note=random_string(10),
            quantity=1,
            unit_id=unit_2.id,
        )
    )

    database.ingredient_units.merge(unit_2.id, unit_1.id)

    updated_item = database.group_shopping_list_item.get_one(item.id)
    assert updated_item
    assert updated_item.unit_id == unit_1.id


def test_unit_listing_query_count_does_not_grow_with_units(unique_user: TestUser):
    """Aliases are loaded with the page, not one query per unit (N+1)."""

    repo = unique_user.repos.ingredient_units

    created: set = set()

    def add_units(n: int):
        for _ in range(n):
            created.add(
                repo.create(
                    IngredientUnitSave(
                        name=random_string(10),
                        group_id=unique_user.group_id,
                        aliases=[IngredientUnitAliasCreate(name=random_string(10))],
                    )
                ).id
            )

    def statements_to_list_all() -> int:
        statements: list[str] = []

        def record(conn, cursor, statement, *args):
            statements.append(statement)

        engine = unique_user.repos.session.get_bind()
        sa.event.listen(engine, "before_cursor_execute", record)
        try:
            page = repo.page_all(PaginationQuery(page=1, per_page=-1))
        finally:
            sa.event.remove(engine, "before_cursor_execute", record)
        assert all(unit.aliases for unit in page.items if unit.id in created)
        return len(statements)

    add_units(3)
    few = statements_to_list_all()
    add_units(12)
    assert statements_to_list_all() == few


def test_unit_merger_moves_aliases(unique_user: TestUser):
    database = unique_user.repos
    target_name = random_string(10)
    target_abbreviation = random_string(4)
    new_alias = random_string(10)
    shared_alias = random_string(10)

    source = database.ingredient_units.create(
        IngredientUnitSave(
            name=random_string(10),
            group_id=unique_user.group_id,
            aliases=[
                IngredientUnitAliasCreate(name=new_alias),
                IngredientUnitAliasCreate(name=f" {shared_alias.upper()} "),
                IngredientUnitAliasCreate(name=target_name.upper()),
                IngredientUnitAliasCreate(name=target_abbreviation),
            ],
        )
    )
    target = database.ingredient_units.create(
        IngredientUnitSave(
            name=target_name,
            abbreviation=target_abbreviation,
            group_id=unique_user.group_id,
            aliases=[IngredientUnitAliasCreate(name=shared_alias)],
        )
    )

    merged = database.ingredient_units.merge(source.id, target.id)

    assert merged
    assert sorted(alias.name for alias in merged.aliases) == sorted([shared_alias, new_alias])
    assert database.ingredient_units.get_one(source.id) is None


def test_unit_merger_ignores_unit_from_another_group(unique_user: TestUser, unique_db: AllRepositories):
    alias = random_string(10)
    other_unit = unique_db.ingredient_units.create(
        IngredientUnitSave(
            name=random_string(10),
            group_id=unique_db.group_id,
            aliases=[IngredientUnitAliasCreate(name=alias)],
        )
    )
    target = unique_user.repos.ingredient_units.create(
        IngredientUnitSave(name=random_string(10), group_id=unique_user.group_id)
    )

    with pytest.raises(NoResultFound):
        unique_user.repos.ingredient_units.merge(other_unit.id, target.id)

    unchanged_target = unique_user.repos.ingredient_units.get_one(target.id)
    unchanged_other_unit = unique_db.ingredient_units.get_one(other_unit.id)
    assert unchanged_target and unchanged_target.aliases == []
    assert unchanged_other_unit and [a.name for a in unchanged_other_unit.aliases] == [alias]
