from datetime import UTC, datetime

from fastapi.testclient import TestClient

from mealie.core.config import get_app_settings
from mealie.db.models.users.users import AuthMethod
from mealie.schema.meal_plan.new_meal import PlanEntryCreate
from tests import utils
from tests.utils import api_routes
from tests.utils.factories import random_email, random_string
from tests.utils.fixture_schemas import TestUser


def generate_create_data() -> dict:
    return {
        "username": random_string(),
        "fullName": random_string(),
        "email": random_email(),
        "admin": False,
        "group": "Home",
        "advanced": False,
        "favoriteRecipes": [],
        "canInvite": False,
        "canManage": False,
        "canOrganize": False,
        "password": random_string(),
    }


def test_init_superuser(api_client: TestClient, admin_user: TestUser):
    settings = get_app_settings()

    response = api_client.get(api_routes.admin_users_item_id(admin_user.user_id), headers=admin_user.token)
    assert response.status_code == 200

    admin_data = response.json()

    assert admin_data["id"] == str(admin_user.user_id)
    assert admin_data["groupId"] == admin_user.group_id

    assert admin_data["fullName"] == "Change Me"
    assert admin_data["email"] == settings._DEFAULT_EMAIL


def test_create_user(api_client: TestClient, admin_token):
    create_data = generate_create_data()
    response = api_client.post(api_routes.admin_users, json=create_data, headers=admin_token)
    assert response.status_code == 201

    form_data = {"username": create_data["email"], "password": create_data["password"]}
    header = utils.login(form_data, api_client)

    response = api_client.get(api_routes.users_self, headers=header)
    assert response.status_code == 200

    user_data = response.json()

    assert user_data["fullName"] == create_data["fullName"]
    assert user_data["email"] == create_data["email"]
    assert user_data["group"] == create_data["group"]
    assert user_data["admin"] == create_data["admin"]
    assert user_data["authMethod"] == AuthMethod.MEALIE.value


def test_create_user_as_non_admin(api_client: TestClient, user_token):
    create_data = generate_create_data()
    response = api_client.post(api_routes.admin_users, json=create_data, headers=user_token)
    assert response.status_code == 403


def test_update_user(api_client: TestClient, admin_user: TestUser):
    # Create a new user
    create_data = generate_create_data()
    response = api_client.post(api_routes.admin_users, json=create_data, headers=admin_user.token)
    assert response.status_code == 201
    update_data = response.json()

    # Change data
    update_data["fullName"] = random_string()
    update_data["email"] = random_email()
    update_data["authMethod"] = AuthMethod.LDAP.value

    response = api_client.put(
        api_routes.admin_users_item_id(update_data["id"]), headers=admin_user.token, json=update_data
    )

    assert response.status_code == 200

    user_data = response.json()
    assert user_data["fullName"] == update_data["fullName"]
    assert user_data["email"] == update_data["email"]
    assert user_data["authMethod"] == update_data["authMethod"]


def test_update_other_user_as_not_admin(api_client: TestClient, unique_user: TestUser, g2_user: TestUser):
    settings = get_app_settings()

    update_data = {
        "id": str(unique_user.user_id),
        "fullName": "Updated Name",
        "email": settings._DEFAULT_EMAIL,
        "group": "Home",
        "admin": True,
    }
    response = api_client.put(
        api_routes.admin_users_item_id(g2_user.user_id), headers=unique_user.token, json=update_data
    )

    assert response.status_code == 403


def test_self_demote_admin(api_client: TestClient, admin_user: TestUser):
    response = api_client.get(api_routes.users_self, headers=admin_user.token)
    assert response.status_code == 200

    user_data = response.json()
    user_data["admin"] = False

    response = api_client.put(
        api_routes.admin_users_item_id(admin_user.user_id), headers=admin_user.token, json=user_data
    )

    assert response.status_code == 403


def test_self_promote_admin(api_client: TestClient, unique_user: TestUser):
    update_data = {
        "id": str(unique_user.user_id),
        "fullName": "Updated Name",
        "email": "user@example.com",
        "group": "Home",
        "admin": True,
    }
    response = api_client.put(
        api_routes.admin_users_item_id(unique_user.user_id), headers=unique_user.token, json=update_data
    )

    assert response.status_code == 403


