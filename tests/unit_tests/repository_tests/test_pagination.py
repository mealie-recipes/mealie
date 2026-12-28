import random
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from random import randint
from unittest.mock import patch
from urllib.parse import parse_qsl, urlsplit

import pytest
import sqlalchemy as sa
from dateutil.relativedelta import relativedelta
from fastapi.testclient import TestClient
from freezegun import freeze_time
from humps import camelize
from pydantic import UUID4

from mealie.db.models.recipe.ingredient import IngredientUnitModel
from mealie.repos.repository_factory import AllRepositories
from mealie.repos.repository_units import RepositoryUnit
from mealie.schema.household.group_shopping_list import (
    ShoppingListItemCreate,
    ShoppingListMultiPurposeLabelCreate,
    ShoppingListMultiPurposeLabelOut,
    ShoppingListSave,
)
from mealie.schema.labels.multi_purpose_label import MultiPurposeLabelSave
from mealie.schema.meal_plan.new_meal import PlanEntryCreate
from mealie.schema.recipe import RecipeDraft
from mealie.schema.recipe.recipe_ingredient import (
    IngredientFoodSave,
    IngredientUnitOut,
    IngredientUnitSave,
)
from mealie.schema.recipe.recipe_nutrition import Nutrition
from mealie.schema.recipe.recipe_organizers import CategorySave, TagSave, ToolSave
from mealie.schema.response.pagination import (
    OrderByNullPosition,
    OrderDirection,
    PaginationQuery,
)
from mealie.schema.user.user import UserRatingUpdate
from mealie.services.query_filter.builder import PlaceholderKeyword
from mealie.services.seeder.seeder_service import SeederService
from tests.utils import api_routes
from tests.utils.factories import random_int, random_string
from tests.utils.fixture_schemas import TestUser


class Reversor:
    """
    Enables reversed sorting

    https://stackoverflow.com/a/56842689
    """

    def __init__(self, obj):
        self.obj = obj

    def __eq__(self, other):
        return other.obj == self.obj

    def __lt__(self, other):
        return other.obj < self.obj


def get_label_position_from_label_id(label_id: UUID4, label_settings: list[ShoppingListMultiPurposeLabelOut]) -> int:
    for label_setting in label_settings:
        if label_setting.label_id == label_id:
            return label_setting.position

    raise Exception("Something went wrong when parsing label settings")


def test_repository_pagination(unique_user: TestUser):
    database = unique_user.repos
    group = database.groups.get_one(unique_user.group_id)
    assert group

    seeder = SeederService(AllRepositories(database.session, group_id=group.id))
    seeder.seed_foods("en-US")

    foods_repo = database.ingredient_foods

    query = PaginationQuery(
        page=1,
        order_by="id",
        per_page=10,
    )

    seen = []

    for _ in range(10):
        results = foods_repo.page_all(query)

        assert len(results.items) == 10

        for result in results.items:
            assert result.id not in seen

        seen += [result.id for result in results.items]

        query.page += 1

    results = foods_repo.page_all(query)

    for result in results.items:
        assert result.id not in seen


def test_pagination_response_and_metadata(unique_user: TestUser):
    database = unique_user.repos
    group = database.groups.get_one(unique_user.group_id)
    assert group

    seeder = SeederService(AllRepositories(database.session, group_id=group.id))
    seeder.seed_foods("en-US")

    foods_repo = database.ingredient_foods

    # this should get all results
    query = PaginationQuery(
        page=1,
        per_page=-1,
    )

    all_results = foods_repo.page_all(query)
    assert all_results.total == len(all_results.items)

    # this should get the last page of results
    query = PaginationQuery(
        page=-1,
        per_page=1,
    )

    last_page_of_results = foods_repo.page_all(query)
    assert last_page_of_results.page == last_page_of_results.total_pages
    assert last_page_of_results.items[-1] == all_results.items[-1]


def test_pagination_total_calculation(unique_user: TestUser):
    db = unique_user.repos
    unique_category_1, unused_category = (
        db.categories.create(CategorySave(group_id=unique_user.group_id, name=random_string(10))) for _ in range(2)
    )
    recipe_1, recipe_2 = (
        db.recipes.create(RecipeDraft(user_id=unique_user.user_id, group_id=unique_user.group_id, name=random_string()))
        for _ in range(2)
    )
    recipe_1.recipe_category = [unique_category_1]

    db.recipes.update(recipe_1.slug, recipe_1)
    db.recipes.update(recipe_2.slug, recipe_2)

    query = PaginationQuery(page=1, per_page=64, query_filter=f"recipeCategory.name NOT IN [{unique_category_1.name}]")
    result = db.recipes.page_all(query)
    assert result.total == 1

    query = PaginationQuery(page=1, per_page=64, query_filter=f"recipeCategory.name NOT IN [{unused_category.name}]")
    result = db.recipes.page_all(query)
    assert result.total == 2


def test_pagination_guides(unique_user: TestUser):
    database = unique_user.repos
    group = database.groups.get_one(unique_user.group_id)
    assert group

    seeder = SeederService(AllRepositories(database.session, group_id=group.id))
    seeder.seed_foods("en-US")

    foods_repo = database.ingredient_foods
    foods_route = (
        "/foods"  # this doesn't actually have to be accurate, it's just a placeholder to test for query params
    )

    query = PaginationQuery(page=1, per_page=1)

    first_page_of_results = foods_repo.page_all(query)
    first_page_of_results.set_pagination_guides(foods_route, query.model_dump())
    assert first_page_of_results.next is not None
    assert first_page_of_results.previous is None

    query = PaginationQuery(page=-1, per_page=1)

    last_page_of_results = foods_repo.page_all(query)
    last_page_of_results.set_pagination_guides(foods_route, query.model_dump())
    assert last_page_of_results.next is None
    assert last_page_of_results.previous is not None

    random_page = randint(2, first_page_of_results.total_pages - 1)
    query = PaginationQuery(page=random_page, per_page=1, filter_string="createdAt>2021-02-22")

    random_page_of_results = foods_repo.page_all(query)
    random_page_of_results.set_pagination_guides(foods_route, query.model_dump())

    next_params: dict = dict(parse_qsl(urlsplit(random_page_of_results.next).query))  # type: ignore
    assert int(next_params["page"]) == random_page + 1

    prev_params: dict = dict(parse_qsl(urlsplit(random_page_of_results.previous).query))  # type: ignore
    assert int(prev_params["page"]) == random_page - 1

    source_params = camelize(query.model_dump())
    for source_param in source_params:
        assert source_param in next_params
        assert source_param in prev_params


@pytest.fixture(scope="function")
def query_units(unique_user: TestUser):
    database = unique_user.repos
    units_repo = database.ingredient_units

    created = [
        units_repo.create(IngredientUnitSave(name="test unit 1", group_id=unique_user.group_id, use_abbreviation=True)),
        units_repo.create(
            IngredientUnitSave(name="test unit 2", group_id=unique_user.group_id, use_abbreviation=False)
        ),
        units_repo.create(
            IngredientUnitSave(name="test unit 3", group_id=unique_user.group_id, use_abbreviation=False)
        ),
    ]

    # the datetime filter tests query the whole group, so these rows need a known order and
    # must stay newer than every other unit in it
    now = datetime.now(UTC).replace(tzinfo=None)
    for position, unit in enumerate(created):
        units_repo.session.execute(
            sa.update(IngredientUnitModel)
            .where(IngredientUnitModel.id == unit.id)
            .values(created_at=now - timedelta(milliseconds=250 * (len(created) - 1 - position)))
        )
    units_repo.session.commit()

    unit_1, unit_2, unit_3 = (units_repo.get_one(unit.id) for unit in created)
    assert unit_1 and unit_2 and unit_3

    unit_ids = [unit.id for unit in [unit_1, unit_2, unit_3]]

    yield units_repo, unit_1, unit_2, unit_3

    for unit_id in unit_ids:
        units_repo.delete(unit_id)


def test_pagination_filter_basic(
    query_units: tuple[RepositoryUnit, IngredientUnitOut, IngredientUnitOut, IngredientUnitOut],
):
    units_repo = query_units[0]
    unit_2 = query_units[2]

    query = PaginationQuery(page=1, per_page=-1, query_filter='name="test unit 2"')
    unit_results = units_repo.page_all(query).items
    assert len(unit_results) == 1
    assert unit_results[0].id == unit_2.id


def test_pagination_filter_string_case_insensitive(
    query_units: tuple[RepositoryUnit, IngredientUnitOut, IngredientUnitOut, IngredientUnitOut],
):
    units_repo, *units = query_units
    target_unit = random.choice(units)

    query = PaginationQuery(page=1, per_page=-1, query_filter=f'name="{target_unit.name.upper()}"')
    unit_results = units_repo.page_all(query).items
    assert len(unit_results) == 1
    assert unit_results[0].id == target_unit.id

    upper_unit = units_repo.create(
        IngredientUnitSave(name="mIxEd-CaSe uNiT", group_id=units_repo.group_id, use_abbreviation=True)
    )
    try:
        query = PaginationQuery(page=1, per_page=-1, query_filter=f'name="{upper_unit.name.lower()}"')
        unit_results = units_repo.page_all(query).items
        assert len(unit_results) == 1
        assert unit_results[0].id == upper_unit.id
    finally:
        units_repo.delete(upper_unit.id)


