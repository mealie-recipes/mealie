import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    Float,
    ForeignKey,
    Integer,
    String,
    Table,
    UniqueConstraint,
    orm,
)
from sqlalchemy.ext.associationproxy import AssociationProxy, association_proxy
from sqlalchemy.orm import Mapped, mapped_column

from mealie.db.models.recipe.tag import Tag, plan_rules_to_tags

from .._model_base import BaseMixins, FilterableColumn, SqlAlchemyBase
from .._model_utils.auto_init import auto_init
from .._model_utils.guid import GUID
from ..recipe.category import Category, plan_rules_to_categories

if TYPE_CHECKING:
    from ..group import Group
    from ..recipe import RecipeModel
    from ..users import User
    from .household import Household

plan_rules_to_households = Table(
    "plan_rules_to_households",
    SqlAlchemyBase.metadata,
    Column("group_plan_rule_id", GUID, ForeignKey("group_meal_plan_rules.id"), index=True),
    Column("household_id", GUID, ForeignKey("households.id"), index=True),
    UniqueConstraint("group_plan_rule_id", "household_id", name="group_plan_rule_id_household_id_key"),
)


class GroupMealPlanRules(BaseMixins, SqlAlchemyBase):
    __tablename__ = "group_meal_plan_rules"

    id: FilterableColumn[GUID] = mapped_column(GUID, primary_key=True, default=GUID.generate)
    group_id: FilterableColumn[GUID | None] = mapped_column(GUID, ForeignKey("groups.id"), nullable=False, index=True)
    household_id: FilterableColumn[GUID | None] = mapped_column(GUID, ForeignKey("households.id"), index=True)

    day: FilterableColumn[str] = mapped_column(
        String, nullable=False, default="unset"
    )  # "MONDAY", "TUESDAY", "WEDNESDAY", etc...
    entry_type: FilterableColumn[str] = mapped_column(
        String, nullable=False, default=""
    )  # "breakfast", "lunch", "dinner", etc ...
    query_filter_string: Mapped[str] = mapped_column(String, nullable=False, default="")

    # Old filters - deprecated in favor of query filter strings
    categories: Mapped[list[Category]] = orm.relationship(Category, secondary=plan_rules_to_categories)
    tags: Mapped[list[Tag]] = orm.relationship(Tag, secondary=plan_rules_to_tags)
    households: Mapped[list[Household]] = orm.relationship("Household", secondary=plan_rules_to_households)

    @auto_init()
    def __init__(self, **_) -> None:
        pass


class GroupMealPlanSeries(SqlAlchemyBase, BaseMixins):
    __tablename__ = "group_meal_plan_series"
    __table_args__ = (CheckConstraint("interval >= 1", name="ck_meal_plan_series_interval"),)

    id: FilterableColumn[GUID] = mapped_column(GUID, primary_key=True, default=GUID.generate)
    group_id: FilterableColumn[GUID] = mapped_column(GUID, ForeignKey("groups.id", ondelete="CASCADE"), index=True)
    household_id: FilterableColumn[GUID] = mapped_column(
        GUID, ForeignKey("households.id", ondelete="CASCADE"), index=True
    )
    user_id: FilterableColumn[GUID] = mapped_column(GUID, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    user: Mapped[User] = orm.relationship("User", back_populates="meal_plan_series")
    start_date: FilterableColumn[datetime.date] = mapped_column(Date)
    frequency: Mapped[str] = mapped_column(String)
    interval: Mapped[int] = mapped_column(Integer)
    until: FilterableColumn[datetime.date | None] = mapped_column(Date)
    is_week_entry: Mapped[bool] = mapped_column(Boolean)
    entry_type: Mapped[str] = mapped_column(String)
    title: Mapped[str] = mapped_column(String)
    text: Mapped[str] = mapped_column(String)
    recipe_id: FilterableColumn[GUID | None] = mapped_column(
        GUID, ForeignKey("recipes.id", ondelete="CASCADE"), index=True
    )
    recipe: Mapped[RecipeModel | None] = orm.relationship("RecipeModel", back_populates="meal_plan_series")
    recipe_scale: Mapped[float] = mapped_column(Float, default=1.0)
    generated_until: Mapped[datetime.date] = mapped_column(Date)
    entries: Mapped[list[GroupMealPlan]] = orm.relationship("GroupMealPlan", back_populates="series")

    @auto_init()
    def __init__(self, **_) -> None:
        pass


class GroupMealPlan(SqlAlchemyBase, BaseMixins):
    __tablename__ = "group_meal_plans"

    date: FilterableColumn[datetime.date] = mapped_column(Date, index=True, nullable=False)
    end_date: FilterableColumn[datetime.date | None] = mapped_column(Date, index=True, nullable=True)
    position: FilterableColumn[int] = mapped_column(Integer, nullable=False, default=0)
    entry_type: FilterableColumn[str] = mapped_column(String, index=True, nullable=False)
    title: FilterableColumn[str] = mapped_column(String, index=True, nullable=False)
    text: FilterableColumn[str] = mapped_column(String, nullable=False)

    group_id: FilterableColumn[GUID | None] = mapped_column(GUID, ForeignKey("groups.id"), index=True)
    group: Mapped[Group | None] = orm.relationship("Group", back_populates="mealplans")
    household_id: AssociationProxy[GUID] = association_proxy("user", "household_id")
    household: AssociationProxy[Household] = association_proxy("user", "household")
    user_id: FilterableColumn[GUID | None] = mapped_column(GUID, ForeignKey("users.id"), index=True)
    user: Mapped[User | None] = orm.relationship("User", back_populates="mealplans")

    recipe_id: FilterableColumn[GUID | None] = mapped_column(GUID, ForeignKey("recipes.id"), index=True)
    recipe_scale: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    recipe: Mapped[RecipeModel | None] = orm.relationship("RecipeModel", back_populates="meal_entries", uselist=False)

    series_id: FilterableColumn[GUID | None] = mapped_column(
        GUID,
        ForeignKey("group_meal_plan_series.id", name="fk_group_meal_plans_series_id", ondelete="SET NULL"),
        index=True,
    )
    series_date: FilterableColumn[datetime.date | None] = mapped_column(Date)
    series: Mapped[GroupMealPlanSeries | None] = orm.relationship("GroupMealPlanSeries", back_populates="entries")

    @auto_init()
    def __init__(self, **_) -> None:
        pass
