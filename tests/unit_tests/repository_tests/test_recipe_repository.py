from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from mealie.repos.all_repositories import get_repositories
from mealie.repos.repository_factory import AllRepositories
from mealie.repos.repository_generic import RepositoryGeneric
from mealie.schema.household.household import HouseholdCreate, HouseholdRecipeCreate
from mealie.schema.recipe import IngredientFoodSave, RecipeIngredient
from mealie.schema.recipe.recipe import RecipeDraft, RecipeOut
from mealie.schema.recipe.recipe_organizers import CategorySave, TagSave, ToolSave
from mealie.schema.response import OrderDirection, PaginationQuery
from mealie.schema.user.user import GroupBase, UserRatingSave
from tests.utils.factories import random_email, random_string
from tests.utils.fixture_schemas import TestUser


def test_create_recipe_stops_retrying_integrity_errors(unique_user: TestUser, monkeypatch: pytest.MonkeyPatch) -> None:
    create = Mock(side_effect=IntegrityError("INSERT", {}, Exception("unrelated constraint failure")))
    monkeypatch.setattr(RepositoryGeneric, "create", create)
    recipe = RecipeDraft(name=random_string(), group_id=unique_user.group_id, user_id=unique_user.user_id)

    with pytest.raises(IntegrityError):
        unique_user.repos.recipes.create(recipe)

    assert create.call_count == 10


@pytest.fixture()
def unique_local_group_id(unfiltered_database: AllRepositories) -> str:
    return str(unfiltered_database.groups.create(GroupBase(name=random_string())).id)


@pytest.fixture()
def unique_local_household_id(unfiltered_database: AllRepositories, unique_local_group_id: str) -> str:
    database = get_repositories(unfiltered_database.session, group_id=UUID(unique_local_group_id), household_id=None)
    return str(
        database.households.create(HouseholdCreate(group_id=UUID(unique_local_group_id), name=random_string())).id
    )


@pytest.fixture()
def unique_local_user_id(
    unfiltered_database: AllRepositories, unique_local_group_id: str, unique_local_household_id: str
) -> str:
    database = get_repositories(
        unfiltered_database.session, group_id=UUID(unique_local_group_id), household_id=UUID(unique_local_household_id)
    )
    group = database.groups.get_one(unique_local_group_id)
    household = database.households.get_one(unique_local_household_id)
    return str(
        database.users.create(
            {
                "username": random_string(),
                "email": random_email(),
                "group": group.name,
                "household": household.name,
                "full_name": random_string(),
                "password": random_string(),
                "admin": False,
            }
        ).id
    )


@pytest.fixture()
def unique_ids(
    unique_local_group_id: str, unique_local_household_id: str, unique_local_user_id: str
) -> tuple[str, str, str]:
    return unique_local_group_id, unique_local_household_id, unique_local_user_id


@pytest.fixture()
def unique_db(session: Session, unique_ids: tuple[str, str, str]):
    group_id, household_id, _ = unique_ids
    return get_repositories(session, group_id=group_id, household_id=household_id)


@pytest.fixture()
def search_recipes(unique_db: AllRepositories, unique_ids: tuple[str, str, str]) -> list[RecipeOut]:
    group_id, _, user_id = unique_ids
    recipes = [
        RecipeDraft(
            group_id=group_id,
            user_id=user_id,
            name="Steinbock Sloop",
            description="My favorite horns are delicious",
            recipe_ingredient=[
                RecipeIngredient(note="alpine animal"),
            ],
        ),
        RecipeDraft(
            group_id=group_id,
            user_id=user_id,
            name="Fiddlehead Fern Stir Fry",
            recipe_ingredient=[
                RecipeIngredient(note="moss"),
            ],
        ),
        RecipeDraft(
            group_id=group_id,
            user_id=user_id,
            name="Animal Sloop",
        ),
        # Test diacritics
        RecipeDraft(
            group_id=group_id,
            user_id=user_id,
            name="Rátàtôuile",
        ),
        # Add a bunch of recipes for stable randomization
        RecipeDraft(
            group_id=group_id,
            user_id=user_id,
            name=f"{random_string(10)} soup",
        ),
        RecipeDraft(
            group_id=group_id,
            user_id=user_id,
            name=f"{random_string(10)} soup",
        ),
        RecipeDraft(
            group_id=group_id,
            user_id=user_id,
            name=f"{random_string(10)} soup",
        ),
        RecipeDraft(
            group_id=group_id,
            user_id=user_id,
            name=f"{random_string(10)} soup",
        ),
        RecipeDraft(
            group_id=group_id,
            user_id=user_id,
            name=f"{random_string(10)} soup",
        ),
        RecipeDraft(
            group_id=group_id,
            user_id=user_id,
            name=f"{random_string(10)} soup",
        ),
    ]

    return unique_db.recipes.create_many(recipes)


