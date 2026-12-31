from collections.abc import Sequence
from functools import cached_property

from pydantic import UUID4
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, with_expression

from mealie.db.models._model_utils.guid import GUID
from mealie.db.models.group import Group, ReportEntryModel, ReportModel
from mealie.db.models.group.ai_providers import AIPromptOverride, AIProvider, AIProviderSettings
from mealie.db.models.group.exports import GroupDataExportsModel
from mealie.db.models.group.preferences import GroupPreferencesModel
from mealie.db.models.household.cookbook import CookBook
from mealie.db.models.household.events import GroupEventNotifierModel
from mealie.db.models.household.household import Household
from mealie.db.models.household.household_to_recipe import HouseholdToRecipe
from mealie.db.models.household.invite_tokens import GroupInviteToken
from mealie.db.models.household.mealplan import GroupMealPlan, GroupMealPlanRules, GroupMealPlanSeries
from mealie.db.models.household.preferences import HouseholdPreferencesModel
from mealie.db.models.household.recipe_action import GroupRecipeAction
from mealie.db.models.household.shopping_list import (
    ShoppingList,
    ShoppingListItem,
    ShoppingListItemRecipeReference,
    ShoppingListMultiPurposeLabel,
    ShoppingListRecipeReference,
)
from mealie.db.models.household.webhooks import GroupWebhooksModel
from mealie.db.models.recipe.category import Category, recipes_to_categories
from mealie.db.models.recipe.comment import RecipeComment
from mealie.db.models.recipe.ingredient import IngredientFoodModel, IngredientUnitModel
from mealie.db.models.recipe.labels import MultiPurposeLabel
from mealie.db.models.recipe.recipe import RecipeModel
from mealie.db.models.recipe.recipe_timeline import RecipeTimelineEvent
from mealie.db.models.recipe.shared import RecipeShareTokenModel
from mealie.db.models.recipe.tag import Tag, recipes_to_tags
from mealie.db.models.recipe.tool import Tool, recipes_to_tools
from mealie.db.models.users import LongLiveToken, User
from mealie.db.models.users.password_reset import PasswordResetModel
from mealie.db.models.users.user_to_recipe import UserToRecipe
from mealie.repos.repository_ai_provider import GroupRepositoryAIPromptOverride, GroupRepositoryAIProvider
from mealie.repos.repository_cookbooks import RepositoryCookbooks
from mealie.repos.repository_foods import RepositoryFood
from mealie.repos.repository_household import RepositoryHousehold, RepositoryHouseholdRecipes
from mealie.repos.repository_meal_plan_rules import RepositoryMealPlanRules
from mealie.repos.repository_meal_plan_series import RepositoryMealPlanSeries
from mealie.repos.repository_units import RepositoryUnit
from mealie.schema.cookbook.cookbook import CookBookOut
from mealie.schema.group.ai_providers import AIPromptOverrideOut, AIProviderOut, AIProviderSettingsOut
from mealie.schema.group.group_exports import GroupDataExport
from mealie.schema.group.group_preferences import GroupPreferencesOut
from mealie.schema.household.group_events import GroupEventNotifierOut
from mealie.schema.household.group_recipe_action import GroupRecipeActionOut
from mealie.schema.household.group_shopping_list import (
    ShoppingListItemOut,
    ShoppingListItemRecipeRefOut,
    ShoppingListMultiPurposeLabelOut,
    ShoppingListOut,
    ShoppingListRecipeRefOut,
)
from mealie.schema.household.household import HouseholdOut, HouseholdRecipeOut
from mealie.schema.household.household_preferences import HouseholdPreferencesOut
from mealie.schema.household.invite_token import InviteTokenOut
from mealie.schema.household.webhook import WebhookOut
from mealie.schema.labels import MultiPurposeLabelOut
from mealie.schema.meal_plan.meal_plan_series import PlanSeriesOut
from mealie.schema.meal_plan.new_meal import PlanEntryOut
from mealie.schema.meal_plan.plan_rules import PlanRulesOut
from mealie.schema.recipe import RecipeCommentOut, RecipeOut
from mealie.schema.recipe.recipe_ingredient import IngredientFoodOut, IngredientUnitOut
from mealie.schema.recipe.recipe_organizers import CategoryOut, TagOut, ToolOut
from mealie.schema.recipe.recipe_share_token import RecipeShareTokenOut
from mealie.schema.recipe.recipe_timeline_events import RecipeTimelineEventOut
from mealie.schema.reports.reports import ReportEntryOut, ReportOut
from mealie.schema.user import GroupOut, LongLiveTokenInDB, PrivateUser
from mealie.schema.user.user import UserRatingOut
from mealie.schema.user.user_passwords import PrivatePasswordResetToken