def test_pagination_filter_null(unique_user_fn_scoped: TestUser):
    database = unique_user_fn_scoped.repos
    recipe_not_made_1 = database.recipes.create(
        RecipeDraft(
            user_id=unique_user_fn_scoped.user_id,
            group_id=unique_user_fn_scoped.group_id,
            name=random_string(),
        )
    )
    recipe_not_made_2 = database.recipes.create(
        RecipeDraft(
            user_id=unique_user_fn_scoped.user_id,
            group_id=unique_user_fn_scoped.group_id,
            name=random_string(),
        )
    )

    # give one recipe a non-null URL
    recipe_with_url = database.recipes.create(
        RecipeDraft(
            user_id=unique_user_fn_scoped.user_id,
            group_id=unique_user_fn_scoped.group_id,
            name=random_string(),
            org_url="https://example.com",
        )
    )

    recipe_repo = database.recipes

    query = PaginationQuery(page=1, per_page=-1, query_filter="orgURL IS NONE")
    recipe_results = recipe_repo.page_all(query).items
    assert len(recipe_results) == 2
    result_ids = {result.id for result in recipe_results}
    assert recipe_not_made_1.id in result_ids
    assert recipe_not_made_2.id in result_ids
    assert recipe_with_url.id not in result_ids

    query = PaginationQuery(page=1, per_page=-1, query_filter="orgURL IS NULL")
    recipe_results = recipe_repo.page_all(query).items
    assert len(recipe_results) == 2
    result_ids = {result.id for result in recipe_results}
    assert recipe_not_made_1.id in result_ids
    assert recipe_not_made_2.id in result_ids
    assert recipe_with_url.id not in result_ids

    query = PaginationQuery(page=1, per_page=-1, query_filter="orgURL IS NOT NONE")
    recipe_results = recipe_repo.page_all(query).items
    assert len(recipe_results) == 1
    result_ids = {result.id for result in recipe_results}
    assert recipe_not_made_1.id not in result_ids
    assert recipe_not_made_2.id not in result_ids
    assert recipe_with_url.id in result_ids

    query = PaginationQuery(page=1, per_page=-1, query_filter="orgURL IS NOT NULL")
    recipe_results = recipe_repo.page_all(query).items
    assert len(recipe_results) == 1
    result_ids = {result.id for result in recipe_results}
    assert recipe_not_made_1.id not in result_ids
    assert recipe_not_made_2.id not in result_ids
    assert recipe_with_url.id in result_ids


def test_pagination_filter_in(
    query_units: tuple[RepositoryUnit, IngredientUnitOut, IngredientUnitOut, IngredientUnitOut],
):
    units_repo, unit_1, unit_2, unit_3 = query_units

    query = PaginationQuery(page=1, per_page=-1, query_filter=f"name IN [{unit_1.name}, {unit_2.name}]")
    unit_results = units_repo.page_all(query).items

    result_ids = {unit.id for unit in unit_results}
    assert unit_1.id in result_ids
    assert unit_2.id in result_ids
    assert unit_3.id not in result_ids

    query = PaginationQuery(page=1, per_page=-1, query_filter=f'name IN ["{unit_3.name}"]')
    unit_results = units_repo.page_all(query).items

    result_ids = {unit.id for unit in unit_results}
    assert unit_1.id not in result_ids
    assert unit_2.id not in result_ids
    assert unit_3.id in result_ids


def test_pagination_filter_not_in(
    query_units: tuple[RepositoryUnit, IngredientUnitOut, IngredientUnitOut, IngredientUnitOut],
):
    units_repo, unit_1, unit_2, unit_3 = query_units

    query = PaginationQuery(page=1, per_page=-1, query_filter=f"name NOT IN [{unit_1.name}, {unit_2.name}]")
    unit_results = units_repo.page_all(query).items

    result_ids = {unit.id for unit in unit_results}
    assert unit_1.id not in result_ids
    assert unit_2.id not in result_ids
    assert unit_3.id in result_ids


def test_pagination_filter_in_m2m(unique_user: TestUser):
    db = unique_user.repos
    unique_category_1, unique_category_2, shared_category = (
        db.categories.create(CategorySave(group_id=unique_user.group_id, name=random_string(10))) for _ in range(3)
    )
    recipe_1, recipe_2 = (
        db.recipes.create(RecipeDraft(user_id=unique_user.user_id, group_id=unique_user.group_id, name=random_string()))
        for _ in range(2)
    )

    recipe_1.recipe_category = [unique_category_1, shared_category]
    recipe_2.recipe_category = [unique_category_2, shared_category]
    db.recipes.update(recipe_1.slug, recipe_1)
    db.recipes.update(recipe_2.slug, recipe_2)

    query = PaginationQuery(page=1, per_page=-1, query_filter=f"recipeCategory.name IN [{shared_category.name}]")
    recipe_results = db.recipes.page_all(query).items
    assert len(recipe_results) == 2
    assert {recipe.id for recipe in recipe_results} == {recipe_1.id, recipe_2.id}


def test_pagination_filter_not_in_m2m(unique_user: TestUser):
    db = unique_user.repos
    unique_category_1, unique_category_2, shared_category = (
        db.categories.create(CategorySave(group_id=unique_user.group_id, name=random_string(10))) for _ in range(3)
    )
    recipe_1, recipe_2 = (
        db.recipes.create(RecipeDraft(user_id=unique_user.user_id, group_id=unique_user.group_id, name=random_string()))
        for _ in range(2)
    )

    recipe_1.recipe_category = [unique_category_1, shared_category]
    recipe_2.recipe_category = [unique_category_2, shared_category]
    db.recipes.update(recipe_1.slug, recipe_1)
    db.recipes.update(recipe_2.slug, recipe_2)

    query = PaginationQuery(page=1, per_page=-1, query_filter=f"recipeCategory.name NOT IN [{unique_category_1.name}]")

    recipe_results = db.recipes.page_all(query).items
    recipe_results_ids = {recipe.id for recipe in recipe_results}
    assert recipe_1.id not in recipe_results_ids
    assert recipe_2.id in recipe_results_ids


def test_pagination_filter_not_in_includes_null(unique_user: TestUser):
    db = unique_user.repos
    unique_category_1, unique_category_2, shared_category = (
        db.categories.create(CategorySave(group_id=unique_user.group_id, name=random_string(10))) for _ in range(3)
    )
    recipe_1, recipe_2, recipe_3 = (
        db.recipes.create(RecipeDraft(user_id=unique_user.user_id, group_id=unique_user.group_id, name=random_string()))
        for _ in range(3)
    )

    recipe_1.recipe_category = [unique_category_1, shared_category]
    recipe_2.recipe_category = [unique_category_2, shared_category]
    db.recipes.update(recipe_1.slug, recipe_1)
    db.recipes.update(recipe_2.slug, recipe_2)

    query = PaginationQuery(page=1, per_page=-1, query_filter=f"recipeCategory.name NOT IN [{unique_category_1.name}]")
    recipe_results = db.recipes.page_all(query).items
    recipe_results_ids = {recipe.id for recipe in recipe_results}
    assert recipe_1.id not in recipe_results_ids
    assert recipe_2.id in recipe_results_ids

    # this recipe has no categories, and therefore should be included in the results
    assert recipe_3.id in recipe_results_ids


def test_pagination_filter_in_advanced(unique_user: TestUser):
    database = unique_user.repos
    slug1, slug2 = (random_string(10) for _ in range(2))

    tags = [
        TagSave(group_id=unique_user.group_id, name=slug1, slug=slug1),
        TagSave(group_id=unique_user.group_id, name=slug2, slug=slug2),
    ]

    tag_1, tag_2 = (database.tags.create(tag) for tag in tags)

    # Bootstrap the database with recipes
    slug = random_string()
    recipe_0 = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=slug,
            slug=slug,
            tags=[],
        )
    )

    slug = random_string()
    recipe_1 = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=slug,
            slug=slug,
            tags=[tag_1],
        )
    )

    slug = random_string()
    recipe_2 = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=slug,
            slug=slug,
            tags=[tag_2],
        )
    )

    slug = random_string()
    recipe_1_2 = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=slug,
            slug=slug,
            tags=[tag_1, tag_2],
        )
    )

    query = PaginationQuery(page=1, per_page=-1, query_filter=f"tags.name IN [{tag_1.name}]")
    recipe_results = database.recipes.page_all(query).items
    assert len(recipe_results) == 2
    recipe_ids = {recipe.id for recipe in recipe_results}
    assert recipe_0.id not in recipe_ids
    assert recipe_1.id in recipe_ids
    assert recipe_2.id not in recipe_ids
    assert recipe_1_2.id in recipe_ids

    query = PaginationQuery(page=1, per_page=-1, query_filter=f"tags.name IN [{tag_1.name}, {tag_2.name}]")
    recipe_results = database.recipes.page_all(query).items
    assert len(recipe_results) == 3
    recipe_ids = {recipe.id for recipe in recipe_results}
    assert recipe_0.id not in recipe_ids
    assert recipe_1.id in recipe_ids
    assert recipe_2.id in recipe_ids
    assert recipe_1_2.id in recipe_ids

    query = PaginationQuery(
        page=1,
        per_page=-1,
        query_filter=f"tags.name CONTAINS ALL [{tag_1.name}, {tag_2.name}]",
    )
    recipe_results = database.recipes.page_all(query).items
    assert len(recipe_results) == 1
    recipe_ids = {recipe.id for recipe in recipe_results}
    assert recipe_0.id not in recipe_ids
    assert recipe_1.id not in recipe_ids
    assert recipe_2.id not in recipe_ids
    assert recipe_1_2.id in recipe_ids

    query = PaginationQuery(
        page=1,
        per_page=-1,
        query_filter=f"tags.name CONTAINS ALL [{tag_1.name}]",
    )
    recipe_results = database.recipes.page_all(query).items
    assert len(recipe_results) == 2
    recipe_ids = {recipe.id for recipe in recipe_results}
    assert recipe_0.id not in recipe_ids
    assert recipe_1.id in recipe_ids
    assert recipe_2.id not in recipe_ids
    assert recipe_1_2.id in recipe_ids


