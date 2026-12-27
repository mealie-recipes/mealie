from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from uuid import UUID

from dateutil.tz import tzlocal

from mealie.core.exceptions import InvalidMealPlanSeries
from mealie.repos.repository_factory import AllRepositories
from mealie.schema.meal_plan import (
    PlanEntryOut,
    PlanEntrySave,
    PlanEntryUpdate,
    PlanSeriesCreate,
    PlanSeriesFrequency,
    PlanSeriesOut,
    PlanSeriesSave,
    PlanSeriesScope,
    PlanWeekRepeatCreate,
    PlanWeekRepeatResult,
)
from mealie.schema.meal_plan.new_meal import WEEK_ENTRY_LENGTH
from mealie.services._base_service import BaseService

HORIZON_WEEKS = 8


def local_today() -> date:
    return datetime.now(tzlocal()).date()


def previous_day(day: date) -> date:
    return date.fromordinal(max(1, day.toordinal() - 1))


class MealPlanSeriesNotFound(Exception):
    pass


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
        self.session = repos.session

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        try:
            yield
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise

    def create_entry(self, data: PlanEntrySave, repeat: PlanSeriesCreate) -> PlanEntryOut:
        with self._transaction():
            entry = self.meals.create(data, commit=False)
            self._create_from_entry(entry, repeat, local_today())
        updated = self.meals.get_one(entry.id)
        assert updated is not None
        return updated

    def _create_from_entry(self, entry: PlanEntryOut, repeat: PlanSeriesCreate, today: date) -> None:
        if entry.series_id is not None:
            raise InvalidMealPlanSeries("This meal already repeats.")
        repeat.validate_start(entry.date, entry.end_date is not None)
        series = self.series.create(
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
            ),
            commit=False,
        )
        self.meals.link_series(entry.id, series.id, entry.date)
        self._extend(series, today)

    def update_from(self, entry: PlanEntryOut, data: PlanEntryUpdate, scope: PlanSeriesScope) -> PlanEntryOut:
        today = local_today()
        values = data.model_dump(exclude={"id", "group_id", "user_id", "repeat", "scope"})
        repeat_changed = False
        if "repeat" in data.model_fields_set:
            submitted = data.repeat.model_dump() if data.repeat is not None else None
            current = entry.series.model_dump() if entry.series is not None else None
            repeat_changed = submitted != current

        with self._transaction():
            if entry.series_id is None:
                updated = self.meals.update(entry.id, values, commit=False)
                if data.repeat is not None:
                    self._create_from_entry(updated, data.repeat, today)
            elif scope == PlanSeriesScope.following or repeat_changed:
                self._require_current(entry, today)
                self._update_following(entry, data, values, today, detach=repeat_changed and data.repeat is None)
            else:
                self.meals.update(entry.id, values, commit=False)
        result = self.meals.get_one(entry.id)
        assert result is not None
        return result

    def _update_following(
        self, entry: PlanEntryOut, data: PlanEntryUpdate, values: dict, today: date, *, detach: bool
    ) -> None:
        assert entry.series_id is not None
        series = self._lock_series(entry.series_id)
        cutoff = self.meals.get_series_date(entry.id)
        if detach:
            self._end_series(series, cutoff, today, keep_id=entry.id)
            self.meals.link_series(entry.id, None, None)
            self.meals.update(entry.id, values, commit=False)
            return

        moved = data.date != entry.date or (data.end_date is None) != (entry.end_date is None)
        # Keep the original cadence unless this edit changes the date or switches between day and week.
        start = data.date if moved else cutoff
        if (data.end_date or data.date) < today:
            raise InvalidMealPlanSeries(
                "Move a recurring meal to today or a later date, or to a week that has not ended."
            )
        is_week_entry = data.end_date is not None
        repeat = data.repeat or PlanSeriesCreate(
            frequency=series.frequency, interval=series.interval, until=series.until
        )
        repeat.validate_start(start, is_week_entry)
        if start < cutoff:
            restart = series.model_copy(update={**repeat.model_dump(), "start_date": start})
            for scheduled, actual in self.meals.earlier_series_dates(series.id, cutoff, start):
                # Earlier occurrences keep both their scheduled slot and any single-meal move.
                if scheduled >= start or occurrence_dates(restart, actual, actual):
                    raise InvalidMealPlanSeries(
                        "This move conflicts with an earlier meal in the series. "
                        "Start the edit from an earlier meal or choose a different date."
                    )
        self.meals.delete_series_from(series.id, cutoff, today, keep_id=entry.id)
        self.meals.update(entry.id, values, commit=False)
        self.meals.link_series(entry.id, series.id, start)
        new_cycle = moved or repeat.frequency != series.frequency or repeat.interval != series.interval
        updated = self.series.update(
            series.id,
            {
                **repeat.model_dump(),
                "start_date": start if new_cycle else series.start_date,
                "is_week_entry": is_week_entry,
                "entry_type": data.entry_type,
                "title": data.title,
                "text": data.text,
                "recipe_id": data.recipe_id,
                "recipe_scale": data.recipe_scale,
                "generated_until": max(start, previous_day(today)),
            },
            commit=False,
        )
        self._extend(updated, today)

    def delete_from(self, entry: PlanEntryOut, scope: PlanSeriesScope) -> None:
        if entry.series_id is None or scope == PlanSeriesScope.this:
            self.meals.delete(entry.id)
            return
        today = local_today()
        self._require_current(entry, today)
        with self._transaction():
            series = self._lock_series(entry.series_id)
            self._end_series(series, self.meals.get_series_date(entry.id), today)

    def list_open(self) -> list[PlanSeriesOut]:
        return self.series.list_open(local_today())

    def stop(self, series_id: UUID) -> None:
        today = local_today()
        with self._transaction():
            series = self._lock_series(series_id)
            self._end_series(series, None, today)

    def repeat_week(self, data: PlanWeekRepeatCreate) -> PlanWeekRepeatResult:
        today = local_today()
        repeat = PlanSeriesCreate(frequency=PlanSeriesFrequency.weekly, interval=data.interval_weeks, until=data.until)
        with self._transaction():
            entries = self.meals.list_in_week(data.start_date, data.start_date + WEEK_ENTRY_LENGTH)
            new_entries = [entry for entry in entries if entry.series_id is None]
            if data.until is not None and new_entries:
                latest_date = max(entry.date for entry in new_entries)
                if data.until < latest_date:
                    raise InvalidMealPlanSeries(
                        f"Set the end date to {latest_date.isoformat()} or later to repeat all meals."
                    )
            for entry in new_entries:
                self._create_from_entry(entry, repeat, today)
        return PlanWeekRepeatResult(repeated=len(new_entries), skipped=len(entries) - len(new_entries))

    def _end_series(
        self, series: PlanSeriesOut, cutoff: date | None, today: date, *, keep_id: int | None = None
    ) -> None:
        until = previous_day(cutoff or today)
        self.series.update(series.id, {"until": min(series.until, until) if series.until else until}, commit=False)
        self.meals.delete_series_from(series.id, cutoff, today, keep_id=keep_id)

    def _lock_series(self, series_id: UUID) -> PlanSeriesOut:
        series = self.series.lock(series_id)
        if series is None:
            raise MealPlanSeriesNotFound
        return series

    @staticmethod
    def _require_current(entry: PlanEntryOut, today: date) -> None:
        if (entry.end_date or entry.date) < today:
            raise InvalidMealPlanSeries("Changes to this past meal cannot affect other meals.")

    def extend(self, series: PlanSeriesOut | None = None) -> None:
        today = local_today()
        for current in [series] if series is not None else self.series.list_open(today):
            with self._transaction():
                locked = self.series.lock(current.id)
                if locked is not None:
                    self._extend(locked, today)

    def _extend(self, series: PlanSeriesOut, today: date) -> None:
        end = today + timedelta(weeks=HORIZON_WEEKS)
        if series.until is not None:
            end = min(end, series.until)
        if end <= series.generated_until:
            return
        self.series.update(series.id, {"generated_until": end}, commit=False)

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
