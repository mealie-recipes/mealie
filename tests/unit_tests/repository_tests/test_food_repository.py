from uuid import UUID

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import NoResultFound

from mealie.db.models.recipe.ingredient import IngredientFoodSubstitutionModel, RecipeIngredientModel
from mealie.schema.household.group_shopping_list import ShoppingListItemCreate, ShoppingListSave
from mealie.schema.recipe.recipe import RecipeDraft, RecipeOut
from mealie.schema.recipe.recipe_ingredient import (
    IngredientFoodAliasCreate,
    IngredientFoodOut,
    IngredientFoodSave,
    IngredientFoodSubstitutionCreate,
    RecipeIngredient,
    RecipeIngredientSubstitution,
)
from mealie.schema.recipe.recipe_settings import RecipeSettings
from mealie.schema.response.pagination import PaginationQuery
from tests.utils.factories import random_string
from tests.utils.fixture_schemas import TestUser


def test_food_merger(unique_user: TestUser):
    recipe: RecipeOut | None = None
    database = unique_user.repos
    slug1 = random_string(10)

    food_1 = database.ingredient_foods.create(
        IngredientFoodSave(
            name=random_string(10),
            group_id=unique_user.group_id,
        )
    )

    food_2 = database.ingredient_foods.create(
        IngredientFoodSave(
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
                RecipeIngredient(note="", food=food_1),  # type: ignore
                RecipeIngredient(note="", food=food_2),  # type: ignore
            ],
        )  # type: ignore
    )

    # Santiy check make sure recipe got created
    assert recipe.id is not None

    for ing in recipe.recipe_ingredient:
        assert ing.food.id in [food_1.id, food_2.id]  # type: ignore

    database.ingredient_foods.merge(food_2.id, food_1.id)

    recipe = database.recipes.get_one(recipe.slug)
    assert recipe

    for ingredient in recipe.recipe_ingredient:
        assert ingredient.food.id == food_1.id  # type: ignore


def test_food_merger_with_shopping_list_reference(unique_user: TestUser):
    """Merging a food that a shopping list item points at should move the reference, not fail."""
    database = unique_user.repos

    food_1 = database.ingredient_foods.create(IngredientFoodSave(name=random_string(10), group_id=unique_user.group_id))
    food_2 = database.ingredient_foods.create(IngredientFoodSave(name=random_string(10), group_id=unique_user.group_id))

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
            food_id=food_2.id,
        )
    )

    database.ingredient_foods.merge(food_2.id, food_1.id)

    updated_item = database.group_shopping_list_item.get_one(item.id)
    assert updated_item
    assert updated_item.food_id == food_1.id


def create_food_with_substitutions(user: TestUser, *, substitutions=None) -> IngredientFoodOut:
    return user.repos.ingredient_foods.create(
        IngredientFoodSave(
            name=random_string(10),
            group_id=user.group_id,
            substitutions=substitutions or [],
        )
    )


def substitution_pairs(user: TestUser, food_id) -> set[tuple]:
    """The (substitute food id, note) pairs currently stored against a food."""

    food = user.repos.ingredient_foods.get_one(food_id)
    assert food
    return {(sub.substitute_food_id, sub.note) for sub in food.substitutions}


def count_edges_touching(user: TestUser, food_id) -> int:
    stmt = (
        sa.select(sa.func.count())
        .select_from(IngredientFoodSubstitutionModel)
        .where(
            sa.or_(
                IngredientFoodSubstitutionModel.food_id == food_id,
                IngredientFoodSubstitutionModel.substitute_food_id == food_id,
            )
        )
    )
    return user.repos.session.execute(stmt).scalar_one()


def test_food_merger_moves_outbound_substitutions(unique_user: TestUser):
    """`from -> S` becomes `to -> S`, rather than being deleted along with the merged-away food."""

    target = create_food_with_substitutions(unique_user)
    substitute = create_food_with_substitutions(unique_user)
    source = create_food_with_substitutions(
        unique_user, substitutions=[IngredientFoodSubstitutionCreate(substitute_food_id=substitute.id)]
    )

    unique_user.repos.ingredient_foods.merge(source.id, target.id)

    assert substitution_pairs(unique_user, target.id) == {(substitute.id, None)}


