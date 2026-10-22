import random
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from mealie.schema.recipe.recipe import RecipeDraft, RecipeOut
from mealie.schema.user.user import UserRatingUpdate
from tests.utils import api_routes
from tests.utils.factories import random_bool, random_int, random_string
from tests.utils.fixture_schemas import TestUser


def random_half_star_rating() -> float:
    """Random rating between 1 and 5 in half-star steps, matching what the API stores"""
    return random.randint(2, 10) / 2


@pytest.fixture(scope="function")
def recipes(user_tuple: tuple[TestUser, TestUser]) -> Generator[list[RecipeOut]]:
    unique_user = random.choice(user_tuple)
    database = unique_user.repos
    recipes_repo = database.recipes

    recipes: list[RecipeOut] = []
    for _ in range(random_int(10, 20)):
        slug = random_string()
        recipes.append(
            recipes_repo.create(
                RecipeDraft(
                    user_id=unique_user.user_id,
                    group_id=unique_user.group_id,
                    name=slug,
                    slug=slug,
                )
            )
        )

    yield recipes
    for recipe in recipes:
        try:
            recipes_repo.delete(recipe.id, match_key="id")
        except Exception:
            pass


@pytest.mark.parametrize("use_self_route", [True, False])
def test_user_recipe_favorites(
    api_client: TestClient, user_tuple: tuple[TestUser, TestUser], recipes: list[RecipeOut], use_self_route: bool
):
    # we use two different users because pytest doesn't support function-scopes within parametrized tests
    if use_self_route:
        unique_user = user_tuple[0]
    else:
        unique_user = user_tuple[1]

    response = api_client.get(api_routes.users_id_favorites(unique_user.user_id), headers=unique_user.token)

    recipes_to_favorite = random.sample(recipes, random_int(5, len(recipes)))

    # add favorites
    for recipe in recipes_to_favorite:
        response = api_client.post(
            api_routes.users_id_favorites_slug(unique_user.user_id, recipe.slug), headers=unique_user.token
        )
        assert response.status_code == 200

    if use_self_route:
        get_url = api_routes.users_self_favorites
    else:
        get_url = api_routes.users_id_favorites(unique_user.user_id)

    response = api_client.get(get_url, headers=unique_user.token)
    ratings = response.json()["ratings"]

    assert len(ratings) == len(recipes_to_favorite)
    fetched_recipe_ids = {rating["recipeId"] for rating in ratings}
    favorited_recipe_ids = {str(recipe.id) for recipe in recipes_to_favorite}
    assert fetched_recipe_ids == favorited_recipe_ids

    # remove favorites
    recipe_favorites_to_remove = random.sample(recipes_to_favorite, 3)
    for recipe in recipe_favorites_to_remove:
        response = api_client.delete(
            api_routes.users_id_favorites_slug(unique_user.user_id, recipe.slug), headers=unique_user.token
        )
        assert response.status_code == 200

    response = api_client.get(get_url, headers=unique_user.token)
    ratings = response.json()["ratings"]

    assert len(ratings) == len(recipes_to_favorite) - len(recipe_favorites_to_remove)
    fetched_recipe_ids = {rating["recipeId"] for rating in ratings}
    removed_recipe_ids = {str(recipe.id) for recipe in recipe_favorites_to_remove}

    for recipe_id in removed_recipe_ids:
        assert recipe_id not in fetched_recipe_ids
    for recipe_id in fetched_recipe_ids:
        assert recipe_id in favorited_recipe_ids


@pytest.mark.parametrize("add_favorite", [True, False])
def test_set_user_favorite_invalid_recipe_404(
    api_client: TestClient, user_tuple: tuple[TestUser, TestUser], add_favorite: bool
):
    unique_user = random.choice(user_tuple)
    if add_favorite:
        response = api_client.post(
            api_routes.users_id_favorites_slug(unique_user.user_id, random_string()), headers=unique_user.token
        )
    else:
        response = api_client.delete(
            api_routes.users_id_favorites_slug(unique_user.user_id, random_string()), headers=unique_user.token
        )
    assert response.status_code == 404


