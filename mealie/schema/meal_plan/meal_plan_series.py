from datetime import date
from enum import StrEnum
from typing import Annotated, Self
from uuid import UUID

from pydantic import ConfigDict, Field, model_validator
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.interfaces import LoaderOption

from mealie.db.models.household import GroupMealPlanSeries
from mealie.schema._mealie import MealieModel, MealieOutModel
from mealie.schema.recipe.recipe import RecipeSummary

MAX_REPEAT_INTERVAL = 2_147_483_647


class PlanEntryType(StrEnum):
    breakfast = "breakfast"
    lunch = "lunch"
    dinner = "dinner"
    side = "side"
    snack = "snack"
    drink = "drink"
    dessert = "dessert"


class PlanSeriesFrequency(StrEnum):
    daily = "daily"
    weekly = "weekly"


class PlanSeriesScope(StrEnum):
    this = "this"
    following = "following"


class PlanSeriesCreate(MealieModel):
    frequency: PlanSeriesFrequency
    interval: Annotated[int, Field(ge=1, le=MAX_REPEAT_INTERVAL)]
    until: date | None = None

    def validate_start(self, start: date, is_week_entry: bool) -> None:
        if self.until is not None and self.until < start:
            raise ValueError("The end date cannot be before the start date.")
        if is_week_entry and self.frequency == PlanSeriesFrequency.daily:
            raise ValueError("Week entries can only repeat in weeks.")


class PlanSeriesSummary(PlanSeriesCreate, MealieOutModel):
    model_config = ConfigDict(from_attributes=True)


class PlanSeriesSave(PlanSeriesCreate):
    group_id: UUID
    household_id: UUID
    user_id: UUID
    start_date: date
    is_week_entry: bool
    entry_type: PlanEntryType
    title: str = ""
    text: str = ""
    recipe_id: UUID | None = None
    recipe_scale: Annotated[float, Field(gt=0)] = 1.0
    generated_until: date


class PlanSeriesOut(PlanSeriesSave, MealieOutModel):
    id: UUID
    recipe: RecipeSummary | None = None
    model_config = ConfigDict(from_attributes=True)

    @classmethod
    def loader_options(cls) -> list[LoaderOption]:
        return [selectinload(GroupMealPlanSeries.recipe).options(*RecipeSummary.loader_options())]


class PlanWeekRepeatCreate(MealieModel):
    start_date: date
    interval_weeks: Annotated[int, Field(ge=1, le=MAX_REPEAT_INTERVAL)]
    until: date | None = None

    @model_validator(mode="after")
    def validate_until(self) -> Self:
        if self.until is not None and self.until < self.start_date:
            raise ValueError("The end date cannot be before the start date.")
        return self


class PlanWeekRepeatResult(MealieOutModel):
    repeated: int
    skipped: int
