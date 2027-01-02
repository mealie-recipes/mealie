from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from tests.utils import api_routes
from tests.utils.factories import user_registration_factory
from tests.utils.fixture_schemas import TestUser
from tests.utils.user_login import login


@pytest.fixture(scope="function")
def invite(api_client: TestClient, admin_user: TestUser) -> None:
    # Test Creation
    r = api_client.post(api_routes.households_invitations, json={"uses": 2}, headers=admin_user.token)
    assert r.status_code == 201
    invitation = r.json()
    return invitation["token"]


def test_get_all_invitation(api_client: TestClient, admin_user: TestUser, invite: str) -> None:
    # Get All Invites
    r = api_client.get(api_routes.households_invitations, headers=admin_user.token)

    assert r.status_code == 200

    items = r.json()

    assert len(items) == 1

    for item in items:
        assert item["groupId"] == admin_user.group_id
        assert item["householdId"] == admin_user.household_id
        assert item["token"] == invite


def test_create_invitation(api_client: TestClient, unique_user: TestUser) -> None:
    # Create invitation for the same group as user
    r = api_client.post(api_routes.households_invitations, json={"uses": 1}, headers=unique_user.token)
    assert r.status_code == 201

    # Create invitation for other group as user
    body = {
        "uses": 1,
        "groupId": str(uuid4()),
        "householdId": str(uuid4()),
    }
    r = api_client.post(api_routes.households_invitations, json=body, headers=unique_user.token)
    assert r.status_code == 403


def register_user(api_client: TestClient, invite: str):
    # Test User can Join Group
    registration = user_registration_factory()
    registration.group = ""
    registration.household = ""
    registration.group_token = invite

    response = api_client.post(api_routes.users_register, json=registration.model_dump(by_alias=True))
    return registration, response


def test_group_invitation_link(api_client: TestClient, admin_user: TestUser, invite: str):
    registration, r = register_user(api_client, invite)
    assert r.status_code == 201

    # Login as new User
    form_data = {"username": registration.email, "password": registration.password}

    r = api_client.post(api_routes.auth_token, data=form_data)
    assert r.status_code == 200
    token = r.json().get("access_token")
    assert token is not None

    # Check user Group and Household match
    r = api_client.get(api_routes.users_self, headers={"Authorization": f"Bearer {token}"})

    assert r.status_code == 200
    assert r.json()["groupId"] == admin_user.group_id
    assert r.json()["householdId"] == admin_user.household_id


def test_group_invitation_delete_after_uses(api_client: TestClient, invite: str) -> None:
    # Register First User
    _, r = register_user(api_client, invite)
    assert r.status_code == 201

    # Register Second User
    _, r = register_user(api_client, invite)
    assert r.status_code == 201

    # Check Group Invitation is Deleted
    _, r = register_user(api_client, invite)
    assert r.status_code == 400


def test_group_invitation_keeps_privacy_settings(api_client: TestClient) -> None:
    # Create a public group
    owner = user_registration_factory()
    owner.private = False
    r = api_client.post(api_routes.users_register, json=owner.model_dump(by_alias=True))
    assert r.status_code == 201
    owner_token = login({"username": owner.email, "password": owner.password}, api_client)

    r = api_client.post(api_routes.households_invitations, json={"uses": 1}, headers=owner_token)
    assert r.status_code == 201
    invite = r.json()["token"]

    group_preferences = api_client.get(api_routes.groups_preferences, headers=owner_token).json()
    household_preferences = api_client.get(api_routes.households_preferences, headers=owner_token).json()
    assert group_preferences["privateGroup"] is False
    assert household_preferences["privateHousehold"] is False
    assert household_preferences["recipePublic"] is True

    # Join the group without a privacy choice
    registration = user_registration_factory().model_dump(by_alias=True, exclude={"group", "household", "private"})
    registration["groupToken"] = invite
    r = api_client.post(api_routes.users_register, json=registration)
    assert r.status_code == 201
    member_token = login({"username": registration["email"], "password": registration["password"]}, api_client)

    # The new member sees the same settings as the owner did before
    r = api_client.get(api_routes.groups_preferences, headers=member_token)
    assert r.status_code == 200
    assert r.json() == group_preferences

    r = api_client.get(api_routes.households_preferences, headers=member_token)
    assert r.status_code == 200
    assert r.json() == household_preferences