def test_recipe_repo_pagination_by_categories(unique_user: TestUser):
    database = unique_user.repos
    slug1, slug2 = (random_string(10) for _ in range(2))

    categories = [
        CategorySave(group_id=unique_user.group_id, name=slug1, slug=slug1),
        CategorySave(group_id=unique_user.group_id, name=slug2, slug=slug2),
    ]

    created_categories = [database.categories.create(category) for category in categories]

    # Bootstrap the database with recipes
    recipes = []

    for i in range(10):
        # None of the categories
        recipes.append(
            RecipeDraft(
                user_id=unique_user.user_id,
                group_id=unique_user.group_id,
                name=random_string(),
            )
        )

        # Only one of the categories
        recipes.append(
            RecipeDraft(
                user_id=unique_user.user_id,
                group_id=unique_user.group_id,
                name=random_string(),
                recipe_category=[created_categories[i % 2]],
            ),
        )

        # Both of the categories
        recipes.append(
            RecipeDraft(
                user_id=unique_user.user_id,
                group_id=unique_user.group_id,
                name=random_string(),
                recipe_category=created_categories,
            )
        )

    for recipe in recipes:
        database.recipes.create(recipe)

    pagination_query = PaginationQuery(
        page=1,
        per_page=-1,
    )

    # Get all recipes with only one category by UUID
    category_id = created_categories[0].id
    recipes_with_one_category = database.recipes.page_all(pagination_query, categories=[category_id]).items
    assert len(recipes_with_one_category) == 15

    for recipe_summary in recipes_with_one_category:
        assert recipe_summary.recipe_category is not None
        category_ids = [category.id for category in recipe_summary.recipe_category]
        assert category_id in category_ids

    # Get all recipes with only one category by slug
    category_slug = created_categories[1].slug
    recipes_with_one_category = database.recipes.page_all(pagination_query, categories=[category_slug]).items
    assert len(recipes_with_one_category) == 15

    for recipe_summary in recipes_with_one_category:
        assert recipe_summary.recipe_category is not None
        category_slugs = [category.slug for category in recipe_summary.recipe_category]
        assert category_slug in category_slugs

    # Get all recipes with both categories
    recipes_with_both_categories = database.recipes.page_all(
        pagination_query, categories=[category.id for category in created_categories]
    ).items
    assert len(recipes_with_both_categories) == 10

    for recipe_summary in recipes_with_both_categories:
        assert recipe_summary.recipe_category is not None
        category_ids = [category.id for category in recipe_summary.recipe_category]
        for category in created_categories:
            assert category.id in category_ids

    # Test random ordering with category filter
    pagination_query = PaginationQuery(
        page=1,
        per_page=-1,
        order_by="random",
        pagination_seed=str(datetime.now(UTC)),
        order_direction=OrderDirection.asc,
    )
    random_ordered = []
    for _ in range(5):
        pagination_query.pagination_seed = str(datetime.now(UTC))
        random_ordered.append(database.recipes.page_all(pagination_query, categories=[category_slug]).items)
    assert not all(i == random_ordered[0] for i in random_ordered)


def test_recipe_repo_random_order_is_stable_across_pages(unique_user_fn_scoped: TestUser):
    database = unique_user_fn_scoped.repos
    for _ in range(10):
        database.recipes.create(
            RecipeDraft(
                user_id=unique_user_fn_scoped.user_id, group_id=unique_user_fn_scoped.group_id, name=random_string()
            )
        )

    seed = random_string()
    all_at_once = [
        r.id
        for r in database.recipes.page_all(
            PaginationQuery(page=1, per_page=-1, order_by="random", pagination_seed=seed)
        ).items
    ]

    paged: list[UUID] = []
    for page in range(1, 5):
        query = PaginationQuery(page=page, per_page=3, order_by="random", pagination_seed=seed)
        paged.extend(r.id for r in database.recipes.page_all(query).items)

    assert len(all_at_once) == 10
    assert paged == all_at_once

    past_the_end = PaginationQuery(page=5, per_page=3, order_by="random", pagination_seed=seed)
    assert database.recipes.page_all(past_the_end).items == []