@pytest.mark.parametrize("use_self_route", [True, False])
def test_set_user_recipe_ratings(
    api_client: TestClient, user_tuple: tuple[TestUser, TestUser], recipes: list[RecipeOut], use_self_route: bool
):
    # we use two different users because pytest doesn't support function-scopes within parametrized tests
    if use_self_route:
        unique_user = user_tuple[0]
    else:
        unique_user = user_tuple[1]

    response = api_client.get(api_routes.users_id_ratings(unique_user.user_id), headers=unique_user.token)
    recipes_to_rate = random.sample(recipes, random_int(8, len(recipes)))

    expected_ratings_by_recipe_id: dict[str, UserRatingUpdate] = {}
    for recipe in recipes_to_rate:
        new_rating = UserRatingUpdate(
            rating=random_half_star_rating(),
        )
        expected_ratings_by_recipe_id[str(recipe.id)] = new_rating
        response = api_client.post(
            api_routes.users_id_ratings_slug(unique_user.user_id, recipe.slug),
            json=new_rating.model_dump(),
            headers=unique_user.token,
        )
        assert response.status_code == 200

    if use_self_route:
        get_url = api_routes.users_self_ratings
    else:
        get_url = api_routes.users_id_ratings(unique_user.user_id)

    response = api_client.get(get_url, headers=unique_user.token)
    ratings = response.json()["ratings"]

    for rating in ratings:
        recipe_id = rating["recipeId"]
        if recipe_id not in expected_ratings_by_recipe_id:
            continue

        assert rating["rating"] == expected_ratings_by_recipe_id.pop(recipe_id).rating
        assert not rating["isFavorite"]

    assert not expected_ratings_by_recipe_id  # we should have popped all of them


def test_set_user_rating_invalid_recipe_404(api_client: TestClient, user_tuple: tuple[TestUser, TestUser]):
    unique_user = random.choice(user_tuple)
    rating = UserRatingUpdate(rating=random_half_star_rating())
    response = api_client.post(
        api_routes.users_id_ratings_slug(unique_user.user_id, random_string()),
        json=rating.model_dump(),
        headers=unique_user.token,
    )
    assert response.status_code == 404


def test_set_rating_and_favorite(
    api_client: TestClient, user_tuple: tuple[TestUser, TestUser], recipes: list[RecipeOut]
):
    unique_user = random.choice(user_tuple)
    recipe = random.choice(recipes)

    rating = UserRatingUpdate(rating=random_half_star_rating(), is_favorite=True)
    response = api_client.post(
        api_routes.users_id_ratings_slug(unique_user.user_id, recipe.slug),
        json=rating.model_dump(),
        headers=unique_user.token,
    )
    assert response.status_code == 200

    response = api_client.get(api_routes.users_self_ratings_recipe_id(recipe.id), headers=unique_user.token)
    data = response.json()
    assert data["recipeId"] == str(recipe.id)
    assert data["rating"] == rating.rating
    assert data["isFavorite"] is True


@pytest.mark.parametrize("favorite_value", [True, False])
def test_set_rating_preserve_favorite(
    api_client: TestClient, user_tuple: tuple[TestUser, TestUser], recipes: list[RecipeOut], favorite_value: bool
):
    initial_rating_value = 1
    updated_rating_value = 5

    unique_user = random.choice(user_tuple)
    recipe = random.choice(recipes)
    rating = UserRatingUpdate(rating=initial_rating_value, is_favorite=favorite_value)
    response = api_client.post(
        api_routes.users_id_ratings_slug(unique_user.user_id, recipe.slug),
        json=rating.model_dump(),
        headers=unique_user.token,
    )
    assert response.status_code == 200

    response = api_client.get(api_routes.users_self_ratings_recipe_id(recipe.id), headers=unique_user.token)
    data = response.json()
    assert data["recipeId"] == str(recipe.id)
    assert data["rating"] == initial_rating_value
    assert data["isFavorite"] == favorite_value

    rating.rating = updated_rating_value
    rating.is_favorite = None  # this should be ignored and the favorite value should be preserved
    response = api_client.post(
        api_routes.users_id_ratings_slug(unique_user.user_id, recipe.slug),
        json=rating.model_dump(),
        headers=unique_user.token,
    )
    assert response.status_code == 200

    response = api_client.get(api_routes.users_self_ratings_recipe_id(recipe.id), headers=unique_user.token)
    data = response.json()
    assert data["recipeId"] == str(recipe.id)
    assert data["rating"] == updated_rating_value
    assert data["isFavorite"] == favorite_value


