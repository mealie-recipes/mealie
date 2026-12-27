import asyncio
from collections.abc import Awaitable, Callable
from enum import StrEnum
from itertools import islice
from re import search as regex_search
from uuid import uuid4

from fastapi import HTTPException, status

from mealie.core.root_logger import get_logger
from mealie.lang.providers import Translator
from mealie.pkgs import cache
from mealie.repos.repository_factory import AllRepositories
from mealie.schema.recipe import RecipeDraft
from mealie.schema.recipe.recipe import create_recipe_slug
from mealie.schema.recipe.recipe_asset import RecipeAsset
from mealie.services.recipe.recipe_data_service import RecipeDataService
from mealie.services.scraper.scraped_extras import ScrapedExtras

from .cleaner import NO_IMAGE
from .recipe_scraper import RecipeScraper

# Bound the number of extra requests a single imported page can trigger.
MAX_STEP_IMAGES = 30

# Bound the total time in seconds that step images can add to an import.
STEP_IMAGES_TIMEOUT = 60


class ParserErrors(StrEnum):
    BAD_RECIPE_DATA = "BAD_RECIPE_DATA"
    NO_RECIPE_DATA = "NO_RECIPE_DATA"
    CONNECTION_ERROR = "CONNECTION_ERROR"


async def create_from_html(
    url: str,
    repos: AllRepositories,
    translator: Translator,
    html: str | None = None,
    on_progress: Callable[[str], Awaitable[None]] | None = None,
    include_tags: bool = False,
    include_categories: bool = False,
) -> tuple[RecipeDraft, ScrapedExtras | None]:
    """Main entry point for generating a recipe from a URL. Pass in a URL and
    a RecipeDraft object will be returned if successful. Optionally pass in the HTML to skip fetching it.

    Args:
        url (str): a valid string representing a URL
        html (str | None): optional HTML string to skip network request. Defaults to None.
        on_progress: optional async callable invoked with a status message at each stage.

    Returns:
        RecipeDraft: RecipeDraft Object
    """
    scraper = RecipeScraper(repos, translator)

    if not html:
        extracted_url = regex_search(r"(https?://|www\.)[^\s]+", url)
        if not extracted_url:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, {"details": ParserErrors.BAD_RECIPE_DATA.value})
        url = extracted_url.group(0)

    new_recipe, extras = await scraper.scrape(
        url,
        html,
        on_progress=on_progress,
        include_tags=include_tags,
        include_categories=include_categories,
    )

    if not new_recipe:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, {"details": ParserErrors.BAD_RECIPE_DATA.value})

    new_recipe = await finalize_scraped_recipe(new_recipe, translator, on_progress=on_progress, extras=extras)
    return new_recipe, extras


async def _import_step_images(recipe: RecipeDraft, extras: ScrapedExtras, service: RecipeDataService) -> None:
    """Attach downloaded assets after cleaning, which strips HTML from step text."""
    # Steps can share a photo, so each URL is downloaded once. A failed URL maps to None.
    assets: dict[str, RecipeAsset | None] = {}

    try:
        async with asyncio.timeout(STEP_IMAGES_TIMEOUT):
            for index, (text, image_url) in islice(extras.step_images.items(), MAX_STEP_IMAGES):
                if index >= len(recipe.recipe_instructions):
                    continue
                step = recipe.recipe_instructions[index]
                if text != step.text:
                    continue

                if image_url not in assets:
                    assets[image_url] = None
                    try:
                        assets[image_url] = await service.scrape_step_image(image_url, index + 1)
                    except Exception:
                        service.logger.exception(f"Could not import image for step {index + 1}")

                    if new_asset := assets[image_url]:
                        recipe.assets.append(new_asset)

                if asset := assets[image_url]:
                    src = f"/api/media/recipes/{recipe.id}/assets/{asset.file_name}"
                    step.text += f'<img src="{src}" height="100%" width="100%"/>'
    except TimeoutError:
        service.logger.warning(f"Stopped importing step images after {STEP_IMAGES_TIMEOUT} seconds")


async def finalize_scraped_recipe(
    recipe: RecipeDraft,
    translator: Translator,
    on_progress: Callable[[str], Awaitable[None]] | None = None,
    extras: ScrapedExtras | None = None,
) -> RecipeDraft:
    """Assigns an id to a freshly scraped recipe, downloads its image, and guarantees it has a name and slug.

    The recipe is not persisted; that's up to the caller.
    """

    recipe.id = uuid4()
    logger = get_logger()
    logger.debug(f"Image {recipe.image}")

    recipe_data_service = RecipeDataService(recipe.id)

    image_written = False

    try:
        if isinstance(recipe.image, list):
            recipe.image = recipe.image[0] if recipe.image else None

        # NO_IMAGE is a placeholder rather than a URL, so there's nothing to download for it
        if recipe.image and recipe.image != NO_IMAGE:
            if on_progress:
                await on_progress(translator.t("recipe.create-progress.downloading-image"))
            image_written = await recipe_data_service.scrape_image(recipe.image) is not None  # type: ignore

        if recipe.name is None:
            recipe.name = "Untitled"

        recipe.slug = create_recipe_slug(recipe.name)
    except Exception as e:
        recipe_data_service.logger.exception(f"Error Scraping Image: {e}")
        image_written = False

    # `image` is the cache key the frontend uses to decide whether to request an image at
    # all, so it must stay empty unless a file actually landed on disk. Stamping a key for
    # a recipe with no image is what makes every render ask for a file that 404s.
    recipe.image = cache.new_key(4) if image_written else None

    if recipe.name is None or recipe.name == "":
        recipe.name = f"No Recipe Name Found - {uuid4()!s}"
        recipe.slug = create_recipe_slug(recipe.name)

    if extras and extras.step_images:
        await _import_step_images(recipe, extras, recipe_data_service)

    return recipe
