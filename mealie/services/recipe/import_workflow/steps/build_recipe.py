from mealie.core.root_logger import get_logger
from mealie.schema.openai.recipe import OpenAIRecipe
from mealie.services.scraper import cleaner

from ..base import WorkflowStep
from ..context import WorkflowContext
from ..exceptions import NoRecipeDataError
from ..recipe_conversion import to_recipe

BUILD_RECIPE_PROMPT = "recipes.build-recipe"


class BuildRecipeStep(WorkflowStep):
    """Turns the Compiled Source Document into a draft recipe."""

    name = "build-recipe"
    progress_key = "recipe.create-progress.creating-recipe"

    def _build_message(self, ctx: WorkflowContext) -> str:
        compiled = ctx.compiled_source
        if not compiled:
            raise NoRecipeDataError(ctx.translator.t("recipe.import-errors.unreadable-source"))

        return f"Below is the transcribed recipe source.\n\n{compiled.content}"

    async def run(self, ctx: WorkflowContext) -> None:
        response = await ctx.ai.get_response(
            ctx.ai.get_prompt(BUILD_RECIPE_PROMPT),
            self._build_message(ctx),
            response_schema=OpenAIRecipe,
        )

        if not response:
            raise NoRecipeDataError(ctx.translator.t("recipe.import-errors.provider-returned-nothing"))

        if not response.ingredients or not response.instructions:
            corrected = None
            try:
                corrected = await ctx.ai.get_response(
                    ctx.ai.get_prompt(BUILD_RECIPE_PROMPT),
                    self._build_message(ctx)
                    + "\n\nExtract the complete ingredient list into ingredients and every cooking step into "
                    "instructions. Do not place either in description. Recognize section headings in the "
                    "source language and preserve that language in every text field. "
                    "Leave a list empty only when the source truly contains none.",
                    response_schema=OpenAIRecipe,
                )
            except Exception:
                get_logger().warning("Recipe correction failed; retaining the initial extraction", exc_info=True)
            if (
                corrected
                and (corrected.ingredients or not response.ingredients)
                and (corrected.instructions or not response.instructions)
            ):
                response = corrected

        if not (response.ingredients or response.instructions):
            raise NoRecipeDataError(ctx.translator.t("recipe.import-errors.no-recipe-found"))

        ctx.draft_recipe = cleaner.clean(to_recipe(ctx, response), ctx.translator)
