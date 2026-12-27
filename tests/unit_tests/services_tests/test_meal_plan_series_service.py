from datetime import date, timedelta
from uuid import UUID

import pytest

from mealie.schema.meal_plan import PlanEntrySave, PlanEntryType, PlanSeriesCreate, PlanSeriesFrequency, PlanSeriesSave
from mealie.services.household_services import meal_plan_series_service
from mealie.services.household_services.meal_plan_series_service import MealPlanSeriesService, occurrence_dates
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
    first = repos.meals.create(
        PlanEntrySave(
            date=START,
            end_date=START + timedelta(days=6),
            title="Soup",
            group_id=UUID(unique_user.group_id),
            user_id=unique_user.user_id,
        )
    )
    linked = service.create_from_entry(first, PlanSeriesCreate(frequency=PlanSeriesFrequency.weekly, interval=1))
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
