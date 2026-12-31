from pydantic import BaseModel

# TODO: Should these exist?!?!?!?!?


class UpdateImageResponse(BaseModel):
    image: str


class UpdateVideoResponse(BaseModel):
    video: str


class RecipeDuplicate(BaseModel):
    name: str | None = None
