import datetime
from datetime import date, timedelta
from typing import Annotated, Self
from uuid import UUID

from pydantic import ConfigDict, Field, field_validator, model_validator
from pydantic_core.core_schema import ValidationInfo
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.interfaces import LoaderOption

from mealie.db.models.household import GroupMealPlan
from mealie.db.models.users.users import User
from mealie.schema._mealie import MealieModel
from mealie.schema._mealie.mealie_model import MealieOutModel, UpdatedAtField
from mealie.schema.recipe.recipe import RecipeSummary
from mealie.schema.response.pagination import PaginationBase

from .meal_plan_series import PlanEntryType as PlanEntryType
from .meal_plan_series import PlanSeriesCreate, PlanSeriesScope, PlanSeriesSummary

WEEK_ENTRY_LENGTH = timedelta(days=6)
"""How far `end_date` is from `date` on an entry planned for a week instead of a specific day"""


def validate_end_date(value: date | None, info: ValidationInfo) -> date | None:
    """Only single-day entries (no `end_date`) and week entries are supported"""
    start = info.data.get("date")
    if value is not None and start is not None and value != start + WEEK_ENTRY_LENGTH:
        raise ValueError(f"`end_date` must be empty or {WEEK_ENTRY_LENGTH.days} days after `date`")

    return value


class RandomPlanEntryCreate(MealieModel):
    date: date
    end_date: datetime.date | None = None
    entry_type: PlanEntryType = PlanEntryType.dinner

    _validate_end_date = field_validator("end_date")(validate_end_date)


class PlanEntryReorderUpdate(MealieModel):
    date: date
    end_date: datetime.date | None = None
    entry_ids: list[int]

    _validate_end_date = field_validator("end_date")(validate_end_date)


class _PlanEntryFields(MealieModel):
    date: date
    end_date: datetime.date | None = None
    entry_type: PlanEntryType = PlanEntryType.breakfast
    title: str = ""
    text: str = ""
    recipe_id: Annotated[UUID | None, Field(validate_default=True)] = None
    recipe_scale: Annotated[float, Field(gt=0)] = 1.0

    @field_validator("recipe_id")
    @classmethod
    def id_or_title(cls, value, info: ValidationInfo):
        if bool(value) is False and bool(info.data["title"]) is False:
            raise ValueError(f"`recipe_id={value}` or `title={info.data['title']}` must be provided")

        return value

    _validate_end_date = field_validator("end_date")(validate_end_date)


class PlanEntryCreate(_PlanEntryFields):
    repeat: PlanSeriesCreate | None = None

    @model_validator(mode="after")
    def validate_repeat(self) -> Self:
        if self.repeat is not None:
            self.repeat.validate_start(self.date, self.end_date is not None)
        return self


class PlanEntryUpdate(PlanEntryCreate):
    id: int
    group_id: UUID
    user_id: UUID
    scope: PlanSeriesScope = PlanSeriesScope.this


class PlanEntrySave(_PlanEntryFields):
    group_id: UUID
    user_id: UUID
    model_config = ConfigDict(from_attributes=True)


class PlanEntryOut(PlanEntrySave, MealieOutModel):
    id: int
    household_id: UUID
    series_id: UUID | None = None
    series: PlanSeriesSummary | None = None
    position: int = 0
    recipe: RecipeSummary | None = None
    updated_at: datetime.datetime | None = UpdatedAtField(None)
    model_config = ConfigDict(from_attributes=True)

    @classmethod
    def loader_options(cls) -> list[LoaderOption]:
        return [
            selectinload(GroupMealPlan.recipe).options(*RecipeSummary.loader_options()),
            selectinload(GroupMealPlan.user).load_only(User.household_id),
            selectinload(GroupMealPlan.series),
        ]


class PlanEntryPagination(PaginationBase):
    items: list[PlanEntryOut]
