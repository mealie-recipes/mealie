import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from mealie.core.config import get_app_settings
from mealie.core.security.providers.openid_provider import OpenIDProvider
from mealie.repos.all_repositories import get_repositories
from tests.utils import api_routes
from tests.utils.factories import random_email, random_string
from tests.utils.fixture_schemas import TestUser


@pytest.fixture
def oidc_settings(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("OIDC_USER_CLAIM", "preferred_username")
    monkeypatch.setenv("OIDC_SIGNUP_ENABLED", "true")
    get_app_settings.cache_clear()
    yield
    monkeypatch.undo()
    get_app_settings.cache_clear()


def test_user_update_without_email_keeps_saved_email(api_client: TestClient, unique_user_fn_scoped: TestUser):
    user = unique_user_fn_scoped
    original = api_client.get(api_routes.users_self, headers=user.token).json()
    assert original["email"]

    data = original.copy()
    del data["email"]
    data["fullName"] = random_string()
    response = api_client.put(api_routes.users_item_id(user.user_id), json=data, headers=user.token)

    assert response.status_code == 422
    assert "'loc': ('body', 'email')" in response.json()["message"]
    assert "'type': 'missing'" in response.json()["message"]

    saved = api_client.get(api_routes.users_self, headers=user.token).json()
    assert saved["email"] == original["email"]
    assert saved["fullName"] == original["fullName"]


@pytest.mark.usefixtures("oidc_settings")
@pytest.mark.parametrize("email_claims", [{}, {"email": ""}, {"email": None}])
def test_oidc_user_without_email_can_update_profile(
    api_client: TestClient, session: Session, admin_user: TestUser, email_claims: dict
):
    claims = {"sub": random_string(), "preferred_username": random_string(), "name": random_string()} | email_claims
    login = OpenIDProvider(session, claims).authenticate()
    assert login is not None
    headers = {"Authorization": f"Bearer {login[0]}"}

    db = get_repositories(session, group_id=None, household_id=None)
    other_claims = {"sub": random_string(), "preferred_username": random_string(), "name": random_string()}
    assert OpenIDProvider(session, other_claims).authenticate() is not None

    response = api_client.get(api_routes.users_self, headers=headers)
    assert response.status_code == 200
    user = response.json()
    assert user["email"] is None

    data = user | {"username": random_string().lower(), "fullName": random_string(), "email": None}
    response = api_client.put(api_routes.users_item_id(user["id"]), json=data, headers=headers)
    assert response.status_code == 200

    saved = api_client.get(api_routes.users_self, headers=headers).json()
    assert saved["email"] is None
    assert saved["username"] == data["username"]
    assert saved["fullName"] == data["fullName"]

    response = api_client.get(api_routes.admin_users_item_id(user["id"]), headers=admin_user.token)
    assert response.status_code == 200
    admin_data = response.json()
    assert admin_data["email"] is None

    response = api_client.put(api_routes.admin_users_item_id(user["id"]), headers=admin_user.token, json=admin_data)
    assert response.status_code == 200
    assert response.json()["email"] is None

    assert OpenIDProvider(session, claims).authenticate() is not None
    stored = db.users.get_one(user["id"])
    assert stored is not None
    assert stored.email is None

    new_email = random_email().lower()
    response = api_client.put(api_routes.users_item_id(user["id"]), json=saved | {"email": new_email}, headers=headers)
    assert response.status_code == 200
    assert api_client.get(api_routes.users_self, headers=headers).json()["email"] == new_email


@pytest.mark.parametrize("email_value", ["missing", None])
def test_admin_cannot_create_user_without_email(
    api_client: TestClient, session: Session, admin_user: TestUser, email_value: str | None
):
    data = {
        "username": random_string(),
        "fullName": random_string(),
        "password": random_string(),
        "group": "Home",
    }
    if email_value != "missing":
        data["email"] = email_value

    response = api_client.post(api_routes.admin_users, json=data, headers=admin_user.token)
    assert response.status_code == 422
    assert "'loc': ('body', 'email')" in response.json()["message"]

    db = get_repositories(session, group_id=None, household_id=None)
    assert db.users.get_by_username(data["username"]) is None

    email = random_email().lower()
    data["email"] = f"  {email.upper()}  "
    response = api_client.post(api_routes.admin_users, json=data, headers=admin_user.token)
    assert response.status_code == 201
    assert response.json()["email"] == email