from ._utils import NOT_SET, NotSet
from .repository_generic import GroupRepositoryGeneric, HouseholdRepositoryGeneric
from .repository_group import RepositoryGroup
from .repository_meals import RepositoryMeals
from .repository_recipes import RepositoryRecipes
from .repository_shopping_list import RepositoryShoppingList
from .repository_users import RepositoryUserRatings, RepositoryUsers

PK_ID = "id"
PK_SLUG = "slug"
PK_TOKEN = "token"
PK_GROUP_ID = "group_id"
PK_HOUSEHOLD_ID = "household_id"


class RepositoryCategories(GroupRepositoryGeneric[CategoryOut, Category]):
    def _query(self, override_schema=None, with_options=True):
        q = super()._query(override_schema=override_schema, with_options=with_options)
        count_sq = (
            select(func.count(recipes_to_categories.c.recipe_id))
            .where(recipes_to_categories.c.category_id == Category.id)
            .correlate(Category)
            .scalar_subquery()
        )
        return q.options(with_expression(Category.recipe_count, count_sq))

    def get_empty(self) -> Sequence[Category]:
        stmt = select(Category).filter(~Category.recipes.any()).filter_by(**self._filter_builder())

        return self.session.execute(stmt).scalars().all()

    def merge(self, from_category: UUID4, to_category: UUID4) -> CategoryOut | None:
        already_in_to = select(recipes_to_categories.c.recipe_id).where(
            recipes_to_categories.c.category_id == to_category
        )

        try:
            self.session.execute(
                update(recipes_to_categories)
                .where(recipes_to_categories.c.category_id == from_category)
                .where(recipes_to_categories.c.recipe_id.not_in(already_in_to))
                .values(category_id=to_category)
            )
            self.session.execute(
                delete(recipes_to_categories).where(recipes_to_categories.c.category_id == from_category)
            )

            from_model = self._query_one(from_category)
            self.session.delete(from_model)
            self.session.commit()
        except Exception as e:
            self.session.rollback()
            raise e

        return self.get_one(to_category)


class RepositoryTags(GroupRepositoryGeneric[TagOut, Tag]):
    def _query(self, override_schema=None, with_options=True):
        q = super()._query(override_schema=override_schema, with_options=with_options)
        count_sq = (
            select(func.count(recipes_to_tags.c.recipe_id))
            .where(recipes_to_tags.c.tag_id == Tag.id)
            .correlate(Tag)
            .scalar_subquery()
        )
        return q.options(with_expression(Tag.recipe_count, count_sq))

    def get_empty(self) -> Sequence[Tag]:
        stmt = select(Tag).filter(~Tag.recipes.any()).filter_by(**self._filter_builder())
        return self.session.execute(stmt).scalars().all()

    def merge(self, from_tag: UUID4, to_tag: UUID4) -> TagOut | None:
        already_in_to = select(recipes_to_tags.c.recipe_id).where(recipes_to_tags.c.tag_id == to_tag)

        try:
            self.session.execute(
                update(recipes_to_tags)
                .where(recipes_to_tags.c.tag_id == from_tag)
                .where(recipes_to_tags.c.recipe_id.not_in(already_in_to))
                .values(tag_id=to_tag)
            )
            self.session.execute(delete(recipes_to_tags).where(recipes_to_tags.c.tag_id == from_tag))

            from_model = self._query_one(from_tag)
            self.session.delete(from_model)
            self.session.commit()
        except Exception as e:
            self.session.rollback()
            raise e

        return self.get_one(to_tag)