def test_food_merger_repoints_inbound_substitutions(unique_user: TestUser):
    """`X -> from` becomes `X -> to`, or it is left pointing at a food that no longer exists."""

    target = create_food_with_substitutions(unique_user)
    source = create_food_with_substitutions(unique_user)
    referrer = create_food_with_substitutions(
        unique_user, substitutions=[IngredientFoodSubstitutionCreate(substitute_food_id=source.id)]
    )

    unique_user.repos.ingredient_foods.merge(source.id, target.id)

    assert substitution_pairs(unique_user, referrer.id) == {(target.id, None)}


def test_food_merger_drops_resulting_self_edges(unique_user: TestUser):
    """
    `from -> to` and `to -> from` both collapse into `to -> to` once the foods are one. This is
    the case a naive implementation ships broken.
    """

    target = create_food_with_substitutions(unique_user)
    source = create_food_with_substitutions(
        unique_user, substitutions=[IngredientFoodSubstitutionCreate(substitute_food_id=target.id)]
    )
    unique_user.repos.ingredient_foods.update(
        target.id,
        IngredientFoodSave(
            id=target.id,
            name=target.name,
            group_id=unique_user.group_id,
            substitutions=[IngredientFoodSubstitutionCreate(substitute_food_id=source.id)],
        ),
    )

    unique_user.repos.ingredient_foods.merge(source.id, target.id)

    assert substitution_pairs(unique_user, target.id) == set()
    assert count_edges_touching(unique_user, target.id) == 0


def test_food_merger_collapses_duplicate_substitutions(unique_user: TestUser):
    """Repointing must not produce a second `to -> S` and violate the unique constraint."""

    substitute = create_food_with_substitutions(unique_user)
    target = create_food_with_substitutions(
        unique_user, substitutions=[IngredientFoodSubstitutionCreate(substitute_food_id=substitute.id, note="keep me")]
    )
    source = create_food_with_substitutions(
        unique_user, substitutions=[IngredientFoodSubstitutionCreate(substitute_food_id=substitute.id, note="drop me")]
    )

    unique_user.repos.ingredient_foods.merge(source.id, target.id)

    assert substitution_pairs(unique_user, target.id) == {(substitute.id, "keep me")}


def test_food_merger_keeps_note_only_substitutions(unique_user: TestUser):
    """Note-only substitutions carry no food reference, so nothing about a merge can invalidate them."""

    target = create_food_with_substitutions(unique_user)
    source = create_food_with_substitutions(
        unique_user,
        substitutions=[
            IngredientFoodSubstitutionCreate(note="water and a bouillon cube"),
            IngredientFoodSubstitutionCreate(note="half butter half applesauce"),
        ],
    )

    unique_user.repos.ingredient_foods.merge(source.id, target.id)

    assert substitution_pairs(unique_user, target.id) == {
        (None, "water and a bouillon cube"),
        (None, "half butter half applesauce"),
    }


def test_food_delete_leaves_no_orphaned_substitutions(unique_user: TestUser):
    """Deleting a food must clean up substitutions in both directions, not just the ones it owns."""

    substitute = create_food_with_substitutions(unique_user)
    doomed = create_food_with_substitutions(
        unique_user,
        substitutions=[
            IngredientFoodSubstitutionCreate(substitute_food_id=substitute.id),
            IngredientFoodSubstitutionCreate(note="a textual workaround"),
        ],
    )
    referrer = create_food_with_substitutions(
        unique_user, substitutions=[IngredientFoodSubstitutionCreate(substitute_food_id=doomed.id)]
    )

    unique_user.repos.ingredient_foods.delete(doomed.id)

    assert count_edges_touching(unique_user, doomed.id) == 0
    assert substitution_pairs(unique_user, referrer.id) == set()
    assert substitution_pairs(unique_user, substitute.id) == set()


def create_recipe_with_ingredient(
    user: TestUser, food: IngredientFoodOut | None, substitute_food_ids: list | None = None
) -> RecipeOut:
    return user.repos.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=user.user_id,
            group_id=UUID(user.group_id),
            recipe_ingredient=[
                RecipeIngredient(
                    note="",
                    food=food,  # type: ignore
                    substitutions=[
                        RecipeIngredientSubstitution(substitute_food_id=food_id)
                        for food_id in substitute_food_ids or []
                    ],
                )
            ],
        )  # type: ignore
    )


