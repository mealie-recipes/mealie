from datetime import date, timedelta
from uuid import UUID

import pytest
from sqlalchemy.exc import NoResultFound

from mealie.repos.all_repositories import get_repositories
from mealie.schema.meal_plan import PlanEntrySave, PlanEntryType, PlanSeriesCreate, PlanSeriesFrequency, PlanSeriesSave
from mealie.services.household_services.meal_plan_series_service import MealPlanSeriesService, local_today
from tests.utils.fixture_schemas import TestUser


def test_series_positions_and_household_scope(unique_user: TestUser, h2_user: TestUser) -> None:
    repos = unique_user.repos
    other = h2_user.repos
    today = date(2026, 1, 5)
    yesterday = today - timedelta(days=1)
    series = repos.meal_plan_series.create(
        PlanSeriesSave(
            group_id=UUID(unique_user.group_id),
            household_id=UUID(unique_user.household_id),
            user_id=unique_user.user_id,
            frequency=PlanSeriesFrequency.daily,
            interval=1,
            start_date=yesterday,
            generated_until=today,
            entry_type=PlanEntryType.lunch,
            is_week_entry=False,
            title="Lunch",
        )
    )
    for entry_type in ("breakfast", "dinner"):
        repos.meals.create(
            {
                "date": today,
                "title": entry_type,
                "text": "",
                "group_id": series.group_id,
                "user_id": series.user_id,
                "entry_type": entry_type,
            }
        )

    rows = [
        {"date": day, "series_date": day, "entry_type": "lunch", "title": "Lunch", "text": ""}
        for day in (yesterday, today)
    ]
    with pytest.raises(NoResultFound):
        other.meals.create_many_for_series(series.id, rows)
    repos.meals.create_many_for_series(series.id, rows)
    repos.session.commit()

    assert other.meal_plan_series.list_open(today) == []
    assert other.meal_plan_series.list_with_occurrence(today, today) == []
    assert repos.meal_plan_series.list_open(today) == [series]
    assert repos.meal_plan_series.list_with_occurrence(today, today) == [series]
    other.meals.delete_series_from(series.id, yesterday, today)

    meals = repos.meals.get_all(order_by="position", order_descending=False)
    assert [(meal.title, meal.position) for meal in meals if meal.date == today] == [
        ("breakfast", 0),
        ("Lunch", 1),
        ("dinner", 2),
    ]

    repos.meals.delete_series_from(series.id, yesterday, today)
    repos.session.commit()
    meals = repos.meals.get_all(order_by="position", order_descending=False)
    assert [(meal.title, meal.position) for meal in meals if meal.date == today] == [("breakfast", 0), ("dinner", 1)]
    assert [meal.series_id for meal in meals if meal.date == yesterday] == [series.id]


def test_series_moves_with_meals_when_creator_changes_household(unique_user: TestUser, h2_user: TestUser) -> None:
    today = local_today()
    entry = MealPlanSeriesService(unique_user.repos).create_entry(
        PlanEntrySave(date=today, group_id=UUID(unique_user.group_id), user_id=unique_user.user_id, title="Pasta"),
        PlanSeriesCreate(frequency=PlanSeriesFrequency.weekly, interval=1),
    )
    assert entry.series_id is not None
    users = get_repositories(unique_user.repos.session, group_id=None, household_id=None).users
    original = users.get_one(unique_user.user_id)
    other = users.get_one(h2_user.user_id)
    assert original is not None and other is not None
    users.update(unique_user.user_id, original.model_dump() | {"household": other.household})
    try:
        assert unique_user.repos.meal_plan_series.get_one(entry.series_id) is None
        assert unique_user.repos.meals.get_one(entry.id) is None
        moved = h2_user.repos.meals.get_one(entry.id)
        assert moved is not None and moved.series_id == entry.series_id
        series = h2_user.repos.meal_plan_series.get_one(entry.series_id)
        assert series is not None and series.household_id == UUID(h2_user.household_id)
    finally:
        users.update(unique_user.user_id, original)
