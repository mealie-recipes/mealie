from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, time, timedelta

from dateutil.parser import parse as parse_dt
from dateutil.tz import tzlocal
from fastapi.testclient import TestClient
from pydantic import UUID4
from pytest import fixture, mark

from mealie.schema.household.household import HouseholdRecipeSummary
from mealie.schema.meal_plan.new_meal import PlanEntryCreate
from mealie.schema.recipe.recipe import RecipeLastMade, RecipeSummary
from mealie.services.scheduler.tasks.create_timeline_events import create_mealplan_timeline_events
from tests.utils import api_routes
from tests.utils.factories import random_int, random_string
from tests.utils.fixture_schemas import TestUser


def test_no_mealplans():
    # make sure this task runs successfully even if it doesn't do anything
    create_mealplan_timeline_events()


@fixture
def enable_automatic_history(api_client: TestClient, admin_user: TestUser, unique_user: TestUser) -> Iterator[None]:
    with _mealplan_history(api_client, admin_user, unique_user, enabled=True):
        yield


@mark.usefixtures("enable_automatic_history")
def test_new_mealplan_event(api_client: TestClient, unique_user: TestUser, h2_user: TestUser):
    recipe_name = random_string(length=25)
    response = api_client.post(api_routes.recipes, json={"name": recipe_name}, headers=unique_user.token)
    assert response.status_code == 201

    response = api_client.get(api_routes.recipes_slug(recipe_name), headers=unique_user.token)
    original_recipe_data: dict = response.json()
    recipe = RecipeSummary.model_validate(original_recipe_data)
    recipe_id = recipe.id
    assert "lastMade" not in original_recipe_data

    # store the number of events, so we can compare later
    params = {"queryFilter": f"recipe_id={recipe_id}"}
    response = api_client.get(api_routes.recipes_timeline_events, params=params, headers=unique_user.token)
    response_json = response.json()
    initial_event_count = len(response_json["items"])

    new_plan = PlanEntryCreate(
        date=datetime.now(tzlocal()).date(), entry_type="dinner", recipe_id=recipe_id
    ).model_dump(by_alias=True)
    new_plan["date"] = datetime.now(tzlocal()).date().isoformat()
    new_plan["recipeId"] = str(recipe_id)

    response = api_client.post(api_routes.households_mealplans, json=new_plan, headers=unique_user.token)
    assert response.status_code == 201

    # run the task and check to make sure a new event was created from the mealplan
    create_mealplan_timeline_events()

    params = {
        "page": "1",
        "perPage": "-1",
        "orderBy": "created_at",
        "orderDirection": "desc",
        "queryFilter": f"recipe_id={recipe_id}",
    }
    response = api_client.get(api_routes.recipes_timeline_events, headers=unique_user.token, params=params)
    response_json = response.json()
    assert len(response_json["items"]) == initial_event_count + 1

    # make sure the mealplan entry type is in the subject
    event = response_json["items"][0]
    assert new_plan["entryType"].lower() in event["subject"].lower()

    # make sure the aggregate last made date is not exposed on the recipe
    response = api_client.get(api_routes.recipes_slug(recipe_name), headers=unique_user.token)
    new_recipe_data: dict = response.json()
    assert "lastMade" not in new_recipe_data

    # make sure nothing else was updated
    for data in [original_recipe_data, new_recipe_data]:
        data.pop("dateUpdated")
        data.pop("updatedAt")

    # instructions ids are generated randomly and aren't consistent between get requests
    old_instructions: list[dict] = original_recipe_data.pop("recipeInstructions")
    new_instructions: list[dict] = new_recipe_data.pop("recipeInstructions")
    assert len(old_instructions) == len(new_instructions)

    for old, new in zip(old_instructions, new_instructions, strict=True):
        old.pop("id")
        new.pop("id")
        assert old == new

    assert original_recipe_data == new_recipe_data

    # make sure the user's last made date was updated
    response = api_client.get(api_routes.households_self_recipes_recipe_slug(recipe_name), headers=unique_user.token)
    assert response.status_code == 200
    response_json = response.json()
    assert response_json["lastMade"]
    assert parse_dt(response_json["lastMade"]).date() == datetime.now(UTC).date()

    # make sure the other user's last made date was not updated
    response = api_client.get(api_routes.households_self_recipes_recipe_slug(recipe_name), headers=h2_user.token)
    assert response.status_code == 200
    response_json = response.json()
    assert response_json["lastMade"] is None


