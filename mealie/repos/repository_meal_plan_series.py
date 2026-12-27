from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from uuid import UUID

from sqlalchemy import or_, select, update

from mealie.db.models.household import GroupMealPlan, GroupMealPlanSeries
from mealie.schema.meal_plan import PlanSeriesOut, PlanSeriesSave

from .repository_generic import HouseholdRepositoryGeneric


class RepositoryMealPlanSeries(HouseholdRepositoryGeneric[PlanSeriesOut, GroupMealPlanSeries]):
    @contextmanager
    def transaction(self) -> Iterator[None]:
        try:
            yield
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise

    def add(self, data: PlanSeriesSave) -> PlanSeriesOut:
        series = GroupMealPlanSeries(session=self.session, **data.model_dump())
        self.session.add(series)
        self.session.flush()
        return self.schema.model_validate(series)

    def list_open(self, today: date) -> list[PlanSeriesOut]:
        query = (
            self._query()
            .filter_by(**self._filter_builder())
            .where(or_(GroupMealPlanSeries.until.is_(None), GroupMealPlanSeries.until >= today))
            .order_by(GroupMealPlanSeries.start_date, GroupMealPlanSeries.id)
        )
        return [self.schema.model_validate(row) for row in self.session.scalars(query)]

    def list_with_occurrence(self, start: date, end: date) -> list[PlanSeriesOut]:
        query = (
            self._query()
            .filter_by(**self._filter_builder())
            .where(
                GroupMealPlanSeries.id.in_(
                    select(GroupMealPlan.series_id)
                    .filter_by(**self._filter_builder())
                    .where(GroupMealPlan.date <= end, or_(GroupMealPlan.date >= start, GroupMealPlan.end_date >= start))
                )
            )
        )
        return [self.schema.model_validate(row) for row in self.session.scalars(query)]

    def lock(self, series_id: UUID) -> PlanSeriesOut | None:
        # The no-op update takes a write lock on both SQLite and PostgreSQL.
        statement = (
            update(GroupMealPlanSeries)
            .filter_by(**self._filter_builder())
            .where(GroupMealPlanSeries.id == series_id)
            .values(generated_until=GroupMealPlanSeries.generated_until)
            .returning(GroupMealPlanSeries)
        )
        series = self.session.scalar(statement.execution_options(populate_existing=True))
        return self.schema.model_validate(series) if series is not None else None

    def change(self, series_id: UUID, **values: object) -> PlanSeriesOut:
        series = self._query_one(series_id)
        series.update(session=self.session, **values)
        self.session.flush()
        return self.schema.model_validate(series)