class RepositoryTools(GroupRepositoryGeneric[ToolOut, Tool]):
    def _query(self, override_schema=None, with_options=True):
        q = super()._query(override_schema=override_schema, with_options=with_options)
        count_sq = (
            select(func.count(recipes_to_tools.c.recipe_id))
            .where(recipes_to_tools.c.tool_id == Tool.id)
            .correlate(Tool)
            .scalar_subquery()
        )
        return q.options(with_expression(Tool.recipe_count, count_sq))

    def get_empty(self) -> Sequence[Tool]:
        stmt = select(Tool).filter(~Tool.recipes.any()).filter_by(**self._filter_builder())
        return self.session.execute(stmt).scalars().all()

    def merge(self, from_tool: UUID4, to_tool: UUID4) -> ToolOut | None:
        already_in_to = select(recipes_to_tools.c.recipe_id).where(recipes_to_tools.c.tool_id == to_tool)

        try:
            self.session.execute(
                update(recipes_to_tools)
                .where(recipes_to_tools.c.tool_id == from_tool)
                .where(recipes_to_tools.c.recipe_id.not_in(already_in_to))
                .values(tool_id=to_tool)
            )
            self.session.execute(delete(recipes_to_tools).where(recipes_to_tools.c.tool_id == from_tool))

            from_model = self._query_one(from_tool)
            self.session.delete(from_model)
            self.session.commit()
        except Exception as e:
            self.session.rollback()
            raise e

        return self.get_one(to_tool)


class RepositoryMultiPurposeLabels(GroupRepositoryGeneric[MultiPurposeLabelOut, MultiPurposeLabel]):
    def get_empty(self) -> Sequence[MultiPurposeLabel]:
        stmt = (
            select(MultiPurposeLabel)
            .filter(~MultiPurposeLabel.foods.any(), ~MultiPurposeLabel.shopping_list_items.any())
            .filter_by(**self._filter_builder())
        )
        return self.session.execute(stmt).scalars().all()

    def merge(self, from_label: UUID4, to_label: UUID4) -> MultiPurposeLabelOut | None:
        # Unlike tags/categories, labels are referenced from two independent tables (foods and
        # shopping list items) rather than a single association table, plus a third table
        # (shopping list label settings) with a uniqueness constraint on (shopping_list_id, label_id)
        # that needs the same overlap de-duplication as the tag/category association-table merge.
        already_in_to_lists = select(ShoppingListMultiPurposeLabel.shopping_list_id).where(
            ShoppingListMultiPurposeLabel.label_id == to_label
        )

        try:
            self.session.execute(
                update(IngredientFoodModel).where(IngredientFoodModel.label_id == from_label).values(label_id=to_label)
            )
            self.session.execute(
                update(ShoppingListItem).where(ShoppingListItem.label_id == from_label).values(label_id=to_label)
            )
            self.session.execute(
                delete(ShoppingListMultiPurposeLabel)
                .where(ShoppingListMultiPurposeLabel.label_id == from_label)
                .where(ShoppingListMultiPurposeLabel.shopping_list_id.in_(already_in_to_lists))
            )
            self.session.execute(
                update(ShoppingListMultiPurposeLabel)
                .where(ShoppingListMultiPurposeLabel.label_id == from_label)
                .values(label_id=to_label)
            )

            from_model = self._query_one(from_label)
            self.session.delete(from_model)
            self.session.commit()
        except Exception as e:
            self.session.rollback()
            raise e

        return self.get_one(to_label)