def recipe_substitute_ids(user: TestUser, recipe: RecipeOut) -> list:
    """The substitute food ids stored against the recipe's only ingredient."""

    stored = user.repos.recipes.get_one(recipe.slug)
    assert stored
    return [sub.substitute_food_id for sub in stored.recipe_ingredient[0].substitutions]


def test_food_delete_removes_recipe_substitutions(unique_user: TestUser):
    """
    A food used only as a recipe-level substitute is still a reference. Left behind it points at
    a row that is gone, which renders as an empty substitutions popover and breaks the delete
    outright on Postgres, where the foreign key is enforced.
    """

    food = create_food_with_substitutions(unique_user)
    doomed = create_food_with_substitutions(unique_user)
    recipe = create_recipe_with_ingredient(unique_user, food, [doomed.id])

    assert recipe_substitute_ids(unique_user, recipe) == [doomed.id]

    unique_user.repos.ingredient_foods.delete(doomed.id)

    assert recipe_substitute_ids(unique_user, recipe) == []


def test_food_merger_repoints_recipe_substitutions(unique_user: TestUser):
    """`ingredient -> from` becomes `ingredient -> to`, rather than dying with the merged-away food."""

    food = create_food_with_substitutions(unique_user)
    target = create_food_with_substitutions(unique_user)
    source = create_food_with_substitutions(unique_user)
    recipe = create_recipe_with_ingredient(unique_user, food, [source.id])

    unique_user.repos.ingredient_foods.merge(source.id, target.id)

    assert recipe_substitute_ids(unique_user, recipe) == [target.id]


def test_food_merger_drops_resulting_recipe_self_substitutions(unique_user: TestUser):
    """
    An ingredient calling for one of the two foods and substituting the other ends up telling the
    reader to replace a food with itself, in both directions.
    """

    target = create_food_with_substitutions(unique_user)
    source = create_food_with_substitutions(unique_user)
    substituting_source = create_recipe_with_ingredient(unique_user, target, [source.id])
    substituting_target = create_recipe_with_ingredient(unique_user, source, [target.id])

    unique_user.repos.ingredient_foods.merge(source.id, target.id)

    assert recipe_substitute_ids(unique_user, substituting_source) == []
    assert recipe_substitute_ids(unique_user, substituting_target) == []


def test_food_merger_collapses_duplicate_recipe_substitutions(unique_user: TestUser):
    """Repointing must not leave the same substitute listed twice on one ingredient."""

    food = create_food_with_substitutions(unique_user)
    target = create_food_with_substitutions(unique_user)
    source = create_food_with_substitutions(unique_user)
    recipe = create_recipe_with_ingredient(unique_user, food, [target.id, source.id])

    unique_user.repos.ingredient_foods.merge(source.id, target.id)

    assert recipe_substitute_ids(unique_user, recipe) == [target.id]