def test_pagination_filter_like(
    query_units: tuple[RepositoryUnit, IngredientUnitOut, IngredientUnitOut, IngredientUnitOut],
):
    units_repo, unit_1, unit_2, unit_3 = query_units

    query = PaginationQuery(page=1, per_page=-1, query_filter=r'name LIKE "test u_it%"')
    unit_results = units_repo.page_all(query).items

    assert len(unit_results) == 3
    result_ids = {unit.id for unit in unit_results}
    assert unit_1.id in result_ids
    assert unit_2.id in result_ids
    assert unit_3.id in result_ids

    query = PaginationQuery(page=1, per_page=-1, query_filter=r'name LIKE "%unit 1"')
    unit_results = units_repo.page_all(query).items

    assert len(unit_results) == 1
    result_ids = {unit.id for unit in unit_results}
    assert unit_1.id in result_ids
    assert unit_2.id not in result_ids
    assert unit_3.id not in result_ids

    query = PaginationQuery(page=1, per_page=-1, query_filter=r'name NOT LIKE %t_1"')
    unit_results = units_repo.page_all(query).items

    assert len(unit_results) == 2
    result_ids = {unit.id for unit in unit_results}
    assert unit_1.id not in result_ids
    assert unit_2.id in result_ids
    assert unit_3.id in result_ids


def test_pagination_filter_like_case_insensitive(
    query_units: tuple[RepositoryUnit, IngredientUnitOut, IngredientUnitOut, IngredientUnitOut],
):
    units_repo, unit_1, *_ = query_units

    query = PaginationQuery(page=1, per_page=-1, query_filter=r'name LIKE "%EST UNIT 1%"')
    unit_results = units_repo.page_all(query).items

    assert len(unit_results) == 1
    assert unit_results[0].id == unit_1.id


def test_pagination_filter_keyword_namespace_conflict(unique_user: TestUser):
    database = unique_user.repos
    recipe_rating_1 = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=random_string(),
            rating=1,
        )
    )
    recipe_rating_2 = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=random_string(),
            rating=2,
        )
    )

    recipe_rating_3 = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=random_string(),
            rating=3,
        )
    )

    recipe_repo = database.recipes

    # "rating" contains the word "in", but we should not parse this as the keyword "IN"
    query = PaginationQuery(page=1, per_page=-1, query_filter="rating > 2")
    recipe_results = recipe_repo.page_all(query).items

    assert len(recipe_results) == 1
    result_ids = {recipe.id for recipe in recipe_results}
    assert recipe_rating_1.id not in result_ids
    assert recipe_rating_2.id not in result_ids
    assert recipe_rating_3.id in result_ids

    query = PaginationQuery(page=1, per_page=-1, query_filter="rating in [1, 3]")
    recipe_results = recipe_repo.page_all(query).items

    assert len(recipe_results) == 2
    result_ids = {recipe.id for recipe in recipe_results}
    assert recipe_rating_1.id in result_ids
    assert recipe_rating_2.id not in result_ids
    assert recipe_rating_3.id in result_ids


def test_pagination_filter_logical_namespace_conflict(unique_user: TestUser):
    database = unique_user.repos
    categories = [
        CategorySave(group_id=unique_user.group_id, name=random_string(10)),
        CategorySave(group_id=unique_user.group_id, name=random_string(10)),
    ]
    category_1, category_2 = (database.categories.create(category) for category in categories)

    # Bootstrap the database with recipes
    slug = random_string()
    recipe_category_0 = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=slug,
            slug=slug,
        )
    )

    slug = random_string()
    recipe_category_1 = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=slug,
            slug=slug,
            recipe_category=[category_1],
        )
    )

    slug = random_string()
    recipe_category_2 = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=slug,
            slug=slug,
            recipe_category=[category_2],
        )
    )

    # "recipeCategory" has the substring "or" in it, which shouldn't break queries
    query = PaginationQuery(page=1, per_page=-1, query_filter=f'recipeCategory.id = "{category_1.id}"')
    recipe_results = database.recipes.page_all(query).items
    assert len(recipe_results) == 1
    recipe_ids = {recipe.id for recipe in recipe_results}
    assert recipe_category_0.id not in recipe_ids
    assert recipe_category_1.id in recipe_ids
    assert recipe_category_2.id not in recipe_ids


def test_pagination_filter_datetimes(
    query_units: tuple[RepositoryUnit, IngredientUnitOut, IngredientUnitOut, IngredientUnitOut],
):
    # units are created in order with increasing createdAt values
    units_repo, unit_1, unit_2, unit_3 = query_units

    ## GT
    past_dt: datetime = unit_1.created_at - timedelta(seconds=1)  # type: ignore
    dt = past_dt.isoformat()
    query = PaginationQuery(page=1, per_page=-1, query_filter=f'createdAt>"{dt}"')
    unit_results = units_repo.page_all(query).items
    unit_ids = {unit.id for unit in unit_results}
    assert len(unit_ids) == 3
    assert unit_1.id in unit_ids
    assert unit_2.id in unit_ids
    assert unit_3.id in unit_ids

    dt = unit_1.created_at.isoformat()  # type: ignore
    query = PaginationQuery(page=1, per_page=-1, query_filter=f'createdAt>"{dt}"')
    unit_results = units_repo.page_all(query).items
    unit_ids = {unit.id for unit in unit_results}
    assert len(unit_ids) == 2
    assert unit_1.id not in unit_ids
    assert unit_2.id in unit_ids
    assert unit_3.id in unit_ids

    dt = unit_2.created_at.isoformat()  # type: ignore
    query = PaginationQuery(page=1, per_page=-1, query_filter=f'createdAt>"{dt}"')
    unit_results = units_repo.page_all(query).items
    unit_ids = {unit.id for unit in unit_results}
    assert len(unit_ids) == 1
    assert unit_1.id not in unit_ids
    assert unit_2.id not in unit_ids
    assert unit_3.id in unit_ids

    dt = unit_3.created_at.isoformat()  # type: ignore
    query = PaginationQuery(page=1, per_page=-1, query_filter=f'createdAt>"{dt}"')
    unit_results = units_repo.page_all(query).items
    unit_ids = {unit.id for unit in unit_results}
    assert len(unit_ids) == 0

    future_dt: datetime = unit_3.created_at + timedelta(seconds=1)  # type: ignore
    dt = future_dt.isoformat()
    query = PaginationQuery(page=1, per_page=-1, query_filter=f'createdAt>"{dt}"')
    unit_results = units_repo.page_all(query).items
    unit_ids = {unit.id for unit in unit_results}
    assert len(unit_ids) == 0

    ## GTE
    past_dt = unit_1.created_at - timedelta(seconds=1)  # type: ignore
    dt = past_dt.isoformat()
    query = PaginationQuery(page=1, per_page=-1, query_filter=f'createdAt>="{dt}"')
    unit_results = units_repo.page_all(query).items
    unit_ids = {unit.id for unit in unit_results}
    assert len(unit_ids) == 3
    assert unit_1.id in unit_ids
    assert unit_2.id in unit_ids
    assert unit_3.id in unit_ids

    dt = unit_1.created_at.isoformat()  # type: ignore
    query = PaginationQuery(page=1, per_page=-1, query_filter=f'createdAt>="{dt}"')
    unit_results = units_repo.page_all(query).items
    unit_ids = {unit.id for unit in unit_results}
    assert len(unit_ids) == 3
    assert unit_1.id in unit_ids
    assert unit_2.id in unit_ids
    assert unit_3.id in unit_ids

    dt = unit_2.created_at.isoformat()  # type: ignore
    query = PaginationQuery(page=1, per_page=-1, query_filter=f'createdAt>="{dt}"')
    unit_results = units_repo.page_all(query).items
    unit_ids = {unit.id for unit in unit_results}
    assert len(unit_ids) == 2
    assert unit_1.id not in unit_ids
    assert unit_2.id in unit_ids
    assert unit_3.id in unit_ids

    dt = unit_3.created_at.isoformat()  # type: ignore
    query = PaginationQuery(page=1, per_page=-1, query_filter=f'createdAt>="{dt}"')
    unit_results = units_repo.page_all(query).items
    unit_ids = {unit.id for unit in unit_results}
    assert len(unit_ids) == 1
    assert unit_1.id not in unit_ids
    assert unit_2.id not in unit_ids
    assert unit_3.id in unit_ids

    future_dt = unit_3.created_at + timedelta(seconds=1)  # type: ignore
    dt = future_dt.isoformat()
    query = PaginationQuery(page=1, per_page=-1, query_filter=f'createdAt>="{dt}"')
    unit_results = units_repo.page_all(query).items
    unit_ids = {unit.id for unit in unit_results}
    assert len(unit_ids) == 0


