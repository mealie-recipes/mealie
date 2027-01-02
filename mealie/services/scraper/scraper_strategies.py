from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from fastapi import HTTPException, status

if TYPE_CHECKING:
    from recipe_scrapers import SchemaScraperFactory
    from recipe_scrapers._grouping_utils import IngredientGroup

from mealie.core import exceptions
from mealie.core.dependencies.dependencies import get_temporary_path
from mealie.core.root_logger import get_logger
from mealie.lang.providers import Translator
from mealie.repos.repository_factory import AllRepositories
from mealie.schema.openai.recipe import OpenAIRecipe
from mealie.schema.recipe.recipe import RecipeDraft, RecipeStep
from mealie.schema.recipe.recipe_ingredient import RecipeIngredient
from mealie.schema.recipe.recipe_notes import RecipeNote
from mealie.services.openai import OpenAIService, transcription
from mealie.services.recipe.import_workflow import (
    RecipeImportWorkflow,
    WorkflowContext,
    WorkflowInput,
    WorkflowOptions,
)
from mealie.services.scraper.scraped_extras import ScrapedExtras

from . import cleaner

# Re-exported for backwards compatibility with existing importers (e.g. recipe route error handling).
# safe_scrape_html lives in `fetch` so the import workflow can fetch pages without importing this module.
from .fetch import (  # noqa: F401
    BROWSER_IMPERSONATIONS,
    SCRAPER_TIMEOUT,
    ForceTimeoutException,
    safe_scrape_html,
)

logger = get_logger()


def _comparable(text: str) -> str:
    return " ".join(str(text).split()).casefold()


def _is_stringified_mapping(text: str) -> bool:
    """Detect a step dict that reached us as its own repr rather than as text.

    recipe_scrapers stringifies the value when a site nests a single step where the spec
    wants a list (hhursev/recipe-scrapers#2006), so this is never real instruction text and
    must not count as content worth preserving.
    """
    return text.strip().startswith(("{'", '{"'))


def _only_adds_line_breaks(structured: list[dict], flat: list[dict]) -> bool:
    """True when the structured parse is the flat parse, step for step, plus line breaks.

    recipe_scrapers collapses all whitespace inside a step, so a step that a site writes as
    several paragraphs arrives as one run-on line. The structured data still has the breaks.
    """
    structured_texts = [step.get("text", "") for step in structured]
    flat_texts = [step["text"] for step in flat if step.get("text")]

    return (
        any("\n" in text for text in structured_texts)
        and len(structured_texts) == len(flat_texts)
        and all(_comparable(a) == _comparable(b) for a, b in zip(structured_texts, flat_texts, strict=True))
    )


def prefer_structured_instructions(structured: list[dict], flat: list[dict]) -> bool:
    """Decide whether the structured parse should replace the scraper's flattened text.

    It does when it holds the same steps and only adds line breaks. Otherwise two things
    have to hold. The structured parse must gain a heading, otherwise there is
    nothing the flat text could not already express. And it must account for every piece of
    text the flat parse produced, as either a step or a heading: a site specific scraper
    reads the instructions off the page rather than out of the structured data, and its text
    can differ from, or beat, what the page publishes as JSON-LD. That keeps the structured
    data a refinement of the same content, never a replacement of better content.
    """
    if _only_adds_line_breaks(structured, flat):
        return True

    headings = [step["title"] for step in structured if step.get("title")]
    headings += [step["summary"] for step in structured if step.get("summary")]
    if not headings:
        return False

    covered = {_comparable(step.get("text", "")) for step in structured}
    covered |= {_comparable(heading) for heading in headings}

    return all(
        _comparable(step["text"]) in covered
        for step in flat
        if step.get("text") and not _is_stringified_mapping(step["text"])
    )


def ingredient_section_titles(groups: list[IngredientGroup], ingredients: list[str]) -> list[str | None]:
    """Line the page's ingredient headings up with the flat ingredient list.

    Returns one entry per ingredient: the heading on the first ingredient of each section, which
    is how the frontend groups the ingredients that follow it, and None everywhere else.

    recipe_scrapers reads the headings off the page and matches each ingredient by similarity, so
    a group can repeat, drop or reorder ingredients. The result is empty unless the groups hold
    exactly the flat list, in the same order. It is also empty when a group without a heading
    follows one with a heading, because its ingredients would join the wrong section.
    """
    if [ingredient for group in groups for ingredient in group.ingredients] != ingredients:
        return []

    headings = [cleaner.clean_string(group.purpose or "") for group in groups]
    if not any(headings) or not all(headings[1:]):
        return []

    titles: list[str | None] = []
    for heading, group in zip(headings, groups, strict=True):
        titles += [heading or None, *[None] * (len(group.ingredients) - 1)]
    return titles