def test_recipe_repo_pagination_by_tags(unique_user: TestUser):
    database = unique_user.repos
    slug1, slug2 = (random_string(10) for _ in range(2))

    tags = [
        TagSave(group_id=unique_user.group_id, name=slug1, slug=slug1),
        TagSave(group_id=unique_user.group_id, name=slug2, slug=slug2),
    ]

    created_tags = [database.tags.create(tag) for tag in tags]

    # Bootstrap the database with recipes
    recipes = []

    for i in range(10):
        # None of the tags
        recipes.append(
            RecipeDraft(
                user_id=unique_user.user_id,
                group_id=unique_user.group_id,
                name=random_string(),
            )
        )

        # Only one of the tags
        recipes.append(
            RecipeDraft(
                user_id=unique_user.user_id,
                group_id=unique_user.group_id,
                name=random_string(),
                tags=[created_tags[i % 2]],
            ),
        )

        # Both of the tags
        recipes.append(
            RecipeDraft(
                user_id=unique_user.user_id,
                group_id=unique_user.group_id,
                name=random_string(),
                tags=created_tags,
            )
        )

    for recipe in recipes:
        database.recipes.create(recipe)

    pagination_query = PaginationQuery(
        page=1,
        per_page=-1,
    )

    # Get all recipes with only one tag by UUID
    tag_id = created_tags[0].id
    recipes_with_one_tag = database.recipes.page_all(pagination_query, tags=[tag_id]).items
    assert len(recipes_with_one_tag) == 15

    for recipe_summary in recipes_with_one_tag:
        assert recipe_summary.tags is not None
        tag_ids = [tag.id for tag in recipe_summary.tags]
        assert tag_id in tag_ids

    # Get all recipes with only one tag by slug
    tag_slug = created_tags[1].slug
    recipes_with_one_tag = database.recipes.page_all(pagination_query, tags=[tag_slug]).items
    assert len(recipes_with_one_tag) == 15

    for recipe_summary in recipes_with_one_tag:
        assert recipe_summary.tags is not None
        tag_slugs = [tag.slug for tag in recipe_summary.tags]
        assert tag_slug in tag_slugs

    # Get all recipes with both tags
    recipes_with_both_tags = database.recipes.page_all(pagination_query, tags=[tag.id for tag in created_tags]).items
    assert len(recipes_with_both_tags) == 10

    for recipe_summary in recipes_with_both_tags:
        assert recipe_summary.tags is not None
        tag_ids = [tag.id for tag in recipe_summary.tags]
        for tag in created_tags:
            assert tag.id in tag_ids

    # Test random ordering with tag filter
    pagination_query = PaginationQuery(
        page=1,
        per_page=-1,
        order_by="random",
        pagination_seed=str(datetime.now(UTC)),
        order_direction=OrderDirection.asc,
    )
    random_ordered = []
    for _ in range(5):
        pagination_query.pagination_seed = str(datetime.now(UTC))
        random_ordered.append(database.recipes.page_all(pagination_query, tags=[tag_slug]).items)
    assert len(random_ordered[0]) == 15
    assert not all(i == random_ordered[0] for i in random_ordered)


def test_recipe_repo_pagination_by_tools(unique_user: TestUser):
    database = unique_user.repos
    slug1, slug2 = (random_string(10) for _ in range(2))

    tools = [
        ToolSave(group_id=unique_user.group_id, name=slug1, slug=slug1),
        ToolSave(group_id=unique_user.group_id, name=slug2, slug=slug2),
    ]

    created_tools = [database.tools.create(tool) for tool in tools]

    # Bootstrap the database with recipes
    recipes = []

    for i in range(10):
        # None of the tools
        recipes.append(
            RecipeDraft(
                user_id=unique_user.user_id,
                group_id=unique_user.group_id,
                name=random_string(),
            )
        )

        # Only one of the tools
        recipes.append(
            RecipeDraft(
                user_id=unique_user.user_id,
                group_id=unique_user.group_id,
                name=random_string(),
                tools=[created_tools[i % 2]],
            ),
        )

        # Both of the tools
        recipes.append(
            RecipeDraft(
                user_id=unique_user.user_id,
                group_id=unique_user.group_id,
                name=random_string(),
                tools=created_tools,
            )
        )

    for recipe in recipes:
        database.recipes.create(recipe)

    pagination_query = PaginationQuery(
        page=1,
        per_page=-1,
    )

    # Get all recipes with only one tool by UUID
    tool_id = created_tools[0].id
    recipes_with_one_tool = database.recipes.page_all(pagination_query, tools=[tool_id]).items
    assert len(recipes_with_one_tool) == 15

    for recipe_summary in recipes_with_one_tool:
        tool_ids = [tool.id for tool in recipe_summary.tools]
        assert tool_id in tool_ids

    # Get all recipes with only one tool by slug
    tool_slug = created_tools[1].slug
    recipes_with_one_tool = database.recipes.page_all(pagination_query, tools=[tool_slug]).items
    assert len(recipes_with_one_tool) == 15

    for recipe_summary in recipes_with_one_tool:
        tool_slugs = [tool.slug for tool in recipe_summary.tools]
        assert tool_slug in tool_slugs

    # Get all recipes with both tools
    recipes_with_both_tools = database.recipes.page_all(
        pagination_query, tools=[tool.id for tool in created_tools]
    ).items
    assert len(recipes_with_both_tools) == 10

    for recipe_summary in recipes_with_both_tools:
        tool_ids = [tool.id for tool in recipe_summary.tools]
        for tool in created_tools:
            assert tool.id in tool_ids

    # Test random ordering with tools filter
    pagination_query = PaginationQuery(
        page=1,
        per_page=-1,
        order_by="random",
        pagination_seed=str(datetime.now(UTC)),
        order_direction=OrderDirection.asc,
    )
    random_ordered = []
    for _ in range(5):
        pagination_query.pagination_seed = str(datetime.now(UTC))
        random_ordered.append(database.recipes.page_all(pagination_query, tools=[tool_id]).items)
    assert len(random_ordered[0]) == 15
    assert not all(i == random_ordered[0] for i in random_ordered)