@pytest.mark.parametrize(
    "order_direction",
    [OrderDirection.asc, OrderDirection.desc],
    ids=["ascending", "descending"],
)
def test_pagination_order_by_multiple(unique_user: TestUser, order_direction: OrderDirection):
    database = unique_user.repos
    current_time = datetime.now(UTC)

    alphabet = ["a", "b", "c", "d", "e"]
    abbreviations = alphabet.copy()
    descriptions = alphabet.copy()

    random.shuffle(abbreviations)
    random.shuffle(descriptions)
    while abbreviations == descriptions:
        random.shuffle(descriptions)

    units_to_create: list[IngredientUnitSave] = []
    for abbreviation in abbreviations:
        for description in descriptions:
            units_to_create.append(
                IngredientUnitSave(
                    group_id=unique_user.group_id,
                    name=random_string(),
                    abbreviation=abbreviation,
                    description=description,
                )
            )

    sorted_units = database.ingredient_units.create_many(units_to_create)
    sorted_units.sort(
        key=lambda x: (x.abbreviation, x.description),
        reverse=order_direction is OrderDirection.desc,
    )

    query = database.ingredient_units.page_all(
        PaginationQuery(
            page=1,
            per_page=-1,
            order_by="abbreviation, description",
            order_direction=order_direction,
            query_filter=f'created_at >= "{current_time.isoformat()}"',
        )
    )

    assert query.items == sorted_units


@pytest.mark.parametrize(
    "order_by_str, order_direction",
    [
        ("abbreviation:asc, description:desc", OrderDirection.asc),
        ("abbreviation:asc, description:desc", OrderDirection.desc),
        ("abbreviation, description:desc", OrderDirection.asc),
        ("abbreviation:asc, description", OrderDirection.desc),
    ],
    ids=[
        "order_by_asc_explicit_order_bys",
        "order_by_desc_explicit_order_bys",
        "order_by_asc_inferred_order_by",
        "order_by_desc_inferred_order_by",
    ],
)
def test_pagination_order_by_multiple_directions(
    unique_user: TestUser, order_by_str: str, order_direction: OrderDirection
):
    database = unique_user.repos
    current_time = datetime.now(UTC)

    alphabet = ["a", "b", "c", "d", "e"]
    abbreviations = alphabet.copy()
    descriptions = alphabet.copy()

    random.shuffle(abbreviations)
    random.shuffle(descriptions)
    while abbreviations == descriptions:
        random.shuffle(descriptions)

    units_to_create: list[IngredientUnitSave] = []
    for abbreviation in abbreviations:
        for description in descriptions:
            units_to_create.append(
                IngredientUnitSave(
                    group_id=unique_user.group_id,
                    name=random_string(),
                    abbreviation=abbreviation,
                    description=description,
                )
            )

    sorted_units = database.ingredient_units.create_many(units_to_create)

    # sort by abbreviation ascending, description descending
    sorted_units.sort(key=lambda x: (x.abbreviation, Reversor(x.description)))

    query = database.ingredient_units.page_all(
        PaginationQuery(
            page=1,
            per_page=-1,
            order_by=order_by_str,
            order_direction=order_direction,
            query_filter=f'created_at >= "{current_time.isoformat()}"',
        )
    )

    assert query.items == sorted_units


@pytest.mark.parametrize(
    "order_direction",
    [OrderDirection.asc, OrderDirection.desc],
    ids=["order_ascending", "order_descending"],
)
def test_pagination_order_by_nested_model(unique_user: TestUser, order_direction: OrderDirection):
    database = unique_user.repos
    current_time = datetime.now(UTC)

    alphabet = ["a", "b", "c", "d", "e"]
    labels = database.group_multi_purpose_labels.create_many(
        [
            MultiPurposeLabelSave(group_id=unique_user.group_id, name=letter + f"_{random_string()}")
            for letter in alphabet
        ]
    )
    random.shuffle(labels)

    sorted_foods = database.ingredient_foods.create_many(
        [IngredientFoodSave(group_id=unique_user.group_id, name=random_string(), label_id=label.id) for label in labels]
    )

    sorted_foods.sort(key=lambda x: x.label.name, reverse=order_direction is OrderDirection.desc)  # type: ignore
    query = database.ingredient_foods.page_all(
        PaginationQuery(
            page=1,
            per_page=-1,
            order_by="label.name",
            order_direction=order_direction,
            query_filter=f'created_at >= "{current_time.isoformat()}"',
        )
    )

    assert query.items == sorted_foods


def test_pagination_order_by_doesnt_filter(unique_user: TestUser):
    database = unique_user.repos
    current_time = datetime.now(UTC)

    label = database.group_multi_purpose_labels.create(
        MultiPurposeLabelSave(name=random_string(), group_id=unique_user.group_id)
    )
    food_with_label = database.ingredient_foods.create(
        IngredientFoodSave(name=random_string(), label_id=label.id, group_id=unique_user.group_id)
    )
    food_without_label = database.ingredient_foods.create(
        IngredientFoodSave(name=random_string(), group_id=unique_user.group_id)
    )

    query = database.ingredient_foods.page_all(
        PaginationQuery(
            per_page=-1,
            query_filter=f"created_at>{current_time.isoformat()}",
            order_by="label.name",
        )
    )
    assert len(query.items) == 2
    found_ids = {item.id for item in query.items}
    assert food_with_label.id in found_ids
    assert food_without_label.id in found_ids


@pytest.mark.parametrize(
    "null_position, order_direction",
    [
        (OrderByNullPosition.first, OrderDirection.asc),
        (OrderByNullPosition.last, OrderDirection.asc),
        (OrderByNullPosition.first, OrderDirection.asc),
        (OrderByNullPosition.last, OrderDirection.asc),
    ],
    ids=[
        "order_by_nulls_first_order_direction_asc",
        "order_by_nulls_last_order_direction_asc",
        "order_by_nulls_first_order_direction_desc",
        "order_by_nulls_last_order_direction_desc",
    ],
)
def test_pagination_order_by_nulls(
    unique_user: TestUser, null_position: OrderByNullPosition, order_direction: OrderDirection
):
    database = unique_user.repos
    current_time = datetime.now(UTC)

    label = database.group_multi_purpose_labels.create(
        MultiPurposeLabelSave(name=random_string(), group_id=unique_user.group_id)
    )
    food_with_label = database.ingredient_foods.create(
        IngredientFoodSave(name=random_string(), label_id=label.id, group_id=unique_user.group_id)
    )
    food_without_label = database.ingredient_foods.create(
        IngredientFoodSave(name=random_string(), group_id=unique_user.group_id)
    )

    query = database.ingredient_foods.page_all(
        PaginationQuery(
            per_page=-1,
            query_filter=f"created_at >= {current_time.isoformat()}",
            order_by="label.name",
            order_by_null_position=null_position,
            order_direction=order_direction,
        )
    )
    assert len(query.items) == 2

    if null_position is OrderByNullPosition.first:
        assert query.items[0] == food_without_label
        assert query.items[1] == food_with_label
    else:
        assert query.items[0] == food_with_label
        assert query.items[1] == food_without_label


@pytest.mark.parametrize("order_direction", [OrderDirection.asc, OrderDirection.desc], ids=["asc", "desc"])
def test_pagination_order_recipes_by_total_time_nulls_last(
    api_client: TestClient, unique_user_fn_scoped: TestUser, order_direction: OrderDirection
):
    unique_user = unique_user_fn_scoped
    times = [3600, None, 600, 5400, None, 1800]
    recipes = [
        unique_user.repos.recipes.create(
            RecipeDraft(
                user_id=unique_user.user_id,
                group_id=unique_user.group_id,
                name=random_string(),
                total_time_seconds=seconds,
            )
        )
        for seconds in times
    ]

    params: dict[str, str | int] = {
        "page": 1,
        "perPage": -1,
        "orderBy": "total_time_seconds",
        "orderDirection": order_direction.value,
        "orderByNullPosition": OrderByNullPosition.last.value,
    }
    response = api_client.get(api_routes.recipes, params=params, headers=unique_user.token)
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == len(recipes)

    with_time = sorted(
        (r for r in recipes if r.total_time_seconds is not None),
        key=lambda r: r.total_time_seconds or 0,
        reverse=order_direction is OrderDirection.desc,
    )
    expected_ids = [str(r.id) for r in with_time]
    assert [item["id"] for item in items[: len(with_time)]] == expected_ids
    assert [item["totalTimeSeconds"] for item in items[len(with_time) :]] == [None, None]


