"""
Integration tests for AI provider CRUD, settings, permissions, and API key security.
"""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from mealie.schema.group.ai_providers import (
    REDACTED_VALUE,
    AIPromptMode,
    AIPromptOverrideCreate,
    AIProviderCreate,
    AIProviderSettingsUpdate,
)
from mealie.services.openai import OpenAIService
from mealie.services.openai.openai import GLOBAL_PROMPT_NAME
from tests.utils import api_routes
from tests.utils.factories import random_string, user_registration_factory
from tests.utils.fixture_schemas import TestUser


class _FakeOpenAIText:
    def __init__(self, text: str):
        self.text = text


def _patch_ping(monkeypatch, *, succeeds: bool, error: str = "", image_matches_recipe: bool = True) -> None:
    """
    Stand in for OpenAIService.ping() (used for both the text and image legs of test_connection)
    so tests never make a real network call.
    """

    async def _fake_ping(self, provider, message, images=None):
        if not succeeds:
            raise Exception(error)
        if images:
            text = "This shows a Tomato & Egg Stir-Fry recipe." if image_matches_recipe else "I'm not sure."
            return _FakeOpenAIText(text)
        return _FakeOpenAIText("Hello!")

    monkeypatch.setattr(OpenAIService, "ping", _fake_ping)


# ==========================================
# Provider CRUD
# ==========================================


def test_create_provider(api_client: TestClient, unique_user: TestUser):
    data = {"name": random_string(), "model": "gpt-4o", "apiKey": "test-key"}
    response = api_client.post(api_routes.groups_ai_providers_providers, json=data, headers=unique_user.token)
    assert response.status_code == 200

    provider = response.json()
    assert provider["name"] == data["name"]
    assert provider["model"] == data["model"]
    assert "id" in provider

    api_client.delete(api_routes.groups_ai_providers_providers_provider_id(provider["id"]), headers=unique_user.token)


@pytest.mark.parametrize("key", ["model", "messages", "response_format", "stream"])
def test_create_provider_rejects_reserved_body_params(api_client: TestClient, unique_user: TestUser, key: str):
    data = {"name": random_string(), "model": "gpt-4o", "apiKey": "test-key", "requestBodyParams": {key: "x"}}
    response = api_client.post(api_routes.groups_ai_providers_providers, json=data, headers=unique_user.token)
    assert response.status_code == 422


def test_get_provider(api_client: TestClient, unique_user: TestUser):
    # Create a provider first
    provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="gpt-4o", api_key="test-key")
    )

    try:
        response = api_client.get(
            api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token
        )
        assert response.status_code == 200

        data = response.json()
        assert data["id"] == str(provider.id)
        assert data["name"] == provider.name
        assert data["model"] == provider.model
    finally:
        api_client.delete(api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token)


def test_get_provider_not_found(api_client: TestClient, unique_user: TestUser):
    response = api_client.get(api_routes.groups_ai_providers_providers_provider_id(uuid4()), headers=unique_user.token)
    assert response.status_code == 404


def test_update_provider(api_client: TestClient, unique_user: TestUser):
    provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="gpt-4o", api_key="original-key")
    )

    try:
        new_model = "gpt-4-turbo"
        update_data = {"name": provider.name, "model": new_model, "apiKey": "updated-key"}
        response = api_client.put(
            api_routes.groups_ai_providers_providers_provider_id(provider.id),
            json=update_data,
            headers=unique_user.token,
        )
        assert response.status_code == 200

        updated = response.json()
        assert updated["model"] == new_model
        assert updated["id"] == str(provider.id)
    finally:
        api_client.delete(api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token)


def test_update_provider_rotates_the_api_key(api_client: TestClient, unique_user: TestUser):
    """A submitted key must actually replace the stored one.

    The key is write-only, so the response can't confirm this; read it back off the repository.
    """
    provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="gpt-4o", api_key="original-key")
    )

    try:
        response = api_client.put(
            api_routes.groups_ai_providers_providers_provider_id(provider.id),
            json={"name": provider.name, "model": provider.model, "apiKey": "rotated-key"},
            headers=unique_user.token,
        )
        assert response.status_code == 200

        stored = unique_user.repos.group_ai_providers.get_one(provider.id)
        assert stored is not None
        assert stored.api_key == "rotated-key"
    finally:
        api_client.delete(api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token)