def test_recipe_repo_pagination_by_foods(unique_user: TestUser):
    database = unique_user.repos
    slug1, slug2 = (random_string(10) for _ in range(2))

    foods = [
        IngredientFoodSave(group_id=unique_user.group_id, name=slug1),
        IngredientFoodSave(group_id=unique_user.group_id, name=slug2),
    ]

    created_foods = [database.ingredient_foods.create(food) for food in foods]

    # Bootstrap the database with recipes
    recipes = []

    for i in range(10):
        # None of the foods
        recipes.append(
            RecipeDraft(
                user_id=unique_user.user_id,
                group_id=unique_user.group_id,
                name=random_string(),
            )
        )

        # Only one of the foods
        recipes.append(
            RecipeDraft(
                user_id=unique_user.user_id,
                group_id=unique_user.group_id,
                name=random_string(),
                recipe_ingredient=[RecipeIngredient(food=created_foods[i % 2])],
            ),
        )

        # Both of the foods
        recipes.append(
            RecipeDraft(
                user_id=unique_user.user_id,
                group_id=unique_user.group_id,
                name=random_string(),
                recipe_ingredient=[RecipeIngredient(food=created_foods[0]), RecipeIngredient(food=created_foods[1])],
            )
        )

    for recipe in recipes:
        database.recipes.create(recipe)

    pagination_query = PaginationQuery(
        page=1,
        per_page=-1,
    )

    # Get all recipes with only one food by UUID
    food_id = created_foods[0].id
    recipes_with_one_food = database.recipes.page_all(pagination_query, foods=[food_id]).items
    assert len(recipes_with_one_food) == 15

    # Get all recipes with both foods
    recipes_with_both_foods = database.recipes.page_all(
        pagination_query, foods=[food.id for food in created_foods]
    ).items
    assert len(recipes_with_both_foods) == 10

    # Get all recipes with either foods
    recipes_with_either_food = database.recipes.page_all(
        pagination_query, foods=[food.id for food in created_foods], require_all_foods=False
    ).items

    assert len(recipes_with_either_food) == 20

    pagination_query = PaginationQuery(
        page=1,
        per_page=-1,
        order_by="random",
        pagination_seed=str(datetime.now(UTC)),
        order_direction=OrderDirection.asc,
    )
    random_ordered = []
    for _ in range(5):
        pagination_query.pagination_seed = str(datetime.now(UTC))
        random_ordered.append(database.recipes.page_all(pagination_query, foods=[food_id]).items)
    assert len(random_ordered[0]) == 15
    assert not all(i == random_ordered[0] for i in random_ordered)


@pytest.mark.parametrize(
    "search, expected_names",
    [
        (random_string(), []),
        ("Steinbock", ["Steinbock Sloop"]),
        ("horns", ["Steinbock Sloop"]),
        ("moss", ["Fiddlehead Fern Stir Fry"]),
        ('"Animal Sloop"', ["Animal Sloop"]),
        ("animal-sloop", ["Animal Sloop"]),
        ("ratat", ["Rátàtôuile"]),
        ("delicious horns", ["Steinbock Sloop"]),
    ],
    ids=[
        "no_match",
        "search_by_title",
        "search_by_description",
        "search_by_ingredient",
        "literal_search",
        "special_character_removal",
        "normalization",
        "token_separation",
    ],
)
def test_basic_recipe_search(
    unique_db: AllRepositories,
    search: str,
    expected_names: list[str],
    search_recipes: list[RecipeOut],  # required so database is populated
):
    repo = unique_db.recipes
    pagination = PaginationQuery(page=1, per_page=-1, order_by="created_at", order_direction=OrderDirection.asc)
    results = repo.page_all(pagination, search=search).items

    if len(expected_names) == 0:
        assert len(results) == 0
    else:
        # if more results are returned, that's acceptable, as long as they are ranked correctly
        assert len(results) >= len(expected_names)
        for recipe, name in zip(results, expected_names, strict=False):
            assert recipe.name == name


def test_fuzzy_recipe_search(
    unique_db: AllRepositories,
    search_recipes: list[RecipeOut],  # required so database is populated
):
    # this only works on postgres
    if unique_db.session.get_bind().name != "postgresql":
        return

    repo = unique_db.recipes
    pagination = PaginationQuery(page=1, per_page=-1, order_by="created_at", order_direction=OrderDirection.asc)
    results = repo.page_all(pagination, search="Steinbuck").items

    assert results and results[0].name == "Steinbock Sloop"


@pytest.mark.parametrize(
    "search, expected_name",
    [
        ("Steinbuck", "Steinbock Sloop"),
        ("delicous", "Steinbock Sloop"),
        ("mosss", "Fiddlehead Fern Stir Fry"),
        ("alpine animl", "Steinbock Sloop"),
    ],
    ids=["fuzzy_title", "fuzzy_description", "fuzzy_ingredient_note", "fuzzy_ingredient_phrase"],
)
def test_fuzzy_recipe_search_sources(
    unique_db: AllRepositories,
    search: str,
    expected_name: str,
    search_recipes: list[RecipeOut],  # required so database is populated
):
    # fuzzy search is postgres-only
    if unique_db.session.get_bind().name != "postgresql":
        return

    repo = unique_db.recipes
    pagination = PaginationQuery(page=1, per_page=-1, order_by="created_at", order_direction=OrderDirection.asc)
    results = repo.page_all(pagination, search=search).items
    names = [recipe.name for recipe in results]

    assert expected_name in names
    assert len(names) == len(set(names)), "a recipe matching in several places must be returned once"