@pytest.mark.parametrize("use_search", [False, True])
def test_pagination_tied_rows_appear_once(unique_user_fn_scoped: TestUser, use_search: bool):
    repo = unique_user_fn_scoped.repos.ingredient_units
    group_id = unique_user_fn_scoped.group_id
    name = random_string()
    units = repo.create_many(
        [IngredientUnitSave(name=f"{name} {i:03}", group_id=group_id, fraction=True) for i in range(150)]
    )

    # The search gives each unit the same rank, and the other case gives each unit the same sort value
    search = name if use_search else None
    order_by = None if use_search else "fraction"

    paged_ids: list[UUID4] = []
    for page in range(1, 6):
        result = repo.page_all(PaginationQuery(page=page, per_page=32, order_by=order_by), search=search)
        paged_ids.extend(unit.id for unit in result.items)

    assert paged_ids == sorted(unit.id for unit in units)


def test_pagination_shopping_list_items_with_labels(unique_user: TestUser):
    database = unique_user.repos

    # create a shopping list and populate it with some items with labels, and some without labels
    shopping_list = database.group_shopping_lists.create(
        ShoppingListSave(
            name=random_string(),
            group_id=unique_user.group_id,
            user_id=unique_user.user_id,
        )
    )

    labels = database.group_multi_purpose_labels.create_many(
        [MultiPurposeLabelSave(name=random_string(), group_id=unique_user.group_id) for _ in range(8)]
    )
    random.shuffle(labels)

    label_settings = database.shopping_list_multi_purpose_labels.create_many(
        [
            ShoppingListMultiPurposeLabelCreate(shopping_list_id=shopping_list.id, label_id=label.id, position=i)
            for i, label in enumerate(labels)
        ]
    )
    random.shuffle(label_settings)

    with_labels_positions = list(range(0, random_int(20, 25)))
    random.shuffle(with_labels_positions)
    items_with_labels = database.group_shopping_list_item.create_many(
        [
            ShoppingListItemCreate(
                note=random_string(),
                shopping_list_id=shopping_list.id,
                label_id=random.choice(labels).id,
                position=position,
            )
            for position in with_labels_positions
        ]
    )
    # sort by item label position ascending, then item position ascending
    items_with_labels.sort(
        key=lambda x: (
            get_label_position_from_label_id(x.label.id, label_settings),  # type: ignore[union-attr]
            x.position,
        )
    )

    without_labels_positions = list(range(len(with_labels_positions), random_int(5, 10)))
    random.shuffle(without_labels_positions)
    items_without_labels = database.group_shopping_list_item.create_many(
        [
            ShoppingListItemCreate(
                note=random_string(),
                shopping_list_id=shopping_list.id,
                label_id=random.choice(labels).id,
                position=position,
            )
            for position in without_labels_positions
        ]
    )
    items_without_labels.sort(key=lambda x: x.position)

    # verify they're in order
    query = database.group_shopping_list_item.page_all(
        PaginationQuery(
            per_page=-1,
            order_by="label.shopping_lists_label_settings.position, position",
            order_direction=OrderDirection.asc,
            order_by_null_position=OrderByNullPosition.first,
        ),
    )

    assert query.items == items_without_labels + items_with_labels


def test_pagination_filter_dates(api_client: TestClient, unique_user: TestUser):
    today = datetime.now(UTC).date()

    yesterday = today - timedelta(days=1)
    tomorrow = today + timedelta(days=1)
    day_after_tomorrow = today + timedelta(days=2)

    mealplan_today = PlanEntryCreate(date=today, entry_type="breakfast", title=random_string(), text=random_string())
    mealplan_tomorrow = PlanEntryCreate(
        date=tomorrow,
        entry_type="breakfast",
        title=random_string(),
        text=random_string(),
    )

    for mealplan_to_create in [mealplan_today, mealplan_tomorrow]:
        data = mealplan_to_create.model_dump()
        data["date"] = data["date"].strftime("%Y-%m-%d")
        response = api_client.post(api_routes.households_mealplans, json=data, headers=unique_user.token)
        assert response.status_code == 201

    ## Yesterday
    params = {
        "page": 1,
        "perPage": -1,
        "queryFilter": f"date >= {yesterday.strftime('%Y-%m-%d')}",
    }
    response = api_client.get(api_routes.households_mealplans, params=params, headers=unique_user.token)
    assert response.status_code == 200
    response_json = response.json()

    assert len(response_json["items"]) == 2
    fetched_mealplan_titles = {mp["title"] for mp in response_json["items"]}
    assert mealplan_today.title in fetched_mealplan_titles
    assert mealplan_tomorrow.title in fetched_mealplan_titles

    params = {
        "page": 1,
        "perPage": -1,
        "queryFilter": f"date > {yesterday.strftime('%Y-%m-%d')}",
    }
    response = api_client.get(api_routes.households_mealplans, params=params, headers=unique_user.token)
    assert response.status_code == 200
    response_json = response.json()

    assert len(response_json["items"]) == 2
    fetched_mealplan_titles = {mp["title"] for mp in response_json["items"]}
    assert mealplan_today.title in fetched_mealplan_titles
    assert mealplan_tomorrow.title in fetched_mealplan_titles

    ## Today
    params = {
        "page": 1,
        "perPage": -1,
        "queryFilter": f"date >= {today.strftime('%Y-%m-%d')}",
    }
    response = api_client.get(api_routes.households_mealplans, params=params, headers=unique_user.token)
    assert response.status_code == 200
    response_json = response.json()

    assert len(response_json["items"]) == 2
    fetched_mealplan_titles = {mp["title"] for mp in response_json["items"]}
    assert mealplan_today.title in fetched_mealplan_titles
    assert mealplan_tomorrow.title in fetched_mealplan_titles

    params = {
        "page": 1,
        "perPage": -1,
        "queryFilter": f"date > {today.strftime('%Y-%m-%d')}",
    }
    response = api_client.get(api_routes.households_mealplans, params=params, headers=unique_user.token)
    assert response.status_code == 200
    response_json = response.json()

    assert len(response_json["items"]) == 1
    fetched_mealplan_titles = {mp["title"] for mp in response_json["items"]}
    assert mealplan_today.title not in fetched_mealplan_titles
    assert mealplan_tomorrow.title in fetched_mealplan_titles

    ## Tomorrow
    params = {
        "page": 1,
        "perPage": -1,
        "queryFilter": f"date >= {tomorrow.strftime('%Y-%m-%d')}",
    }
    response = api_client.get(api_routes.households_mealplans, params=params, headers=unique_user.token)
    assert response.status_code == 200
    response_json = response.json()

    assert len(response_json["items"]) == 1
    fetched_mealplan_titles = {mp["title"] for mp in response_json["items"]}
    assert mealplan_today.title not in fetched_mealplan_titles
    assert mealplan_tomorrow.title in fetched_mealplan_titles

    params = {
        "page": 1,
        "perPage": -1,
        "queryFilter": f"date > {tomorrow.strftime('%Y-%m-%d')}",
    }
    response = api_client.get(api_routes.households_mealplans, params=params, headers=unique_user.token)
    assert response.status_code == 200
    response_json = response.json()

    assert len(response_json["items"]) == 0

    ## Day After Tomorrow
    params = {
        "page": 1,
        "perPage": -1,
        "queryFilter": f"date >= {day_after_tomorrow.strftime('%Y-%m-%d')}",
    }
    response = api_client.get(api_routes.households_mealplans, params=params, headers=unique_user.token)
    assert response.status_code == 200
    response_json = response.json()
    assert len(response_json["items"]) == 0

    params = {
        "page": 1,
        "perPage": -1,
        "queryFilter": f"date > {day_after_tomorrow.strftime('%Y-%m-%d')}",
    }
    response = api_client.get(api_routes.households_mealplans, params=params, headers=unique_user.token)
    assert response.status_code == 200
    response_json = response.json()
    assert len(response_json["items"]) == 0


def test_pagination_filter_booleans(
    query_units: tuple[RepositoryUnit, IngredientUnitOut, IngredientUnitOut, IngredientUnitOut],
):
    units_repo = query_units[0]
    unit_1 = query_units[1]

    query = PaginationQuery(
        page=1,
        per_page=-1,
        query_filter=f"useAbbreviation=true AND id IN [{', '.join([str(unit.id) for unit in query_units[1:]])}]",
    )
    unit_results = units_repo.page_all(query).items
    assert len(unit_results) == 1
    assert unit_results[0].id == unit_1.id


def test_pagination_filter_advanced(
    query_units: tuple[RepositoryUnit, IngredientUnitOut, IngredientUnitOut, IngredientUnitOut],
):
    units_repo, unit_1, unit_2, unit_3 = query_units

    dt = str(unit_3.created_at.isoformat())  # type: ignore
    qf = f'name="test unit 1" OR (useAbbreviation=f AND (name="{unit_2.name}" OR createdAt > "{dt}"))'
    query = PaginationQuery(page=1, per_page=-1, query_filter=qf)
    unit_results = units_repo.page_all(query).items

    result_ids = {unit.id for unit in unit_results}
    assert unit_1.id in result_ids
    assert unit_2.id in result_ids
    assert unit_3.id not in result_ids

    qf = f'(name LIKE %_1 OR name IN ["{unit_2.name}"]) AND createdAt IS NOT NONE'
    query = PaginationQuery(page=1, per_page=-1, query_filter=qf)
    unit_results = units_repo.page_all(query).items

    result_ids = {unit.id for unit in unit_results}
    assert unit_1.id in result_ids
    assert unit_2.id in result_ids
    assert unit_3.id not in result_ids


