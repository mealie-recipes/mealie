from datetime import date, timedelta
from uuid import UUID

import pytest

from mealie.schema.meal_plan import PlanEntrySave, PlanSeriesCreate, PlanSeriesFrequency, PlanSeriesOut
from mealie.services.household_services import meal_plan_series_service
from mealie.services.household_services.meal_plan_series_service import MealPlanSeriesService
from mealie.services.scheduler.tasks import extend_mealplan_series
from tests.utils.fixture_schemas import TestUser


@pytest.mark.parametrize("fail_first", [False, True])
def test_daily_task_extends_all_households(
    unique_user: TestUser, h2_user: TestUser, monkeypatch: pytest.MonkeyPatch, fail_first: bool
) -> None:
    today = date(2026, 1, 5)
    monkeypatch.setattr(meal_plan_series_service, "local_today", lambda: today)
    users = (unique_user, h2_user)
    series_ids = []
    for user in users:
        service = MealPlanSeriesService(user.repos)
        meal = service.create_entry(
            PlanEntrySave(date=today, group_id=UUID(user.group_id), user_id=user.user_id, title="Pasta"),
            PlanSeriesCreate(frequency=PlanSeriesFrequency.weekly, interval=1),
        )
        assert meal.series_id is not None
        series_ids.append(meal.series_id)

    failed: list[UUID] = []
    extend = MealPlanSeriesService._extend

    def extend_with_failure(service: MealPlanSeriesService, series: PlanSeriesOut, day: date) -> None:
        extend(service, series, day)
        if not failed and series.id in series_ids:
            failed.append(series.id)
            raise RuntimeError("Cannot extend series")

    if fail_first:
        monkeypatch.setattr(MealPlanSeriesService, "_extend", extend_with_failure)

    today += timedelta(weeks=2)
    extend_mealplan_series()
    assert len(failed) == int(fail_first)
    for user, series_id in zip(users, series_ids, strict=True):
        meals = [meal for meal in user.repos.meals.get_all() if meal.series_id == series_id]
        missed = series_id in failed
        assert len(meals) == (9 if missed else 11)
        assert max(meal.date for meal in meals) == today + timedelta(weeks=6 if missed else 8)