def test_update_provider_without_an_api_key_keeps_the_stored_one(api_client: TestClient, unique_user: TestUser):
    """Editing other fields must not wipe the key, since the client never receives it to resend."""

    provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="gpt-4o", api_key="original-key")
    )

    try:
        response = api_client.put(
            api_routes.groups_ai_providers_providers_provider_id(provider.id),
            json={"name": provider.name, "model": "gpt-4-turbo"},
            headers=unique_user.token,
        )
        assert response.status_code == 200
        assert response.json()["model"] == "gpt-4-turbo"

        stored = unique_user.repos.group_ai_providers.get_one(provider.id)
        assert stored is not None
        assert stored.api_key == "original-key"
    finally:
        api_client.delete(api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token)


def _create_provider_with_secrets(unique_user: TestUser):
    return unique_user.repos.group_ai_providers.create(
        AIProviderCreate(
            name=random_string(),
            model="gpt-4o",
            api_key="original-key",
            base_url="https://1.1.1.1/v1",
            request_headers={"Authorization": "Bearer header-secret"},
            request_params={"token": "param-secret"},
            request_body_params={"user": "body-secret"},
        )
    )


def test_get_provider_redacts_header_and_param_values(api_client: TestClient, unique_user: TestUser):
    provider = _create_provider_with_secrets(unique_user)

    try:
        response = api_client.get(
            api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token
        )
        assert response.status_code == 200
        assert "header-secret" not in response.text
        assert "param-secret" not in response.text
        assert "body-secret" not in response.text
        assert list(response.json()["requestHeaders"]) == ["Authorization"]
        assert list(response.json()["requestParams"]) == ["token"]
        assert list(response.json()["requestBodyParams"]) == ["user"]
    finally:
        api_client.delete(api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token)


def test_update_provider_keeps_redacted_header_values_when_base_url_is_unchanged(
    api_client: TestClient, unique_user: TestUser
):
    provider = _create_provider_with_secrets(unique_user)

    try:
        got = api_client.get(
            api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token
        ).json()
        got["name"] = random_string()
        got["model"] = "gpt-4-turbo"
        response = api_client.put(
            api_routes.groups_ai_providers_providers_provider_id(provider.id), json=got, headers=unique_user.token
        )
        assert response.status_code == 200

        stored = unique_user.repos.group_ai_providers.get_one(provider.id)
        assert stored is not None
        assert stored.name == got["name"]
        assert stored.api_key == "original-key"
        assert stored.request_headers == {"Authorization": "Bearer header-secret"}
        assert stored.request_params == {"token": "param-secret"}
        assert stored.request_body_params == {"user": "body-secret"}
    finally:
        api_client.delete(api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token)


def test_update_provider_changing_base_url_requires_a_new_api_key(api_client: TestClient, unique_user: TestUser):
    provider = _create_provider_with_secrets(unique_user)
    url = api_routes.groups_ai_providers_providers_provider_id(provider.id)

    try:
        body = {"name": provider.name, "model": provider.model, "baseUrl": "https://8.8.8.8/v1"}
        response = api_client.put(url, json=body, headers=unique_user.token)
        assert response.status_code == 400

        stored = unique_user.repos.group_ai_providers.get_one(provider.id)
        assert stored is not None
        assert stored.base_url == "https://1.1.1.1/v1"
        assert stored.api_key == "original-key"

        response = api_client.put(url, json={**body, "apiKey": "new-key"}, headers=unique_user.token)
        assert response.status_code == 200
        stored = unique_user.repos.group_ai_providers.get_one(provider.id)
        assert stored is not None
        assert stored.base_url == "https://8.8.8.8/v1"
        assert stored.api_key == "new-key"
    finally:
        api_client.delete(url, headers=unique_user.token)


def test_update_provider_changing_base_url_rejects_redacted_header_values(
    api_client: TestClient, unique_user: TestUser
):
    provider = _create_provider_with_secrets(unique_user)

    try:
        body = {
            "name": provider.name,
            "model": provider.model,
            "apiKey": "new-key",
            "baseUrl": "https://8.8.8.8/v1",
            "requestHeaders": {"Authorization": REDACTED_VALUE},
        }
        response = api_client.put(
            api_routes.groups_ai_providers_providers_provider_id(provider.id), json=body, headers=unique_user.token
        )
        assert response.status_code == 400

        stored = unique_user.repos.group_ai_providers.get_one(provider.id)
        assert stored is not None
        assert stored.base_url == "https://1.1.1.1/v1"
    finally:
        api_client.delete(api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token)


def test_delete_provider(api_client: TestClient, unique_user: TestUser):
    provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="gpt-4o", api_key="test-key")
    )

    response = api_client.delete(
        api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token
    )
    assert response.status_code == 200

    # Verify it's gone
    response = api_client.get(
        api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token
    )
    assert response.status_code == 404


# ==========================================
# Provider Settings CRUD
# ==========================================