def test_pagination_filter_advanced_frontend_sort(unique_user: TestUser):
    database = unique_user.repos
    categories = [
        CategorySave(group_id=unique_user.group_id, name=random_string(10)),
        CategorySave(group_id=unique_user.group_id, name=random_string(10)),
    ]
    category_1, category_2 = (database.categories.create(category) for category in categories)

    slug1, slug2 = (random_string(10) for _ in range(2))
    tags = [
        TagSave(group_id=unique_user.group_id, name=slug1, slug=slug1),
        TagSave(group_id=unique_user.group_id, name=slug2, slug=slug2),
    ]
    tag_1, tag_2 = (database.tags.create(tag) for tag in tags)

    tools = [
        ToolSave(group_id=unique_user.group_id, name=random_string(10)),
        ToolSave(group_id=unique_user.group_id, name=random_string(10)),
    ]
    tool_1, tool_2 = (database.tools.create(tool) for tool in tools)

    # Bootstrap the database with recipes
    slug = random_string()
    recipe_ct0_tg0_tl0 = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=slug,
            slug=slug,
        )
    )

    slug = random_string()
    recipe_ct1_tg0_tl0 = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=slug,
            slug=slug,
            recipe_category=[category_1],
        )
    )

    slug = random_string()
    recipe_ct12_tg0_tl0 = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=slug,
            slug=slug,
            recipe_category=[category_1, category_2],
        )
    )

    slug = random_string()
    recipe_ct1_tg1_tl0 = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=slug,
            slug=slug,
            recipe_category=[category_1],
            tags=[tag_1],
        )
    )

    slug = random_string()
    recipe_ct1_tg0_tl1 = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=slug,
            slug=slug,
            recipe_category=[category_1],
            tools=[tool_1],
        )
    )

    slug = random_string()
    recipe_ct0_tg2_tl2 = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=slug,
            slug=slug,
            tags=[tag_2],
            tools=[tool_2],
        )
    )

    slug = random_string()
    recipe_ct12_tg12_tl2 = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=slug,
            slug=slug,
            recipe_category=[category_1, category_2],
            tags=[tag_1, tag_2],
            tools=[tool_2],
        )
    )

    repo = database.recipes

    qf = f'recipeCategory.id IN ["{category_1.id}"] AND tools.id IN ["{tool_1.id}"]'
    query = PaginationQuery(page=1, per_page=-1, query_filter=qf)
    recipe_results = repo.page_all(query).items
    assert len(recipe_results) == 1
    recipe_ids = {recipe.id for recipe in recipe_results}
    assert recipe_ct0_tg0_tl0.id not in recipe_ids
    assert recipe_ct1_tg0_tl0.id not in recipe_ids
    assert recipe_ct12_tg0_tl0.id not in recipe_ids
    assert recipe_ct1_tg1_tl0.id not in recipe_ids
    assert recipe_ct1_tg0_tl1.id in recipe_ids
    assert recipe_ct0_tg2_tl2.id not in recipe_ids
    assert recipe_ct12_tg12_tl2.id not in recipe_ids

    qf = f'recipeCategory.id CONTAINS ALL ["{category_1.id}", "{category_2.id}"] AND tags.id IN ["{tag_1.id}"]'
    query = PaginationQuery(page=1, per_page=-1, query_filter=qf)
    recipe_results = repo.page_all(query).items
    assert len(recipe_results) == 1
    recipe_ids = {recipe.id for recipe in recipe_results}
    assert recipe_ct0_tg0_tl0.id not in recipe_ids
    assert recipe_ct1_tg0_tl0.id not in recipe_ids
    assert recipe_ct12_tg0_tl0.id not in recipe_ids
    assert recipe_ct1_tg1_tl0.id not in recipe_ids
    assert recipe_ct1_tg0_tl1.id not in recipe_ids
    assert recipe_ct0_tg2_tl2.id not in recipe_ids
    assert recipe_ct12_tg12_tl2.id in recipe_ids

    qf = f'tags.id IN ["{tag_1.id}", "{tag_2.id}"] AND tools.id IN ["{tool_2.id}"]'
    query = PaginationQuery(page=1, per_page=-1, query_filter=qf)
    recipe_results = repo.page_all(query).items
    assert len(recipe_results) == 2
    recipe_ids = {recipe.id for recipe in recipe_results}
    assert recipe_ct0_tg0_tl0.id not in recipe_ids
    assert recipe_ct1_tg0_tl0.id not in recipe_ids
    assert recipe_ct12_tg0_tl0.id not in recipe_ids
    assert recipe_ct1_tg1_tl0.id not in recipe_ids
    assert recipe_ct1_tg0_tl1.id not in recipe_ids
    assert recipe_ct0_tg2_tl2.id in recipe_ids
    assert recipe_ct12_tg12_tl2.id in recipe_ids

    qf = (
        f'recipeCategory.id CONTAINS ALL ["{category_1.id}", "{category_2.id}"]'
        f'AND tags.id IN ["{tag_1.id}", "{tag_2.id}"] AND tools.id IN ["{tool_1.id}", "{tool_2.id}"]'
    )
    query = PaginationQuery(page=1, per_page=-1, query_filter=qf)
    recipe_results = repo.page_all(query).items
    assert len(recipe_results) == 1
    recipe_ids = {recipe.id for recipe in recipe_results}
    assert recipe_ct0_tg0_tl0.id not in recipe_ids
    assert recipe_ct1_tg0_tl0.id not in recipe_ids
    assert recipe_ct12_tg0_tl0.id not in recipe_ids
    assert recipe_ct1_tg1_tl0.id not in recipe_ids
    assert recipe_ct1_tg0_tl1.id not in recipe_ids
    assert recipe_ct0_tg2_tl2.id not in recipe_ids
    assert recipe_ct12_tg12_tl2.id in recipe_ids


@pytest.mark.parametrize(
    "qf",
    [
        pytest.param('(name="test name" AND useAbbreviation=f))', id="unbalanced parenthesis"),
        pytest.param(
            'name <> "test name") OR (useAbbreviation=f',
            id="parenthesis closed before they're opened",
        ),
        pytest.param('id="this is not a valid UUID"', id="invalid UUID"),
        pytest.param(
            'createdAt="this is not a valid datetime format"',
            id="invalid datetime format",
        ),
        pytest.param('name IS "test name"', id="IS can only be used with NULL or NONE"),
        pytest.param('name IS NOT "test name"', id="IS NOT can only be used with NULL or NONE"),
        pytest.param('name IN "test name"', id="IN must use a list of values"),
        pytest.param('name NOT IN "test name"', id="NOT IN must use a list of values"),
        pytest.param('name CONTAINS ALL "test name"', id="CONTAINS ALL must use a list of values"),
        pytest.param('createdAt LIKE "2023-02-25"', id="LIKE is only valid for string columns"),
        pytest.param(
            'createdAt NOT LIKE "2023-02-25"',
            id="NOT LIKE is only valid for string columns",
        ),
        pytest.param('badAttribute="test value"', id="invalid attribute"),
        pytest.param('group.badAttribute="test value"', id="bad nested attribute"),
        pytest.param(
            'group.preferences.badAttribute="test value"',
            id="bad double nested attribute",
        ),
    ],
)
def test_malformed_query_filters(api_client: TestClient, unique_user: TestUser, qf: str):
    # verify that improper queries throw 400 errors
    route = "/api/units"

    response = api_client.get(route, params={"queryFilter": qf}, headers=unique_user.token)
    assert response.status_code == 400


def test_pagination_filter_nested(api_client: TestClient, user_tuple: list[TestUser]):
    # create a few recipes for each user
    slugs: defaultdict[int, list[str]] = defaultdict(list)
    for i, user in enumerate(user_tuple):
        for _ in range(random_int(3, 5)):
            slug: str = random_string()
            response = api_client.post(api_routes.recipes, json={"name": slug}, headers=user.token)

            assert response.status_code == 201
            slugs[i].append(slug)

    # query recipes with a nested user filter
    recipe_ids: defaultdict[int, list[str]] = defaultdict(list)
    for i, user in enumerate(user_tuple):
        params = {"page": 1, "perPage": -1, "queryFilter": f'user.id="{user.user_id}"'}
        response = api_client.get(api_routes.recipes, params=params, headers=user.token)

        assert response.status_code == 200
        recipes_data: list[dict] = response.json()["items"]
        assert recipes_data

        for recipe_data in recipes_data:
            slug = recipe_data["slug"]
            assert slug in slugs[i]
            assert slug not in slugs[(i + 1) % len(user_tuple)]

            recipe_ids[i].append(recipe_data["id"])

    # query timeline events with a double nested recipe.user filter
    for i, user in enumerate(user_tuple):
        params = {
            "page": 1,
            "perPage": -1,
            "queryFilter": f'recipe.user.id="{user.user_id}"',
        }
        response = api_client.get(api_routes.recipes_timeline_events, params=params, headers=user.token)

        assert response.status_code == 200
        events_data: list[dict] = response.json()["items"]
        assert events_data

        for event_data in events_data:
            recipe_id = event_data["recipeId"]
            assert recipe_id in recipe_ids[i]
            assert recipe_id not in recipe_ids[(i + 1) % len(user_tuple)]