def test_fuzzy_recipe_search_no_match(
    unique_db: AllRepositories,
    search_recipes: list[RecipeOut],  # required so database is populated
):
    if unique_db.session.get_bind().name != "postgresql":
        return

    repo = unique_db.recipes
    pagination = PaginationQuery(page=1, per_page=-1, order_by="created_at", order_direction=OrderDirection.asc)
    assert repo.page_all(pagination, search="qzxwvjk").items == []


def test_fuzzy_recipe_search_ingredient_threshold(
    unique_db: AllRepositories,
    unique_ids: tuple[str, str, str],
):
    # ingredients match at pg_trgm's default threshold: "salt" scores ~0.57 against "salmon"
    if unique_db.session.get_bind().name != "postgresql":
        return

    group_id, _, user_id = unique_ids
    unique_db.recipes.create(
        RecipeDraft(
            group_id=group_id,
            user_id=user_id,
            name="Plain Toast",
            recipe_ingredient=[RecipeIngredient(note="1 teaspoon salt")],
        )
    )

    repo = unique_db.recipes
    pagination = PaginationQuery(page=1, per_page=-1, order_by="created_at", order_direction=OrderDirection.asc)
    assert "Plain Toast" not in [recipe.name for recipe in repo.page_all(pagination, search="salmon").items]


def test_random_order_recipe_search(
    unique_db: AllRepositories,
    search_recipes: list[RecipeOut],  # required so database is populated
):
    repo = unique_db.recipes
    pagination = PaginationQuery(
        page=1,
        per_page=-1,
        order_by="random",
        pagination_seed=str(datetime.now(UTC)),
        order_direction=OrderDirection.asc,
    )
    random_ordered = []
    for _ in range(5):
        pagination.pagination_seed = str(datetime.now(UTC))
        random_ordered.append(repo.page_all(pagination, search="soup").items)
    assert not all(i == random_ordered[0] for i in random_ordered)


def test_order_by_recipe_name_ignores_accents(unique_db: AllRepositories, unique_ids: tuple[str, str, str]) -> None:
    group_id, _, user_id = unique_ids
    repo = unique_db.recipes
    repo.create_many(
        RecipeDraft(group_id=group_id, user_id=user_id, name=name, description=description)
        for name, description in [("Zucchini", "main"), ("Apple-Pie", "dessert"), ("Überbackenes", "main")]
    )

    query = PaginationQuery(order_by="name", order_direction=OrderDirection.asc)
    assert [recipe.name for recipe in repo.page_all(query).items] == ["Apple-Pie", "Überbackenes", "Zucchini"]

    query = PaginationQuery(order_by="description:asc, name:desc")
    assert [recipe.name for recipe in repo.page_all(query).items] == ["Apple-Pie", "Zucchini", "Überbackenes"]

    query = PaginationQuery(order_by="name", query_filter='name="Apple-Pie"')
    assert [recipe.name for recipe in repo.page_all(query).items] == ["Apple-Pie"]


def test_order_by_last_made(unique_user: TestUser, h2_user: TestUser):
    dt_1 = datetime.now(UTC)
    dt_2 = dt_1 + timedelta(days=2)

    recipe_1, recipe_2 = (
        unique_user.repos.recipes.create(
            RecipeDraft(user_id=unique_user.user_id, group_id=unique_user.group_id, name=random_string())
        )
        for _ in range(2)
    )

    # In ascending order:
    # unique_user: recipe_1, recipe_2
    # h2_user: recipe_2, recipe_1
    unique_user.repos.household_recipes.create(
        HouseholdRecipeCreate(recipe_id=recipe_1.id, household_id=unique_user.household_id, last_made=dt_1)
    )
    h2_user.repos.household_recipes.create(
        HouseholdRecipeCreate(recipe_id=recipe_1.id, household_id=h2_user.household_id, last_made=dt_2)
    )
    unique_user.repos.household_recipes.create(
        HouseholdRecipeCreate(recipe_id=recipe_2.id, household_id=unique_user.household_id, last_made=dt_2)
    )
    h2_user.repos.household_recipes.create(
        HouseholdRecipeCreate(recipe_id=recipe_2.id, household_id=h2_user.household_id, last_made=dt_1)
    )

    h1_recipes = get_repositories(
        unique_user.repos.session, group_id=unique_user.group_id, household_id=None
    ).recipes.by_user(unique_user.user_id)
    h2_recipes = get_repositories(h2_user.repos.session, group_id=h2_user.group_id, household_id=None).recipes.by_user(
        h2_user.user_id
    )

    h1_query = h1_recipes.page_all(
        PaginationQuery(
            page=1,
            per_page=-1,
            order_by="last_made",
            order_direction=OrderDirection.asc,
            query_filter=f"id IN [{recipe_1.id}, {recipe_2.id}]",
        )
    )
    assert [item.id for item in h1_query.items] == [recipe_1.id, recipe_2.id]

    h2_query = h2_recipes.page_all(
        PaginationQuery(
            page=1,
            per_page=-1,
            order_by="lastMade",
            order_direction=OrderDirection.asc,
            query_filter=f"id IN [{recipe_1.id}, {recipe_2.id}]",
        )
    )
    assert [item.id for item in h2_query.items] == [recipe_2.id, recipe_1.id]