def test_get_settings(api_client: TestClient, unique_user: TestUser):
    response = api_client.get(api_routes.groups_ai_providers_settings, headers=unique_user.token)
    assert response.status_code == 200

    settings = response.json()
    assert "providers" in settings
    assert "defaultProviderId" in settings
    assert "audioProviderId" in settings
    assert "imageProviderId" in settings


def test_update_settings_set_default_provider(api_client: TestClient, unique_user: TestUser):
    provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="gpt-4o", api_key="test-key")
    )

    try:
        update = {"defaultProviderId": str(provider.id), "audioProviderId": None, "imageProviderId": None}
        response = api_client.put(api_routes.groups_ai_providers_settings, json=update, headers=unique_user.token)
        assert response.status_code == 200

        settings = response.json()
        assert settings["defaultProviderId"] == str(provider.id)
    finally:
        unique_user.repos.group_ai_provider_settings.update(
            unique_user.repos.group_id,
            AIProviderSettingsUpdate(default_provider_id=None, audio_provider_id=None, image_provider_id=None),
        )
        api_client.delete(api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token)


def test_update_settings_all_provider_types(api_client: TestClient, unique_user: TestUser):
    default_provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="gpt-4o", api_key="test-key")
    )
    audio_provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="whisper-1", api_key="test-key")
    )
    image_provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="dall-e-3", api_key="test-key")
    )

    try:
        update = {
            "defaultProviderId": str(default_provider.id),
            "audioProviderId": str(audio_provider.id),
            "imageProviderId": str(image_provider.id),
        }
        response = api_client.put(api_routes.groups_ai_providers_settings, json=update, headers=unique_user.token)
        assert response.status_code == 200

        settings = response.json()
        assert settings["defaultProviderId"] == str(default_provider.id)
        assert settings["audioProviderId"] == str(audio_provider.id)
        assert settings["imageProviderId"] == str(image_provider.id)
    finally:
        unique_user.repos.group_ai_provider_settings.update(
            unique_user.repos.group_id,
            AIProviderSettingsUpdate(default_provider_id=None, audio_provider_id=None, image_provider_id=None),
        )
        for p in [default_provider, audio_provider, image_provider]:
            api_client.delete(api_routes.groups_ai_providers_providers_provider_id(p.id), headers=unique_user.token)


def test_update_settings_clear_providers(api_client: TestClient, unique_user: TestUser):
    provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="gpt-4o", api_key="test-key")
    )
    unique_user.repos.group_ai_provider_settings.update(
        unique_user.repos.group_id,
        AIProviderSettingsUpdate(default_provider_id=provider.id, audio_provider_id=None, image_provider_id=None),
    )

    try:
        # Now clear all
        update = {"defaultProviderId": None, "audioProviderId": None, "imageProviderId": None}
        response = api_client.put(api_routes.groups_ai_providers_settings, json=update, headers=unique_user.token)
        assert response.status_code == 200

        settings = response.json()
        assert settings["defaultProviderId"] is None
    finally:
        api_client.delete(api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token)


def test_update_settings_enrich_non_ai_imports(api_client: TestClient, unique_user: TestUser):
    provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="gpt-4o", api_key="test-key")
    )

    try:
        update = {
            "defaultProviderId": str(provider.id),
            "audioProviderId": None,
            "imageProviderId": None,
            "enrichNonAiImports": True,
        }
        response = api_client.put(api_routes.groups_ai_providers_settings, json=update, headers=unique_user.token)
        assert response.status_code == 200

        settings = response.json()
        assert settings["enrichNonAiImports"] is True
        assert settings["enrichNonAiImportsEnabled"] is True

        # the setting is kept without a default provider, but has no effect
        update["defaultProviderId"] = None
        response = api_client.put(api_routes.groups_ai_providers_settings, json=update, headers=unique_user.token)
        assert response.status_code == 200

        settings = response.json()
        assert settings["enrichNonAiImports"] is True
        assert settings["enrichNonAiImportsEnabled"] is False
    finally:
        unique_user.repos.group_ai_provider_settings.update(
            unique_user.repos.group_id,
            AIProviderSettingsUpdate(default_provider_id=None, audio_provider_id=None, image_provider_id=None),
        )
        api_client.delete(api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token)


def test_settings_providers_list_populated(api_client: TestClient, unique_user: TestUser):
    provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="gpt-4o", api_key="test-key")
    )

    try:
        response = api_client.get(api_routes.groups_ai_providers_settings, headers=unique_user.token)
        assert response.status_code == 200

        provider_ids = [p["id"] for p in response.json()["providers"]]
        assert str(provider.id) in provider_ids
    finally:
        api_client.delete(api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token)