@mark.usefixtures("enable_automatic_history")
def test_new_mealplan_event_duplicates(api_client: TestClient, unique_user: TestUser):
    recipe_name = random_string(length=25)
    response = api_client.post(api_routes.recipes, json={"name": recipe_name}, headers=unique_user.token)
    assert response.status_code == 201

    response = api_client.get(api_routes.recipes_slug(recipe_name), headers=unique_user.token)
    recipe = RecipeSummary.model_validate(response.json())
    recipe_id = recipe.id

    # store the number of events, so we can compare later
    params = {"queryFilter": f"recipe_id={recipe_id}"}
    response = api_client.get(api_routes.recipes_timeline_events, params=params, headers=unique_user.token)
    response_json = response.json()
    initial_event_count = len(response_json["items"])

    new_plan = PlanEntryCreate(
        date=datetime.now(tzlocal()).date(), entry_type="dinner", recipe_id=recipe_id
    ).model_dump(by_alias=True)
    new_plan["date"] = datetime.now(tzlocal()).date().isoformat()
    new_plan["recipeId"] = str(recipe_id)

    response = api_client.post(api_routes.households_mealplans, json=new_plan, headers=unique_user.token)
    assert response.status_code == 201

    # run the task multiple times and make sure we only create one event
    for _ in range(3):
        create_mealplan_timeline_events()

    params = {
        "page": "1",
        "perPage": "-1",
        "orderBy": "created_at",
        "orderDirection": "desc",
        "queryFilter": f"recipe_id={recipe_id}",
    }
    response = api_client.get(api_routes.recipes_timeline_events, headers=unique_user.token, params=params)
    response_json = response.json()
    assert len(response_json["items"]) == initial_event_count + 1


@mark.parametrize("automatic_history", [True, False])
def test_new_mealplan_event_skipped_when_made_manually(
    api_client: TestClient, unique_user: TestUser, admin_user: TestUser, automatic_history: bool
) -> None:
    recipe, _ = _create_recipe_and_mealplan(api_client, unique_user, "dinner")
    before = _recipe_events(api_client, unique_user, recipe)
    made_this_dt = datetime.combine(datetime.now(tzlocal()).date(), time(23, 59, 59), tzinfo=tzlocal())
    with _mealplan_history(api_client, admin_user, unique_user, enabled=automatic_history):
        response = api_client.post(
            api_routes.recipes_timeline_events,
            json={
                "recipeId": str(recipe.id),
                "subject": random_string(),
                "eventType": "info",
                "timestamp": made_this_dt.isoformat(),
            },
            headers=unique_user.token,
        )
        assert response.status_code == 201
        expected = {**before, response.json()["id"]: str(unique_user.user_id)}
        response = api_client.patch(
            api_routes.recipes_slug_last_made(recipe.slug),
            json=RecipeLastMade(timestamp=made_this_dt).model_dump(mode="json"),
            headers=unique_user.token,
        )
        assert response.status_code == 200
        assert _recipe_events(api_client, unique_user, recipe) == expected
        assert _household_last_made(api_client, unique_user, recipe) == made_this_dt
        create_mealplan_timeline_events()
        assert _recipe_events(api_client, unique_user, recipe) == expected
        assert _household_last_made(api_client, unique_user, recipe) == made_this_dt

    if not automatic_history:
        with _mealplan_history(api_client, admin_user, unique_user, enabled=True):
            create_mealplan_timeline_events()
            assert _recipe_events(api_client, unique_user, recipe) == expected
            assert _household_last_made(api_client, unique_user, recipe) == made_this_dt


