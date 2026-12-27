from datetime import date

import pytest
from pydantic import ValidationError

from mealie.schema.meal_plan.meal_plan_series import PlanSeriesFrequency, PlanWeekRepeatCreate
from mealie.schema.meal_plan.new_meal import PlanEntryCreate
from mealie.schema.meal_plan.plan_rules import PlanRulesDay

test_cases = [
    (date(2022, 2, 7), PlanRulesDay.monday),
    (date(2022, 2, 8), PlanRulesDay.tuesday),
    (date(2022, 2, 9), PlanRulesDay.wednesday),
    (date(2022, 2, 10), PlanRulesDay.thursday),
    (date(2022, 2, 11), PlanRulesDay.friday),
    (date(2022, 2, 12), PlanRulesDay.saturday),
    (date(2022, 2, 13), PlanRulesDay.sunday),
]


@pytest.mark.parametrize("day, expected", test_cases)
def test_date_obj_to_enum(day: date, expected: PlanRulesDay):
    assert PlanRulesDay.from_date(day) == expected


@pytest.mark.parametrize(
    ("repeat", "end_date"),
    [
        ({"frequency": "weekly", "interval": 0}, None),
        ({"frequency": "weekly", "interval": 1, "until": "2026-01-04"}, None),
        ({"frequency": "daily", "interval": 1}, "2026-01-11"),
    ],
)
def test_entry_rejects_invalid_repeat(repeat: dict, end_date: str | None) -> None:
    with pytest.raises(ValidationError):
        PlanEntryCreate.model_validate({"date": "2026-01-05", "endDate": end_date, "title": "Pizza", "repeat": repeat})


def test_week_entry_can_repeat_until_its_start() -> None:
    entry = PlanEntryCreate.model_validate(
        {
            "date": "2026-01-05",
            "endDate": "2026-01-11",
            "title": "Pizza",
            "repeat": {"frequency": "weekly", "interval": 2, "until": "2026-01-05"},
        }
    )
    assert entry.repeat is not None
    assert entry.repeat.frequency == PlanSeriesFrequency.weekly


@pytest.mark.parametrize(("interval", "until"), [(0, None), (2, "2026-01-04")])
def test_repeat_week_rejects_invalid_rule(interval: int, until: str | None) -> None:
    with pytest.raises(ValidationError):
        PlanWeekRepeatCreate.model_validate({"startDate": "2026-01-05", "intervalWeeks": interval, "until": until})
