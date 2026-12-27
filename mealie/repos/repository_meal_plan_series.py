from datetime import date
from uuid import UUID

from sqlalchemy import or_, update

from mealie.db.models.household import GroupMealPlanSeries
from mealie.schema.meal_plan import PlanSeriesOut

from .repository_generic import HouseholdRepositoryGeneric


class RepositoryMealPlanSeries(HouseholdRepositoryGeneric[PlanSeriesOut, GroupMealPlanSeries]):
    def list_open(self, today: date) -> list[PlanSeriesOut]:
        query = (
            self._query()
            .filter_by(**self._filter_builder())
            .where(or_(GroupMealPlanSeries.until.is_(None), GroupMealPlanSeries.until >= today))
            .order_by(GroupMealPlanSeries.start_date, GroupMealPlanSeries.id)
        )
        return [self.schema.model_validate(row) for row in self.session.scalars(query)]

    def lock(self, series_id: UUID) -> PlanSeriesOut | None:
        filters = self._filter_builder(id=series_id)
        if self.session.get_bind().dialect.name == "sqlite":
            # SQLite does not support row locks. A write locks the database until the transaction ends.
            statement = (
                update(GroupMealPlanSeries)
                .filter_by(**filters)
                .values(generated_until=GroupMealPlanSeries.generated_until)
                .returning(GroupMealPlanSeries)
            )
            series = self.session.scalar(statement.execution_options(populate_existing=True))
        else:
            statement = self._query().filter_by(**filters).with_for_update(of=GroupMealPlanSeries)
            series = self.session.scalar(statement.execution_options(populate_existing=True))
        return self.schema.model_validate(series) if series is not None else None
