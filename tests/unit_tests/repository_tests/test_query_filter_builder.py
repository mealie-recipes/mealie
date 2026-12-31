import pytest
import sqlalchemy as sa

from mealie.db.models.recipe.ingredient import IngredientFoodModel
from mealie.db.models.recipe.recipe import RecipeModel
from mealie.db.models.users.users import LongLiveToken, User
from mealie.services.query_filter.builder import (
    LogicalOperator,
    NonFilterableValueError,
    QueryFilterBuilder,
    QueryFilterBuilderComponent,
    QueryFilterJSON,
    QueryFilterJSONPart,
    RelationalKeyword,
    RelationalOperator,
)


def test_query_filter_builder_json():
    qf = (
        '(( (name = "my-recipe") AND is_active = TRUE) AND tags.name CONTAINS ALL ["tag1","tag2"]) '
        'OR (name="my-other-recipe" AND (count=1 OR count=2) )'
    )
    builder = QueryFilterBuilder(qf)
    assert builder.as_json_model() == QueryFilterJSON(
        parts=[
            QueryFilterJSONPart(
                left_parenthesis="(((",
                attribute_name="name",
                relational_operator=RelationalOperator.EQ,
                value="my-recipe",
                right_parenthesis=")",
            ),
            QueryFilterJSONPart(
                logical_operator=LogicalOperator.AND,
                attribute_name="is_active",
                relational_operator=RelationalOperator.EQ,
                value="TRUE",
                right_parenthesis=")",
            ),
            QueryFilterJSONPart(
                logical_operator=LogicalOperator.AND,
                attribute_name="tags.name",
                relational_operator=RelationalKeyword.CONTAINS_ALL,
                value=["tag1", "tag2"],
                right_parenthesis=")",
            ),
            QueryFilterJSONPart(
                logical_operator=LogicalOperator.OR,
                left_parenthesis="(",
                attribute_name="name",
                relational_operator=RelationalOperator.EQ,
                value="my-other-recipe",
            ),
            QueryFilterJSONPart(
                logical_operator=LogicalOperator.AND,
                left_parenthesis="(",
                attribute_name="count",
                relational_operator=RelationalOperator.EQ,
                value="1",
            ),
            QueryFilterJSONPart(
                logical_operator=LogicalOperator.OR,
                attribute_name="count",
                relational_operator=RelationalOperator.EQ,
                value="2",
                right_parenthesis="))",
            ),
        ]
    )


def test_query_filter_builder_json_uses_raw_value():
    qf = "last_made <= $NOW-30d"
    builder = QueryFilterBuilder(qf)
    assert builder.as_json_model() == QueryFilterJSON(
        parts=[
            QueryFilterJSONPart(
                attribute_name="last_made",
                relational_operator=RelationalOperator.LTE,
                value="$NOW-30d",
            ),
        ]
    )


# ---------------------------------------------------------------------------
# FilterableColumn tests
# ---------------------------------------------------------------------------


def test_non_filterable_field_user_password_raises():
    """Filtering on User.password (plain Mapped, not FilterableColumn) should raise ValueError."""
    with pytest.raises(NonFilterableValueError):
        QueryFilterBuilder.get_model_and_model_attr_from_attr_string("password", User)


def test_non_filterable_field_user_email_raises():
    """Filtering on User.email (plain Mapped, not FilterableColumn) should raise ValueError."""
    with pytest.raises(NonFilterableValueError):
        QueryFilterBuilder.get_model_and_model_attr_from_attr_string("email", User)


def test_non_filterable_field_long_live_token_raises():
    """Filtering on LongLiveToken.token (plain Mapped, not FilterableColumn) should raise ValueError."""
    with pytest.raises(NonFilterableValueError):
        QueryFilterBuilder.get_model_and_model_attr_from_attr_string("token", LongLiveToken)


def test_filterable_field_does_not_raise():
    """Filtering on a FilterableColumn field should not raise."""
    model, attr = QueryFilterBuilder.get_model_and_model_attr_from_attr_string("full_name", User)
    assert model is User
    assert attr is User.full_name


# ---------------------------------------------------------------------------
# Relationship traversal tests
# ---------------------------------------------------------------------------


def test_deep_traversal_to_filterable_field_works():
    """Traversing a relationship to a FilterableColumn field should succeed."""
    model, attr = QueryFilterBuilder.get_model_and_model_attr_from_attr_string("user.full_name", RecipeModel)
    assert model is User
    assert attr is User.full_name


def test_deep_traversal_to_non_filterable_field_raises():
    """Traversing a relationship to a plain Mapped field should raise ValueError."""
    with pytest.raises(NonFilterableValueError):
        QueryFilterBuilder.get_model_and_model_attr_from_attr_string("user.email", RecipeModel)


def test_deep_traversal_user_password_raises():
    """Traversing RecipeModel.user.password should raise ValueError."""
    with pytest.raises(NonFilterableValueError):
        QueryFilterBuilder.get_model_and_model_attr_from_attr_string("user.password", RecipeModel)