def test_set_favorite_preserve_rating(
    api_client: TestClient, user_tuple: tuple[TestUser, TestUser], recipes: list[RecipeOut]
):
    rating_value = random_half_star_rating()
    initial_favorite_value = random_bool()

    unique_user = random.choice(user_tuple)
    recipe = random.choice(recipes)
    rating = UserRatingUpdate(rating=rating_value, is_favorite=initial_favorite_value)
    response = api_client.post(
        api_routes.users_id_ratings_slug(unique_user.user_id, recipe.slug),
        json=rating.model_dump(),
        headers=unique_user.token,
    )
    assert response.status_code == 200

    response = api_client.get(api_routes.users_self_ratings_recipe_id(recipe.id), headers=unique_user.token)
    data = response.json()
    assert data["recipeId"] == str(recipe.id)
    assert data["rating"] == rating_value
    assert data["isFavorite"] is initial_favorite_value

    rating.is_favorite = not initial_favorite_value
    rating.rating = None  # this should be ignored and the rating value should be preserved
    response = api_client.post(
        api_routes.users_id_ratings_slug(unique_user.user_id, recipe.slug),
        json=rating.model_dump(),
        headers=unique_user.token,
    )
    assert response.status_code == 200

    response = api_client.get(api_routes.users_self_ratings_recipe_id(recipe.id), headers=unique_user.token)
    data = response.json()
    assert data["recipeId"] == str(recipe.id)
    assert data["rating"] == rating_value
    assert data["isFavorite"] is not initial_favorite_value


def test_set_rating_to_zero(api_client: TestClient, user_tuple: tuple[TestUser, TestUser], recipes: list[RecipeOut]):
    unique_user = random.choice(user_tuple)
    recipe = random.choice(recipes)

    rating_value = random_half_star_rating()
    rating = UserRatingUpdate(rating=rating_value)
    response = api_client.post(
        api_routes.users_id_ratings_slug(unique_user.user_id, recipe.slug),
        json=rating.model_dump(),
        headers=unique_user.token,
    )
    assert response.status_code == 200

    response = api_client.get(api_routes.users_self_ratings_recipe_id(recipe.id), headers=unique_user.token)
    data = response.json()
    assert data["rating"] == rating_value

    rating.rating = 0
    response = api_client.post(
        api_routes.users_id_ratings_slug(unique_user.user_id, recipe.slug),
        json=rating.model_dump(),
        headers=unique_user.token,
    )
    assert response.status_code == 200

    response = api_client.get(api_routes.users_self_ratings_recipe_id(recipe.id), headers=unique_user.token)
    data = response.json()
    assert data["rating"] == 0


def test_delete_recipe_deletes_ratings(
    api_client: TestClient, user_tuple: tuple[TestUser, TestUser], recipes: list[RecipeOut]
):
    unique_user = random.choice(user_tuple)
    database = unique_user.repos
    recipe = random.choice(recipes)
    rating = UserRatingUpdate(rating=random_half_star_rating(), is_favorite=random.choice([True, False, None]))
    response = api_client.post(
        api_routes.users_id_ratings_slug(unique_user.user_id, recipe.slug),
        json=rating.model_dump(),
        headers=unique_user.token,
    )
    assert response.status_code == 200

    response = api_client.get(api_routes.users_self_ratings_recipe_id(recipe.id), headers=unique_user.token)
    assert response.status_code == 200
    assert response.json()

    database.recipes.delete(recipe.id, match_key="id")
    database.session.commit()
    response = api_client.get(api_routes.users_self_ratings_recipe_id(recipe.id), headers=unique_user.token)
    assert response.status_code == 404


