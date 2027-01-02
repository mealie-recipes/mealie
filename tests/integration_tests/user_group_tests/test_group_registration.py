from typing import Any

from fastapi.testclient import TestClient

from mealie.repos.all_repositories import get_repositories
from mealie.repos.repository_factory import AllRepositories
from mealie.schema.response.pagination import PaginationQuery
from tests.utils import api_routes
from tests.utils.factories import random_string, user_registration_factory
from tests.utils.seed_data import seeded_food_names, seeded_unit_names
from tests.utils.user_login import login


def register_and_login(api_client: TestClient, registration: dict[str, Any]) -> dict[str, str]:
    response = api_client.post(api_routes.users_register, json=registration)
    assert response.status_code == 201

    return login({"username": registration["email"], "password": registration["password"]}, api_client)


def create_recipe(api_client: TestClient, token: dict[str, str]) -> dict[str, Any]:
    response = api_client.post(api_routes.recipes, json={"name": random_string()}, headers=token)
    assert response.status_code == 201

    response = api_client.get(api_routes.recipes_slug(response.json()), headers=token)
    assert response.status_code == 200
    return response.json()


def public_group_routes(group_slug: str, recipe_slug: str) -> list[str]:
    return [
        api_routes.explore_groups_group_slug_cookbooks(group_slug),
        api_routes.explore_groups_group_slug_foods(group_slug),
        api_routes.explore_groups_group_slug_households(group_slug),
        api_routes.explore_groups_group_slug_labels(group_slug),
        api_routes.explore_groups_group_slug_organizers_categories(group_slug),
        api_routes.explore_groups_group_slug_organizers_tags(group_slug),
        api_routes.explore_groups_group_slug_organizers_tools(group_slug),
        api_routes.explore_groups_group_slug_recipes(group_slug),
        api_routes.explore_groups_group_slug_recipes_recipe_slug(group_slug, recipe_slug),
    ]


def test_user_registration_new_group(api_client: TestClient):
    registration = user_registration_factory()

    response = api_client.post(api_routes.users_register, json=registration.model_dump(by_alias=True))
    assert response.status_code == 201

    # Login
    form_data = {"username": registration.email, "password": registration.password}

    response = api_client.post(api_routes.auth_token, data=form_data)
    assert response.status_code == 200
    token = response.json().get("access_token")

    assert token is not None


def test_user_registration_saves_locale(api_client: TestClient):
    registration = user_registration_factory()
    registration.locale = "fr-FR"

    response = api_client.post(api_routes.users_register, json=registration.model_dump(by_alias=True))
    assert response.status_code == 201

    form_data = {"username": registration.email, "password": registration.password}
    response = api_client.post(api_routes.auth_token, data=form_data)
    assert response.status_code == 200

    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    response = api_client.get(api_routes.users_self, headers=headers)
    assert response.status_code == 200
    assert response.json()["locale"] == "fr-FR"


def test_new_user_group_permissions(api_client: TestClient):
    registration = user_registration_factory()

    response = api_client.post(api_routes.users_register, json=registration.model_dump(by_alias=True))
    assert response.status_code == 201

    # Login
    form_data = {"username": registration.email, "password": registration.password}

    response = api_client.post(api_routes.auth_token, data=form_data)
    assert response.status_code == 200
    token = response.json().get("access_token")

    assert token is not None

    # Get User

    headers = {"Authorization": f"Bearer {token}"}
    response = api_client.get(api_routes.users_self, headers=headers)

    assert response.status_code == 200
    user = response.json()

    assert user.get("canInvite") is True
    assert user.get("canManage") is True
    assert user.get("canOrganize") is True


def test_user_registration_with_seed_data(api_client: TestClient, unfiltered_database: AllRepositories):
    registration = user_registration_factory()
    registration.seed_data = True

    response = api_client.post(api_routes.users_register, json=registration.model_dump(by_alias=True))
    assert response.status_code == 201

    group_id = response.json()["groupId"]
    group_repos = get_repositories(unfiltered_database.session, group_id=group_id)

    foods = group_repos.ingredient_foods.page_all(PaginationQuery(page=1, per_page=-1)).items
    units = group_repos.ingredient_units.page_all(PaginationQuery(page=1, per_page=-1)).items

    assert {food.name for food in foods} == seeded_food_names(registration.locale)
    assert {unit.name for unit in units} == seeded_unit_names(registration.locale)
    assert all(food.label_id is not None for food in foods)


def test_new_group_is_private_by_default(api_client: TestClient, unfiltered_database: AllRepositories):
    registration = user_registration_factory().model_dump(by_alias=True)
    del registration["private"]
    token = register_and_login(api_client, registration)

    group = api_client.get(api_routes.groups_self, headers=token).json()
    assert group["preferences"]["privateGroup"] is True

    group_repos = get_repositories(unfiltered_database.session, group_id=group["id"])
    households = group_repos.households.page_all(PaginationQuery(page=1, per_page=-1)).items
    assert registration["household"] in {household.name for household in households}
    for household in households:
        assert household.preferences
        assert household.preferences.private_household is True
        assert household.preferences.recipe_public is False

    recipe = create_recipe(api_client, token)
    assert recipe["settings"]["public"] is False

    # The client keeps the session cookie from the login, so clear it to become a visitor without login
    api_client.cookies.clear()
    for route in public_group_routes(group["slug"], recipe["slug"]):
        assert api_client.get(route).status_code == 404, route


def test_new_group_can_be_public(api_client: TestClient, unfiltered_database: AllRepositories):
    registration = user_registration_factory().model_dump(by_alias=True)
    registration["private"] = False
    token = register_and_login(api_client, registration)

    group = api_client.get(api_routes.groups_self, headers=token).json()
    assert group["preferences"]["privateGroup"] is False

    group_repos = get_repositories(unfiltered_database.session, group_id=group["id"])
    households = group_repos.households.page_all(PaginationQuery(page=1, per_page=-1)).items
    assert registration["household"] in {household.name for household in households}
    for household in households:
        assert household.preferences
        assert household.preferences.private_household is False
        assert household.preferences.recipe_public is True

    recipe = create_recipe(api_client, token)
    assert recipe["settings"]["public"] is True

    # The client keeps the session cookie from the login, so clear it to become a visitor without login
    api_client.cookies.clear()
    for route in public_group_routes(group["slug"], recipe["slug"]):
        assert api_client.get(route).status_code == 200, route