class ABCScraperStrategy(ABC):
    """
    Abstract class for all recipe parsers.
    """

    url: str
    resolved_url: str | None

    is_fallback: bool = False
    """Fallback strategies accept any page, so they run only after a FlareSolverr retry has been tried."""

    uses_ai: bool = False
    """Whether the strategy builds the recipe with an AI provider. Recipes from other strategies may be enriched."""

    def __init__(
        self,
        url: str,
        translator: Translator,
        repos: AllRepositories,
        raw_html: str | None = None,
        include_tags: bool = False,
        include_categories: bool = False,
        resolved_url: str | None = None,
    ) -> None:
        self.logger = get_logger()
        self.url = url
        self.resolved_url = resolved_url
        self.raw_html = raw_html
        self.translator = translator
        self.repos = repos

        # only used by strategies that have to ask for organizers, rather than reading them
        # out of the page's structured data
        self.include_tags = include_tags
        self.include_categories = include_categories

    @property
    def resource_url(self) -> str:
        """Landing URL after redirects, or the URL the user supplied if we have not fetched."""
        return self.resolved_url or self.url

    @abstractmethod
    def can_scrape(self) -> bool: ...

    @abstractmethod
    async def get_html(self, url: str) -> str: ...

    @abstractmethod
    async def parse(
        self, on_progress: Callable[[str], Awaitable[None]] | None = None
    ) -> tuple[RecipeDraft, ScrapedExtras] | tuple[None, None]:
        """Parse a recipe from a web URL.

        Args:
            recipe_url (str): Full URL of the recipe to scrape.

        Returns:
            RecipeDraft: RecipeDraft object.
        """
        ...


