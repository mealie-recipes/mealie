from datetime import date, timedelta
from uuid import UUID

import pytest

from mealie.schema.meal_plan import PlanEntrySave, PlanSeriesCreate, PlanSeriesFrequency
from mealie.services.household_services import meal_plan_series_service
from mealie.services.household_services.meal_plan_series_service import MealPlanSeriesService
from mealie.services.scheduler.tasks import extend_mealplan_series
from tests.utils.fixture_schemas import TestUser


def test_daily_task_extends_all_households(
    unique_user: TestUser, h2_user: TestUser, monkeypatch: pytest.MonkeyPatch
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

    today += timedelta(weeks=2)
    extend_mealplan_series()
    for user, series_id in zip(users, series_ids, strict=True):
        meals = [meal for meal in user.repos.meals.get_all() if meal.series_id == series_id]
        assert len(meals) == 11
        assert max(meal.date for meal in meals) == today + timedelta(weeks=8)