@mark.usefixtures("enable_automatic_history")
def test_new_mealplan_events_with_multiple_recipes(api_client: TestClient, unique_user: TestUser):
    recipes: list[RecipeSummary] = []
    for _ in range(3):
        recipe_name = random_string(length=25)
        response = api_client.post(api_routes.recipes, json={"name": recipe_name}, headers=unique_user.token)
        assert response.status_code == 201

        response = api_client.get(api_routes.recipes_slug(recipe_name), headers=unique_user.token)
        recipes.append(RecipeSummary.model_validate(response.json()))

    # store the number of events, so we can compare later
    params = {"queryFilter": f"recipe_id={recipes[0].id}"}
    response = api_client.get(api_routes.recipes_timeline_events, params=params, headers=unique_user.token)
    response_json = response.json()
    initial_event_count = len(response_json["items"])

    # create a few mealplans for each recipe
    mealplan_count_by_recipe_id: dict[UUID4, int] = {}
    for recipe in recipes:
        mealplan_count_by_recipe_id[recipe.id] = 0  # type: ignore
        for _ in range(random_int(1, 5)):
            new_plan = PlanEntryCreate(
                date=datetime.now(tzlocal()).date(), entry_type="dinner", recipe_id=str(recipe.id)
            ).model_dump(by_alias=True)
            new_plan["date"] = datetime.now(tzlocal()).date().isoformat()
            new_plan["recipeId"] = str(recipe.id)

            response = api_client.post(api_routes.households_mealplans, json=new_plan, headers=unique_user.token)
            assert response.status_code == 201
            mealplan_count_by_recipe_id[recipe.id] += 1  # type: ignore

    # run the task once and make sure the event counts are correct
    create_mealplan_timeline_events()

    for recipe in recipes:
        target_count = initial_event_count + mealplan_count_by_recipe_id[recipe.id]  # type: ignore
        params = {
            "page": "1",
            "perPage": "-1",
            "orderBy": "created_at",
            "orderDirection": "desc",
            "queryFilter": f"recipe_id={recipe.id}",
        }
        response = api_client.get(api_routes.recipes_timeline_events, headers=unique_user.token, params=params)
        response_json = response.json()
        assert len(response_json["items"]) == target_count

    # run the task a few more times and confirm the counts are the same
    for _ in range(3):
        create_mealplan_timeline_events()

    for recipe in recipes:
        target_count = initial_event_count + mealplan_count_by_recipe_id[recipe.id]  # type: ignore
        params = {
            "page": "1",
            "perPage": "-1",
            "orderBy": "created_at",
            "orderDirection": "desc",
            "queryFilter": f"recipe_id={recipe.id}",
        }
        response = api_client.get(api_routes.recipes_timeline_events, headers=unique_user.token, params=params)
        response_json = response.json()
        assert len(response_json["items"]) == target_count


@mark.usefixtures("enable_automatic_history")
def test_preserve_future_made_date(api_client: TestClient, unique_user: TestUser, h2_user: TestUser):
    recipe_name = random_string(length=25)
    response = api_client.post(api_routes.recipes, json={"name": recipe_name}, headers=unique_user.token)
    assert response.status_code == 201

    response = api_client.get(api_routes.recipes_slug(recipe_name), headers=unique_user.token)
    recipe = RecipeSummary.model_validate(response.json())
    recipe_id = str(recipe.id)

    future_dt = datetime.now(UTC) + timedelta(days=random_int(1, 10))
    response = api_client.patch(
        api_routes.recipes_slug_last_made(recipe.slug),
        json=RecipeLastMade(timestamp=future_dt).model_dump(mode="json"),
        headers=unique_user.token,
    )
    assert response.status_code == 200

    # verify the last made date was updated only on unique_user
    response = api_client.get(api_routes.households_self_recipes_recipe_slug(recipe.slug), headers=unique_user.token)
    household_recipe = HouseholdRecipeSummary.model_validate(response.json())
    assert household_recipe.last_made == future_dt

    response = api_client.get(api_routes.households_self_recipes_recipe_slug(recipe.slug), headers=h2_user.token)
    household_recipe = HouseholdRecipeSummary.model_validate(response.json())
    assert household_recipe.last_made is None

    new_plan = PlanEntryCreate(
        date=datetime.now(tzlocal()).date(), entry_type="dinner", recipe_id=recipe_id
    ).model_dump(by_alias=True)
    new_plan["date"] = datetime.now(tzlocal()).date().isoformat()
    new_plan["recipeId"] = str(recipe_id)

    response = api_client.post(api_routes.households_mealplans, json=new_plan, headers=unique_user.token)
    assert response.status_code == 201

    # run the task and make sure the recipe's last made date was not updated for either user
    create_mealplan_timeline_events()

    response = api_client.get(api_routes.households_self_recipes_recipe_slug(recipe.slug), headers=unique_user.token)
    assert response.status_code == 200
    household_recipe = HouseholdRecipeSummary.model_validate(response.json())
    assert household_recipe.last_made == future_dt

    response = api_client.get(api_routes.households_self_recipes_recipe_slug(recipe.slug), headers=h2_user.token)
    household_recipe = HouseholdRecipeSummary.model_validate(response.json())
    assert household_recipe.last_made is None