class RecipeScraperPackage(ABCScraperStrategy):
    def can_scrape(self) -> bool:
        return bool(self.url or self.raw_html)

    @staticmethod
    def ld_json_to_html(ld_json: str) -> str:
        return (
            "<!DOCTYPE html><html><head>"
            f'<script type="application/ld+json">{ld_json}</script>'
            "</head><body></body></html>"
        )

    async def get_html(self, url: str) -> str:
        return self.raw_html or await safe_scrape_html(url)

    def clean_scraper(
        self, scraped_data: SchemaScraperFactory.SchemaScraper, url: str
    ) -> tuple[RecipeDraft, ScrapedExtras]:
        def try_get_default(
            func_call: Callable | None,
            get_attr: str,
            default: Any,
            clean_func=None,
            **clean_func_kwargs,
        ):
            value = default

            if func_call:
                try:
                    value = func_call()
                except Exception:
                    self.logger.error(f"Error parsing recipe func_call for '{get_attr}'")

            if value == default:
                try:
                    value = scraped_data.schema.data.get(get_attr)
                except Exception:
                    self.logger.error(f"Error parsing recipe attribute '{get_attr}'")

            if clean_func:
                value = clean_func(value, **clean_func_kwargs)

            return value

        def get_ingredients() -> list[Any]:
            ingredients = try_get_default(
                scraped_data.ingredients,
                "recipeIngredient",
                [""],
                cleaner.clean_ingredients,
            )

            try:
                titles = ingredient_section_titles(scraped_data.ingredient_groups(), scraped_data.ingredients())
            except Exception:
                self.logger.debug("Unable to read ingredient sections, importing a flat ingredient list")
                return ingredients

            if len(titles) != len(ingredients):
                return ingredients

            return [
                RecipeIngredient(title=title, note=ingredient)
                for title, ingredient in zip(titles, ingredients, strict=True)
            ]

        def get_instructions() -> list[RecipeStep]:
            flat = get_flat_instructions()
            instructions = pick_structured_instructions(flat) or flat

            self.logger.debug(f"Cleaned Instructions: (Type: {type(instructions)}) \n {instructions}")

            try:
                return [
                    RecipeStep(title=x.get("title", ""), summary=x.get("summary", ""), text=x.get("text"))
                    for x in instructions
                ]
            except TypeError:
                return []

        def pick_structured_instructions(flat: list[dict]) -> list[dict]:
            """Parse the recipe's own structured data, and use it only when it is strictly better.

            recipe_scrapers renders instructions as text, which flattens HowToSections and emits
            each section name as a line of its own (so headings arrive as bogus steps), and drops
            a step's own heading entirely. The structured data still holds both.

            It is not always the better source though, so `prefer_structured_instructions`
            decides: see there for when the scraper's own parsing wins instead.
            """
            try:
                raw_instructions = scraped_data.schema.data.get("recipeInstructions")
            except Exception:
                self.logger.error("Error reading structured recipeInstructions")
                return []

            try:
                structured = cleaner.clean_instructions(raw_instructions or [])
            except TypeError:
                self.logger.error("Error parsing structured instructions, falling back to the scraped text")
                return []

            if not prefer_structured_instructions(structured, flat):
                return []

            self.logger.debug(
                f"Scraped Structured Instructions: (Type: {type(raw_instructions)}) \n {raw_instructions}"
            )
            return structured

        def get_flat_instructions() -> list[dict]:
            instruction_as_text = try_get_default(
                scraped_data.instructions,
                "recipeInstructions",
                ["No Instructions Found"],
            )

            self.logger.debug(f"Scraped Instructions: (Type: {type(instruction_as_text)}) \n {instruction_as_text}")

            return cleaner.clean_instructions(instruction_as_text)

        def get_notes() -> list[RecipeNote]:
            """Extract notes from schema.org recipe data and convert to RecipeNote objects"""
            notes_data = try_get_default(None, "notes", None)

            if not notes_data or not isinstance(notes_data, list):
                return []

            cleaned_notes = []
            for note in notes_data:
                if not isinstance(note, dict):
                    continue

                if text := note.get("text"):
                    cleaned_notes.append(
                        RecipeNote(
                            title=cleaner.clean_string(note.get("title", "")),
                            text=cleaner.clean_string(text),
                        )
                    )

            return cleaned_notes

        def get_time(raw_time: Any) -> tuple[int | None, str | None]:
            """Seconds when the time is structured, otherwise the cleaned text"""
            if (seconds := cleaner.clean_duration(raw_time)) is not None:
                return seconds, None
            return None, cleaner.clean_time(raw_time, translator=self.translator)

        total_time_seconds, total_time = get_time(try_get_default(scraped_data.total_time, "totalTime", None))
        prep_time_seconds, prep_time = get_time(try_get_default(scraped_data.prep_time, "prepTime", None))
        perform_time_seconds, perform_time = get_time(
            try_get_default(None, "performTime", None) or try_get_default(scraped_data.cook_time, "cookTime", None)
        )

        extras = ScrapedExtras()

        extras.set_tags(try_get_default(scraped_data.keywords, "keywords", "", cleaner.clean_tags))
        extras.set_categories(try_get_default(scraped_data.category, "recipeCategory", "", cleaner.clean_categories))
        extras.set_tools(try_get_default(None, "tool", [], cleaner.clean_tools))

        recipe = RecipeDraft(
            name=try_get_default(scraped_data.title, "name", "No Name Found", cleaner.clean_string),
            slug="",
            image=try_get_default(scraped_data.image, "image", None, cleaner.clean_image),
            description=try_get_default(scraped_data.description, "description", "", cleaner.clean_string),
            nutrition=try_get_default(scraped_data.nutrients, "nutrition", None, cleaner.clean_nutrition),
            recipe_yield=try_get_default(scraped_data.yields, "recipeYield", "1", cleaner.clean_string),
            recipe_ingredient=get_ingredients(),
            recipe_instructions=get_instructions(),
            total_time=total_time,
            total_time_seconds=total_time_seconds,
            prep_time=prep_time,
            prep_time_seconds=prep_time_seconds,
            perform_time=perform_time,
            perform_time_seconds=perform_time_seconds,
            org_url=url or try_get_default(None, "url", None, cleaner.clean_string),
            notes=get_notes(),
        )

        return recipe, extras

    async def scrape_url(self) -> SchemaScraperFactory.SchemaScraper | Any | None:
        from recipe_scrapers import NoSchemaFoundInWildMode, scrape_html

        recipe_html = await self.get_html(self.url)

        try:
            # scrape_html requires a URL, but we might not have one, so we default to a dummy URL
            scraped_schema = scrape_html(recipe_html, org_url=self.url or "https://example.com", supported_only=False)
        except NoSchemaFoundInWildMode, AttributeError:
            self.logger.error(f"Recipe Scraper was unable to extract a recipe from {self.url}")
            return None

        except ConnectionError as e:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, {"details": "CONNECTION_ERROR"}) from e

        # Check to see if the recipe is valid
        try:
            ingredients = scraped_schema.ingredients()
        except Exception:
            ingredients = []

        try:
            instruct: list | str = scraped_schema.instructions()
        except Exception:
            instruct = []

        if instruct or ingredients:
            return scraped_schema

        self.logger.debug(f"Recipe Scraper [Package] was unable to extract a recipe from {self.url}")
        return None

    async def parse(self, on_progress: Callable[[str], Awaitable[None]] | None = None):
        """
        Parse a recipe from a given url.
        """

        if on_progress:
            await on_progress(self.translator.t("recipe.create-progress.extracting-recipe-data"))

        scraped_data = await self.scrape_url()

        if scraped_data is None:
            return None

        return self.clean_scraper(scraped_data, self.url)