def test_pagination_filter_by_custom_last_made(api_client: TestClient, unique_user: TestUser, h2_user: TestUser):
    recipe_1, recipe_2 = (
        unique_user.repos.recipes.create(
            RecipeDraft(user_id=unique_user.user_id, group_id=unique_user.group_id, name=random_string())
        )
        for _ in range(2)
    )
    dt_1 = "2023-02-25"
    dt_2 = "2023-03-25"

    r = api_client.patch(
        api_routes.recipes_slug_last_made(recipe_1.slug),
        json={"timestamp": dt_1},
        headers=unique_user.token,
    )
    assert r.status_code == 200
    r = api_client.patch(
        api_routes.recipes_slug_last_made(recipe_2.slug),
        json={"timestamp": dt_2},
        headers=unique_user.token,
    )
    assert r.status_code == 200
    r = api_client.patch(
        api_routes.recipes_slug_last_made(recipe_1.slug),
        json={"timestamp": dt_2},
        headers=h2_user.token,
    )
    assert r.status_code == 200
    r = api_client.patch(
        api_routes.recipes_slug_last_made(recipe_2.slug),
        json={"timestamp": dt_1},
        headers=h2_user.token,
    )
    assert r.status_code == 200

    params = {"page": 1, "perPage": -1, "queryFilter": "lastMade > 2023-03-01"}

    # User 1 should fetch Recipe 2
    response = api_client.get(api_routes.recipes, params=params, headers=unique_user.token)
    assert response.status_code == 200
    recipes_data = response.json()["items"]
    assert len(recipes_data) == 1
    assert recipes_data[0]["id"] == str(recipe_2.id)

    # User 2 should fetch Recipe 1
    response = api_client.get(api_routes.recipes, params=params, headers=h2_user.token)
    assert response.status_code == 200
    recipes_data = response.json()["items"]
    assert len(recipes_data) == 1
    assert recipes_data[0]["id"] == str(recipe_1.id)


def test_pagination_filter_by_custom_rating(api_client: TestClient, user_tuple: list[TestUser]):
    user_1, user_2 = user_tuple
    recipe_1, recipe_2 = (
        user_1.repos.recipes.create(RecipeDraft(user_id=user_1.user_id, group_id=user_1.group_id, name=random_string()))
        for _ in range(2)
    )

    r = api_client.post(
        api_routes.users_id_ratings_slug(user_1.user_id, recipe_1.slug),
        json=UserRatingUpdate(rating=5).model_dump(),
        headers=user_1.token,
    )
    assert r.status_code == 200
    r = api_client.post(
        api_routes.users_id_ratings_slug(user_1.user_id, recipe_2.slug),
        json=UserRatingUpdate(rating=1).model_dump(),
        headers=user_1.token,
    )
    assert r.status_code == 200
    r = api_client.post(
        api_routes.users_id_ratings_slug(user_2.user_id, recipe_1.slug),
        json=UserRatingUpdate(rating=1).model_dump(),
        headers=user_2.token,
    )
    assert r.status_code == 200
    r = api_client.post(
        api_routes.users_id_ratings_slug(user_2.user_id, recipe_2.slug),
        json=UserRatingUpdate(rating=5).model_dump(),
        headers=user_2.token,
    )
    assert r.status_code == 200

    qf = "rating > 3"
    params = {"page": 1, "perPage": -1, "queryFilter": qf}

    # User 1 should fetch Recipe 1
    response = api_client.get(api_routes.recipes, params=params, headers=user_1.token)
    assert response.status_code == 200
    recipes_data = response.json()["items"]
    assert len(recipes_data) == 1
    assert recipes_data[0]["id"] == str(recipe_1.id)

    # User 2 should fetch Recipe 2
    response = api_client.get(api_routes.recipes, params=params, headers=user_2.token)
    assert response.status_code == 200
    recipes_data = response.json()["items"]
    assert len(recipes_data) == 1
    assert recipes_data[0]["id"] == str(recipe_2.id)


def test_parse_now_with_remainder_too_short():
    with pytest.raises(ValueError, match="Invalid remainder"):
        PlaceholderKeyword._parse_now("$NOW+d")


def test_parse_now_without_arithmetic():
    result = PlaceholderKeyword._parse_now("$NOW")
    assert isinstance(result, str)
    dt = datetime.fromisoformat(result)
    assert isinstance(dt, datetime)


def test_parse_now_passthrough_non_placeholder():
    test_string = "2024-01-15"
    result = PlaceholderKeyword._parse_now(test_string)
    assert result == test_string


@freeze_time("2024-01-15 12:00:00")
def test_parse_now_with_int_amount():
    result = PlaceholderKeyword._parse_now("$NOW+30d")
    assert isinstance(result, str)
    dt = datetime.fromisoformat(result)
    assert isinstance(dt, datetime)
    # Verify offset is exactly 30 days from the frozen time
    dt = dt.replace(tzinfo=UTC)
    expected = datetime(2024, 2, 14, 12, 0, 0, tzinfo=UTC)
    assert dt == expected


@freeze_time("2024-01-15 12:00:00")
def test_parse_now_with_single_digit_int():
    result = PlaceholderKeyword._parse_now("$NOW+1d")
    assert isinstance(result, str)
    dt = datetime.fromisoformat(result)
    assert isinstance(dt, datetime)
    # Verify offset is exactly 1 day from the frozen time
    dt = dt.replace(tzinfo=UTC)
    expected = datetime(2024, 1, 16, 12, 0, 0, tzinfo=UTC)
    assert dt == expected


@pytest.mark.parametrize("invalid_amount", ["apple", "abc", "!@#"])
def test_parse_now_with_invalid_amount(invalid_amount):
    with pytest.raises(ValueError, match="Invalid amount"):
        PlaceholderKeyword._parse_now(f"$NOW+{invalid_amount}d")


@pytest.mark.parametrize(
    "unit,offset_delta",
    [
        ("y", relativedelta(years=5)),
        ("m", relativedelta(months=5)),
        ("d", timedelta(days=5)),
        ("H", timedelta(hours=5)),
        ("M", timedelta(minutes=5)),
        ("S", timedelta(seconds=5)),
    ],
)
@freeze_time("2024-01-15 12:00:00")
def test_parse_now_with_valid_units(unit, offset_delta):
    result = PlaceholderKeyword._parse_now(f"$NOW+5{unit}")
    assert isinstance(result, str)
    dt = datetime.fromisoformat(result)
    assert isinstance(dt, datetime)
    # Verify offset is correct from the frozen time
    dt = dt.replace(tzinfo=UTC)
    frozen_time = datetime(2024, 1, 15, 12, 0, 0, tzinfo=UTC)
    expected = frozen_time + offset_delta
    assert dt == expected


def test_parse_now_with_invalid_unit():
    with pytest.raises(ValueError, match="Invalid time unit"):
        PlaceholderKeyword._parse_now("$NOW+1x")


def test_parse_now_with_missing_unit():
    with pytest.raises(ValueError, match="Invalid remainder"):
        PlaceholderKeyword._parse_now("$NOW+1")


@pytest.mark.parametrize("operation,expected_sign", [("+", 1), ("-", -1)])
@freeze_time("2024-01-15 12:00:00")
def test_parse_now_with_valid_operations(operation, expected_sign):
    result = PlaceholderKeyword._parse_now(f"$NOW{operation}5d")
    assert isinstance(result, str)
    dt = datetime.fromisoformat(result)
    assert isinstance(dt, datetime)
    # Verify offset direction is correct from the frozen time
    dt = dt.replace(tzinfo=UTC)
    frozen_time = datetime(2024, 1, 15, 12, 0, 0, tzinfo=UTC)
    expected = frozen_time + (timedelta(days=5) * expected_sign)
    assert dt == expected


@pytest.mark.parametrize("invalid_operation", ["*", "/", "=", "x"])
def test_parse_now_with_invalid_operations(invalid_operation):
    with pytest.raises(ValueError, match="Invalid operator"):
        PlaceholderKeyword._parse_now(f"$NOW{invalid_operation}5d")


@pytest.mark.parametrize(
    "placeholder",
    [
        pytest.param("$NOW", id="now_current_day"),
        pytest.param("$NOW+1d", id="now_plus_one_day"),
    ],
)
def test_e2e_parse_now_placeholder(
    api_client: TestClient,
    unique_user: TestUser,
    placeholder: str,
):
    with patch.object(PlaceholderKeyword, "parse_value", wraps=PlaceholderKeyword.parse_value) as mock_parse:
        params = {
            "page": 1,
            "perPage": -1,
            "queryFilter": f'id="{unique_user.user_id}" AND lastMade >= "{placeholder}"',
        }
        response = api_client.get(api_routes.recipes, params=params, headers=unique_user.token)
        assert response.status_code == 200

    # Verify that the placeholder parsing was called
    assert mock_parse.call_count