def test_coalesce_last_made(unique_user: TestUser):
    dt = datetime.now(UTC)

    made_recipe, unmade_recipe = (
        unique_user.repos.recipes.create(
            RecipeDraft(user_id=unique_user.user_id, group_id=unique_user.group_id, name=random_string())
        )
        for _ in range(2)
    )
    unique_user.repos.household_recipes.create(
        HouseholdRecipeCreate(recipe_id=made_recipe.id, household_id=unique_user.household_id, last_made=dt)
    )

    repos = get_repositories(
        unique_user.repos.session, group_id=unique_user.group_id, household_id=None
    ).recipes.by_user(unique_user.user_id)
    r = repos.page_all(
        PaginationQuery(
            page=1,
            per_page=-1,
            order_by="last_made",
            order_direction=OrderDirection.asc,
            query_filter=f"id IN [{made_recipe.id}, {unmade_recipe.id}] AND lastMade <= {dt.isoformat()}",
        )
    )
    assert len(r.items) == 2
    assert [item.id for item in r.items] == [unmade_recipe.id, made_recipe.id]

    r = repos.page_all(
        PaginationQuery(
            page=1,
            per_page=-1,
            order_by="last_made",
            order_direction=OrderDirection.desc,
            query_filter=f"id IN [{made_recipe.id}, {unmade_recipe.id}]",
        )
    )
    assert len(r.items) == 2
    assert [item.id for item in r.items] == [made_recipe.id, unmade_recipe.id]


def test_last_made_has_value(unique_user: TestUser):
    made_recipe, unmade_recipe = (
        unique_user.repos.recipes.create(
            RecipeDraft(user_id=unique_user.user_id, group_id=unique_user.group_id, name=random_string())
        )
        for _ in range(2)
    )
    unique_user.repos.household_recipes.create(
        HouseholdRecipeCreate(
            recipe_id=made_recipe.id, household_id=unique_user.household_id, last_made=datetime.now(UTC)
        )
    )

    repos = get_repositories(
        unique_user.repos.session, group_id=unique_user.group_id, household_id=None
    ).recipes.by_user(unique_user.user_id)

    for operator, expected_recipe in [("IS NOT", made_recipe), ("IS", unmade_recipe)]:
        r = repos.page_all(
            PaginationQuery(
                page=1,
                per_page=-1,
                query_filter=f"id IN [{made_recipe.id}, {unmade_recipe.id}] AND lastMade {operator} NULL",
            )
        )
        assert [item.id for item in r.items] == [expected_recipe.id]