def test_recipe_rating_is_average_user_rating(
    api_client: TestClient, user_tuple: tuple[TestUser, TestUser], recipes: list[RecipeOut]
):
    recipe = random.choice(recipes)
    user_ratings = (UserRatingUpdate(rating=5), UserRatingUpdate(rating=2))

    for i, user in enumerate(user_tuple):
        response = api_client.post(
            api_routes.users_id_ratings_slug(user.user_id, recipe.slug),
            json=user_ratings[i].model_dump(),
            headers=user.token,
        )
        assert response.status_code == 200

    response = api_client.get(api_routes.recipes_slug(recipe.slug), headers=user_tuple[0].token)
    assert response.status_code == 200
    data = response.json()
    assert data["rating"] == 3.5


def test_recipe_rating_is_readonly(
    api_client: TestClient, user_tuple: tuple[TestUser, TestUser], recipes: list[RecipeOut]
):
    unique_user = random.choice(user_tuple)
    recipe = random.choice(recipes)

    rating = UserRatingUpdate(rating=random_half_star_rating(), is_favorite=random.choice([True, False, None]))
    response = api_client.post(
        api_routes.users_id_ratings_slug(unique_user.user_id, recipe.slug),
        json=rating.model_dump(),
        headers=unique_user.token,
    )
    assert response.status_code == 200

    response = api_client.get(api_routes.recipes_slug(recipe.slug), headers=unique_user.token)
    assert response.status_code == 200
    data = response.json()
    assert data["rating"] == rating.rating

    # try to update the rating manually and verify it didn't change
    new_rating = random_half_star_rating()
    while new_rating == rating.rating:
        new_rating = random_half_star_rating()
    response = api_client.patch(
        api_routes.recipes_slug(recipe.slug), json={"rating": new_rating}, headers=unique_user.token
    )
    assert response.status_code == 200
    assert response.json()["rating"] == rating.rating

    response = api_client.get(api_routes.recipes_slug(recipe.slug), headers=unique_user.token)
    assert response.status_code == 200
    data = response.json()
    assert data["rating"] == rating.rating


def test_user_can_rate_recipes_in_other_households(api_client: TestClient, unique_user: TestUser, h2_user: TestUser):
    response = api_client.post(api_routes.recipes, json={"name": random_string()}, headers=unique_user.token)
    assert response.status_code == 201
    recipe = unique_user.repos.recipes.get_one(response.json())
    assert recipe and recipe.id

    rating = UserRatingUpdate(rating=random_half_star_rating(), is_favorite=True)
    response = api_client.post(
        api_routes.users_id_ratings_slug(h2_user.user_id, recipe.slug),
        json=rating.model_dump(),
        headers=h2_user.token,
    )
    assert response.status_code == 200

    response = api_client.get(api_routes.users_self_ratings_recipe_id(recipe.id), headers=h2_user.token)
    data = response.json()
    assert data["recipeId"] == str(recipe.id)
    assert data["rating"] == rating.rating
    assert data["isFavorite"] is True


def test_average_recipe_rating_includes_all_households(
    api_client: TestClient, unique_user: TestUser, h2_user: TestUser
):
    response = api_client.post(api_routes.recipes, json={"name": random_string()}, headers=unique_user.token)
    assert response.status_code == 201
    recipe = unique_user.repos.recipes.get_one(response.json())
    assert recipe

    user_ratings = (UserRatingUpdate(rating=5), UserRatingUpdate(rating=2))
    for i, user in enumerate([unique_user, h2_user]):
        response = api_client.post(
            api_routes.users_id_ratings_slug(user.user_id, recipe.slug),
            json=user_ratings[i].model_dump(),
            headers=user.token,
        )
        assert response.status_code == 200

    response = api_client.get(api_routes.recipes_slug(recipe.slug), headers=unique_user.token)
    assert response.status_code == 200
    data = response.json()
    assert data["rating"] == 3.5


