from enum import StrEnum

from fastapi import APIRouter, HTTPException, status
from pydantic import UUID4
from starlette.responses import FileResponse

from mealie.routes._base.permissions import not_found
from mealie.schema.recipe import RecipeOut
from mealie.schema.recipe.recipe_timeline_events import RecipeTimelineEventOut
from mealie.schema.recipe.recipe_video_types import RecipeVideoTypes

router = APIRouter(prefix="/recipes")


class ImageType(StrEnum):
    original = "original.webp"
    small = "min-original.webp"
    tiny = "tiny-original.webp"


@router.get("/{recipe_id}/images/{file_name}")
async def get_recipe_img(recipe_id: UUID4, file_name: ImageType = ImageType.original):
    """
    Takes in a recipe id, returns the static image. This route is proxied in the docker image
    and should not hit the API in production
    """
    recipe_image = RecipeOut.directory_from_id(recipe_id).joinpath("images", file_name.value)

    if recipe_image.exists():
        return FileResponse(recipe_image, media_type="image/webp")
    else:
        raise not_found()


@router.get("/{recipe_id}/images/timeline/{timeline_event_id}/{file_name}")
async def get_recipe_timeline_event_img(
    recipe_id: UUID4, timeline_event_id: UUID4, file_name: ImageType = ImageType.original
):
    """
    Takes in a recipe id and event timeline id, returns the static image. This route is proxied in the docker image
    and should not hit the API in production
    """
    timeline_event_image = RecipeTimelineEventOut.image_dir_from_id(recipe_id, timeline_event_id).joinpath(
        file_name.value
    )

    if timeline_event_image.exists():
        return FileResponse(timeline_event_image, media_type="image/webp")
    else:
        raise not_found()


@router.get("/{recipe_id}/video")
async def get_recipe_video(recipe_id: UUID4):
    """Takes in a recipe id, returns the recipe's video"""
    video_dir = RecipeOut.directory_from_id(recipe_id).joinpath("videos")

    for video_type in RecipeVideoTypes:
        recipe_video = video_dir.joinpath(video_type.value)
        if recipe_video.exists():
            return FileResponse(
                recipe_video, media_type=video_type.media_type, headers={"X-Content-Type-Options": "nosniff"}
            )

    raise not_found()


@router.get("/{recipe_id}/assets/{file_name}")
async def get_recipe_asset(recipe_id: UUID4, file_name: str):
    """Returns a recipe asset"""
    asset_dir = RecipeOut.directory_from_id(recipe_id).joinpath("assets")
    file = asset_dir.joinpath(file_name).resolve()

    if not file.is_relative_to(asset_dir.resolve()):
        raise HTTPException(status.HTTP_400_BAD_REQUEST)

    if file.exists():
        # Force download and disable MIME sniffing so uploaded assets cannot be
        # served as active content in Mealie's origin.
        return FileResponse(
            file,
            filename=file.name,
            content_disposition_type="attachment",
            headers={"X-Content-Type-Options": "nosniff"},
        )
    else:
        raise not_found()
