"""Tests that a user without the organize permission can mark a tool on hand for their own household (issue #9270)."""

from fastapi.testclient import TestClient

from tests.utils.factories import random_string
from tests.utils.fixture_schemas import TestUser

TOOLS = "/api/organizers/tools"


def set_can_organize(user: TestUser, value: bool) -> None:
    db_user = user.repos.users.get_one(user.user_id)
    assert db_user
    db_user.can_organize = value
    user.repos.users.update(db_user.id, db_user)


def create_tool(api_client: TestClient, user: TestUser) -> dict:
    """Creates a tool as a user with the organize permission and returns it."""
    set_can_organize(user, True)
    response = api_client.post(TOOLS, json={"name": random_string(10)}, headers=user.token)
    assert response.status_code == 201
    return response.json()


def household_slug(user: TestUser) -> str:
    household = user.repos.households.get_one(user.household_id)
    assert household
    return household.slug


def test_a_user_without_the_organize_permission_can_mark_a_tool_on_hand(
    api_client: TestClient, unique_user_fn_scoped: TestUser
):
    user = unique_user_fn_scoped
    slug = household_slug(user)
    tool = create_tool(api_client, user)
    payload = {"name": tool["name"], "householdsWithTool": [slug]}

    set_can_organize(user, False)
    response = api_client.put(f"{TOOLS}/{tool['id']}", json=payload, headers=user.token)
    assert response.status_code == 200
    assert response.json()["householdsWithTool"] == [slug]

    payload["householdsWithTool"] = []
    response = api_client.put(f"{TOOLS}/{tool['id']}", json=payload, headers=user.token)
    assert response.status_code == 200
    assert response.json()["householdsWithTool"] == []


def test_a_user_without_the_organize_permission_cannot_rename_a_tool(
    api_client: TestClient, unique_user_fn_scoped: TestUser
):
    user = unique_user_fn_scoped
    tool = create_tool(api_client, user)
    renamed = {"name": random_string(10), "householdsWithTool": []}

    set_can_organize(user, False)
    response = api_client.put(f"{TOOLS}/{tool['id']}", json=renamed, headers=user.token)
    assert response.status_code == 403

    response = api_client.get(f"{TOOLS}/{tool['id']}", headers=user.token)
    assert response.status_code == 200
    assert response.json()["name"] == tool["name"]


def test_a_user_without_the_organize_permission_cannot_change_another_household(
    api_client: TestClient, unique_user_fn_scoped: TestUser
):
    user = unique_user_fn_scoped
    tool = create_tool(api_client, user)
    payload = {"name": tool["name"], "householdsWithTool": ["another-household"]}

    set_can_organize(user, False)
    response = api_client.put(f"{TOOLS}/{tool['id']}", json=payload, headers=user.token)
    assert response.status_code == 403

    response = api_client.get(f"{TOOLS}/{tool['id']}", headers=user.token)
    assert response.status_code == 200
    assert response.json()["householdsWithTool"] == []


def test_a_user_with_the_organize_permission_can_still_rename_a_tool(
    api_client: TestClient, unique_user_fn_scoped: TestUser
):
    user = unique_user_fn_scoped
    tool = create_tool(api_client, user)
    new_name = random_string(10)

    response = api_client.put(
        f"{TOOLS}/{tool['id']}", json={"name": new_name, "householdsWithTool": []}, headers=user.token
    )
    assert response.status_code == 200
    assert response.json()["name"] == new_name


def test_a_missing_tool_is_not_found(api_client: TestClient, unique_user_fn_scoped: TestUser):
    user = unique_user_fn_scoped
    set_can_organize(user, False)
    response = api_client.put(
        f"{TOOLS}/00000000-0000-0000-0000-000000000000",
        json={"name": "Skillet", "householdsWithTool": []},
        headers=user.token,
    )
    assert response.status_code == 404