class AllRepositories:
    """
    `AllRepositories` class is the data access layer for all database actions within
    Mealie. Database uses composition from classes derived from AccessModel. These
    can be substantiated from the AccessModel class or through inheritance when
    additional methods are required.
    """

    def __init__(
        self,
        session: Session,
        *,
        group_id: UUID4 | None | NotSet = NOT_SET,
        household_id: UUID4 | None | NotSet = NOT_SET,
    ) -> None:
        self.session = session
        self.group_id = group_id
        self.household_id = household_id

    @property
    def scoped_group_id(self) -> UUID4 | None:
        """The group these repositories are limited to, or None when they see every group."""
        return None if isinstance(self.group_id, NotSet) else self.group_id

    def uuid_to_str(self, val: UUID4) -> str:
        """Helper method to convert a UUID into a database-safe string"""

        dialect = self.session.bind.dialect
        return GUID.convert_value_to_guid(val, dialect) or ""

    # ================================================================
    # Recipe

    @cached_property
    def recipes(self) -> RepositoryRecipes:
        return RepositoryRecipes(
            self.session, PK_SLUG, RecipeModel, RecipeOut, group_id=self.group_id, household_id=self.household_id
        )

    @cached_property
    def ingredient_foods(self) -> RepositoryFood:
        return RepositoryFood(self.session, PK_ID, IngredientFoodModel, IngredientFoodOut, group_id=self.group_id)

    @cached_property
    def ingredient_units(self) -> RepositoryUnit:
        return RepositoryUnit(self.session, PK_ID, IngredientUnitModel, IngredientUnitOut, group_id=self.group_id)

    @cached_property
    def tools(self) -> RepositoryTools:
        return RepositoryTools(self.session, PK_ID, Tool, ToolOut, group_id=self.group_id)

    @cached_property
    def comments(self) -> GroupRepositoryGeneric[RecipeCommentOut, RecipeComment]:
        # Since users can comment on recipes that belong to other households,
        # this is a group repository, rather than a household repository.
        return GroupRepositoryGeneric(self.session, PK_ID, RecipeComment, RecipeCommentOut, group_id=self.group_id)

    @cached_property
    def categories(self) -> RepositoryCategories:
        return RepositoryCategories(self.session, PK_ID, Category, CategoryOut, group_id=self.group_id)

    @cached_property
    def tags(self) -> RepositoryTags:
        return RepositoryTags(self.session, PK_ID, Tag, TagOut, group_id=self.group_id)

    @cached_property
    def recipe_share_tokens(self) -> GroupRepositoryGeneric[RecipeShareTokenOut, RecipeShareTokenModel]:
        return GroupRepositoryGeneric(
            self.session, PK_ID, RecipeShareTokenModel, RecipeShareTokenOut, group_id=self.group_id
        )

    @cached_property
    def recipe_timeline_events(self) -> GroupRepositoryGeneric[RecipeTimelineEventOut, RecipeTimelineEvent]:
        # Since users can post events on recipes that belong to other households,
        # this is a group repository, rather than a household repository.
        return GroupRepositoryGeneric(
            self.session, PK_ID, RecipeTimelineEvent, RecipeTimelineEventOut, group_id=self.group_id
        )

    # ================================================================
    # User

    @cached_property
    def users(self) -> RepositoryUsers:
        return RepositoryUsers(self.session, PK_ID, User, PrivateUser, group_id=self.group_id)

    @cached_property
    def user_ratings(self) -> RepositoryUserRatings:
        return RepositoryUserRatings(self.session, PK_ID, UserToRecipe, UserRatingOut, group_id=self.group_id)

    @cached_property
    def api_tokens(self) -> GroupRepositoryGeneric[LongLiveTokenInDB, LongLiveToken]:
        return GroupRepositoryGeneric(self.session, PK_ID, LongLiveToken, LongLiveTokenInDB, group_id=self.group_id)

    @cached_property
    def tokens_pw_reset(self) -> GroupRepositoryGeneric[PrivatePasswordResetToken, PasswordResetModel]:
        return GroupRepositoryGeneric(
            self.session, PK_TOKEN, PasswordResetModel, PrivatePasswordResetToken, group_id=self.group_id
        )

    # ================================================================
    # Group

    @cached_property
    def groups(self) -> RepositoryGroup:
        return RepositoryGroup(self.session, PK_ID, Group, GroupOut)

    @cached_property
    def group_preferences(self) -> GroupRepositoryGeneric[GroupPreferencesOut, GroupPreferencesModel]:
        return GroupRepositoryGeneric(
            self.session, PK_GROUP_ID, GroupPreferencesModel, GroupPreferencesOut, group_id=self.group_id
        )

    @cached_property
    def group_exports(self) -> GroupRepositoryGeneric[GroupDataExport, GroupDataExportsModel]:
        return GroupRepositoryGeneric(
            self.session, PK_ID, GroupDataExportsModel, GroupDataExport, group_id=self.group_id
        )

    @cached_property
    def group_reports(self) -> GroupRepositoryGeneric[ReportOut, ReportModel]:
        return GroupRepositoryGeneric(self.session, PK_ID, ReportModel, ReportOut, group_id=self.group_id)

    @cached_property
    def group_report_entries(self) -> GroupRepositoryGeneric[ReportEntryOut, ReportEntryModel]:
        return GroupRepositoryGeneric(self.session, PK_ID, ReportEntryModel, ReportEntryOut, group_id=self.group_id)

    @cached_property
    def group_ai_provider_settings(self) -> GroupRepositoryGeneric[AIProviderSettingsOut, AIProviderSettings]:
        return GroupRepositoryGeneric(
            self.session, PK_GROUP_ID, AIProviderSettings, AIProviderSettingsOut, group_id=self.group_id
        )

    @cached_property
    def group_ai_providers(self) -> GroupRepositoryAIProvider:
        return GroupRepositoryAIProvider(self.session, PK_ID, AIProvider, AIProviderOut, group_id=self.group_id)

    @cached_property
    def group_ai_prompt_overrides(self) -> GroupRepositoryAIPromptOverride:
        return GroupRepositoryAIPromptOverride(
            self.session, PK_ID, AIPromptOverride, AIPromptOverrideOut, group_id=self.group_id
        )

    # ================================================================
    # Household

    @cached_property
    def households(self) -> RepositoryHousehold:
        return RepositoryHousehold(self.session, PK_ID, Household, HouseholdOut, group_id=self.group_id)

    @cached_property
    def household_preferences(self) -> HouseholdRepositoryGeneric[HouseholdPreferencesOut, HouseholdPreferencesModel]:
        return HouseholdRepositoryGeneric(
            self.session,
            PK_HOUSEHOLD_ID,
            HouseholdPreferencesModel,
            HouseholdPreferencesOut,
            group_id=self.group_id,
            household_id=self.household_id,
        )

    @cached_property
    def household_recipes(self) -> RepositoryHouseholdRecipes:
        return RepositoryHouseholdRecipes(
            self.session,
            PK_ID,
            HouseholdToRecipe,
            HouseholdRecipeOut,
            group_id=self.group_id,
            household_id=self.household_id,
        )

    @cached_property
    def cookbooks(self) -> RepositoryCookbooks:
        return RepositoryCookbooks(
            self.session, PK_ID, CookBook, CookBookOut, group_id=self.group_id, household_id=self.household_id
        )

    @cached_property
    def group_invite_tokens(self) -> HouseholdRepositoryGeneric[InviteTokenOut, GroupInviteToken]:
        return HouseholdRepositoryGeneric(
            self.session,
            PK_TOKEN,
            GroupInviteToken,
            InviteTokenOut,
            group_id=self.group_id,
            household_id=self.household_id,
        )

    @cached_property
    def group_recipe_actions(self) -> HouseholdRepositoryGeneric[GroupRecipeActionOut, GroupRecipeAction]:
        return HouseholdRepositoryGeneric(
            self.session,
            PK_ID,
            GroupRecipeAction,
            GroupRecipeActionOut,
            group_id=self.group_id,
            household_id=self.household_id,
        )

    # ================================================================
    # Meal Plan

    @cached_property
    def meals(self) -> RepositoryMeals:
        return RepositoryMeals(
            self.session, PK_ID, GroupMealPlan, PlanEntryOut, group_id=self.group_id, household_id=self.household_id
        )

    @cached_property
    def meal_plan_series(self) -> RepositoryMealPlanSeries:
        return RepositoryMealPlanSeries(
            self.session,
            PK_ID,
            GroupMealPlanSeries,
            PlanSeriesOut,
            group_id=self.group_id,
            household_id=self.household_id,
        )

    @cached_property
    def group_meal_plan_rules(self) -> RepositoryMealPlanRules:
        return RepositoryMealPlanRules(
            self.session,
            PK_ID,
            GroupMealPlanRules,
            PlanRulesOut,
            group_id=self.group_id,
            household_id=self.household_id,
        )

    # ================================================================
    # Shopping List

    @cached_property
    def group_shopping_lists(self) -> RepositoryShoppingList:
        return RepositoryShoppingList(
            self.session, PK_ID, ShoppingList, ShoppingListOut, group_id=self.group_id, household_id=self.household_id
        )

    @cached_property
    def group_shopping_list_item(self) -> HouseholdRepositoryGeneric[ShoppingListItemOut, ShoppingListItem]:
        return HouseholdRepositoryGeneric(
            self.session,
            PK_ID,
            ShoppingListItem,
            ShoppingListItemOut,
            group_id=self.group_id,
            household_id=self.household_id,
        )

    @cached_property
    def group_shopping_list_item_references(
        self,
    ) -> HouseholdRepositoryGeneric[ShoppingListItemRecipeRefOut, ShoppingListItemRecipeReference]:
        return HouseholdRepositoryGeneric(
            self.session,
            PK_ID,
            ShoppingListItemRecipeReference,
            ShoppingListItemRecipeRefOut,
            group_id=self.group_id,
            household_id=self.household_id,
        )

    @cached_property
    def group_shopping_list_recipe_refs(
        self,
    ) -> HouseholdRepositoryGeneric[ShoppingListRecipeRefOut, ShoppingListRecipeReference]:
        return HouseholdRepositoryGeneric(
            self.session,
            PK_ID,
            ShoppingListRecipeReference,
            ShoppingListRecipeRefOut,
            group_id=self.group_id,
            household_id=self.household_id,
        )

    @cached_property
    def shopping_list_multi_purpose_labels(
        self,
    ) -> HouseholdRepositoryGeneric[ShoppingListMultiPurposeLabelOut, ShoppingListMultiPurposeLabel]:
        return HouseholdRepositoryGeneric(
            self.session,
            PK_ID,
            ShoppingListMultiPurposeLabel,
            ShoppingListMultiPurposeLabelOut,
            group_id=self.group_id,
            household_id=self.household_id,
        )

    @cached_property
    def group_multi_purpose_labels(self) -> RepositoryMultiPurposeLabels:
        return RepositoryMultiPurposeLabels(
            self.session, PK_ID, MultiPurposeLabel, MultiPurposeLabelOut, group_id=self.group_id
        )

    # ================================================================
    # Events

    @cached_property
    def group_event_notifier(self) -> HouseholdRepositoryGeneric[GroupEventNotifierOut, GroupEventNotifierModel]:
        return HouseholdRepositoryGeneric(
            self.session,
            PK_ID,
            GroupEventNotifierModel,
            GroupEventNotifierOut,
            group_id=self.group_id,
            household_id=self.household_id,
        )

    @cached_property
    def webhooks(self) -> HouseholdRepositoryGeneric[WebhookOut, GroupWebhooksModel]:
        return HouseholdRepositoryGeneric(
            self.session, PK_ID, GroupWebhooksModel, WebhookOut, group_id=self.group_id, household_id=self.household_id
        )