# ==========================================
# Delete provider cascades to settings
# ==========================================


def test_delete_default_provider_clears_settings(api_client: TestClient, unique_user: TestUser):
    provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="gpt-4o", api_key="test-key")
    )
    unique_user.repos.group_ai_provider_settings.update(
        unique_user.repos.group_id,
        AIProviderSettingsUpdate(default_provider_id=provider.id, audio_provider_id=None, image_provider_id=None),
    )

    # Delete the provider
    response = api_client.delete(
        api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token
    )
    assert response.status_code == 200

    # Settings should now have nulled-out default
    settings = unique_user.repos.group_ai_provider_settings.get_one(unique_user.repos.group_id)
    assert settings is not None
    assert settings.default_provider_id is None


def test_delete_audio_provider_clears_settings(api_client: TestClient, unique_user: TestUser):
    default_provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="gpt-4o", api_key="test-key")
    )
    audio_provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="whisper-1", api_key="test-key")
    )
    unique_user.repos.group_ai_provider_settings.update(
        unique_user.repos.group_id,
        AIProviderSettingsUpdate(
            default_provider_id=default_provider.id,
            audio_provider_id=audio_provider.id,
            image_provider_id=None,
        ),
    )

    try:
        # Delete only the audio provider
        api_client.delete(
            api_routes.groups_ai_providers_providers_provider_id(audio_provider.id), headers=unique_user.token
        )

        settings = unique_user.repos.group_ai_provider_settings.get_one(unique_user.repos.group_id)
        assert settings is not None
        assert settings.audio_provider_id is None
        assert settings.default_provider_id == default_provider.id
    finally:
        unique_user.repos.group_ai_provider_settings.update(
            unique_user.repos.group_id,
            AIProviderSettingsUpdate(default_provider_id=None, audio_provider_id=None, image_provider_id=None),
        )
        api_client.delete(
            api_routes.groups_ai_providers_providers_provider_id(default_provider.id), headers=unique_user.token
        )


def test_delete_image_provider_clears_settings(api_client: TestClient, unique_user: TestUser):
    default_provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="gpt-4o", api_key="test-key")
    )
    image_provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="dall-e-3", api_key="test-key")
    )
    unique_user.repos.group_ai_provider_settings.update(
        unique_user.repos.group_id,
        AIProviderSettingsUpdate(
            default_provider_id=default_provider.id,
            audio_provider_id=None,
            image_provider_id=image_provider.id,
        ),
    )

    try:
        # Delete only the image provider
        api_client.delete(
            api_routes.groups_ai_providers_providers_provider_id(image_provider.id), headers=unique_user.token
        )

        settings = unique_user.repos.group_ai_provider_settings.get_one(unique_user.repos.group_id)
        assert settings is not None
        assert settings.image_provider_id is None
        assert settings.default_provider_id == default_provider.id
    finally:
        unique_user.repos.group_ai_provider_settings.update(
            unique_user.repos.group_id,
            AIProviderSettingsUpdate(default_provider_id=None, audio_provider_id=None, image_provider_id=None),
        )
        api_client.delete(
            api_routes.groups_ai_providers_providers_provider_id(default_provider.id), headers=unique_user.token
        )


# ==========================================
# API key not exposed in responses
# ==========================================


def test_api_key_not_in_create_response(api_client: TestClient, unique_user: TestUser):
    data = {"name": random_string(), "model": "gpt-4o", "apiKey": "super-secret-key"}
    response = api_client.post(api_routes.groups_ai_providers_providers, json=data, headers=unique_user.token)
    assert response.status_code == 200

    provider = response.json()
    try:
        assert "apiKey" not in provider
        assert "api_key" not in provider
        assert "super-secret-key" not in str(provider)
    finally:
        api_client.delete(
            api_routes.groups_ai_providers_providers_provider_id(provider["id"]), headers=unique_user.token
        )


def test_api_key_not_in_get_response(api_client: TestClient, unique_user: TestUser):
    provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="gpt-4o", api_key="super-secret-key")
    )

    try:
        response = api_client.get(
            api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token
        )
        assert response.status_code == 200

        data = response.json()
        assert "apiKey" not in data
        assert "api_key" not in data
        assert "super-secret-key" not in str(data)
    finally:
        api_client.delete(api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token)


