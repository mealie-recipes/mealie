import json

import pytest
from fastapi.testclient import TestClient

from mealie.schema.group.ai_providers import AIProviderCreate, AIProviderSettingsUpdate
from mealie.schema.openai.food_match import OpenAIFoodMatch, OpenAIFoodMatches
from mealie.schema.recipe.recipe_ingredient import IngredientFoodOut, IngredientFoodSave
from mealie.services.openai import OpenAIService
from tests.utils import api_routes
from tests.utils.factories import random_string
from tests.utils.fixture_schemas import TestUser


def set_matching(user: TestUser, enabled: bool, with_provider: bool = True) -> None:
    provider_id = None
    if with_provider:
        provider_id = user.repos.group_ai_providers.create(
            AIProviderCreate(name=random_string(), model="gpt-4o", api_key="test-key")
        ).id

    user.repos.group_ai_provider_settings.update(
        user.repos.group_id,
        AIProviderSettingsUpdate(
            default_provider_id=provider_id,
            audio_provider_id=None,
            image_provider_id=None,
            match_foods_with_ai=enabled,
        ),
    )


def create_food(user: TestUser, name: str) -> IngredientFoodOut:
    return user.repos.ingredient_foods.create(IngredientFoodSave(name=name, group_id=user.repos.group_id))


def mock_ai(monkeypatch: pytest.MonkeyPatch, matches: list[OpenAIFoodMatch]) -> list[dict]:
    """Installs a stand-in provider that returns `matches`, and returns the list of messages it was sent."""

    messages: list[dict] = []

    async def mock_get_response(self, prompt, message, *args, **kwargs):
        messages.append(json.loads(message))
        return OpenAIFoodMatches(matches=matches)

    monkeypatch.setattr(OpenAIService, "get_response", mock_get_response)
    return messages


def parse(api_client: TestClient, user: TestUser, ingredients: list[str]) -> list[dict]:
    response = api_client.post(
        api_routes.parser_ingredients,
        json={"parser": "brute", "ingredients": ingredients},
        headers=user.token,
    )
    assert response.status_code == 200
    return [parsed["ingredient"] for parsed in response.json()]


def test_unmatched_food_is_matched_with_ai(
    api_client: TestClient, unique_user: TestUser, monkeypatch: pytest.MonkeyPatch
):
    known, other = create_food(unique_user, random_string(20)), create_food(unique_user, random_string(20))
    unmatched = random_string(20)
    set_matching(unique_user, True)
    messages = mock_ai(monkeypatch, [OpenAIFoodMatch(name=unmatched, food=known.name)])

    ingredients = parse(api_client, unique_user, [f"1 cup {other.name}", f"1 cup {unmatched}"])

    assert ingredients[0]["food"]["id"] == str(other.id)
    assert ingredients[1]["food"]["id"] == str(known.id)

    # one request, only about the food that has no match
    assert len(messages) == 1
    assert messages[0]["unmatched"] == [{"name": unmatched, "lines": [f"1 cup {unmatched}"]}]
    assert {known.name, other.name} <= set(messages[0]["foods"])


def test_single_ingredient_is_matched_with_ai(
    api_client: TestClient, unique_user: TestUser, monkeypatch: pytest.MonkeyPatch
):
    known, unmatched = create_food(unique_user, random_string(20)), random_string(20)
    set_matching(unique_user, True)
    mock_ai(monkeypatch, [OpenAIFoodMatch(name=unmatched, food=known.name)])

    response = api_client.post(
        api_routes.parser_ingredient,
        json={"parser": "brute", "ingredient": f"1 cup {unmatched}"},
        headers=unique_user.token,
    )
    assert response.status_code == 200
    assert response.json()["ingredient"]["food"]["id"] == str(known.id)


def test_words_the_match_drops_are_kept_in_the_note(
    api_client: TestClient, unique_user: TestUser, monkeypatch: pytest.MonkeyPatch
):
    known, unmatched = create_food(unique_user, random_string(20)), random_string(20)
    set_matching(unique_user, True)
    messages = mock_ai(monkeypatch, [OpenAIFoodMatch(name=unmatched, food=known.name, dropped="large")])

    # both lines have the same food, so AI is asked about it once
    ingredients = parse(api_client, unique_user, [f"1 cup {unmatched}", f"1 cup {unmatched}, at room temperature"])
    assert len(messages[0]["unmatched"]) == 1
    assert [ingredient["food"]["id"] for ingredient in ingredients] == [str(known.id)] * 2
    assert ingredients[0]["note"] == "large"
    assert ingredients[1]["note"] == "large, at room temperature"


@pytest.mark.parametrize("enabled, with_provider", [(False, True), (True, False)])
def test_no_request_when_the_setting_is_not_in_effect(
    api_client: TestClient,
    unique_user: TestUser,
    monkeypatch: pytest.MonkeyPatch,
    enabled: bool,
    with_provider: bool,
):
    create_food(unique_user, random_string(20))
    set_matching(unique_user, enabled, with_provider=with_provider)
    messages = mock_ai(monkeypatch, [])

    ingredients = parse(api_client, unique_user, [f"1 cup {random_string(20)}"])
    assert not ingredients[0]["food"].get("id")
    assert not messages


def test_no_request_when_every_food_has_a_match(
    api_client: TestClient, unique_user: TestUser, monkeypatch: pytest.MonkeyPatch
):
    known = create_food(unique_user, random_string(20))
    set_matching(unique_user, True)
    messages = mock_ai(monkeypatch, [])

    parse(api_client, unique_user, [f"1 cup {known.name}"])
    assert not messages


def test_answers_that_are_not_usable_are_ignored(
    api_client: TestClient, unique_user: TestUser, monkeypatch: pytest.MonkeyPatch
):
    known, unmatched = create_food(unique_user, random_string(20)), random_string(20)
    set_matching(unique_user, True)
    mock_ai(
        monkeypatch,
        [
            OpenAIFoodMatch(name=unmatched, food=random_string(20), dropped=random_string()),
            OpenAIFoodMatch(name=unmatched, food=None),
            OpenAIFoodMatch(name=random_string(20), food=known.name),
        ],
    )

    ingredients = parse(api_client, unique_user, [f"1 cup {unmatched}"])
    assert ingredients[0]["food"]["name"] == unmatched
    assert not ingredients[0]["food"].get("id")
    assert not ingredients[0]["note"]


def test_ai_failure_keeps_the_parsed_ingredients(
    api_client: TestClient, unique_user: TestUser, monkeypatch: pytest.MonkeyPatch
):
    create_food(unique_user, random_string(20))
    unmatched = random_string(20)
    set_matching(unique_user, True)

    async def mock_get_response(*args, **kwargs):
        raise Exception("provider is down")

    monkeypatch.setattr(OpenAIService, "get_response", mock_get_response)

    ingredients = parse(api_client, unique_user, [f"1 cup {unmatched}"])
    assert ingredients[0]["food"]["name"] == unmatched
