from enum import StrEnum


class RecipeVideoTypes(StrEnum):
    mp4 = "original.mp4"
    mov = "original.mov"
    webm = "original.webm"

    @property
    def media_type(self) -> str:
        return "video/quicktime" if self is RecipeVideoTypes.mov else f"video/{self.name}"
