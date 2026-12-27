from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from pydantic import UUID4, BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.exc import NoResultFound

from mealie.core.exceptions import MealPlanEntriesChanged
from mealie.db.models.household import GroupMealPlan, GroupMealPlanSeries
from mealie.schema.meal_plan.new_meal import PlanEntryOut, PlanEntryReorderUpdate, PlanEntryType

from .repository_generic import HouseholdRepositoryGeneric


class RepositoryMeals(HouseholdRepositoryGeneric[PlanEntryOut, GroupMealPlan]):
    def update(self, match_value: str | int | UUID4, new_data: dict | BaseModel) -> PlanEntryOut:
        self.change_entry(match_value, new_data)
        self.session.commit()
        return self.schema.model_validate(self._query_one(match_value))

    def change_entry(self, match_value: str | int | UUID4, new_data: dict | BaseModel) -> PlanEntryOut:
        new_data = new_data.copy() if isinstance(new_data, dict) else new_data.model_dump()
        current_entry = self._query_one(match_value=match_value)
        # The plan's household comes from its user, so a client-supplied user_id could move it to another household
        new_data["user_id"] = current_entry.user_id

        new_date = new_data.get("date", current_entry.date)
        new_end_date = new_data.get("end_date", current_entry.end_date)
        # end_date = None => meal is scheduled on a specific weekday
        schedule_changed = new_date != current_entry.date or (new_end_date is not None) != (
            current_entry.end_date is not None
        )

        if schedule_changed:
            previous_date = current_entry.date
            previous_is_week = current_entry.end_date is not None
            new_data["position"] = self._insert_position(
                new_date,
                new_end_date,
                new_data.get("entry_type", current_entry.entry_type),
            )
            current_entry.date = new_date
            current_entry.end_date = new_end_date
            self.session.flush()
            self._renumber_positions_in_source_list(previous_date, previous_is_week)

        current_entry.update(session=self.session, **self._keep_scope(current_entry, new_data))
        self.session.flush()
        return self.schema.model_validate(current_entry)

    def _insert_position(self, date_value: date, end_date_value: date | None, entry_type: str) -> int:
        if not self.household_id:
            raise Exception("household_id not set")

        entries = self.session.scalars(
            select(GroupMealPlan)
            # select the destination list: day entries when end_date_value is None, or week entries otherwise
            .where(
                GroupMealPlan.date == date_value,
                GroupMealPlan.end_date.is_not(None) if end_date_value is not None else GroupMealPlan.end_date.is_(None),
                GroupMealPlan.household_id == self.household_id,
            )
            .order_by(GroupMealPlan.position, GroupMealPlan.id)
        ).all()
        type_order = {plan_type.value: rank for rank, plan_type in enumerate(PlanEntryType)}
        # Preserve manual order: join the last matching type, otherwise precede a later type.
        matching = [i for i, entry in enumerate(entries) if entry.entry_type == entry_type]
        if matching:
            position = matching[-1] + 1
        else:
            new_type_rank = type_order.get(entry_type, len(type_order))
            position = len(entries)
            for i, entry in enumerate(entries):
                existing_type_rank = type_order.get(entry.entry_type, len(type_order))
                if existing_type_rank > new_type_rank:
                    position = i
                    break
        # shift the affected positions to make a gap
        for i, entry in enumerate(entries):
            entry.position = i if i < position else i + 1
        return position

    def _renumber_positions_in_source_list(self, date_value: date, is_week: bool) -> None:
        entries = self.session.scalars(
            select(GroupMealPlan)
            .where(
                GroupMealPlan.date == date_value,
                GroupMealPlan.end_date.is_not(None) if is_week else GroupMealPlan.end_date.is_(None),
                GroupMealPlan.household_id == self.household_id,
            )
            .order_by(GroupMealPlan.position, GroupMealPlan.id)
        ).all()
        for position, entry in enumerate(entries):
            entry.position = position

    def create(self, data: PlanEntryOut | BaseModel | dict[str, Any]) -> PlanEntryOut:
        data = data if isinstance(data, dict) else data.model_dump()
        data["position"] = self._insert_position(
            data["date"], data.get("end_date"), data.get("entry_type", PlanEntryType.breakfast)
        )
        return super().create(data)

    def add_entry(self, data: BaseModel) -> PlanEntryOut:
        values = data.model_dump()
        position = self._insert_position(values["date"], values.get("end_date"), values["entry_type"])
        meal = GroupMealPlan(session=self.session, **values, position=position)
        self.session.add(meal)
        self.session.flush()
        return self.schema.model_validate(meal)

    def get_series_date(self, meal_id: int) -> date:
        meal = self._query_one(meal_id)
        return meal.series_date or meal.date

    def earlier_series_dates(self, series_id: UUID, cutoff: date, start: date) -> list[tuple[date, date]]:
        query = (
            select(GroupMealPlan.series_date, GroupMealPlan.date)
            .filter_by(**self._filter_builder())
            .where(
                GroupMealPlan.series_id == series_id,
                GroupMealPlan.series_date < cutoff,
                or_(GroupMealPlan.series_date >= start, GroupMealPlan.date >= start),
            )
        )
        return [(scheduled, actual) for scheduled, actual in self.session.execute(query) if scheduled is not None]

    def list_in_week(self, start: date, end: date) -> list[PlanEntryOut]:
        query = self._query().filter_by(**self._filter_builder()).where(GroupMealPlan.date.between(start, end))
        return [self.schema.model_validate(row) for row in self.session.scalars(query.order_by(GroupMealPlan.id))]

    def link_series(self, meal_id: int, series_id: UUID | None, series_date: date | None) -> None:
        meal = self._query_one(meal_id)
        meal.series_id = series_id
        meal.series_date = series_date
        self.session.flush()
        self.session.expire(meal, ["series"])

    def create_many_for_series(self, series_id: UUID, rows: list[dict[str, Any]]) -> None:
        if not self.household_id:
            raise ValueError("household_id not set")
        series = self.session.scalar(select(GroupMealPlanSeries).filter_by(id=series_id, **self._filter_builder()))
        if series is None:
            raise NoResultFound
        occupied_dates = set(
            self.session.scalars(select(GroupMealPlan.series_date).where(GroupMealPlan.series_id == series_id))
        )
        for row in rows:
            if row["series_date"] in occupied_dates:
                continue
            position = self._insert_position(row["date"], row.get("end_date"), row["entry_type"])
            self.session.add(
                GroupMealPlan(
                    session=self.session,
                    **row,
                    position=position,
                    group_id=series.group_id,
                    user_id=series.user_id,
                    series_id=series.id,
                )
            )
            self.session.flush()

    def delete_series_from(
        self, series_id: UUID, from_date: date | None, today: date, *, keep_id: int | None = None
    ) -> None:
        if not self.household_id:
            raise ValueError("household_id not set")
        query = select(GroupMealPlan).filter_by(**self._filter_builder()).where(GroupMealPlan.series_id == series_id)
        if from_date is None:
            # Stop repeating keeps a whole-week meal if its week already started.
            query = query.where(GroupMealPlan.date >= today)
        else:
            query = query.where(
                GroupMealPlan.series_date >= from_date,
                func.coalesce(GroupMealPlan.end_date, GroupMealPlan.date) >= today,
            )
        if keep_id is not None:
            query = query.where(GroupMealPlan.id != keep_id)
        rows = self.session.scalars(query).all()
        buckets = {(row.date, row.end_date is not None) for row in rows}
        for row in rows:
            self.session.delete(row)
        self.session.flush()
        for date_value, is_week in sorted(buckets):
            self._renumber_positions_in_source_list(date_value, is_week)
        self.session.flush()

    def reorder(self, days: list[PlanEntryReorderUpdate]) -> None:
        if not self.household_id:
            raise Exception("household_id not set")

        requested_ids = [entry_id for day in days for entry_id in day.entry_ids]
        position_buckets = [
            (GroupMealPlan.date == day.date)
            & (GroupMealPlan.end_date.is_not(None) if day.end_date is not None else GroupMealPlan.end_date.is_(None))
            for day in days
        ]

        entries = (
            self.session.execute(
                select(GroupMealPlan).where(
                    or_(*position_buckets),
                    GroupMealPlan.household_id == self.household_id,
                )
            )
            .scalars()
            .all()
        )
        entries_by_id = {entry.id: entry for entry in entries}
        if set(requested_ids) != set(entries_by_id):
            raise MealPlanEntriesChanged

        try:
            for day in days:
                for position, entry_id in enumerate(day.entry_ids):
                    entry = entries_by_id[entry_id]
                    entry.date = day.date
                    entry.end_date = day.end_date
                    entry.position = position

            self.session.commit()
        except Exception:
            self.session.rollback()
            raise

    def get_today(self, tz=UTC) -> list[PlanEntryOut]:
        if not self.household_id:
            raise Exception("household_id not set")

        today = datetime.now(tz=tz).date()
        stmt = (
            select(GroupMealPlan)
            .filter(
                GroupMealPlan.date == today,
                GroupMealPlan.end_date.is_(None),  # week entries aren't planned for a specific day
                GroupMealPlan.household_id == self.household_id,
            )
            .order_by(GroupMealPlan.position)
        )
        plans = self.session.execute(stmt).scalars().all()
        return [self.schema.model_validate(x) for x in plans]

    def get_meals_by_date_range(self, start_date: datetime, end_date: datetime) -> list[PlanEntryOut]:
        if not self.household_id:
            raise Exception("household_id not set")

        stmt = (
            select(GroupMealPlan)
            .filter(
                GroupMealPlan.date >= start_date.date(),
                GroupMealPlan.date <= end_date.date(),
                GroupMealPlan.end_date.is_(None),  # week entries aren't planned for a specific day
                GroupMealPlan.household_id == self.household_id,
            )
            .order_by(GroupMealPlan.date, GroupMealPlan.position)
        )
        plans = self.session.execute(stmt).scalars().all()
        return [self.schema.model_validate(x) for x in plans]