def test_food_listing_query_count_does_not_grow_with_foods(unique_user: TestUser):
    """Aliases are loaded with the page, not one query per food (N+1)."""

    repo = unique_user.repos.ingredient_foods

    created: set = set()

    def add_foods(n: int):
        for _ in range(n):
            created.add(
                repo.create(
                    IngredientFoodSave(
                        name=random_string(10),
                        group_id=unique_user.group_id,
                        aliases=[IngredientFoodAliasCreate(name=random_string(10))],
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
        assert all(food.aliases for food in page.items if food.id in created)
        return len(statements)

    add_foods(3)
    few = statements_to_list_all()
    add_foods(12)
    assert statements_to_list_all() == few


def test_food_merger_moves_aliases(unique_user: TestUser):
    database = unique_user.repos
    target_name = random_string(10)
    new_alias = random_string(10)
    shared_alias = random_string(10)

    source = database.ingredient_foods.create(
        IngredientFoodSave(
            name=random_string(10),
            group_id=unique_user.group_id,
            aliases=[
                IngredientFoodAliasCreate(name=new_alias),
                IngredientFoodAliasCreate(name=f" {shared_alias.upper()} "),
                IngredientFoodAliasCreate(name=target_name.upper()),
            ],
        )
    )
    target = database.ingredient_foods.create(
        IngredientFoodSave(
            name=target_name,
            group_id=unique_user.group_id,
            aliases=[IngredientFoodAliasCreate(name=shared_alias)],
        )
    )

    merged = database.ingredient_foods.merge(source.id, target.id)

    assert merged
    assert sorted(alias.name for alias in merged.aliases) == sorted([shared_alias, new_alias])
    assert database.ingredient_foods.get_one(source.id) is None


def test_food_merger_moves_households_with_ingredient_food(unique_user: TestUser, h2_user: TestUser):
    database = unique_user.repos
    household_slug = database.households.get_one(unique_user.household_id).slug  # type: ignore
    h2_household_slug = database.households.get_one(h2_user.household_id).slug  # type: ignore

    source = database.ingredient_foods.create(
        IngredientFoodSave(
            name=random_string(10),
            group_id=unique_user.group_id,
            households_with_ingredient_food=[household_slug, h2_household_slug],
        )
    )
    target = database.ingredient_foods.create(
        IngredientFoodSave(
            name=random_string(10),
            group_id=unique_user.group_id,
            households_with_ingredient_food=[household_slug],
        )
    )

    merged = database.ingredient_foods.merge(source.id, target.id)

    assert merged
    assert sorted(merged.households_with_ingredient_food) == sorted([household_slug, h2_household_slug])


def test_food_merger_ignores_food_from_another_group(unique_user: TestUser, g2_user: TestUser):
    alias = random_string(10)
    other_food = g2_user.repos.ingredient_foods.create(
        IngredientFoodSave(
            name=random_string(10),
            group_id=g2_user.group_id,
            aliases=[IngredientFoodAliasCreate(name=alias)],
        )
    )
    target = unique_user.repos.ingredient_foods.create(
        IngredientFoodSave(name=random_string(10), group_id=unique_user.group_id)
    )

    with pytest.raises(NoResultFound):
        unique_user.repos.ingredient_foods.merge(other_food.id, target.id)

    unchanged_target = unique_user.repos.ingredient_foods.get_one(target.id)
    unchanged_other_food = g2_user.repos.ingredient_foods.get_one(other_food.id)
    assert unchanged_target and unchanged_target.aliases == []
    assert unchanged_other_food and [a.name for a in unchanged_other_food.aliases] == [alias]


@pytest.mark.parametrize("note", [None, "finely chopped"])
def test_food_delete_moves_name_to_notes(unique_user: TestUser, h2_user: TestUser, note: str | None):
    """Recipes and shopping lists of every household keep the name of a deleted food as text."""

    food = create_food_with_substitutions(unique_user)
    expected_note = f"{food.name} {note}" if note else food.name

    recipe = h2_user.repos.recipes.create(
        RecipeDraft(
            name=random_string(10),
            user_id=h2_user.user_id,
            group_id=UUID(h2_user.group_id),
            settings=RecipeSettings(locked=True),
            recipe_ingredient=[RecipeIngredient(note=note, food=food)],  # type: ignore
        )  # type: ignore
    )
    items = []
    for user in (unique_user, h2_user):
        shopping_list = user.repos.group_shopping_lists.create(
            ShoppingListSave(name=random_string(10), group_id=user.group_id, user_id=user.user_id)
        )
        item = user.repos.group_shopping_list_item.create(
            ShoppingListItemCreate(shopping_list_id=shopping_list.id, food_id=food.id, note=note)
        )
        items.append((user, item.id))

    unique_user.repos.ingredient_foods.delete(food.id)

    for user, item_id in items:
        updated_item = user.repos.group_shopping_list_item.get_one(item_id)
        assert updated_item
        assert updated_item.food_id is None
        assert updated_item.note == expected_note

    ingredient = unique_user.repos.session.execute(
        sa.select(RecipeIngredientModel).filter_by(recipe_id=recipe.id)
    ).scalar_one()
    assert ingredient.food_id is None
    assert ingredient.note == expected_note
    assert ingredient.note_normalized == RecipeIngredientModel.normalize(expected_note)