def test_update_user_group_change_rejected(api_client: TestClient, admin_token):
    """https://github.com/mealie-recipes/mealie/issues/9634"""
    group = _create_group(api_client, admin_token, ["Other"])
    user_id, _ = _create_household_user(api_client, admin_token, group, "Family")

    response = api_client.get(api_routes.admin_users_item_id(user_id), headers=admin_token)
    assert response.status_code == 200
    user_data = response.json()

    other_group = _create_group(api_client, admin_token, ["Second"])
    update_data = user_data | {"group": other_group, "household": "Second", "fullName": random_string()}
    response = api_client.put(api_routes.admin_users_item_id(user_id), json=update_data, headers=admin_token)
    assert response.status_code == 403

    response = api_client.get(api_routes.admin_users_item_id(user_id), headers=admin_token)
    assert response.status_code == 200
    assert response.json()["group"] == group
    assert response.json()["groupId"] == user_data["groupId"]
    assert response.json()["household"] == "Family"
    assert response.json()["householdId"] == user_data["householdId"]
    assert response.json()["fullName"] == user_data["fullName"]


def test_update_user_household_change_same_group(api_client: TestClient, admin_token):
    """https://github.com/mealie-recipes/mealie/issues/9634"""
    group = _create_group(api_client, admin_token, ["Other"])
    user_id, _ = _create_household_user(api_client, admin_token, group, "Family")

    response = api_client.get(api_routes.admin_users_item_id(user_id), headers=admin_token)
    assert response.status_code == 200
    user_data = response.json()

    update_data = user_data | {"household": "Other"}
    response = api_client.put(api_routes.admin_users_item_id(user_id), json=update_data, headers=admin_token)
    assert response.status_code == 200
    assert response.json()["group"] == group
    assert response.json()["household"] == "Other"


def test_delete_user(api_client: TestClient, admin_token, unique_user: TestUser):
    response = api_client.delete(api_routes.admin_users_item_id(unique_user.user_id), headers=admin_token)
    assert response.status_code == 200


def test_delete_user_with_multiple_mealplans_and_shopping_lists(
    api_client: TestClient, admin_token, unique_user_fn_scoped: TestUser
):
    """
    Regression test for https://github.com/mealie-recipes/mealie/issues/7529

    `User.mealplans` and `User.shopping_lists` were mapped as scalar relationships
    (`Mapped[Optional[...]]`) instead of collections (`Mapped[list[...]]`), so
    SQLAlchemy only ever cascade-deleted a single row on user delete. A user with
    two or more meal plans or shopping lists would leave the rest behind and the
    subsequent `DELETE FROM users` would fail with a foreign key violation.
    """
    for _ in range(3):
        new_plan = PlanEntryCreate(
            date=datetime.now(UTC).date(), entry_type="dinner", title=random_string(), text=random_string()
        ).model_dump()
        new_plan["date"] = datetime.now(UTC).date().strftime("%Y-%m-%d")

        response = api_client.post(api_routes.households_mealplans, json=new_plan, headers=unique_user_fn_scoped.token)
        assert response.status_code == 201

    for _ in range(3):
        response = api_client.post(
            api_routes.households_shopping_lists,
            json={"name": random_string()},
            headers=unique_user_fn_scoped.token,
        )
        assert response.status_code == 201

    response = api_client.delete(api_routes.admin_users_item_id(unique_user_fn_scoped.user_id), headers=admin_token)
    assert response.status_code == 200


def test_delete_user_with_rated_and_favorited_recipe(
    api_client: TestClient, admin_token, unique_user_fn_scoped: TestUser
):
    """
    Regression test for https://github.com/mealie-recipes/mealie/issues/8121

    `User.rated_recipes` and `User.favorite_recipes` are two relationships mapped
    onto the same `users_to_recipes` secondary table (favorites filtered to
    `is_favorite == True`). When a recipe is both rated and favorited it belongs
    to both collections, so on user delete SQLAlchemy tried to delete the shared
    secondary row twice and the second delete raised `StaleDataError`.
    """
    response = api_client.post(api_routes.recipes, json={"name": random_string()}, headers=unique_user_fn_scoped.token)
    assert response.status_code == 201
    slug = response.json()

    response = api_client.post(
        api_routes.users_id_ratings_slug(unique_user_fn_scoped.user_id, slug),
        json={"rating": 5, "isFavorite": True},
        headers=unique_user_fn_scoped.token,
    )
    assert response.status_code == 200

    response = api_client.delete(api_routes.admin_users_item_id(unique_user_fn_scoped.user_id), headers=admin_token)
    assert response.status_code == 200


def _create_household_user(
    api_client: TestClient, admin_token, group: str, household: str, admin: bool = False
) -> tuple[str, dict]:
    data = generate_create_data() | {"group": group, "household": household, "admin": admin}
    response = api_client.post(api_routes.admin_users, json=data, headers=admin_token)
    assert response.status_code == 201

    token = utils.login({"username": data["email"], "password": data["password"]}, api_client)
    return response.json()["id"], token