def test_order_by_rating(user_tuple: tuple[TestUser, TestUser]):
    user_1, user_2 = user_tuple
    database = user_1.repos
    repo = database.recipes

    recipes: list[RecipeOut] = []
    for i in range(3):
        slug = f"recipe-{i + 1}-{random_string(5)}"
        recipes.append(
            repo.create(
                RecipeDraft(
                    user_id=user_1.user_id,
                    group_id=user_1.group_id,
                    name=slug,
                    slug=slug,
                )
            )
        )

    # set the rating for user_1 and confirm both users see the same ordering
    recipe_1, recipe_2, recipe_3 = recipes
    database.user_ratings.create(
        UserRatingSave(
            user_id=user_1.user_id,
            recipe_id=recipe_1.id,
            rating=5,
        )
    )
    database.user_ratings.create(
        UserRatingSave(
            user_id=user_1.user_id,
            recipe_id=recipe_2.id,
            rating=4,
        )
    )
    database.user_ratings.create(
        UserRatingSave(
            user_id=user_1.user_id,
            recipe_id=recipe_3.id,
            rating=3,
        )
    )

    pq = PaginationQuery(page=1, per_page=-1, order_by="rating", order_direction=OrderDirection.desc)
    data_1 = repo.by_user(user_1.user_id).page_all(pq).items
    data_2 = repo.by_user(user_2.user_id).page_all(pq).items
    for data in [data_1, data_2]:
        assert len(data) == 3
        assert data[0].slug == recipe_1.slug  # global and user rating == 5
        assert data[1].slug == recipe_2.slug  # global and user rating == 4
        assert data[2].slug == recipe_3.slug  # global and user rating == 3

    pq = PaginationQuery(page=1, per_page=-1, order_by="rating", order_direction=OrderDirection.asc)
    data_1 = repo.by_user(user_1.user_id).page_all(pq).items
    data_2 = repo.by_user(user_2.user_id).page_all(pq).items
    for data in [data_1, data_2]:
        assert len(data) == 3
        assert data[0].slug == recipe_3.slug  # global and user rating == 3
        assert data[1].slug == recipe_2.slug  # global and user rating == 4
        assert data[2].slug == recipe_1.slug  # global and user rating == 5

    # set rating for one recipe for user_2 and confirm user_2 sees the correct order and user_1's order is unchanged
    database.user_ratings.create(
        UserRatingSave(
            user_id=user_2.user_id,
            recipe_id=recipe_1.id,
            rating=3.5,
        )
    )

    pq = PaginationQuery(page=1, per_page=-1, order_by="rating", order_direction=OrderDirection.desc)
    data_1 = repo.by_user(user_1.user_id).page_all(pq).items
    data_2 = repo.by_user(user_2.user_id).page_all(pq).items

    assert len(data_1) == 3
    assert data_1[0].slug == recipe_1.slug  # user rating == 5
    assert data_1[1].slug == recipe_2.slug  # user rating == 4
    assert data_1[2].slug == recipe_3.slug  # user rating == 3

    assert len(data_2) == 3
    assert data_2[0].slug == recipe_2.slug  # global rating == 4
    assert data_2[1].slug == recipe_1.slug  # user rating == 3.5
    assert data_2[2].slug == recipe_3.slug  # user rating == 3

    pq = PaginationQuery(page=1, per_page=-1, order_by="rating", order_direction=OrderDirection.asc)
    data_1 = repo.by_user(user_1.user_id).page_all(pq).items
    data_2 = repo.by_user(user_2.user_id).page_all(pq).items

    assert len(data_1) == 3
    assert data_1[0].slug == recipe_3.slug  # global and user rating == 3
    assert data_1[1].slug == recipe_2.slug  # global and user rating == 4
    assert data_1[2].slug == recipe_1.slug  # global and user rating == 5

    assert len(data_2) == 3
    assert data_2[0].slug == recipe_3.slug  # user rating == 3
    assert data_2[1].slug == recipe_1.slug  # user rating == 3.5
    assert data_2[2].slug == recipe_2.slug  # global rating == 4

    # verify public users see only global ratings
    database.user_ratings.create(
        UserRatingSave(
            user_id=user_2.user_id,
            recipe_id=recipe_2.id,
            rating=1,
        )
    )

    pq = PaginationQuery(page=1, per_page=-1, order_by="rating", order_direction=OrderDirection.desc)
    data = database.recipes.page_all(pq).items

    assert len(data) == 3
    assert data[0].slug == recipe_1.slug  # global rating == 4.25 (avg of 5 and 3.5)
    assert data[1].slug == recipe_3.slug  # global rating == 3
    assert data[2].slug == recipe_2.slug  # global rating == 2.5 (avg of 4 and 1)

    pq = PaginationQuery(page=1, per_page=-1, order_by="rating", order_direction=OrderDirection.asc)
    data = database.recipes.page_all(pq).items

    assert len(data) == 3
    assert data[0].slug == recipe_2.slug  # global rating == 2.5 (avg of 4 and 1)
    assert data[1].slug == recipe_3.slug  # global rating == 3
    assert data[2].slug == recipe_1.slug  # global rating == 4.25 (avg of 5 and 3.5)


def test_recipe_update_preserves_identity_when_omitted(unique_user: TestUser):
    # A client (e.g. a hand-edited JSON import) may omit or null id/user_id/household_id/group_id.
    # update() must always preserve these from the existing DB entry rather than erroring.
    database = unique_user.repos
    recipe = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=random_string(),
        )
    )

    new_name = random_string()
    payload = {
        "name": new_name,
        "id": None,
        "user_id": None,
        "household_id": None,
        "group_id": None,
    }

    updated_recipe = database.recipes.update(recipe.slug, payload)

    assert updated_recipe.id == recipe.id
    assert updated_recipe.user_id == recipe.user_id
    assert updated_recipe.household_id == recipe.household_id
    assert str(updated_recipe.group_id) == unique_user.group_id
    assert updated_recipe.name == new_name


def test_recipe_update_rejects_cross_group_organizer_id(unique_user: TestUser, unique_local_group_id: str):
    # Regression test for the CHANGES_REQUESTED security fix on PR #7785:
    # a client-supplied organizer id belonging to a *different* group must never be
    # accepted as-is (it would force-overwrite that organizer's group_id to the caller's
    # group). It should instead be treated as not-found and resolved/created by name.
    database = unique_user.repos
    foreign_repos = get_repositories(database.session, group_id=UUID(unique_local_group_id), household_id=None)

    foreign_tag = foreign_repos.tags.create(TagSave(group_id=UUID(unique_local_group_id), name=random_string()))
    foreign_category = foreign_repos.categories.create(
        CategorySave(group_id=UUID(unique_local_group_id), name=random_string())
    )
    foreign_tool = foreign_repos.tools.create(ToolSave(group_id=UUID(unique_local_group_id), name=random_string()))

    recipe = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=random_string(),
        )
    )

    new_tag_name = random_string()
    new_cat_name = random_string()
    new_tool_name = random_string()

    payload = {
        "name": recipe.name,
        "tags": [{"id": str(foreign_tag.id), "name": new_tag_name}],
        "recipe_category": [{"id": str(foreign_category.id), "name": new_cat_name}],
        "tools": [{"id": str(foreign_tool.id), "name": new_tool_name}],
    }

    updated_recipe = database.recipes.update(recipe.slug, payload)

    # None of the foreign organizer ids were accepted...
    assert updated_recipe.tags[0].id != foreign_tag.id
    assert updated_recipe.recipe_category[0].id != foreign_category.id
    assert updated_recipe.tools[0].id != foreign_tool.id

    # ...and each was resolved/created by name in the *caller's* group instead.
    assert str(updated_recipe.tags[0].group_id) == unique_user.group_id
    assert updated_recipe.tags[0].name == new_tag_name
    assert str(updated_recipe.recipe_category[0].group_id) == unique_user.group_id
    assert updated_recipe.recipe_category[0].name == new_cat_name
    assert str(updated_recipe.tools[0].group_id) == unique_user.group_id
    assert updated_recipe.tools[0].name == new_tool_name

    # The foreign group's organizers themselves were left untouched.
    assert foreign_repos.tags.get_one(foreign_tag.id).group_id == UUID(unique_local_group_id)
    assert foreign_repos.categories.get_one(foreign_category.id).group_id == UUID(unique_local_group_id)
    assert foreign_repos.tools.get_one(foreign_tool.id).group_id == UUID(unique_local_group_id)


