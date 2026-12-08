from pydantic import UUID4, AwareDatetime, BaseModel, ConfigDict, Field

from mealie.schema._mealie import MealieModel


class RecipeIngredientEdit(MealieModel):
    model_config = ConfigDict(extra="forbid")

    reference_id: UUID4
    food_id: UUID4 | None = None
    unit_id: UUID4 | None = None
    quantity: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    original_text: str | None = None
    note: str | None = None


class RecipeIngredientBatchUpdate(MealieModel):
    model_config = ConfigDict(extra="forbid")

    expected_updated_at: AwareDatetime
    ingredients: list[RecipeIngredientEdit] = Field(min_length=1)


# TODO: Should these exist?!?!?!?!?


class UpdateImageResponse(BaseModel):
    image: str


class RecipeDuplicate(BaseModel):
    name: str | None = None