def _create_group(api_client: TestClient, admin_token, households: list[str]) -> str:
    group = random_string()
    response = api_client.post(api_routes.admin_groups, json={"name": group}, headers=admin_token)
    assert response.status_code == 201
    group_id = response.json()["id"]

    for household in households:
        response = api_client.post(
            api_routes.admin_households, json={"name": household, "groupId": group_id}, headers=admin_token
        )
        assert response.status_code == 201
    return group


def test_delete_user_hands_recipes_to_household_member(api_client: TestClient, admin_token):
    """https://github.com/mealie-recipes/mealie/issues/3171"""
    group = _create_group(api_client, admin_token, ["Other"])
    _create_household_user(api_client, admin_token, group, "Other", admin=True)
    household_user_id, household_user_token = _create_household_user(api_client, admin_token, group, "Family")
    deleted_user_id, deleted_user_token = _create_household_user(api_client, admin_token, group, "Family")

    response = api_client.post(api_routes.recipes, json={"name": random_string()}, headers=deleted_user_token)
    assert response.status_code == 201
    slug = response.json()

    response = api_client.delete(api_routes.admin_users_item_id(deleted_user_id), headers=admin_token)
    assert response.status_code == 200

    response = api_client.get(api_routes.recipes_slug(slug), headers=household_user_token)
    assert response.status_code == 200
    assert response.json()["userId"] == household_user_id


def test_delete_user_prefers_admin(api_client: TestClient, admin_token):
    """https://github.com/mealie-recipes/mealie/issues/3171"""
    group = _create_group(api_client, admin_token, [])
    _create_household_user(api_client, admin_token, group, "Family")
    admin_id, admin_user_token = _create_household_user(api_client, admin_token, group, "Family", admin=True)
    deleted_user_id, deleted_user_token = _create_household_user(api_client, admin_token, group, "Family")

    response = api_client.post(api_routes.recipes, json={"name": random_string()}, headers=deleted_user_token)
    assert response.status_code == 201
    slug = response.json()

    response = api_client.delete(api_routes.admin_users_item_id(deleted_user_id), headers=admin_token)
    assert response.status_code == 200

    response = api_client.get(api_routes.recipes_slug(slug), headers=admin_user_token)
    assert response.status_code == 200
    assert response.json()["userId"] == admin_id


def test_delete_last_household_user_hands_recipes_to_group_member(api_client: TestClient, admin_token):
    """https://github.com/mealie-recipes/mealie/issues/3171"""
    group = _create_group(api_client, admin_token, ["Other"])
    other_household_user_id, other_household_user_token = _create_household_user(
        api_client, admin_token, group, "Other"
    )
    deleted_user_id, deleted_user_token = _create_household_user(api_client, admin_token, group, "Family")

    response = api_client.post(api_routes.recipes, json={"name": random_string()}, headers=deleted_user_token)
    assert response.status_code == 201
    slug = response.json()

    response = api_client.delete(api_routes.admin_users_item_id(deleted_user_id), headers=admin_token)
    assert response.status_code == 200

    response = api_client.get(api_routes.recipes_slug(slug), headers=other_household_user_token)
    assert response.status_code == 200
    assert response.json()["userId"] == other_household_user_id


def test_delete_moved_user_hands_recipes_to_member_of_recipe_group(
    api_client: TestClient, admin_token, unfiltered_database
):
    """https://github.com/mealie-recipes/mealie/issues/3171"""
    old_group = _create_group(api_client, admin_token, [])
    old_group_user_id, old_group_user_token = _create_household_user(api_client, admin_token, old_group, "Family")
    deleted_user_id, deleted_user_token = _create_household_user(api_client, admin_token, old_group, "Family")
    new_group = _create_group(api_client, admin_token, [])
    _create_household_user(api_client, admin_token, new_group, "Family")

    response = api_client.post(api_routes.recipes, json={"name": random_string()}, headers=deleted_user_token)
    assert response.status_code == 201
    slug = response.json()

    # The admin API rejects a group change, so move the user in the database
    # to set up a user whose recipes sit in a group the user left.
    moved_user = unfiltered_database.users.get_one(deleted_user_id)
    assert moved_user is not None
    moved_user.group = new_group
    moved_user.household = "Family"
    assert unfiltered_database.users.update(deleted_user_id, moved_user).group == new_group

    response = api_client.delete(api_routes.admin_users_item_id(deleted_user_id), headers=admin_token)
    assert response.status_code == 200

    response = api_client.get(api_routes.recipes_slug(slug), headers=old_group_user_token)
    assert response.status_code == 200
    assert response.json()["userId"] == old_group_user_id