def test_api_key_not_in_update_response(api_client: TestClient, unique_user: TestUser):
    provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="gpt-4o", api_key="original-key")
    )

    try:
        update_data = {"name": provider.name, "model": "gpt-4-turbo", "apiKey": "updated-secret-key"}
        response = api_client.put(
            api_routes.groups_ai_providers_providers_provider_id(provider.id),
            json=update_data,
            headers=unique_user.token,
        )
        assert response.status_code == 200

        data = response.json()
        assert "apiKey" not in data
        assert "api_key" not in data
        assert "updated-secret-key" not in str(data)
        assert "original-key" not in str(data)
    finally:
        api_client.delete(api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token)


def test_api_key_not_in_settings_response(api_client: TestClient, unique_user: TestUser):
    provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="gpt-4o", api_key="secret-in-settings")
    )
    unique_user.repos.group_ai_provider_settings.update(
        unique_user.repos.group_id,
        AIProviderSettingsUpdate(default_provider_id=provider.id, audio_provider_id=None, image_provider_id=None),
    )

    try:
        response = api_client.get(api_routes.groups_ai_providers_settings, headers=unique_user.token)
        assert response.status_code == 200

        data = response.json()
        assert "apiKey" not in data
        assert "api_key" not in data
        assert "secret-in-settings" not in str(data)
    finally:
        unique_user.repos.group_ai_provider_settings.update(
            unique_user.repos.group_id,
            AIProviderSettingsUpdate(default_provider_id=None, audio_provider_id=None, image_provider_id=None),
        )
        api_client.delete(api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token)


def test_api_key_not_in_groups_self_response(api_client: TestClient, unique_user: TestUser):
    """Ensure the groups/self endpoint does not expose any AI provider data including API keys."""
    provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="gpt-4o", api_key="groups-self-secret")
    )

    try:
        response = api_client.get(api_routes.groups_self, headers=unique_user.token)
        assert response.status_code == 200

        data = response.json()
        assert "api_key" not in str(data)
        assert "apiKey" not in str(data)
        assert "groups-self-secret" not in str(data)
    finally:
        api_client.delete(api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token)


# ==========================================
# Provider connectivity test
# ==========================================


def test_test_unsaved_provider_success(api_client: TestClient, unique_user: TestUser, monkeypatch):
    _patch_ping(monkeypatch, succeeds=True)

    data = {"name": random_string(), "model": "gpt-4o", "apiKey": "test-key"}
    response = api_client.post(api_routes.groups_ai_providers_providers_test, json=data, headers=unique_user.token)
    assert response.status_code == 200

    result = response.json()
    assert result["success"] is True
    assert result["supportsImages"] is True


def test_test_unsaved_provider_failure(api_client: TestClient, unique_user: TestUser, monkeypatch):
    _patch_ping(monkeypatch, succeeds=False, error="invalid api key")

    data = {"name": random_string(), "model": "gpt-4o", "apiKey": "wrong-key"}
    response = api_client.post(api_routes.groups_ai_providers_providers_test, json=data, headers=unique_user.token)
    # A failed connectivity check is a normal response, not an HTTP error
    assert response.status_code == 200

    result = response.json()
    assert result["success"] is False
    # The error is identified by type, without relaying what the provider actually returned
    assert result["message"] == "Exception"
    assert "invalid api key" not in result["message"]
    assert result["supportsImages"] is None


def test_test_unsaved_provider_reports_text_only_provider(api_client: TestClient, unique_user: TestUser, monkeypatch):
    # Connection works, but the reply to the follow-up image doesn't mention the bundled test
    # recipe - e.g. a text-only model. That's capability info, not a failed connection.
    _patch_ping(monkeypatch, succeeds=True, image_matches_recipe=False)

    data = {"name": random_string(), "model": "gpt-4o", "apiKey": "test-key"}
    response = api_client.post(api_routes.groups_ai_providers_providers_test, json=data, headers=unique_user.token)
    assert response.status_code == 200

    result = response.json()
    assert result["success"] is True
    assert result["supportsImages"] is False


def test_test_unsaved_provider_never_persists(api_client: TestClient, unique_user: TestUser, monkeypatch):
    _patch_ping(monkeypatch, succeeds=True)

    data = {"name": random_string(), "model": "gpt-4o", "apiKey": "test-key"}
    response = api_client.post(api_routes.groups_ai_providers_providers_test, json=data, headers=unique_user.token)
    assert response.status_code == 200

    settings_response = api_client.get(api_routes.groups_ai_providers_settings, headers=unique_user.token)
    assert settings_response.json()["providers"] == []


def test_test_saved_provider_success(api_client: TestClient, unique_user: TestUser, monkeypatch):
    provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="gpt-4o", api_key="test-key")
    )
    _patch_ping(monkeypatch, succeeds=True)

    try:
        response = api_client.post(
            api_routes.groups_ai_providers_providers_provider_id_test(provider.id), headers=unique_user.token
        )
        assert response.status_code == 200
        assert response.json()["success"] is True
    finally:
        api_client.delete(api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token)


