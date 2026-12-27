from datetime import date, timedelta
from uuid import UUID

import pytest

from mealie.core.exceptions import InvalidMealPlanSeries
from mealie.schema.meal_plan import (
    PlanEntryOut,
    PlanEntrySave,
    PlanEntryType,
    PlanEntryUpdate,
    PlanSeriesCreate,
    PlanSeriesFrequency,
    PlanSeriesSave,
    PlanSeriesScope,
    PlanWeekRepeatCreate,
)
from mealie.services.household_services import meal_plan_series_service
from mealie.services.household_services.meal_plan_series_service import (
    MealPlanSeriesService,
    occurrence_dates,
)
from tests.utils.fixture_schemas import TestUser

START = date(2026, 1, 5)


@pytest.mark.parametrize(
    ("frequency", "interval", "is_week", "offsets"),
    [
        (PlanSeriesFrequency.daily, 3, False, [3, 6, 9, 12, 15]),
        (PlanSeriesFrequency.weekly, 1, False, [7, 14]),
        (PlanSeriesFrequency.weekly, 2, True, [14]),
    ],
)
def test_occurrence_dates(
    unique_user: TestUser, frequency: PlanSeriesFrequency, interval: int, is_week: bool, offsets: list[int]
) -> None:
    series = PlanSeriesSave(
        frequency=frequency,
        interval=interval,
        start_date=START,
        until=START + timedelta(days=16),
        generated_until=START,
        is_week_entry=is_week,
        entry_type=PlanEntryType.lunch,
        group_id=UUID(unique_user.group_id),
        household_id=UUID(unique_user.household_id),
        user_id=unique_user.user_id,
    )
    assert occurrence_dates(series, START + timedelta(days=2), START + timedelta(days=28)) == [
        START + timedelta(days=offset) for offset in offsets
    ]