def test_pagination_filter_multi_tag_page_is_not_short(unique_user: TestUser):
    """https://github.com/mealie-recipes/mealie/issues/7828"""
    database = unique_user.repos

    tag_names = [random_string(10) for _ in range(3)]
    tags = [database.tags.create(TagSave(group_id=unique_user.group_id, name=n, slug=n)) for n in tag_names]

    for _ in range(5):
        slug = random_string()
        database.recipes.create(
            RecipeDraft(
                user_id=unique_user.user_id,
                group_id=unique_user.group_id,
                name=slug,
                slug=slug,
                tags=tags,
            )
        )

    query_filter = f"tags.name IN [{', '.join(tag_names)}]"

    query = PaginationQuery(page=1, per_page=-1, query_filter=query_filter)
    assert len(database.recipes.page_all(query).items) == 5

    query = PaginationQuery(page=1, per_page=5, query_filter=query_filter)
    result = database.recipes.page_all(query)
    assert result.total == 5
    assert len(result.items) == 5


def test_pagination_filter_two_tag_conditions_anded(unique_user: TestUser):
    """https://github.com/mealie-recipes/mealie/issues/7828"""
    database = unique_user.repos

    name_1, name_2 = (random_string(10) for _ in range(2))
    tag_1 = database.tags.create(TagSave(group_id=unique_user.group_id, name=name_1, slug=name_1))
    tag_2 = database.tags.create(TagSave(group_id=unique_user.group_id, name=name_2, slug=name_2))

    slug = random_string()
    both = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=slug,
            slug=slug,
            tags=[tag_1, tag_2],
        )
    )

    slug = random_string()
    database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=slug,
            slug=slug,
            tags=[tag_1],
        )
    )

    query = PaginationQuery(
        page=1,
        per_page=-1,
        query_filter=f"tags.name IN [{tag_1.name}] AND tags.name IN [{tag_2.name}]",
    )
    results = database.recipes.page_all(query).items
    assert [recipe.id for recipe in results] == [both.id]


def test_pagination_filter_to_one_relationship(unique_user: TestUser):
    """https://github.com/mealie-recipes/mealie/issues/7828"""
    database = unique_user.repos

    shopping_list = database.group_shopping_lists.create(
        ShoppingListSave(
            name=random_string(),
            group_id=unique_user.group_id,
            user_id=unique_user.user_id,
        )
    )

    label_1, label_2 = database.group_multi_purpose_labels.create_many(
        [MultiPurposeLabelSave(name=random_string(), group_id=unique_user.group_id) for _ in range(2)]
    )

    labeled_1, _labeled_2, _unlabeled = database.group_shopping_list_item.create_many(
        [
            ShoppingListItemCreate(note=random_string(), shopping_list_id=shopping_list.id, label_id=label_1.id),
            ShoppingListItemCreate(note=random_string(), shopping_list_id=shopping_list.id, label_id=label_2.id),
            ShoppingListItemCreate(note=random_string(), shopping_list_id=shopping_list.id),
        ]
    )

    query = PaginationQuery(
        page=1,
        per_page=-1,
        query_filter=f'shoppingListId = "{shopping_list.id}" AND label.name IN [{label_1.name}]',
    )
    results = database.group_shopping_list_item.page_all(query).items
    assert [item.id for item in results] == [labeled_1.id]


def test_pagination_filter_not_in_related_field(unique_user: TestUser):
    """https://github.com/mealie-recipes/mealie/issues/7828"""
    database = unique_user.repos

    name_1, name_2 = (random_string(10) for _ in range(2))
    tag_1 = database.tags.create(TagSave(group_id=unique_user.group_id, name=name_1, slug=name_1))
    tag_2 = database.tags.create(TagSave(group_id=unique_user.group_id, name=name_2, slug=name_2))

    recipes = []
    for tags in ([tag_1, tag_2], [tag_2]):
        slug = random_string()
        recipes.append(
            database.recipes.create(
                RecipeDraft(
                    user_id=unique_user.user_id,
                    group_id=unique_user.group_id,
                    name=slug,
                    slug=slug,
                    tags=tags,
                )
            )
        )
    excluded, kept = recipes

    # a recipe carrying the excluded tag is filtered out even though its other tag is not excluded
    query = PaginationQuery(page=1, per_page=-1, query_filter=f"tags.name NOT IN [{tag_1.name}]")
    result_ids = {recipe.id for recipe in database.recipes.page_all(query).items}
    assert excluded.id not in result_ids
    assert kept.id in result_ids


def test_pagination_order_by_to_many_field_page_is_not_short(unique_user: TestUser):
    """https://github.com/mealie-recipes/mealie/issues/8302"""
    database = unique_user.repos
    current_time = datetime.now(UTC)

    # each recipe carries its own tags, so a recipe's duplicate rows sort next to each other
    prefix = random_string(10)
    for i in range(5):
        tags = [
            database.tags.create(TagSave(group_id=unique_user.group_id, name=name, slug=name))
            for name in (f"{prefix}-{i}-{j}" for j in range(3))
        ]

        slug = random_string()
        database.recipes.create(
            RecipeDraft(
                user_id=unique_user.user_id,
                group_id=unique_user.group_id,
                name=slug,
                slug=slug,
                tags=tags,
            )
        )

    query = PaginationQuery(
        page=1,
        per_page=5,
        order_by="tags.name",
        query_filter=f'created_at >= "{current_time.isoformat()}"',
    )
    result = database.recipes.page_all(query)
    assert result.total == 5
    assert len(result.items) == 5


@pytest.mark.parametrize(
    "order_direction",
    [OrderDirection.asc, OrderDirection.desc],
    ids=["order_ascending", "order_descending"],
)
def test_pagination_order_by_to_many_field(unique_user: TestUser, order_direction: OrderDirection):
    """https://github.com/mealie-recipes/mealie/issues/8302"""
    database = unique_user.repos
    current_time = datetime.now(UTC)

    tag_a, tag_b, tag_c, tag_d = [
        database.tags.create(TagSave(group_id=unique_user.group_id, name=name, slug=name))
        for name in (f"{letter}{random_string(10)}" for letter in "abcd")
    ]

    recipes = []
    for tags in ([tag_a, tag_c], [tag_b, tag_d], []):
        slug = random_string()
        recipes.append(
            database.recipes.create(
                RecipeDraft(
                    user_id=unique_user.user_id,
                    group_id=unique_user.group_id,
                    name=slug,
                    slug=slug,
                    tags=tags,
                )
            )
        )
    recipe_ac, recipe_bd, recipe_untagged = recipes

    query = PaginationQuery(
        page=1,
        per_page=-1,
        order_by="tags.name",
        order_direction=order_direction,
        order_by_null_position=OrderByNullPosition.last,
        query_filter=f'created_at >= "{current_time.isoformat()}"',
    )
    result_ids = [recipe.id for recipe in database.recipes.page_all(query).items]

    if order_direction is OrderDirection.asc:
        # ordered by each recipe's lowest tag name: a, then b
        assert result_ids == [recipe_ac.id, recipe_bd.id, recipe_untagged.id]
    else:
        # ordered by each recipe's highest tag name: d, then c
        assert result_ids == [recipe_bd.id, recipe_ac.id, recipe_untagged.id]


@pytest.mark.parametrize(
    "condition, expected",
    [
        ("", set(range(13))),
        ("nutrition.calories_kcal >= 300 AND nutrition.calories_kcal <= 500", {3, 4, 5}),
        ("nutrition.calories_kcal <= 100", {0, 1}),
        ("nutrition.calories_kcal > 300", {4, 5, 6, 7}),
        ("nutrition.calories_kcal >= 325.8 AND nutrition.calories_kcal <= 325.8", {4}),
        ("nutrition.calories_kcal >= 500 AND nutrition.calories_kcal <= 300", set()),
        ("nutrition.calories_kcal = 0", {0}),
        ("nutrition.calories = 36", {1}),
    ],
)
def test_recipe_calorie_range(
    api_client: TestClient, unique_user_fn_scoped: TestUser, condition: str, expected: set[int]
):
    user = unique_user_fn_scoped
    values = ["0", "36", "299.9", "300", "325.8", " 500 ", "500.1", "1688", None, "", "400 kcal", "NaN", "-1"]
    names = [f"{random_string()}-{i}" for i in range(len(values))]
    for name, value in zip(names, values, strict=True):
        user.repos.recipes.create(
            RecipeDraft(user_id=user.user_id, group_id=user.group_id, name=name, nutrition=Nutrition(calories=value))
        )
    found = []
    for page in range(1, len(expected) + 2):
        params: dict[str, str | int] = {"page": page, "perPage": 1, "orderBy": "name"}
        if condition:
            params["queryFilter"] = condition
        response = api_client.get(api_routes.recipes, params=params, headers=user.token)
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["total"] == len(expected)
        found.extend(item["name"] for item in result["items"])
        if len(found) == len(expected):
            break
    assert sorted(found) == sorted(names[i] for i in expected)


@pytest.mark.parametrize("value", ["-1", "NaN", "1e3", "1234567890", "300.1234567"])
def test_invalid_calorie_limit(api_client: TestClient, unique_user: TestUser, value: str):
    response = api_client.get(
        api_routes.recipes,
        params={"queryFilter": f"nutrition.calories_kcal >= {value}"},
        headers=unique_user.token,
    )
    assert response.status_code == 400
