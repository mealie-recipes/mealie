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

    def claim_extension(self, series_id: UUID, previous_end: date, new_end: date) -> bool:
        statement = (
            update(GroupMealPlanSeries)
            .filter_by(**self._filter_builder())
            .where(GroupMealPlanSeries.id == series_id, GroupMealPlanSeries.generated_until == previous_end)
            .values(generated_until=new_end)
            .returning(GroupMealPlanSeries.id)
        )
        return self.session.scalar(statement) is not None
