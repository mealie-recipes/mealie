from pydantic import Field

from ._base import OpenAIBase


class OpenAIFoodMatch(OpenAIBase):
    name: str = Field(
        ...,
        description="The ingredient name, copied exactly from `unmatched`.",
    )
    food: str | None = Field(
        None,
        description="The matching food, copied exactly from `foods`. Null if there is no match.",
    )
    dropped: str | None = Field(
        None,
        description="Words that describe the food but are not in the match, e.g. 'large'. Null if there are none.",
    )


class OpenAIFoodMatches(OpenAIBase):
    matches: list[OpenAIFoodMatch] = Field(
        default_factory=list,
        description="The entries that have a match.",
    )