def _create_recipe_and_mealplan(api_client: TestClient, user: TestUser, entry_type: str) -> tuple[RecipeSummary, int]:
    recipe_name = random_string(length=25)
    response = api_client.post(api_routes.recipes, json={"name": recipe_name}, headers=user.token)
    assert response.status_code == 201

    response = api_client.get(api_routes.recipes_slug(recipe_name), headers=user.token)
    recipe = RecipeSummary.model_validate(response.json())

    params = {"queryFilter": f"recipe_id={recipe.id}"}
    response = api_client.get(api_routes.recipes_timeline_events, params=params, headers=user.token)
    initial_event_count = len(response.json()["items"])

    new_plan = PlanEntryCreate(
        date=datetime.now(tzlocal()).date(), entry_type=entry_type, recipe_id=recipe.id
    ).model_dump(by_alias=True)
    new_plan["date"] = datetime.now(tzlocal()).date().isoformat()
    new_plan["recipeId"] = str(recipe.id)
    response = api_client.post(api_routes.households_mealplans, json=new_plan, headers=user.token)
    assert response.status_code == 201

    return recipe, initial_event_count


@contextmanager
def _mealplan_history(api_client: TestClient, admin: TestUser, user: TestUser, *, enabled: bool) -> Iterator[None]:
    url = api_routes.admin_households_item_id(user.household_id)
    response = api_client.get(url, headers=admin.token)
    assert response.status_code == 200
    household = response.json()
    preferences = {**household["preferences"], "mealplanAutoTimelineEvents": enabled}
    response = api_client.put(url, json={**household, "preferences": preferences}, headers=admin.token)
    assert response.status_code == 200
    assert response.json()["preferences"]["mealplanAutoTimelineEvents"] is enabled
    try:
        yield
    finally:
        assert api_client.put(url, json=household, headers=admin.token).status_code == 200


def _recipe_events(api_client: TestClient, user: TestUser, recipe: RecipeSummary) -> dict[str, str]:
    response = api_client.get(
        api_routes.recipes_timeline_events,
        headers=user.token,
        params={"perPage": -1, "queryFilter": f"recipe_id={recipe.id}"},
    )
    assert response.status_code == 200
    return {event["id"]: event["userId"] for event in response.json()["items"]}


def _household_last_made(api_client: TestClient, user: TestUser, recipe: RecipeSummary) -> datetime | None:
    response = api_client.get(api_routes.households_self_recipes_recipe_slug(recipe.slug), headers=user.token)
    assert response.status_code == 200
    return HouseholdRecipeSummary.model_validate(response.json()).last_made