def test_test_saved_provider_uses_override_values(api_client: TestClient, unique_user: TestUser, monkeypatch):
    # Simulates editing a provider (changing the model) and testing before saving, without
    # entering a new API key. The override's model should be what actually gets tested, not the
    # one still in the database, and the saved API key should still be used since none was given.
    provider = unique_user.repos.group_ai_providers.create(
        AIProviderCreate(name=random_string(), model="gpt-4o", api_key="original-key")
    )

    seen_providers = []

    async def _fake_ping(self, provider, message, images=None):
        seen_providers.append(provider)
        return _FakeOpenAIText("Hello!") if not images else _FakeOpenAIText("Tomato & Egg Stir-Fry")

    monkeypatch.setattr(OpenAIService, "ping", _fake_ping)

    try:
        overrides = {"name": provider.name, "model": "gpt-4o-mini"}  # no apiKey - keep the saved one
        response = api_client.post(
            api_routes.groups_ai_providers_providers_provider_id_test(provider.id),
            json=overrides,
            headers=unique_user.token,
        )
        assert response.status_code == 200
        assert response.json()["success"] is True

        assert seen_providers
        assert all(p.model == "gpt-4o-mini" for p in seen_providers)
        assert all(p.api_key == "original-key" for p in seen_providers)
    finally:
        api_client.delete(api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token)


def test_test_saved_provider_with_new_base_url_does_not_use_stored_secrets(
    api_client: TestClient, unique_user: TestUser, monkeypatch
):
    provider = _create_provider_with_secrets(unique_user)

    seen_providers = []

    async def _fake_ping(self, provider, message, images=None):
        seen_providers.append(provider)
        return _FakeOpenAIText("Hello!")

    monkeypatch.setattr(OpenAIService, "ping", _fake_ping)
    url = api_routes.groups_ai_providers_providers_provider_id_test(provider.id)

    try:
        overrides = {"name": provider.name, "model": provider.model, "baseUrl": "https://8.8.8.8/v1"}
        response = api_client.post(url, json=overrides, headers=unique_user.token)
        assert response.status_code == 400

        response = api_client.post(
            url,
            json={**overrides, "requestHeaders": {"Authorization": REDACTED_VALUE}, "apiKey": "typed-key"},
            headers=unique_user.token,
        )
        assert response.status_code == 400
        assert not seen_providers

        response = api_client.post(url, json={**overrides, "apiKey": "typed-key"}, headers=unique_user.token)
        assert response.status_code == 200
        assert seen_providers
        for seen in seen_providers:
            assert seen.base_url == "https://8.8.8.8/v1"
            assert seen.api_key == "typed-key"
            assert seen.request_headers == {}
            assert seen.request_params == {}
            assert seen.request_body_params == {}
    finally:
        api_client.delete(api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token)


def test_test_saved_provider_keeps_stored_secrets_when_base_url_is_unchanged(
    api_client: TestClient, unique_user: TestUser, monkeypatch
):
    provider = _create_provider_with_secrets(unique_user)

    seen_providers = []

    async def _fake_ping(self, provider, message, images=None):
        seen_providers.append(provider)
        return _FakeOpenAIText("Hello!")

    monkeypatch.setattr(OpenAIService, "ping", _fake_ping)

    try:
        overrides = {
            "name": provider.name,
            "model": "gpt-4o-mini",
            "baseUrl": provider.base_url,
            "requestHeaders": {"Authorization": REDACTED_VALUE},
        }
        response = api_client.post(
            api_routes.groups_ai_providers_providers_provider_id_test(provider.id),
            json=overrides,
            headers=unique_user.token,
        )
        assert response.status_code == 200
        assert seen_providers
        assert all(p.api_key == "original-key" for p in seen_providers)
        assert all(p.request_headers == {"Authorization": "Bearer header-secret"} for p in seen_providers)
    finally:
        api_client.delete(api_routes.groups_ai_providers_providers_provider_id(provider.id), headers=unique_user.token)


def test_test_saved_provider_not_found(api_client: TestClient, unique_user: TestUser):
    response = api_client.post(
        api_routes.groups_ai_providers_providers_provider_id_test(uuid4()), headers=unique_user.token
    )
    assert response.status_code == 404


# ==========================================
# New group creation creates empty settings singleton
# ==========================================