def test_extend_catches_up_without_restoring_deleted_meals(
    unique_user: TestUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    repos = unique_user.repos
    service = MealPlanSeriesService(repos)
    monkeypatch.setattr(meal_plan_series_service, "local_today", lambda: START)
    linked = service.create_entry(
        meal_data(unique_user, START, "Soup", week=True),
        PlanSeriesCreate(frequency=PlanSeriesFrequency.weekly, interval=1),
    )
    assert linked.series_id is not None

    def meals():
        return [meal for meal in repos.meals.get_all() if meal.series_id == linked.series_id]

    assert len(meals()) == 9
    assert all(meal.end_date == meal.date + timedelta(days=6) for meal in meals())
    deleted_date = START + timedelta(weeks=2)
    repos.meals.delete(next(meal.id for meal in meals() if meal.date == deleted_date))
    stale_series = repos.meal_plan_series.get_one(linked.series_id)
    assert stale_series is not None

    monkeypatch.setattr(meal_plan_series_service, "local_today", lambda: START + timedelta(weeks=3))
    service.extend()
    service.extend(stale_series)
    service.extend()
    assert sorted(meal.date for meal in meals()) == [START + timedelta(weeks=i) for i in range(12) if i != 2]


def meal_data(user: TestUser, day: date, title: str, *, week: bool = False) -> PlanEntrySave:
    return PlanEntrySave(
        date=day,
        end_date=day + timedelta(days=6) if week else None,
        title=title,
        group_id=UUID(user.group_id),
        user_id=user.user_id,
    )


def update_data(meal: PlanEntryOut, **values: object) -> PlanEntryUpdate:
    return PlanEntryUpdate.model_validate(meal.model_dump() | values)


def test_create_rolls_back_meal_and_series_on_error(unique_user: TestUser, monkeypatch: pytest.MonkeyPatch) -> None:
    repos = unique_user.repos
    service = MealPlanSeriesService(repos)
    monkeypatch.setattr(meal_plan_series_service, "local_today", lambda: START)
    before_meals = {meal.id for meal in repos.meals.get_all()}
    before_series = {series.id for series in repos.meal_plan_series.get_all()}
    create_many = repos.meals.create_many_for_series

    def fail_after_creating_meals(series_id: UUID, rows: list[dict]) -> None:
        create_many(series_id, rows)
        raise RuntimeError("Cannot create later meals")

    monkeypatch.setattr(repos.meals, "create_many_for_series", fail_after_creating_meals)
    with pytest.raises(RuntimeError, match="Cannot create later meals"):
        service.create_entry(
            meal_data(unique_user, START, "Pasta"), PlanSeriesCreate(frequency=PlanSeriesFrequency.weekly, interval=1)
        )
    assert {meal.id for meal in repos.meals.get_all()} == before_meals
    assert {series.id for series in repos.meal_plan_series.get_all()} == before_series


def test_same_repeat_rule_keeps_edit_to_one_meal(unique_user: TestUser, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(meal_plan_series_service, "local_today", lambda: START)
    repos = unique_user.repos
    service = MealPlanSeriesService(repos)
    repeat = PlanSeriesCreate(frequency=PlanSeriesFrequency.weekly, interval=1, until=START + timedelta(weeks=1))
    first = service.create_entry(meal_data(unique_user, START, "Pasta"), repeat)

    service.update_from(first, update_data(first, title="Pizza", repeat=repeat.model_dump()), PlanSeriesScope.this)

    meals = sorted((meal for meal in repos.meals.get_all() if meal.series_id == first.series_id), key=lambda m: m.date)
    assert [meal.title for meal in meals] == ["Pizza", "Pasta"]


def test_following_replaces_exceptions_but_keeps_past(unique_user: TestUser, monkeypatch: pytest.MonkeyPatch) -> None:
    today = START + timedelta(weeks=12)
    monkeypatch.setattr(meal_plan_series_service, "local_today", lambda: today)
    service = MealPlanSeriesService(unique_user.repos)
    first = service.create_entry(
        meal_data(unique_user, today, "Pasta"), PlanSeriesCreate(frequency=PlanSeriesFrequency.weekly, interval=1)
    )
    following = PlanSeriesScope.following

    def meals() -> list[PlanEntryOut]:
        return sorted(
            (meal for meal in unique_user.repos.meals.get_all() if meal.series_id == first.series_id),
            key=lambda meal: meal.date,
        )

    second, third, fourth = meals()[1:4]
    service.update_from(third, update_data(third, title="Risotto"), PlanSeriesScope.this)
    service.delete_from(fourth, PlanSeriesScope.this)
    today += timedelta(days=1)
    with pytest.raises(InvalidMealPlanSeries, match="past meal"):
        service.update_from(first, update_data(first, title="Salad"), following)
    with pytest.raises(InvalidMealPlanSeries, match="past meal"):
        service.delete_from(first, following)

    service.update_from(second, update_data(second, recipe_scale=2), following)
    assert meals()[0].recipe_scale == 1
    assert (meals()[2].title, meals()[2].recipe_scale) == ("Pasta", 2)
    assert meals()[3].date == fourth.date

    moved = service.update_from(second, update_data(second, date=second.date + timedelta(days=1)), following)
    assert meals()[1].date == moved.date
    assert meals()[2].date == moved.date + timedelta(weeks=1)

    detached = service.update_from(moved, update_data(moved, repeat=None), PlanSeriesScope.this)
    assert detached.series is None
    assert detached.series_id is None
    assert [meal.id for meal in meals()] == [first.id]


@pytest.mark.parametrize("move_first", [False, True])
def test_move_weekly_series_earlier_into_a_gap(
    unique_user: TestUser, monkeypatch: pytest.MonkeyPatch, move_first: bool
) -> None:
    monkeypatch.setattr(meal_plan_series_service, "local_today", lambda: START)
    repos = unique_user.repos
    service = MealPlanSeriesService(repos)
    first = service.create_entry(
        meal_data(unique_user, START, "Pasta"),
        PlanSeriesCreate(frequency=PlanSeriesFrequency.weekly, interval=1, until=START + timedelta(weeks=3)),
    )

    def meals() -> list[PlanEntryOut]:
        return sorted(
            (meal for meal in repos.meals.get_all() if meal.series_id == first.series_id), key=lambda meal: meal.date
        )

    second = meals()[1]
    new_start = START + timedelta(days=5)
    if move_first:
        # The earlier occurrence keeps its scheduled date, but was dragged onto the new cycle's second date.
        service.update_from(first, update_data(first, date=new_start + timedelta(weeks=1)), PlanSeriesScope.this)
        before = meals()
        with pytest.raises(InvalidMealPlanSeries, match="Start the edit from an earlier meal"):
            service.update_from(second, update_data(second, date=new_start, title="Pizza"), PlanSeriesScope.following)
        assert meals() == before
    else:
        moved = service.update_from(
            second, update_data(second, date=new_start, title="Pizza"), PlanSeriesScope.following
        )
        after = meals()
        assert after[0].id == first.id
        assert after[1].id == moved.id == second.id
        assert [(meal.date, meal.title) for meal in after] == [
            (START, "Pasta"),
            *((new_start + timedelta(weeks=i), "Pizza") for i in range(3)),
        ]


@pytest.mark.parametrize("original_date_passed", [False, True])
def test_following_edit_keeps_a_moved_meal_and_the_original_cadence(
    unique_user: TestUser, monkeypatch: pytest.MonkeyPatch, original_date_passed: bool
) -> None:
    today = START
    monkeypatch.setattr(meal_plan_series_service, "local_today", lambda: today)
    repos = unique_user.repos
    service = MealPlanSeriesService(repos)
    first = service.create_entry(
        meal_data(unique_user, START, "Pasta"),
        PlanSeriesCreate(frequency=PlanSeriesFrequency.weekly, interval=1, until=START + timedelta(weeks=3)),
    )

    def meals() -> list[PlanEntryOut]:
        return sorted(
            (meal for meal in repos.meals.get_all() if meal.series_id == first.series_id), key=lambda meal: meal.date
        )

    second = meals()[1]
    wednesday = second.date + timedelta(days=2)
    moved = service.update_from(second, update_data(second, date=wednesday), PlanSeriesScope.this)
    if original_date_passed:
        today = second.date + timedelta(days=1)
    updated = service.update_from(moved, update_data(moved, title="Pizza"), PlanSeriesScope.following)

    assert (updated.id, updated.date) == (second.id, wednesday)
    assert repos.meals.get_series_date(updated.id) == second.date
    assert [(meal.date, meal.title) for meal in meals()] == [
        (START, "Pasta"),
        (wednesday, "Pizza"),
        (START + timedelta(weeks=2), "Pizza"),
        (START + timedelta(weeks=3), "Pizza"),
    ]


@pytest.mark.parametrize("day_of_week", [1, 6])
def test_current_week_allows_series_edits_and_delete(
    unique_user: TestUser, monkeypatch: pytest.MonkeyPatch, day_of_week: int
) -> None:
    today = START
    monkeypatch.setattr(meal_plan_series_service, "local_today", lambda: today)
    repos = unique_user.repos
    service = MealPlanSeriesService(repos)
    first = service.create_entry(
        meal_data(unique_user, START, "Pasta", week=True),
        PlanSeriesCreate(frequency=PlanSeriesFrequency.weekly, interval=1, until=START + timedelta(weeks=3)),
    )

    today += timedelta(weeks=1, days=day_of_week)
    current_week = START + timedelta(weeks=1)
    entry = next(
        meal for meal in repos.meals.get_all() if meal.series_id == first.series_id and meal.date == current_week
    )
    assert first.series is not None
    updated = service.update_from(
        entry,
        update_data(entry, title="Pizza", repeat={"frequency": "weekly", "interval": 2, "until": first.series.until}),
        PlanSeriesScope.following,
    )
    assert updated.date == current_week
    assert updated.end_date == current_week + timedelta(days=6)
    meals = sorted(
        (meal for meal in repos.meals.get_all() if meal.series_id == first.series_id), key=lambda meal: meal.date
    )
    assert [(meal.date, meal.title) for meal in meals] == [
        (START, "Pasta"),
        (current_week, "Pizza"),
        (START + timedelta(weeks=3), "Pizza"),
    ]
    service.delete_from(updated, PlanSeriesScope.following)
    assert [meal.id for meal in repos.meals.get_all() if meal.series_id == first.series_id] == [first.id]


def test_repeat_change_starts_a_new_cycle(unique_user: TestUser, monkeypatch: pytest.MonkeyPatch) -> None:
    today = START + timedelta(weeks=36)
    monkeypatch.setattr(meal_plan_series_service, "local_today", lambda: today)
    repos = unique_user.repos
    service = MealPlanSeriesService(repos)
    first = service.create_entry(
        meal_data(unique_user, today, "Pizza"), PlanSeriesCreate(frequency=PlanSeriesFrequency.weekly, interval=1)
    )
    assert first.series_id is not None

    def meals() -> list[PlanEntryOut]:
        return sorted(
            (meal for meal in repos.meals.get_all() if meal.series_id == first.series_id), key=lambda meal: meal.date
        )

    second = meals()[1]
    service.update_from(
        second, update_data(second, repeat={"frequency": "weekly", "interval": 2}), PlanSeriesScope.this
    )
    assert [meal.date for meal in meals()] == [today + timedelta(weeks=i) for i in (0, 1, 3, 5, 7)]
    service.delete_from(meals()[2], PlanSeriesScope.following)
    assert [meal.id for meal in meals()] == [first.id, second.id]
    service.extend()
    assert [meal.id for meal in meals()] == [first.id, second.id]


def test_repeat_week_rotation_and_stop(unique_user: TestUser, monkeypatch: pytest.MonkeyPatch) -> None:
    today = START + timedelta(weeks=48)
    monkeypatch.setattr(meal_plan_series_service, "local_today", lambda: today)
    repos = unique_user.repos
    service = MealPlanSeriesService(repos)
    first_meals = []
    for i in range(4):
        day = today + timedelta(weeks=i)
        first_meals.append(repos.meals.create(meal_data(unique_user, day, f"Soup {i}", week=True)))
        repos.meals.create(meal_data(unique_user, day + timedelta(days=2), f"Pasta {i}"))
        data = PlanWeekRepeatCreate(start_date=day, interval_weeks=4)
        result = service.repeat_week(data)
        assert (result.repeated, result.skipped) == (2, 0)
        result = service.repeat_week(data)
        assert (result.repeated, result.skipped) == (0, 2)

    for i, first in enumerate(first_meals):
        linked = repos.meals.get_one(first.id)
        assert linked is not None and linked.series_id is not None
        meals = [meal for meal in repos.meals.get_all() if meal.series_id == linked.series_id]
        assert all(meal.end_date == meal.date + timedelta(days=6) for meal in meals)
        assert sorted(meal.date for meal in meals) == [today + timedelta(weeks=j) for j in range(i, 9, 4)]

    linked = repos.meals.get_one(first_meals[0].id)
    assert linked is not None and linked.series_id is not None
    today += timedelta(days=1)
    service.stop(linked.series_id)
    assert [meal.id for meal in repos.meals.get_all() if meal.series_id == linked.series_id] == [linked.id]