class RecipeScraperOpenAI(ABCScraperStrategy):
    """
    Extracts a recipe from a URL using AI, by running the recipe import workflow over the
    page's contents rather than trying to scrape it directly.
    """

    is_fallback = True
    uses_ai = True

    def can_scrape(self) -> bool:
        group_id = self.repos.scoped_group_id
        settings = self.repos.group_ai_provider_settings.get_one(group_id) if group_id else None
        return bool(settings and settings.ai_enabled and (self.url or self.raw_html))

    async def get_html(self, url: str) -> str:
        # required by the base class, but unused: the workflow fetches the page itself
        return self.raw_html or await safe_scrape_html(url)

    def build_context(self, on_progress: Callable[[str], Awaitable[None]] | None = None) -> WorkflowContext:
        return WorkflowContext(
            # the HTML belongs to the URL, so it's passed as the page's content rather than as
            # extra material, which would compile the same page twice
            input=WorkflowInput(page_content=self.raw_html, url=self.url),
            resolved_url=self.resolved_url,
            options=WorkflowOptions(
                # organizers are only worth asking for if the caller intends to use them, and
                # they're reported back through ScrapedExtras so the caller stays in control
                resolve_organizers=self.include_tags or self.include_categories,
                attach_organizers=False,
            ),
            repos=self.repos,
            translator=self.translator,
            ai=OpenAIService(self.repos),
            on_progress=on_progress,
        )

    async def parse(self, on_progress: Callable[[str], Awaitable[None]] | None = None):
        ctx = self.build_context(on_progress)
        result = await RecipeImportWorkflow().run(ctx)

        extras = ScrapedExtras()
        if ctx.organizer_names:
            # normalized the same way as organizers read out of a page's structured data
            extras.set_tags(cleaner.clean_tags(ctx.organizer_names.tags))
            extras.set_categories(cleaner.clean_categories(ctx.organizer_names.categories))

        return result.recipe, extras


