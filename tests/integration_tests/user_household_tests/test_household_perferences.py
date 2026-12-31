from fastapi.testclient import TestClient
from pytest import mark

from mealie.schema.household.household_preferences import HouseholdPreferencesUpdate
from tests.utils import api_routes
from tests.utils.assertion_helpers import assert_ignore_keys
from tests.utils.factories import random_bool
from tests.utils.fixture_schemas import TestUser


def test_get_preferences(api_client: TestClient, unique_user: TestUser) -> None:
    response = api_client.get(api_routes.households_preferences, headers=unique_user.token)
    assert response.status_code == 200

    preferences = response.json()

    assert preferences["recipePublic"] in {True, False}
    assert preferences["recipeShowNutrition"] in {True, False}
    assert preferences["mealplanAutoTimelineEvents"] is False


def test_preferences_in_household(api_client: TestClient, unique_user: TestUser) -> None:
    response = api_client.get(api_routes.households_self, headers=unique_user.token)

    assert response.status_code == 200

    household = response.json()

    assert household["preferences"] is not None

    # Spot Check
    assert household["preferences"]["recipePublic"] in {True, False}
    assert household["preferences"]["recipeShowNutrition"] in {True, False}


def test_update_preferences(api_client: TestClient, user_tuple: list[TestUser]) -> None:
    unique_user, other_user = user_tuple

    user = other_user.repos.users.get_one(unique_user.user_id)
    assert user
    user.can_manage_household = True
    other_user.repos.users.update(user.id, user)

    new_data = HouseholdPreferencesUpdate(recipe_public=random_bool(), recipe_show_nutrition=random_bool())
    response = api_client.put(api_routes.households_preferences, json=new_data.model_dump(), headers=unique_user.token)
    assert response.status_code == 200

    preferences = response.json()
    assert preferences is not None
    assert preferences["recipePublic"] == new_data.recipe_public
    assert preferences["recipeShowNutrition"] == new_data.recipe_show_nutrition
    assert_ignore_keys(new_data.model_dump(by_alias=True), preferences, ["id", "householdId"])


@mark.parametrize("enabled", [True, False])
def test_mealplan_auto_timeline_preference_round_trip(
    api_client: TestClient, unique_user_fn_scoped: TestUser, enabled: bool
) -> None:
    headers = unique_user_fn_scoped.token
    response = api_client.get(api_routes.households_preferences, headers=headers)
    assert response.status_code == 200
    legacy_preferences = response.json()
    assert legacy_preferences.pop("mealplanAutoTimelineEvents") is False

    response = api_client.put(
        api_routes.households_preferences,
        json={**legacy_preferences, "mealplanAutoTimelineEvents": not enabled},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["mealplanAutoTimelineEvents"] is not enabled

    response = api_client.put(
        api_routes.households_preferences,
        json={**legacy_preferences, "mealplanAutoTimelineEvents": enabled},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["mealplanAutoTimelineEvents"] is enabled

    legacy_preferences["firstDayOfWeek"] = 2
    response = api_client.put(api_routes.households_preferences, json=legacy_preferences, headers=headers)
    assert response.status_code == 200
    assert response.json()["firstDayOfWeek"] == 2
    assert response.json()["mealplanAutoTimelineEvents"] is enabled
    assert (
        api_client.get(api_routes.households_preferences, headers=headers).json()["mealplanAutoTimelineEvents"]
        is enabled
    )
    household = api_client.get(api_routes.households_self, headers=headers).json()
    assert household["preferences"]["mealplanAutoTimelineEvents"] is enabled

    response = api_client.put(
        api_routes.households_preferences,
        json={**legacy_preferences, "mealplanAutoTimelineEvents": None},
        headers=headers,
    )
    assert response.status_code == 422


def test_mealplan_auto_timeline_preference_requires_household_manage(
    api_client: TestClient, unprivileged_user: TestUser
) -> None:
    response = api_client.put(
        api_routes.households_preferences, json={"mealplanAutoTimelineEvents": False}, headers=unprivileged_user.token
    )
    assert response.status_code == 403