def test_new_group_has_empty_ai_provider_settings(api_client: TestClient):
    """When a user registers (creating a new group), empty AI provider settings are created."""
    registration = user_registration_factory()
    response = api_client.post(api_routes.users_register, json=registration.model_dump(by_alias=True))
    assert response.status_code == 201

    # Login
    form_data = {"username": registration.email, "password": registration.password}
    response = api_client.post(api_routes.auth_token, data=form_data)
    assert response.status_code == 200
    token = response.json()["access_token"]

    headers = {"Authorization": f"Bearer {token}"}

    # Fetch AI provider settings for the newly created group
    response = api_client.get(api_routes.groups_ai_providers_settings, headers=headers)
    assert response.status_code == 200

    settings = response.json()
    assert settings["defaultProviderId"] is None
    assert settings["audioProviderId"] is None
    assert settings["imageProviderId"] is None
    assert settings["providers"] == []


def test_new_group_created_via_admin_has_empty_ai_provider_settings(
    api_client: TestClient,
    admin_token: dict,
):
    """When an admin creates a group, empty AI provider settings are created."""
    group_name = random_string()
    response = api_client.post(api_routes.admin_groups, json={"name": group_name}, headers=admin_token)
    assert response.status_code == 201
    group_id = response.json()["id"]

    try:
        # Create a user in the new group with can_manage=True
        user_data = {
            "fullName": random_string(),
            "username": random_string(),
            "email": f"{random_string()}@example.com",
            "password": "useruser",
            "group": group_name,
            "household": "Family",
            "admin": False,
            "canManage": True,
            "tokens": [],
        }
        response = api_client.post(api_routes.admin_users, json=user_data, headers=admin_token)
        assert response.status_code == 201

        # Login as the new user
        form_data = {"username": user_data["email"], "password": "useruser"}
        response = api_client.post(api_routes.auth_token, data=form_data)
        assert response.status_code == 200
        token = response.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        response = api_client.get(api_routes.groups_ai_providers_settings, headers=headers)
        assert response.status_code == 200

        settings = response.json()
        assert settings["defaultProviderId"] is None
        assert settings["audioProviderId"] is None
        assert settings["imageProviderId"] is None
        assert settings["providers"] == []
    finally:
        api_client.delete(api_routes.admin_groups_item_id(group_id), headers=admin_token)


# ==========================================
# Prompts
# ==========================================

USER_PROMPT = "recipes.build-recipe"
SYSTEM_PROMPT = "system.compile-source"


def _get_prompt(prompts: dict, name: str) -> dict:
    return next(prompt for prompt in prompts["prompts"] if prompt["name"] == name)


def test_get_prompts_lists_every_prompt_uncustomized(api_client: TestClient, unique_user_fn_scoped: TestUser):
    response = api_client.get(api_routes.groups_ai_providers_prompts, headers=unique_user_fn_scoped.token)
    assert response.status_code == 200

    prompts = response.json()
    assert prompts["globalInstructions"] is None

    names = [prompt["name"] for prompt in prompts["prompts"]]
    assert sorted(names) == sorted(OpenAIService.get_prompt_names())
    # User prompts come before system prompts
    is_system = [prompt["isSystem"] for prompt in prompts["prompts"]]
    assert is_system == sorted(is_system)

    prompt = _get_prompt(prompts, USER_PROMPT)
    assert prompt["isSystem"] is False
    assert prompt["defaultContent"] == OpenAIService.get_default_prompt(USER_PROMPT)
    assert prompt["mode"] is None
    assert prompt["content"] is None
    assert prompt["defaultChanged"] is False

    assert _get_prompt(prompts, SYSTEM_PROMPT)["isSystem"] is True


def test_update_prompt_append(api_client: TestClient, unique_user_fn_scoped: TestUser):
    data = {"mode": "append", "content": "Use metric units."}
    response = api_client.put(
        api_routes.groups_ai_providers_prompts_prompt_name(USER_PROMPT), json=data, headers=unique_user_fn_scoped.token
    )
    assert response.status_code == 200

    prompt = _get_prompt(response.json(), USER_PROMPT)
    assert prompt["mode"] == "append"
    assert prompt["content"] == "Use metric units."

    assert "Use metric units." in OpenAIService(unique_user_fn_scoped.repos).get_prompt(USER_PROMPT)


def test_update_prompt_override_replaces_existing(api_client: TestClient, unique_user_fn_scoped: TestUser):
    route = api_routes.groups_ai_providers_prompts_prompt_name(USER_PROMPT)
    api_client.put(route, json={"mode": "append", "content": "first"}, headers=unique_user_fn_scoped.token)
    response = api_client.put(
        route, json={"mode": "override", "content": "second"}, headers=unique_user_fn_scoped.token
    )
    assert response.status_code == 200

    prompt = _get_prompt(response.json(), USER_PROMPT)
    assert prompt["mode"] == "override"
    assert prompt["content"] == "second"
    assert prompt["defaultChanged"] is False

    overrides = unique_user_fn_scoped.repos.group_ai_prompt_overrides.get_all()
    assert [override.content for override in overrides] == ["second"]