@pytest.mark.parametrize("route", ["patch", "update"])
def test_recipe_inject_organizer_group_id(unique_user: TestUser, route: str):
    # Regression test for #6802 - Ensure explicit group_id injection works for new organizers
    database = unique_user.repos
    recipe = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=random_string(),
        )
    )

    new_tag_name = random_string()
    new_cat_name = random_string()
    new_tool_name = random_string()

    patch_data = RecipeDraft(
        name=recipe.name,
        tags=[new_tag_name],
        recipe_category=[new_cat_name],
        tools=[{"id": uuid4(), "name": new_tool_name, "slug": new_tool_name}],
    )

    # This should not raise IntegrityError or TypeError
    update_func = database.recipes.patch if route == "patch" else database.recipes.update
    if route == "patch":
        updated_recipe = update_func(recipe.slug, patch_data.model_dump(exclude_unset=True))
    elif route == "update":
        updated_recipe = update_func(recipe.slug, patch_data.model_dump(exclude_unset=True))

    assert updated_recipe

    assert updated_recipe.tags
    assert len(updated_recipe.tags) == 1
    assert updated_recipe.tags[0].name == new_tag_name

    assert updated_recipe.recipe_category
    assert len(updated_recipe.recipe_category) == 1
    assert updated_recipe.recipe_category[0].name == new_cat_name

    assert updated_recipe.tools
    assert len(updated_recipe.tools) == 1
    assert updated_recipe.tools[0].name == new_tool_name


def test_recipe_note_step_references(unique_user: TestUser) -> None:
    """Note references on a step round-trip through save and load."""
    from mealie.schema.recipe.recipe_notes import RecipeNote
    from mealie.schema.recipe.recipe_step import NoteReference, RecipeStep

    database = unique_user.repos

    # Create a recipe with one note
    recipe = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=random_string(),
            notes=[RecipeNote(title="my note", text="note body")],
            recipe_instructions=[RecipeStep(text="step one", note_references=[])],
        )
    )

    # Get the note reference_id from the saved recipe
    assert recipe.notes, "expected at least one note"
    reference_id = recipe.notes[0].reference_id
    assert reference_id is not None

    # Update the step to reference the note
    recipe.recipe_instructions[0].note_references = [NoteReference(reference_id=reference_id)]
    updated = database.recipes.update(recipe.slug, recipe)

    # Assert the reference survived the round-trip
    assert updated.recipe_instructions is not None
    step = updated.recipe_instructions[0]
    assert len(step.note_references) == 1
    assert step.note_references[0].reference_id == reference_id


def test_recipe_create_keeps_provided_id(unique_user: TestUser) -> None:
    recipe_id = uuid4()
    recipe = unique_user.repos.recipes.create(
        RecipeDraft(
            id=recipe_id,
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=random_string(),
        )
    )

    assert recipe.id == recipe_id


def test_recipe_update_ignores_id_in_payload(unique_user: TestUser) -> None:
    database = unique_user.repos
    recipe = database.recipes.create(
        RecipeDraft(
            user_id=unique_user.user_id,
            group_id=unique_user.group_id,
            name=random_string(),
        )
    )

    updated = database.recipes.update(recipe.slug, recipe.model_copy(update={"id": None, "description": "changed"}))

    assert updated.id == recipe.id
    assert updated.description == "changed"


def test_recipe_repo_count_all(
    unique_db: AllRepositories, unfiltered_database: AllRepositories, unique_ids: tuple[str, str, str]
):
    group_id, household_id, user_id = unique_ids
    for _ in range(2):
        unique_db.recipes.create(RecipeDraft(group_id=group_id, user_id=user_id, name=random_string()))

    # group_id is a column on recipes, household_id is an association proxy through the user
    assert unfiltered_database.recipes.count_all("group_id", UUID(group_id)) == 2
    assert unfiltered_database.recipes.count_all("household_id", UUID(household_id)) == 2
    assert unfiltered_database.recipes.count_all("household_id", uuid4()) == 0
