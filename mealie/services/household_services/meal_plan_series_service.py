from datetime import date, datetime, timedelta

from dateutil.tz import tzlocal

from mealie.repos.repository_factory import AllRepositories
from mealie.schema.meal_plan import PlanEntryOut, PlanSeriesCreate, PlanSeriesFrequency, PlanSeriesOut, PlanSeriesSave
from mealie.schema.meal_plan.new_meal import WEEK_ENTRY_LENGTH
from mealie.services._base_service import BaseService

HORIZON_WEEKS = 8


def local_today() -> date:
    return datetime.now(tzlocal()).date()


def occurrence_dates(series: PlanSeriesSave, start: date, end: date) -> list[date]:
    start = max(start, series.start_date)
    if series.until is not None:
        end = min(end, series.until)
    step = series.interval if series.frequency == PlanSeriesFrequency.daily else 7 * series.interval
    anchor = series.start_date.toordinal()
    first = start.toordinal() + (anchor - start.toordinal()) % step
    return [date.fromordinal(day) for day in range(first, end.toordinal() + 1, step)]


class MealPlanSeriesService(BaseService):
    def __init__(self, repos: AllRepositories) -> None:
        super().__init__()
        self.meals = repos.meals
        self.series = repos.meal_plan_series

    def create_from_entry(self, entry: PlanEntryOut, repeat: PlanSeriesCreate) -> PlanEntryOut:
        with self.series.transaction():
            self._create_from_entry(entry, repeat, local_today())
        updated = self.meals.get_one(entry.id)
        assert updated is not None
        return updated

    def _create_from_entry(self, entry: PlanEntryOut, repeat: PlanSeriesCreate, today: date) -> None:
        if entry.series_id is not None:
            raise ValueError("This meal already repeats.")
        repeat.validate_start(entry.date, entry.end_date is not None)
        series = self.series.add(
            PlanSeriesSave(
                **repeat.model_dump(),
                group_id=entry.group_id,
                household_id=entry.household_id,
                user_id=entry.user_id,
                start_date=entry.date,
                is_week_entry=entry.end_date is not None,
                entry_type=entry.entry_type,
                title=entry.title,
                text=entry.text,
                recipe_id=entry.recipe_id,
                recipe_scale=entry.recipe_scale,
                generated_until=max(entry.date, today - timedelta(days=1)),
            )
        )
        self.meals.link_series(entry.id, series.id, entry.date)
        self._extend(series, today)

    def extend(self, series: PlanSeriesOut | None = None) -> None:
        today = local_today()
        for current in [series] if series is not None else self.series.list_open(today):
            with self.series.transaction():
                self._extend(current, today)

    def _extend(self, series: PlanSeriesOut, today: date) -> None:
        end = today + timedelta(weeks=HORIZON_WEEKS)
        if series.until is not None:
            end = min(end, series.until)
        if end <= series.generated_until or not self.series.claim_extension(series.id, series.generated_until, end):
            return

        dates = occurrence_dates(series, series.generated_until + timedelta(days=1), end)
        self.meals.create_many_for_series(
            series.id,
            [
                {
                    "series_date": day,
                    "date": day,
                    "end_date": day + WEEK_ENTRY_LENGTH if series.is_week_entry else None,
                    "entry_type": series.entry_type,
                    "title": series.title,
                    "text": series.text,
                    "recipe_id": series.recipe_id,
                    "recipe_scale": series.recipe_scale,
                }
                for day in dates
            ],
        )
