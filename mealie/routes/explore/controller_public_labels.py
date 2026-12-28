from fastapi import APIRouter, Depends, HTTPException
from pydantic import UUID4

from mealie.routes._base import controller
from mealie.routes._base.base_controllers import BasePublicGroupExploreController
from mealie.schema.labels.multi_purpose_label import MultiPurposeLabelOut, MultiPurposeLabelSummary
from mealie.schema.make_dependable import make_dependable
from mealie.schema.response.pagination import PaginationBase, PaginationQuery

router = APIRouter(prefix="/labels")


@controller(router)
class PublicLabelsController(BasePublicGroupExploreController):
    @property
    def labels(self):
        return self.repos.group_multi_purpose_labels

    @router.get("", response_model=PaginationBase[MultiPurposeLabelSummary])
    def get_all(
        self,
        q: PaginationQuery = Depends(make_dependable(PaginationQuery)),
        search: str | None = None,
    ) -> PaginationBase[MultiPurposeLabelSummary]:
        response = self.labels.page_all(
            pagination=q,
            override=MultiPurposeLabelSummary,
            search=search,
        )

        response.set_pagination_guides(self.get_explore_url_path(router.url_path_for("get_all")), q.model_dump())
        return response

    @router.get("/{item_id}", response_model=MultiPurposeLabelOut)
    def get_one(self, item_id: UUID4) -> MultiPurposeLabelOut:
        item = self.labels.get_one(item_id)
        if not item:
            raise HTTPException(404, "label not found")

        return item
