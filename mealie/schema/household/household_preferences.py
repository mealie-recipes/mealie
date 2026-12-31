from typing import Any

from pydantic import UUID4, ConfigDict
from sqlalchemy.orm import joinedload
from sqlalchemy.orm.interfaces import LoaderOption

from mealie.db.models.household.household import Household
from mealie.db.models.household.preferences import HouseholdPreferencesModel
from mealie.schema._mealie import MealieModel
from mealie.schema._mealie.mealie_model import MealieOutModel


class HouseholdPreferencesUpdate(MealieModel):
    private_household: bool = True
    show_announcements: bool = True

    lock_recipe_edits_from_other_households: bool = True
    first_day_of_week: int = 0
    mealplan_auto_timeline_events: bool = False

    # Recipe Defaults
    recipe_public: bool = True
    recipe_show_nutrition: bool = False
    recipe_show_assets: bool = False
    recipe_landscape_view: bool = False
    recipe_disable_comments: bool = False

    def as_update_dict(self) -> dict[str, Any]:
        # Preserve the saved value when older clients omit this field.
        return self.model_dump(exclude={"mealplan_auto_timeline_events"} - self.model_fields_set)


class HouseholdPreferencesCreate(HouseholdPreferencesUpdate): ...


class HouseholdPreferencesSave(HouseholdPreferencesUpdate):
    household_id: UUID4


class HouseholdPreferencesOut(HouseholdPreferencesCreate, MealieOutModel):
    id: UUID4
    model_config = ConfigDict(from_attributes=True)

    @classmethod
    def loader_options(cls) -> list[LoaderOption]:
        return [
            joinedload(HouseholdPreferencesModel.household).load_only(Household.group_id),
        ]
