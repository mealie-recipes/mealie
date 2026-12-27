from datetime import date, timedelta
from uuid import UUID

import pytest
from sqlalchemy.exc import NoResultFound

from mealie.schema.meal_plan import PlanEntryType, PlanSeriesFrequency, PlanSeriesSave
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