def test_filter_query_user_email_raises():
    """filter_query on user.email should raise ValueError."""
    query = sa.select(RecipeModel)
    builder = QueryFilterBuilder('user.email = "test@example.com"')
    with pytest.raises(NonFilterableValueError):
        builder.filter_query(query, RecipeModel)


def test_filter_query_user_password_raises():
    """filter_query on user.password should raise ValueError."""
    query = sa.select(RecipeModel)
    builder = QueryFilterBuilder('user.password = "secret"')
    with pytest.raises(NonFilterableValueError):
        builder.filter_query(query, RecipeModel)


def test_association_proxy_resolving_to_filterable_field_works():
    """Single-hop association proxy (e.g. household_id) resolving to a FilterableColumn should succeed."""
    model, attr = QueryFilterBuilder.get_model_and_model_attr_from_attr_string("household_id", RecipeModel)
    assert model is User
    assert attr is User.household_id


def test_deep_traversal_to_food_label_works():
    """Traversing recipe -> ingredient -> food to a food's label should succeed."""
    model, attr = QueryFilterBuilder.get_model_and_model_attr_from_attr_string(
        "recipe_ingredient.food.label_id", RecipeModel
    )
    assert model is IngredientFoodModel
    assert attr is IngredientFoodModel.label_id


def test_filter_query_by_food_label_joins_through_ingredients():
    """Filtering recipes by food label should join recipes -> ingredients -> foods."""
    label_id = "a5f1c6d2-0000-4000-8000-000000000001"
    builder = QueryFilterBuilder(f'recipe_ingredient.food.label_id IN ["{label_id}"]')
    query = builder.filter_query(sa.select(RecipeModel.id), RecipeModel)

    sql = " ".join(str(query.compile(compile_kwargs={"literal_binds": True})).split())
    # The builder correlates through the relationship chain with EXISTS rather than joining, so a
    # recipe comes back once no matter how many of its ingredients carry the label.
    assert "EXISTS (SELECT 1 FROM recipes_ingredients" in sql
    assert "recipes.id = recipes_ingredients.recipe_id" in sql
    assert "EXISTS (SELECT 1 FROM ingredient_foods" in sql
    assert "ingredient_foods.id = recipes_ingredients.food_id" in sql
    assert "ingredient_foods.label_id IN" in sql


def test_filter_query_excluding_food_label_excludes_the_whole_recipe():
    """
    Excluding a food label must exclude recipes containing any matching ingredient, rather than
    matching recipes that merely contain some other ingredient.
    """
    label_id = "a5f1c6d2-0000-4000-8000-000000000001"
    builder = QueryFilterBuilder(f'recipe_ingredient.food.label_id NOT IN ["{label_id}"]')
    query = builder.filter_query(sa.select(RecipeModel.id), RecipeModel)

    sql = " ".join(str(query.compile(compile_kwargs={"literal_binds": True})).split())
    # NOT wraps the whole correlated EXISTS, so the recipe drops out as soon as one of its
    # ingredients carries the label, rather than being matched on its other ingredients.
    assert "NOT (EXISTS (SELECT 1 FROM recipes_ingredients" in sql
    assert "ingredient_foods.label_id IN" in sql


@pytest.mark.parametrize(
    ("query_filter", "expected_operator", "expected_values"),
    [
        ('name IN ["Soup, Salad"]', RelationalKeyword.IN, ["Soup, Salad"]),
        ('name NOT IN ["Soup, Salad"]', RelationalKeyword.NOT_IN, ["Soup, Salad"]),
        ('name IN ["Soup", "Salad"]', RelationalKeyword.IN, ["Soup", "Salad"]),
        (
            'name IN ["Chicken, Rice", "Pasta"]',
            RelationalKeyword.IN,
            ["Chicken, Rice", "Pasta"],
        ),
    ],
)
def test_query_filter_builder_preserves_commas_in_quoted_list_values(
    query_filter: str,
    expected_operator: RelationalKeyword,
    expected_values: list[str],
):
    builder = QueryFilterBuilder(query_filter)

    parsed_filter = builder.as_json_model()

    assert len(parsed_filter.parts) == 1
    assert parsed_filter.parts[0].relational_operator == expected_operator
    assert parsed_filter.parts[0].value == expected_values


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("TRUE", True),
        ("yes", True),
        ("on", True),
        ("1", True),
        ("FALSE", False),
        ("no", False),
        ("off", False),
        ("0", False),
    ],
)
def test_query_filter_builder_boolean_values(value, expected):
    component = QueryFilterBuilderComponent("checked", RelationalOperator.EQ, value)
    assert component.validate(sa.Boolean()) is expected


@pytest.mark.parametrize("value", ["banana", "ture", "2", ""])
def test_query_filter_builder_rejects_invalid_boolean_values(value):
    component = QueryFilterBuilderComponent("checked", RelationalOperator.EQ, value)
    with pytest.raises(ValueError, match="invalid boolean"):
        component.validate(sa.Boolean())
