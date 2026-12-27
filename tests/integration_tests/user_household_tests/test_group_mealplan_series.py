from datetime import date, timedelta
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from mealie.routes.households import controller_mealplan_series
from mealie.routes.households.controller_mealplan import GroupMealplanController
from mealie.routes.households.controller_mealplan_series import MealPlanSeriesController
from mealie.services.event_bus_service.event_types import EventTypes
from mealie.services.household_services import meal_plan_series_service
from mealie.services.household_services.meal_plan_series_service import MealPlanSeriesService
from tests.utils import api_routes
from tests.utils.fixture_schemas import TestUser


@pytest.mark.parametrize(("frequency", "interval", "step"), [("daily", 3, 3), ("weekly", 2, 14)])
def test_create_series_and_read_past_horizon(
    api_client: TestClient,
    unique_user: TestUser,
    monkeypatch: pytest.MonkeyPatch,
    frequency: str,
    interval: int,
    step: int,
) -> None:
    today = date(2026, 2, 2)
    monkeypatch.setattr(meal_plan_series_service, "local_today", lambda: today)
    publish = Mock()
    monkeypatch.setattr(GroupMealplanController, "publish_event", publish)
    title = f"Pizza {frequency}"
    response = api_client.post(
        api_routes.households_mealplans,
        json={"date": today.isoformat(), "title": title, "repeat": {"frequency": frequency, "interval": interval}},
        headers=unique_user.token,
    )
    assert response.status_code == 201, response.text
    item = response.json()
    assert item["seriesId"]
    assert item["series"]["interval"] == interval
    publish.assert_called_once()
    assert publish.call_args.kwargs["event_type"] == EventTypes.mealplan_entry_created

    response = api_client.get(
        api_routes.households_mealplans,
        params={"start_date": today.isoformat(), "end_date": (today + timedelta(weeks=12)).isoformat(), "perPage": -1},
        headers=unique_user.token,
    )
    assert response.status_code == 200
    dates = [meal["date"] for meal in response.json()["items"] if meal["seriesId"] == item["seriesId"]]
    assert dates == [(today + timedelta(days=i)).isoformat() for i in range(0, 57, step)]
    listing = api_client.get(api_routes.households_mealplans_series, headers=unique_user.token)
    series = next(series for series in listing.json() if series["id"] == item["seriesId"])
    assert series["generatedUntil"] == (today + timedelta(weeks=8)).isoformat()

    publish.reset_mock()
    url = api_routes.households_mealplans_item_id(item["id"])
    response = api_client.put(url, json={**item, "title": "Pasta", "scope": "following"}, headers=unique_user.token)
    assert response.status_code == 200, response.text
    publish.assert_called_once()
    assert publish.call_args.kwargs["event_type"] == EventTypes.mealplan_entry_updated

    publish.reset_mock()
    response = api_client.delete(url, params={"scope": "following"}, headers=unique_user.token)
    assert response.status_code == 200
    publish.assert_called_once()
    assert publish.call_args.kwargs["event_type"] == EventTypes.mealplan_entry_deleted


