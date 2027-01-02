import hashlib
import importlib.util
import json
from pathlib import Path
from uuid import UUID

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from pytest import fixture
from sqlalchemy.orm import Session

from mealie.db.models.users.users import LongLiveToken
from mealie.repos.repository_factory import AllRepositories
from tests.utils import api_routes
from tests.utils.fixture_schemas import TestUser


@fixture
def long_live_token(api_client: TestClient, admin_token):
    response = api_client.post(api_routes.users_api_tokens, json={"name": "Test Fixture Token"}, headers=admin_token)
    assert response.status_code == 201

    return {"Authorization": f"Bearer {json.loads(response.text).get('token')}"}


def test_api_token_creation(api_client: TestClient, admin_token):
    response = api_client.post(api_routes.users_api_tokens, json={"name": "Test API Token"}, headers=admin_token)
    assert response.status_code == 201
    assert response.json()["token"]


def test_api_token_private(api_client: TestClient, admin_token):
    response = api_client.post(api_routes.users_api_tokens, json={"name": "Test API Token"}, headers=admin_token)
    assert response.status_code == 201

    response = api_client.get(api_routes.admin_users, headers=admin_token, params={"perPage": -1})
    assert response.status_code == 200
    for user in response.json()["items"]:
        for user_token in user["tokens"] or []:
            assert "token" not in user_token

    response = api_client.get(api_routes.users_self, headers=admin_token)
    assert response.status_code == 200
    response_json = response.json()
    assert response_json["tokens"]
    for user_token in response_json["tokens"]:
        assert "token" not in user_token


def test_use_token(api_client: TestClient, long_live_token):
    response = api_client.get(api_routes.admin_users, headers=long_live_token)

    assert response.status_code == 200


def test_delete_token(api_client: TestClient, admin_token):
    created_ids = []
    for _ in range(2):
        response = api_client.post(api_routes.users_api_tokens, json={"name": "Test Delete Token"}, headers=admin_token)
        assert response.status_code == 201
        created_ids.append(response.json()["id"])

    for token_id in created_ids:
        response = api_client.delete(api_routes.users_api_tokens_token_id(token_id), headers=admin_token)
        assert response.status_code == 200


def test_delete_token_denies_other_users(api_client: TestClient, unique_user: TestUser, unique_admin: TestUser):
    """Another user's token isn't yours to revoke, even when you share a group.

    Both users have to be in one group: repositories are group-scoped, so a token belonging to an
    outsider 404s on lookup and never reaches the ownership check at all.
    """
    response = api_client.post(api_routes.users_api_tokens, json={"name": "Not Yours"}, headers=unique_admin.token)
    assert response.status_code == 201
    token_id = response.json()["id"]

    response = api_client.delete(api_routes.users_api_tokens_token_id(token_id), headers=unique_user.token)
    assert response.status_code == 403

    # still there, and still the owner's to delete
    response = api_client.delete(api_routes.users_api_tokens_token_id(token_id), headers=unique_admin.token)
    assert response.status_code == 200


def test_user_with_token_can_move_group(
    api_client: TestClient, unfiltered_database: AllRepositories, unique_user_fn_scoped: TestUser, g2_user: TestUser
):
    user = unique_user_fn_scoped
    response = api_client.post(api_routes.users_api_tokens, json={"name": "Moving Token"}, headers=user.token)
    assert response.status_code == 201
    token_id = response.json()["id"]

    user_data = unfiltered_database.users.get_one(user.user_id)
    assert user_data
    user_data.group_id = UUID(g2_user.group_id)
    user_data.household_id = UUID(g2_user.household_id)
    updated = unfiltered_database.users.update(user.user_id, user_data)

    assert str(updated.group_id) == g2_user.group_id
    assert [token.id for token in updated.tokens] == [token_id]


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _run_token_hash_migration(engine) -> None:
    path = next(Path("mealie/alembic/versions").glob("*_hash_long_live_tokens_at_rest.py"))
    spec = importlib.util.spec_from_file_location("hash_long_live_tokens_at_rest", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    with engine.begin() as conn:
        context = MigrationContext.configure(conn)
        with Operations.context(context):
            module.upgrade()


def test_api_token_is_hashed_at_rest(api_client: TestClient, admin_token, session: Session):
    response = api_client.post(api_routes.users_api_tokens, json={"name": "Hashed Token"}, headers=admin_token)
    assert response.status_code == 201
    body = response.json()
    plaintext = body["token"]

    stored = session.get(LongLiveToken, body["id"])
    assert stored is not None
    assert stored.token == _token_hash(plaintext)
    assert stored.token != plaintext

    response = api_client.get(api_routes.admin_users, headers={"Authorization": f"Bearer {plaintext}"})
    assert response.status_code == 200


def test_plaintext_token_does_not_authenticate(api_client: TestClient, admin_token, session: Session):
    """A row that still holds a plaintext token is not a valid lookup key."""
    response = api_client.post(api_routes.users_api_tokens, json={"name": "Plaintext Token"}, headers=admin_token)
    assert response.status_code == 201
    body = response.json()

    stored = session.get(LongLiveToken, body["id"])
    assert stored is not None
    stored.token = body["token"]
    session.commit()

    response = api_client.get(api_routes.admin_users, headers={"Authorization": f"Bearer {body['token']}"})
    assert response.status_code == 401


def test_migration_hashes_existing_tokens_and_keeps_them_working(api_client: TestClient, admin_token, session: Session):
    response = api_client.post(api_routes.users_api_tokens, json={"name": "Legacy Token"}, headers=admin_token)
    assert response.status_code == 201
    body = response.json()
    plaintext = body["token"]

    # The column held the signed token itself before this change.
    stored = session.get(LongLiveToken, body["id"])
    assert stored is not None
    stored.token = plaintext
    session.commit()

    _run_token_hash_migration(session.get_bind())

    session.expire_all()
    stored = session.get(LongLiveToken, body["id"])
    assert stored is not None
    assert stored.token == _token_hash(plaintext)

    response = api_client.get(api_routes.admin_users, headers={"Authorization": f"Bearer {plaintext}"})
    assert response.status_code == 200

    # A second pass changes nothing, so a re-run of the migration is safe.
    _run_token_hash_migration(session.get_bind())

    session.expire_all()
    stored = session.get(LongLiveToken, body["id"])
    assert stored is not None
    assert stored.token == _token_hash(plaintext)

    response = api_client.get(api_routes.admin_users, headers={"Authorization": f"Bearer {plaintext}"})
    assert response.status_code == 200


def test_migration_runs_on_an_empty_database():
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE long_live_tokens (id INTEGER PRIMARY KEY, token VARCHAR)"))

    _run_token_hash_migration(engine)

    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT count(*) FROM long_live_tokens")).scalar_one() == 0

    engine.dispose()


def test_tampered_and_revoked_tokens_are_rejected(api_client: TestClient, admin_token):
    response = api_client.post(api_routes.users_api_tokens, json={"name": "Rejected Token"}, headers=admin_token)
    assert response.status_code == 201
    body = response.json()

    tampered = body["token"][:-4] + "AAAA"
    response = api_client.get(api_routes.admin_users, headers={"Authorization": f"Bearer {tampered}"})
    assert response.status_code == 401

    response = api_client.delete(api_routes.users_api_tokens_token_id(body["id"]), headers=admin_token)
    assert response.status_code == 200

    response = api_client.get(api_routes.admin_users, headers={"Authorization": f"Bearer {body['token']}"})
    assert response.status_code == 401
