from mealie.core import root_logger
from mealie.db.db_setup import session_context
from mealie.repos.all_repositories import get_repositories
from mealie.services.household_services.meal_plan_series_service import MealPlanSeriesService


def extend_mealplan_series() -> None:
    logger = root_logger.get_logger()
    with session_context() as session:
        for group in get_repositories(session).groups.get_all():
            households = get_repositories(session, group_id=group.id).households.get_all()
            for household in households:
                household_id = household.id
                try:
                    repos = get_repositories(session, group_id=group.id, household_id=household_id)
                    MealPlanSeriesService(repos).extend()
                except Exception:
                    session.rollback()
                    logger.exception("Could not extend meal plan series for household %s", household_id)