def test_cannot_read_other_users_ratings_or_favorites_cross_group(
    api_client: TestClient, unique_user: TestUser, g2_user: TestUser
):
    # g2_user is in a different group entirely
    response = api_client.get(api_routes.users_id_ratings(unique_user.user_id), headers=g2_user.token)
    assert response.status_code == 403

    response = api_client.get(api_routes.users_id_favorites(unique_user.user_id), headers=g2_user.token)
    assert response.status_code == 403


def test_cannot_read_other_users_ratings_or_favorites_same_group(
    api_client: TestClient, unique_user: TestUser, h2_user: TestUser
):
    # h2_user is in the same group but a different household
    response = api_client.get(api_routes.users_id_ratings(unique_user.user_id), headers=h2_user.token)
    assert response.status_code == 403

    response = api_client.get(api_routes.users_id_favorites(unique_user.user_id), headers=h2_user.token)
    assert response.status_code == 403


def test_can_read_own_ratings_and_favorites_via_id_route(api_client: TestClient, unique_user: TestUser):
    response = api_client.get(api_routes.users_id_ratings(unique_user.user_id), headers=unique_user.token)
    assert response.status_code == 200

    response = api_client.get(api_routes.users_id_favorites(unique_user.user_id), headers=unique_user.token)
    assert response.status_code == 200


@pytest.mark.parametrize(
    ["rating_input", "expected_rating"],
    [
        (3.5, 3.5),
        (3.37, 3.5),
        (3.74, 3.5),
        (3.75, 4.0),
        (4.2, 4.0),
        (0.1, 0.0),
        (5, 5.0),
    ],
)
def test_set_user_rating_snaps_to_half_stars(
    api_client: TestClient,
    user_tuple: tuple[TestUser, TestUser],
    recipes: list[RecipeOut],
    rating_input: float,
    expected_rating: float,
):
    unique_user = random.choice(user_tuple)
    recipe = random.choice(recipes)

    response = api_client.post(
        api_routes.users_id_ratings_slug(unique_user.user_id, recipe.slug),
        json={"rating": rating_input},
        headers=unique_user.token,
    )
    assert response.status_code == 200

    response = api_client.get(api_routes.users_self_ratings_recipe_id(recipe.id), headers=unique_user.token)
    assert response.json()["rating"] == expected_rating


@pytest.mark.parametrize("rating_input", [-0.5, 5.5, 10])
def test_set_user_rating_out_of_range_422(
    api_client: TestClient, user_tuple: tuple[TestUser, TestUser], recipes: list[RecipeOut], rating_input: float
):
    unique_user = random.choice(user_tuple)
    recipe = random.choice(recipes)

    response = api_client.post(
        api_routes.users_id_ratings_slug(unique_user.user_id, recipe.slug),
        json={"rating": rating_input},
        headers=unique_user.token,
    )
    assert response.status_code == 422


def test_half_star_ratings_average_into_recipe_rating(
    api_client: TestClient, user_tuple: tuple[TestUser, TestUser], recipes: list[RecipeOut]
):
    user_1, user_2 = user_tuple
    recipe = random.choice(recipes)

    for user, rating in ((user_1, 3.5), (user_2, 4.0)):
        response = api_client.post(
            api_routes.users_id_ratings_slug(user.user_id, recipe.slug),
            json={"rating": rating},
            headers=user.token,
        )
        assert response.status_code == 200

    # the repo without a user context returns the household average rather than a user's own rating
    user_1.repos.session.expire_all()
    recipe_out = user_1.repos.recipes.get_one(recipe.slug)
    assert recipe_out
    assert recipe_out.rating == 3.75
