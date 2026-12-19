from functools import cached_property
from typing import cast

from fastapi import APIRouter, Depends, HTTPException
from pydantic import UUID4

from mealie.routes._base.base_controllers import BaseUserController
from mealie.routes._base.controller import controller
from mealie.routes._base.mixins import HttpRepo
from mealie.routes._base.permissions import Perm, require
from mealie.routes._base.routers import MealieCrudRoute
from mealie.schema import mapper
from mealie.schema.recipe.recipe_ingredient import (
    IngredientFoodCreate,
    IngredientFoodMerge,
    IngredientFoodNutritionOut,
    IngredientFoodOut,
    IngredientFoodPagination,
    IngredientFoodPortion,
    IngredientFoodPortionSource,
    IngredientFoodSave,
)
from mealie.schema.response.pagination import PaginationQuery
from mealie.schema.response.responses import ErrorResponse, SuccessResponse
from mealie.services.nutrition.fdc_service import FdcError, FdcService

router = APIRouter(prefix="/foods", tags=["Recipes: Foods"], route_class=MealieCrudRoute)


@controller(router)
class IngredientFoodsController(BaseUserController):
    @cached_property
    def repo(self):
        return self.repos.ingredient_foods

    @cached_property
    def mixins(self):
        return HttpRepo[IngredientFoodSave, IngredientFoodOut, IngredientFoodCreate](
            self.repo,
            self.logger,
            self.registered_exceptions,
        )

    @router.get("", response_model=IngredientFoodPagination)
    def get_all(self, q: PaginationQuery = Depends(PaginationQuery), search: str | None = None):
        response = self.repo.page_all(
            pagination=q,
            override=IngredientFoodOut,
            search=search,
        )

        response.set_pagination_guides(router.url_path_for("get_all"), q.model_dump())
        return response

    def _get_nutrition(self, item_id: UUID4) -> IngredientFoodNutritionOut:
        nutrition = self.repo.get_one(item_id, override_schema=IngredientFoodNutritionOut)
        if not nutrition:
            raise HTTPException(404, ErrorResponse.respond(message="Not found."))
        return cast(IngredientFoodNutritionOut, nutrition)

    async def _get_nutrition_changes(
        self, fdc_id: str | None, current: IngredientFoodNutritionOut | None = None
    ) -> dict:
        """
        Gets the nutrition data for a new FDC ID before the food is saved, so a food never keeps an
        FDC ID without its data. The new FDC portions replace the old ones; user portions stay.
        """
        if current and fdc_id == current.fdc_id:
            return {}

        user_portions = [p for p in current.portions if p.source == IngredientFoodPortionSource.user] if current else []
        if not fdc_id:
            if not current:
                return {}
            return {"nutrient_basis": None, "nutrients": [], "portions": [p.model_dump() for p in user_portions]}

        try:
            nutrition = await FdcService().get_food_nutrition(fdc_id)
        except FdcError as e:
            raise HTTPException(400, ErrorResponse.respond(message=self.t(e.message_key))) from e

        nutrition.portions = user_portions + nutrition.portions
        return nutrition.model_dump()

    @router.post("", response_model=IngredientFoodOut, status_code=201, dependencies=[require(Perm.GROUP_ORGANIZE)])
    async def create_one(self, data: IngredientFoodCreate):
        save_data = mapper.cast(data, IngredientFoodSave, group_id=self.group_id)
        nutrition_changes = await self._get_nutrition_changes(save_data.fdc_id)

        food: IngredientFoodOut | None = None
        try:
            food = self.repo.create(save_data.model_dump() | nutrition_changes)
        except Exception as ex:
            self.mixins.handle_exception(ex)

        return food

    @router.get("/empty", response_model=list[IngredientFoodOut])
    def get_all_empty(self):
        """Returns a list of foods that are not used by any recipe"""
        return self.repo.get_empty()

    @router.put("/merge", response_model=SuccessResponse, dependencies=[require(Perm.GROUP_ORGANIZE)])
    def merge_one(self, data: IngredientFoodMerge):
        try:
            self.repo.merge(data.from_food, data.to_food)
            return SuccessResponse.respond("Successfully merged foods")
        except Exception as e:
            self.logger.error(e)
            raise HTTPException(500, "Failed to merge foods") from e

    @router.get("/{item_id}", response_model=IngredientFoodOut)
    def get_one(self, item_id: UUID4):
        return self.mixins.get_one(item_id)

    @router.put("/{item_id}", response_model=IngredientFoodOut, dependencies=[require(Perm.GROUP_ORGANIZE)])
    async def update_one(self, item_id: UUID4, data: IngredientFoodCreate):
        current = self._get_nutrition(item_id)
        save_data = mapper.cast(data, IngredientFoodSave, group_id=self.group_id)
        nutrition_changes = await self._get_nutrition_changes(save_data.fdc_id, current)

        food: IngredientFoodOut | None = None
        try:
            food = self.repo.update(item_id, save_data.model_dump() | nutrition_changes)
        except Exception as ex:
            self.mixins.handle_exception(ex)

        return food

    @router.get("/{item_id}/nutrition", response_model=IngredientFoodNutritionOut)
    def get_nutrition(self, item_id: UUID4):
        """Returns the nutrients per 100 g (or 100 ml) and the portion weights of a food"""
        return self._get_nutrition(item_id)

    @router.put(
        "/{item_id}/portions",
        response_model=IngredientFoodNutritionOut,
        dependencies=[require(Perm.GROUP_ORGANIZE)],
    )
    def update_portions(self, item_id: UUID4, data: list[IngredientFoodPortion]):
        """Replaces the portion weights of a food"""
        self._get_nutrition(item_id)
        try:
            self.repo.set_portions(item_id, data)
        except Exception as ex:
            self.mixins.handle_exception(ex)

        return self._get_nutrition(item_id)

    @router.delete("/{item_id}", response_model=IngredientFoodOut, dependencies=[require(Perm.GROUP_ORGANIZE)])
    def delete_one(self, item_id: UUID4):
        return self.mixins.delete_one(item_id)
