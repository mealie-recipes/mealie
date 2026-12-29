from functools import cached_property

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import UUID4

from mealie.routes._base.base_controllers import BaseUserController
from mealie.routes._base.controller import controller
from mealie.routes._base.mixins import HttpRepo
from mealie.routes._base.permissions import Perm, forbidden, require
from mealie.schema import mapper
from mealie.schema.recipe.recipe_organizers import OrganizerMerge, ToolCreate, ToolOut, ToolPagination, ToolSave
from mealie.schema.recipe.recipe_tool import ToolWithRecipes
from mealie.schema.response.pagination import PaginationQuery

router = APIRouter(prefix="/tools", tags=["Organizer: Tools"])


def _only_own_household_on_hand(existing: ToolOut, data: ToolCreate, household_slug: str) -> bool:
    """Whether the update only adds or removes the caller's own household from the tool's on-hand list."""
    if data.name != existing.name:
        return False
    return set(data.households_with_tool) ^ set(existing.households_with_tool) <= {household_slug}


@controller(router)
class RecipeToolController(BaseUserController):
    @cached_property
    def repo(self):
        return self.repos.tools

    @property
    def mixins(self) -> HttpRepo:
        return HttpRepo[ToolCreate, ToolOut, ToolCreate](self.repo, self.logger)

    @router.get("", response_model=ToolPagination)
    def get_all(self, q: PaginationQuery = Depends(PaginationQuery), search: str | None = None):
        response = self.repo.page_all(
            pagination=q,
            override=ToolOut,
            search=search,
        )

        response.set_pagination_guides(router.url_path_for("get_all"), q.model_dump())
        return response

    @router.post("", response_model=ToolOut, status_code=201, dependencies=[require(Perm.GROUP_ORGANIZE)])
    def create_one(self, data: ToolCreate):
        save_data = mapper.cast(data, ToolSave, group_id=self.group_id)
        return self.mixins.create_one(save_data)

    @router.get("/empty", response_model=list[ToolOut])
    def get_all_empty(self):
        """Returns a list of tools that are not used by any recipe"""
        return self.repo.get_empty()

    @router.post("/merge", response_model=ToolOut, dependencies=[require(Perm.GROUP_ORGANIZE)])
    def merge_tools(self, body: OrganizerMerge):
        """Merges the from_id tool into the to_id tool, then deletes from_id."""
        if body.from_id == body.to_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "from_id and to_id must be different")

        if not self.repo.get_one(body.from_id):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "from_id tool not found")
        if not self.repo.get_one(body.to_id):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "to_id tool not found")

        return self.repo.merge(body.from_id, body.to_id)

    @router.get("/{item_id}", response_model=ToolOut)
    def get_one(self, item_id: UUID4):
        return self.mixins.get_one(item_id)

    @router.put("/{item_id}", response_model=ToolOut)
    def update_one(self, item_id: UUID4, data: ToolCreate):
        existing = self.mixins.get_one(item_id)
        own_household_only = _only_own_household_on_hand(existing, data, self.user.household_slug)

        # nosemgrep: mealie-permission-flag-in-handler -- a user without the organize
        # permission may still change their own household on hand, so the handler has to
        # decide this one and cannot leave it to a route dependency.
        if not self.user.can_organize and not own_household_only:
            raise forbidden(self.t("exceptions.permission-denied"))

        data = mapper.cast(data, ToolSave, group_id=self.group_id)
        return self.mixins.update_one(data, item_id)

    @router.delete("/{item_id}", response_model=ToolOut, dependencies=[require(Perm.GROUP_ORGANIZE)])
    def delete_one(self, item_id: UUID4):
        return self.mixins.delete_one(item_id)  # type: ignore

    @router.get("/slug/{tool_slug}", response_model=ToolWithRecipes)
    def get_one_by_slug(self, tool_slug: str):
        return self.repo.get_one(tool_slug, "slug", override_schema=ToolWithRecipes)