def test_update_prompt_rejects_blank_content(api_client: TestClient, unique_user_fn_scoped: TestUser):
    response = api_client.put(
        api_routes.groups_ai_providers_prompts_prompt_name(USER_PROMPT),
        json={"mode": "append", "content": "   "},
        headers=unique_user_fn_scoped.token,
    )
    assert response.status_code == 422


def test_get_prompts_flags_changed_default(api_client: TestClient, unique_user_fn_scoped: TestUser):
    # Overrides saved against an older version of the built-in prompt
    for mode in (AIPromptMode.override, AIPromptMode.append):
        name = USER_PROMPT if mode == AIPromptMode.override else SYSTEM_PROMPT
        unique_user_fn_scoped.repos.group_ai_prompt_overrides.create(
            AIPromptOverrideCreate(name=name, mode=mode, content="custom", base_prompt_hash="stale")
        )

    response = api_client.get(api_routes.groups_ai_providers_prompts, headers=unique_user_fn_scoped.token)
    assert response.status_code == 200

    prompts = response.json()
    assert _get_prompt(prompts, USER_PROMPT)["defaultChanged"] is True
    # Appended instructions still apply on top of the new default, so there's nothing to flag
    assert _get_prompt(prompts, SYSTEM_PROMPT)["defaultChanged"] is False


def test_delete_prompt_resets_to_default(api_client: TestClient, unique_user_fn_scoped: TestUser):
    route = api_routes.groups_ai_providers_prompts_prompt_name(USER_PROMPT)
    api_client.put(route, json={"mode": "override", "content": "custom"}, headers=unique_user_fn_scoped.token)

    response = api_client.delete(route, headers=unique_user_fn_scoped.token)
    assert response.status_code == 200

    prompt = _get_prompt(response.json(), USER_PROMPT)
    assert prompt["mode"] is None
    assert prompt["content"] is None
    assert unique_user_fn_scoped.repos.group_ai_prompt_overrides.get_all() == []


def test_delete_uncustomized_prompt(api_client: TestClient, unique_user_fn_scoped: TestUser):
    response = api_client.delete(
        api_routes.groups_ai_providers_prompts_prompt_name(USER_PROMPT), headers=unique_user_fn_scoped.token
    )
    assert response.status_code == 200


def test_update_global_instructions(api_client: TestClient, unique_user_fn_scoped: TestUser):
    route = api_routes.groups_ai_providers_prompts_prompt_name(GLOBAL_PROMPT_NAME)
    response = api_client.put(
        route, json={"mode": "append", "content": "Use metric units."}, headers=unique_user_fn_scoped.token
    )
    assert response.status_code == 200
    assert response.json()["globalInstructions"] == "Use metric units."

    response = api_client.delete(route, headers=unique_user_fn_scoped.token)
    assert response.status_code == 200
    assert response.json()["globalInstructions"] is None


def test_update_global_instructions_cannot_override(api_client: TestClient, unique_user_fn_scoped: TestUser):
    response = api_client.put(
        api_routes.groups_ai_providers_prompts_prompt_name(GLOBAL_PROMPT_NAME),
        json={"mode": "override", "content": "custom"},
        headers=unique_user_fn_scoped.token,
    )
    assert response.status_code == 400


def test_update_unknown_prompt(api_client: TestClient, unique_user_fn_scoped: TestUser):
    for name in ("recipes.does-not-exist", "debug", "..secrets"):
        route = api_routes.groups_ai_providers_prompts_prompt_name(name)
        response = api_client.put(route, json={"mode": "append", "content": "x"}, headers=unique_user_fn_scoped.token)
        assert response.status_code == 404

        response = api_client.delete(route, headers=unique_user_fn_scoped.token)
        assert response.status_code == 404


def test_prompts_are_scoped_to_group(api_client: TestClient, unique_user_fn_scoped: TestUser, g2_user: TestUser):
    api_client.put(
        api_routes.groups_ai_providers_prompts_prompt_name(USER_PROMPT),
        json={"mode": "override", "content": "custom"},
        headers=unique_user_fn_scoped.token,
    )

    assert g2_user.repos.group_ai_prompt_overrides.get_all() == []
    assert OpenAIService(g2_user.repos).get_prompt(USER_PROMPT) == OpenAIService.get_default_prompt(USER_PROMPT)