class RecipeScraperOpenAITranscription(ABCScraperStrategy):
    uses_ai = True

    def can_scrape(self) -> bool:
        if not self.url:
            return False

        group_id = self.repos.scoped_group_id

        settings = self.repos.group_ai_provider_settings.get_one(group_id) if group_id else None
        if not (settings and settings.audio_provider_enabled):
            return False

        # Check if we can actually download something to transcribe
        return transcription.is_video_url(self.resource_url)

    async def get_html(self, url: str) -> str:
        return self.raw_html or ""  # we don't use HTML with this scraper since we use ytdlp

    async def parse(
        self,
        on_progress: Callable[[str], Awaitable[None]] | None = None,
    ) -> tuple[RecipeDraft, ScrapedExtras] | tuple[None, None]:
        openai_service = OpenAIService(self.repos)

        with get_temporary_path() as temp_path:
            if on_progress:
                await on_progress(self.translator.t("recipe.create-progress.downloading-video"))

            video_data = await asyncio.to_thread(transcription.download_video, self.resource_url, temp_path)

            async def report_transcribing() -> None:
                if on_progress:
                    await on_progress(self.translator.t("recipe.create-progress.transcribing-audio-with-ai"))

            video_data["transcription"] = await transcription.resolve_transcription(
                video_data, openai_service, before_transcribe=report_transcribing
            )

        if not video_data["transcription"]:
            self.logger.error("Could not extract a transcript (no data)")
            return None, None

        self.logger.debug(f"Transcription: {video_data['transcription'][:200]}...")
        prompt = openai_service.get_prompt("recipes.parse-recipe-video")

        message_parts = [
            f"Title: {video_data['title']}",
            f"Description: {video_data['description']}",
            f"Transcription: {video_data['transcription']}",
        ]

        if on_progress:
            await on_progress(self.translator.t("recipe.create-progress.creating-recipe-from-transcript-with-ai"))

        try:
            response = await openai_service.get_response(prompt, "\n".join(message_parts), response_schema=OpenAIRecipe)
        except exceptions.RateLimitError:
            raise
        except Exception as e:
            raise exceptions.OpenAIServiceError(f"Failed to extract recipe from video: {e}") from e

        if not response:
            raise exceptions.OpenAIServiceError("OpenAI returned an empty response when extracting recipe")

        recipe = RecipeDraft(
            name=response.name,
            slug="",
            description=response.description,
            recipe_yield=response.recipe_yield,
            total_time=response.total_time,
            prep_time=response.prep_time,
            perform_time=response.perform_time,
            recipe_ingredient=[
                RecipeIngredient(title=ingredient.title, note=ingredient.text)
                for ingredient in response.ingredients
                if ingredient.text
            ],
            recipe_instructions=[
                RecipeStep(title=instruction.title, text=instruction.text)
                for instruction in response.instructions
                if instruction.text
            ],
            notes=[RecipeNote(title=note.title or "", text=note.text) for note in response.notes if note.text],
            image=video_data["thumbnail_url"] or None,
            org_url=self.url,
        )

        self.logger.info(f"Successfully extracted recipe from video: {video_data['title']}")
        return recipe, ScrapedExtras()


class RecipeScraperOpenGraph(ABCScraperStrategy):
    is_fallback = True

    def can_scrape(self) -> bool:
        return bool(self.url or self.raw_html)

    async def get_html(self, url: str) -> str:
        return self.raw_html or await safe_scrape_html(url)

    def get_recipe_fields(self, html) -> dict | None:
        """
        Get the recipe fields from the Open Graph data.
        """

        def og_field(properties: dict, field_name: str) -> str:
            return next((val for name, val in properties if name == field_name), "")

        def og_fields(properties: list[tuple[str, str]], field_name: str) -> list[str]:
            return list({val for name, val in properties if name == field_name})

        import extruct
        from slugify import slugify
        from w3lib.html import get_base_url

        base_url = get_base_url(html, self.url)
        data = extruct.extract(html, base_url=base_url, errors="log")
        try:
            properties = data["opengraph"][0]["properties"]
        except Exception:
            return None

        return {
            "name": og_field(properties, "og:title"),
            "description": og_field(properties, "og:description"),
            "image": og_field(properties, "og:image"),
            "recipeYield": "",
            "recipeIngredient": ["Could not detect ingredients"],
            "recipeInstructions": [{"text": "Could not detect instructions"}],
            "slug": slugify(og_field(properties, "og:title")),
            "orgURL": self.url or og_field(properties, "og:url"),
            "categories": [],
            "tags": og_fields(properties, "og:article:tag"),
            "dateAdded": None,
            "notes": [],
            "extras": [],
        }

    async def parse(
        self,
        on_progress: Callable[[str], Awaitable[None]] | None = None,
    ):
        """
        Parse a recipe from a given url.
        """

        if on_progress:
            await on_progress(self.translator.t("recipe.create-progress.creating-recipe-from-webpage-data"))

        html = await self.get_html(self.url)

        og_data = self.get_recipe_fields(html)

        if og_data is None:
            return None

        return RecipeDraft(**og_data), ScrapedExtras()
