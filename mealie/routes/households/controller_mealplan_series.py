from datetime import date
from functools import cached_property
from uuid import UUID

from fastapi import HTTPException, Response

from mealie.core.exceptions import InvalidMealPlanSeries
from mealie.routes._base.base_controllers import BaseCrudController
from mealie.routes._base.controller import controller
from mealie.routes._base.permissions import not_found
from mealie.routes._base.routers import UserAPIRouter
from mealie.schema.meal_plan import PlanSeriesOut, PlanWeekRepeatCreate, PlanWeekRepeatResult
from mealie.services.event_bus_service.event_types import EventMealPlanSeriesData, EventOperation, EventTypes
from mealie.services.household_services.meal_plan_series_service import (
    MealPlanSeriesNotFound,
    MealPlanSeriesService,
    local_today,
)

router = UserAPIRouter(prefix="/households/mealplans/series", tags=["Households: Meal Plan Series"])


@controller(router)
class MealPlanSeriesController(BaseCrudController):
    @cached_property
    def service(self) -> MealPlanSeriesService:
        return MealPlanSeriesService(self.repos)

    @router.get("")
    def list_series(self) -> list[PlanSeriesOut]:
        return self.service.list_open()

    @router.get("/today")
    def get_server_date(self, response: Response) -> date:
        response.headers["Cache-Control"] = "no-store"
        return local_today()

    @router.post("/repeat-week")
    def repeat_week(self, data: PlanWeekRepeatCreate) -> PlanWeekRepeatResult:
        try:
            result = self.service.repeat_week(data)
        except InvalidMealPlanSeries as error:
            raise HTTPException(status_code=422, detail={"message": str(error)}) from error
        if result.repeated:
            self.publish_event(
                event_type=EventTypes.mealplan_entry_updated,
                document_data=EventMealPlanSeriesData(
                    operation=EventOperation.update,
                    start_date=data.start_date,
                    repeated=result.repeated,
                    skipped=result.skipped,
                ),
                group_id=self.group_id,
                household_id=self.household_id,
                message=self.t("notifications.mealplan-week-repeated", date=data.start_date),
            )
        return result

    @router.post("/{series_id}/stop", status_code=204)
    def stop_series(self, series_id: UUID) -> None:
        try:
            self.service.stop(series_id)
        except MealPlanSeriesNotFound as error:
            raise not_found() from error
        self.publish_event(
            event_type=EventTypes.mealplan_entry_deleted,
            document_data=EventMealPlanSeriesData(operation=EventOperation.delete, series_id=series_id),
            group_id=self.group_id,
            household_id=self.household_id,
            message=self.t("notifications.mealplan-series-stopped"),
        )