@mark.parametrize("owner_disabled", [True, False])
def test_automatic_history_uses_the_plan_household_preference(
    api_client: TestClient, unique_user: TestUser, h2_user: TestUser, admin_user: TestUser, owner_disabled: bool
) -> None:
    recipe, _ = _create_recipe_and_mealplan(api_client, unique_user, "dinner")
    today = datetime.now(tzlocal()).date()
    response = api_client.post(
        api_routes.households_mealplans,
        json={"date": today.isoformat(), "entryType": "dinner", "recipeId": str(recipe.id)},
        headers=h2_user.token,
    )
    assert response.status_code == 201
    plan = response.json()
    disabled, opted_in = (unique_user, h2_user) if owner_disabled else (h2_user, unique_user)
    previous_date = datetime.now(UTC) - timedelta(days=1) if owner_disabled else None
    if previous_date:
        response = api_client.patch(
            api_routes.recipes_slug_last_made(recipe.slug),
            json=RecipeLastMade(timestamp=previous_date).model_dump(mode="json"),
            headers=disabled.token,
        )
        assert response.status_code == 200
    before = _recipe_events(api_client, unique_user, recipe)

    with _mealplan_history(api_client, admin_user, opted_in, enabled=True):
        for _ in range(2):
            create_mealplan_timeline_events()

        after = _recipe_events(api_client, unique_user, recipe)
        assert before.items() <= after.items()
        assert [after[key] for key in after.keys() - before.keys()] == [str(opted_in.user_id)]
        assert _household_last_made(api_client, disabled, recipe) == previous_date
        last_made = _household_last_made(api_client, opted_in, recipe)
        assert last_made and last_made.astimezone(tzlocal()).date() == today
        response = api_client.get(f"{api_routes.households_mealplans}/{plan['id']}", headers=h2_user.token)
        assert response.status_code == 200
        assert response.json() == plan

    with _mealplan_history(api_client, admin_user, disabled, enabled=True):
        create_mealplan_timeline_events()
        after_enable = _recipe_events(api_client, unique_user, recipe)
        assert [after_enable[key] for key in after_enable.keys() - after.keys()] == [str(disabled.user_id)]
        last_made = _household_last_made(api_client, disabled, recipe)
        assert last_made and last_made.astimezone(tzlocal()).date() == today


def test_automatic_history_skips_households_without_preferences(
    api_client: TestClient, unique_user_fn_scoped: TestUser
) -> None:
    user = unique_user_fn_scoped
    recipe, _ = _create_recipe_and_mealplan(api_client, user, "dinner")
    before = _recipe_events(api_client, user, recipe)
    user.repos.household_preferences.delete(user.household_id)

    create_mealplan_timeline_events()

    assert _recipe_events(api_client, user, recipe) == before
    assert _household_last_made(api_client, user, recipe) is None


def _get_mealplan_event(
    api_client: TestClient, user: TestUser, recipe: RecipeSummary, initial_count: int, extra_headers: dict
) -> dict:
    create_mealplan_timeline_events()

    params = {
        "page": "1",
        "perPage": "-1",
        "orderBy": "created_at",
        "orderDirection": "desc",
        "queryFilter": f"recipe_id={recipe.id}",
    }
    response = api_client.get(
        api_routes.recipes_timeline_events, headers={**user.token, **extra_headers}, params=params
    )
    items = response.json()["items"]
    assert len(items) == initial_count + 1
    return items[0]


@mark.usefixtures("enable_automatic_history")
def test_mealplan_event_subject_is_translated(api_client: TestClient, unique_user: TestUser):
    """Mealplan timeline event subjects are stored as i18n key references and translated at serve time."""
    # --- dinner entry type ---
    recipe, initial_count = _create_recipe_and_mealplan(api_client, unique_user, "dinner")
    event = _get_mealplan_event(api_client, unique_user, recipe, initial_count, {"Accept-Language": "en-US"})

    expected = f"{unique_user.full_name} made this for dinner"
    assert event["subject"] == expected, f"expected {expected!r}, got {event['subject']!r}"

    # --- side entry type uses a distinct phrase ---
    recipe2, initial_count2 = _create_recipe_and_mealplan(api_client, unique_user, "side")
    event2 = _get_mealplan_event(api_client, unique_user, recipe2, initial_count2, {"Accept-Language": "en-US"})

    expected2 = f"{unique_user.full_name} made this as a side"
    assert event2["subject"] == expected2, f"expected {expected2!r}, got {event2['subject']!r}"

    # --- locale fallback: a locale with no messages file falls back to en-US ---
    recipe3, initial_count3 = _create_recipe_and_mealplan(api_client, unique_user, "lunch")
    event3 = _get_mealplan_event(api_client, unique_user, recipe3, initial_count3, {"Accept-Language": "xx-XX"})

    expected3 = f"{unique_user.full_name} made this for lunch"
    assert event3["subject"] == expected3, f"expected en-US fallback {expected3!r}, got {event3['subject']!r}"