def test_following_cannot_move_back_over_an_earlier_meal(
    api_client: TestClient, unique_user: TestUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    today = date(2026, 2, 2)
    monkeypatch.setattr(meal_plan_series_service, "local_today", lambda: today)
    headers = unique_user.token
    response = api_client.post(
        api_routes.households_mealplans,
        json={
            "date": today.isoformat(),
            "title": "Pasta",
            "repeat": {"frequency": "daily", "interval": 1, "until": (today + timedelta(days=3)).isoformat()},
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    series_id = response.json()["seriesId"]

    def meals() -> list[dict]:
        response = api_client.get(
            api_routes.households_mealplans,
            params={"start_date": today.isoformat(), "end_date": (today + timedelta(days=3)).isoformat()},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        return [meal for meal in response.json()["items"] if meal["seriesId"] == series_id]

    before = meals()
    _, second, third, _ = before
    response = api_client.put(
        api_routes.households_mealplans_item_id(third["id"]),
        json={**third, "date": second["date"], "scope": "following", "title": "Pizza"},
        headers=headers,
    )
    assert response.status_code == 422, response.text
    assert "Start the edit from an earlier meal" in response.json()["detail"]["message"]
    assert meals() == before


def test_server_date_uses_server_calendar(
    api_client: TestClient, unique_user: TestUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    today = date(2026, 3, 2)
    monkeypatch.setattr(controller_mealplan_series, "local_today", lambda: today)
    response = api_client.get(api_routes.households_mealplans_series_today, headers=unique_user.token)
    assert response.status_code == 200, response.text
    assert response.json() == today.isoformat()
    assert response.headers["Cache-Control"] == "no-store"


def test_repeat_week_does_not_treat_unrelated_error_as_invalid_input(
    api_client: TestClient, unique_user: TestUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(MealPlanSeriesService, "repeat_week", Mock(side_effect=ValueError("household_id not set")))
    with pytest.raises(ValueError, match="household_id not set"):
        api_client.post(
            api_routes.households_mealplans_series_repeat_week,
            json={"startDate": "2026-03-02", "intervalWeeks": 1},
            headers=unique_user.token,
        )


def test_repeat_week_rejects_end_date_before_last_eligible_meal(
    api_client: TestClient, unique_user: TestUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    today = date(2026, 3, 2)
    monkeypatch.setattr(meal_plan_series_service, "local_today", lambda: today)
    headers = unique_user.token
    dates = [today.isoformat(), (today + timedelta(days=5)).isoformat()]
    urls = []
    for day in dates:
        response = api_client.post(
            api_routes.households_mealplans, json={"date": day, "title": "Soup"}, headers=headers
        )
        assert response.status_code == 201, response.text
        urls.append(api_routes.households_mealplans_item_id(response.json()["id"]))

    url = api_routes.households_mealplans_series_repeat_week
    payload = {"startDate": dates[0], "intervalWeeks": 1, "until": dates[0]}
    response = api_client.post(url, json=payload, headers=headers)
    assert response.status_code == 422, response.text
    assert dates[1] in response.json()["detail"]["message"]
    for item_url in urls:
        assert api_client.get(item_url, headers=headers).json()["seriesId"] is None

    response = api_client.post(url, json={**payload, "until": dates[1]}, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json() == {"repeated": 2, "skipped": 0}
    for item_url in urls:
        series_id = api_client.get(item_url, headers=headers).json()["seriesId"]
        stop_url = api_routes.households_mealplans_series_series_id_stop(series_id)
        assert api_client.post(stop_url, headers=headers).status_code == 204


def test_repeat_week_stop_and_scope_errors(
    api_client: TestClient, unique_user: TestUser, h2_user: TestUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    today = date(2026, 3, 2)
    monkeypatch.setattr(meal_plan_series_service, "local_today", lambda: today)
    publish = Mock()
    monkeypatch.setattr(MealPlanSeriesController, "publish_event", publish)
    headers = unique_user.token
    meal_data = {"date": today.isoformat(), "endDate": (today + timedelta(days=6)).isoformat(), "title": "Soup"}
    response = api_client.post(
        api_routes.households_mealplans,
        json={**meal_data, "repeat": {"frequency": "daily", "interval": 1}},
        headers=headers,
    )
    assert response.status_code == 422
    response = api_client.post(api_routes.households_mealplans, json=meal_data, headers=headers)
    assert response.status_code == 201
    meal = response.json()
    assert meal["seriesId"] is None

    payload = {"startDate": today.isoformat(), "intervalWeeks": 4}
    url = api_routes.households_mealplans_series_repeat_week
    assert api_client.post(url, json=payload, headers=headers).json() == {"repeated": 1, "skipped": 0}
    assert api_client.post(url, json=payload, headers=headers).json() == {"repeated": 0, "skipped": 1}
    publish.assert_called_once()
    assert publish.call_args.kwargs["document_data"].repeated == 1
    publish.reset_mock()
    meal_url = api_routes.households_mealplans_item_id(meal["id"])
    meal = api_client.get(meal_url, headers=headers).json()
    stop_url = api_routes.households_mealplans_series_series_id_stop(meal["seriesId"])
    assert api_client.post(stop_url, headers=h2_user.token).status_code == 404
    assert api_client.get(api_routes.households_mealplans_series, headers=h2_user.token).json() == []

    today += timedelta(weeks=1)
    assert api_client.delete(meal_url, params={"scope": "following"}, headers=headers).status_code == 422
    response = api_client.put(meal_url, json={**meal, "scope": "following", "title": "Pasta"}, headers=headers)
    assert response.status_code == 422
    assert api_client.post(stop_url, headers=headers).status_code == 204
    publish.assert_called_once()
    assert str(publish.call_args.kwargs["document_data"].series_id) == meal["seriesId"]
    assert api_client.get(api_routes.households_mealplans_series, headers=headers).json() == []
    assert api_client.get(meal_url, headers=headers).json()["title"] == "Soup"


def test_randomize_changes_only_the_saved_meal(
    api_client: TestClient, unique_user: TestUser, h2_user: TestUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    today = date(2026, 4, 6)
    end_date = today + timedelta(days=6)
    monkeypatch.setattr(meal_plan_series_service, "local_today", lambda: today)
    headers = unique_user.token
    recipes = []
    for name in ("Original meal for randomize", "Replacement meal for randomize"):
        response = api_client.post(api_routes.recipes, json={"name": name}, headers=headers)
        assert response.status_code == 201, response.text
        recipe = unique_user.repos.recipes.get_one(response.json())
        assert recipe is not None
        recipes.append(recipe)
    original, replacement = recipes
    response = api_client.post(
        api_routes.households_mealplans,
        json={
            "date": today.isoformat(),
            "endDate": end_date.isoformat(),
            "entryType": "dinner",
            "recipeId": str(original.id),
            "recipeScale": 2,
            "repeat": {"frequency": "weekly", "interval": 1, "until": (today + timedelta(weeks=1)).isoformat()},
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    entry = response.json()
    pick_recipe = Mock(return_value=replacement)
    publish = Mock()
    monkeypatch.setattr(GroupMealplanController, "_pick_random_recipe", pick_recipe)
    monkeypatch.setattr(GroupMealplanController, "publish_event", publish)
    url = api_routes.households_mealplans_item_id_randomize(entry["id"])

    assert api_client.post(url, headers=h2_user.token).status_code == 404
    pick_recipe.assert_not_called()
    response = api_client.post(url, headers=headers)
    assert response.status_code == 200, response.text
    updated = response.json()
    pick_recipe.assert_called_once_with(today, "dinner", end_date)
    for field in ("id", "seriesId", "date", "endDate", "entryType", "position"):
        assert updated[field] == entry[field]
    assert updated["recipeId"] == str(replacement.id)
    assert updated["recipeScale"] == 1
    publish.assert_called_once()
    assert publish.call_args.kwargs["event_type"] == EventTypes.mealplan_entry_updated

    listing = api_client.get(
        api_routes.households_mealplans,
        params={"start_date": today.isoformat(), "end_date": entry["series"]["until"], "include_week_entries": True},
        headers=headers,
    )
    assert listing.status_code == 200, listing.text
    meals = [meal for meal in listing.json()["items"] if meal["seriesId"] == entry["seriesId"]]
    assert [(meal["recipeId"], meal["recipeScale"]) for meal in meals] == [
        (str(replacement.id), 1),
        (str(original.id), 2),
    ]
    stop_url = api_routes.households_mealplans_series_series_id_stop(entry["seriesId"])
    assert api_client.post(stop_url, headers=headers).status_code == 204


def test_delete_recipe_removes_series(api_client: TestClient, unique_user: TestUser) -> None:
    headers = unique_user.token
    slug = api_client.post(api_routes.recipes, json={"name": "Recurring soup recipe"}, headers=headers).json()
    recipe_url = api_routes.recipes_slug(slug)
    recipe = api_client.get(recipe_url, headers=headers).json()
    meal = api_client.post(
        api_routes.households_mealplans,
        json={
            "date": meal_plan_series_service.local_today().isoformat(),
            "recipeId": recipe["id"],
            "repeat": {"frequency": "weekly", "interval": 1},
        },
        headers=headers,
    )
    assert meal.status_code == 201, meal.text
    entry = meal.json()
    assert entry["seriesId"]
    assert api_client.delete(recipe_url, headers=headers).is_success
    assert api_client.get(api_routes.households_mealplans_series, headers=headers).json() == []
