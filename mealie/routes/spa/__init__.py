import json
import pathlib
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from fastapi import Depends, FastAPI, Response
from fastapi.encoders import jsonable_encoder
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm.session import Session
from starlette.exceptions import HTTPException
from starlette.responses import RedirectResponse
from text_unidecode import os

from mealie.core.config import get_app_settings
from mealie.core.dependencies.dependencies import try_get_current_user
from mealie.db.db_setup import generate_session
from mealie.repos.public_visibility import is_recipe_publicly_visible
from mealie.repos.repository_factory import AllRepositories
from mealie.routes.spa.manifest import serve_manifest
from mealie.schema.recipe.recipe import RecipeOut
from mealie.schema.user.user import PrivateUser
from mealie.services.recipe.step_text import render_step_text


@dataclass
class MetaTag:
    hid: str
    property_name: str
    content: str  # raw text; BeautifulSoup escapes attribute values when it serializes


class SPAStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope):
        try:
            response = await super().get_response(path, scope)
        except HTTPException as ex:
            if ex.status_code == 404:
                response = await super().get_response("index.html", scope)
            else:
                raise ex

        # StaticFiles(html=True) redirects directory URLs without a trailing slash (e.g. /login -> /login/)
        # to an absolute URL built from the request's Host header. That breaks behind reverse proxies that
        # rewrite Host, and lets a spoofed Host pick the redirect target. Redirect to a relative path instead,
        # collapsing leading slashes so it can't become a protocol-relative URL (//host/...).
        if isinstance(response, RedirectResponse):
            location = urlsplit(response.headers["location"])
            response.headers["location"] = urlunsplit(("", "", "/" + location.path.lstrip("/"), location.query, ""))

        # StaticFiles(html=True) serves 404.html (which IS the SPA shell) with
        # status_code=404 for any unknown path, without raising HTTPException.
        # Rewrite to 200 so reverse proxies that intercept 4xx don't replace the
        # body with a generic error page.
        if response.status_code == 404 and response.media_type == "text/html":
            response.status_code = 200

        # Hashed assets (_nuxt/*) are safe to cache forever since new builds produce new filenames.
        # HTML must revalidate so browsers always fetch the correct bundle references after a
        # container rebuild (prevents blank white page from stale index.html in HA iframes, etc).
        if path.startswith("_nuxt/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif path == "." or response.media_type == "text/html":
            response.headers["Cache-Control"] = "no-cache"

        return response


__app_settings = get_app_settings()
__contents = ""


_SCRIPT_JSON_ESCAPES = {ord("<"): "\\u003c", ord(">"): "\\u003e", ord("&"): "\\u0026"}


def script_safe_json(data: Any) -> str:
    """
    Serializes `data` as JSON that is safe to place inside a <script> element.

    Escaping `<`, `>` and `&` as JSON unicode escapes means no value can close the element with
    `</script>` or open a comment, and JSON parsers still read back the original text.
    """
    return json.dumps(jsonable_encoder(data)).translate(_SCRIPT_JSON_ESCAPES)


def inject_meta(contents: str, tags: list[MetaTag]) -> str:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(contents, "lxml")
    scraped_meta_tags = soup.find_all("meta")

    tags_by_hid = {tag.hid: tag for tag in tags}
    tags_by_property = {tag.property_name: tag for tag in tags}

    for scraped_meta_tag in scraped_meta_tags:
        # Try to match by data-hid first
        scraped_hid = scraped_meta_tag.get("data-hid")
        matched_tag = tags_by_hid.pop(scraped_hid, None) if scraped_hid else None

        # If no match by data-hid, try matching by property name
        if not matched_tag:
            scraped_property = scraped_meta_tag.get("property")
            matched_tag = tags_by_property.get(scraped_property) if scraped_property else None
            if matched_tag:
                tags_by_hid.pop(matched_tag.hid, None)
                tags_by_property.pop(scraped_property, None)

        if not matched_tag:
            continue

        scraped_meta_tag["property"] = matched_tag.property_name
        scraped_meta_tag["content"] = matched_tag.content
        # Add data-hid if it doesn't exist
        if "data-hid" not in scraped_meta_tag.attrs:
            scraped_meta_tag["data-hid"] = matched_tag.hid

    # add any tags we didn't find
    if soup.html and soup.html.head:
        for tag in tags_by_hid.values():
            html_tag = soup.new_tag(
                "meta",
                **{"data-n-head": "1", "data-hid": tag.hid, "property": tag.property_name, "content": tag.content},
            )
            soup.html.head.append(html_tag)

    return str(soup)


def iso_duration(seconds: int | None) -> str | None:
    """schema.org requires ISO 8601 durations, e.g. 5400 -> "PT1H30M" """
    if not seconds:
        return None

    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return "PT" + "".join(f"{n}{unit}" for n, unit in ((hours, "H"), (minutes, "M"), (seconds, "S")) if n)


def inject_recipe_json(contents: str, schema: dict) -> str:
    schema_as_html_tag = f"""<script type="application/ld+json">{script_safe_json(schema)}</script>"""
    return contents.replace("</head>", schema_as_html_tag + "\n</head>", 1)


def content_with_meta(group_slug: str, recipe: RecipeOut) -> str:
    # Inject meta tags
    recipe_url = f"{__app_settings.BASE_URL}/g/{group_slug}/r/{recipe.slug}"
    if recipe.image:
        image_url = (
            f"{__app_settings.BASE_URL}/api/media/recipes/{recipe.id}/images/original.webp?version={recipe.image}"
        )
    else:
        image_url = "https://raw.githubusercontent.com/mealie-recipes/mealie/9571816ac4eed5beacfc0abf6c03eff1427fd0eb/frontend/static/icons/android-chrome-512x512.png"

    ingredients: list[str] = []
    for ing in recipe.recipe_ingredient:
        components: list[str] = []
        if ing.quantity:
            # Keep decimals machine-readable, even for units displayed as fractions.
            quantity = int(ing.quantity) if ing.quantity.is_integer() else ing.quantity
            components.append(str(quantity))
        if ing.unit:
            components.append(ing._format_unit_for_display())
        if ing.food:
            components.append(ing.food.name)
        s = " ".join(components)
        if ing.note:
            s = f"{s}, {ing.note}" if s else ing.note

        ingredients.append(s)

    nutrition: dict[str, str | None] = recipe.nutrition.model_dump(by_alias=True) if recipe.nutrition else {}

    as_schema_org: dict[str, Any] = {
        "@context": "https://schema.org",
        "@type": "Recipe",
        "name": recipe.name,
        "description": recipe.description,
        "image": [image_url],
        "datePublished": recipe.created_at,
        "prepTime": iso_duration(recipe.prep_time_seconds),
        "cookTime": iso_duration(recipe.perform_time_seconds),
        "totalTime": iso_duration(recipe.total_time_seconds),
        "recipeYield": recipe.recipe_yield_display,
        "recipeIngredient": ingredients,
        "recipeInstructions": [
            render_step_text(step, recipe.recipe_ingredient) for step in recipe.recipe_instructions or []
        ],
        "recipeCategory": [c.name for c in recipe.recipe_category] if recipe.recipe_category else [],
        "keywords": [t.name for t in recipe.tags] if recipe.tags else [],
        "nutrition": nutrition,
    }

    meta_tags = [
        MetaTag(hid="og:title", property_name="og:title", content=recipe.name or ""),
        MetaTag(hid="og:description", property_name="og:description", content=recipe.description or ""),
        MetaTag(hid="og:image", property_name="og:image", content=image_url),
        MetaTag(hid="og:url", property_name="og:url", content=recipe_url),
        MetaTag(hid="twitter:card", property_name="twitter:card", content="summary_large_image"),
        MetaTag(hid="twitter:title", property_name="twitter:title", content=recipe.name or ""),
        MetaTag(hid="twitter:description", property_name="twitter:description", content=recipe.description or ""),
        MetaTag(hid="twitter:image", property_name="twitter:image", content=image_url),
        MetaTag(hid="twitter:url", property_name="twitter:url", content=recipe_url),
    ]

    global __contents
    contents = __contents  # make a local copy so we don't modify the global contents
    contents = inject_recipe_json(contents, as_schema_org)
    contents = inject_meta(contents, meta_tags)

    return contents


def response_404():
    return Response(__contents, media_type="text/html", status_code=404)


def serve_recipe_with_meta_public(
    group_slug: str,
    recipe_slug: str,
    session: Session = Depends(generate_session),
):
    try:
        public_repos = AllRepositories(session)
        group = public_repos.groups.get_by_slug_or_id(group_slug)

        if not (group and group.preferences) or group.preferences.private_group:
            return response_404()

        group_repos = AllRepositories(session, group_id=group.id, household_id=None)
        recipe = group_repos.recipes.get_one(recipe_slug)

        household = group_repos.households.get_one(recipe.household_id) if recipe else None
        if not is_recipe_publicly_visible(recipe, household):
            return response_404()

        # Inject meta tags
        return Response(content_with_meta(group_slug, recipe), media_type="text/html")
    except Exception:
        return response_404()


async def serve_recipe_with_meta(
    group_slug: str,
    recipe_slug: str,
    user: PrivateUser | None = Depends(try_get_current_user),
    session: Session = Depends(generate_session),
):
    if not user or user.group_slug != group_slug:
        return serve_recipe_with_meta_public(group_slug, recipe_slug, session)

    try:
        group_repos = AllRepositories(session, group_id=user.group_id, household_id=None)

        recipe = group_repos.recipes.get_one(recipe_slug, "slug")
        if recipe is None:
            return response_404()

        # Serve contents as HTML
        return Response(content_with_meta(group_slug, recipe), media_type="text/html")
    except Exception:
        return response_404()


async def serve_shared_recipe_with_meta(group_slug: str, token_id: str, session: Session = Depends(generate_session)):
    try:
        public_repos = AllRepositories(session, group_id=None)
        token_summary = public_repos.recipe_share_tokens.get_one(token_id)
        if token_summary is None or token_summary.is_expired:
            raise Exception("Token Not Found")

        return Response(content_with_meta(group_slug, token_summary.recipe), media_type="text/html")

    except Exception:
        return response_404()


def mount_spa(app: FastAPI):
    if not os.path.exists(__app_settings.STATIC_FILES):
        return

    global __contents
    __contents = pathlib.Path(__app_settings.STATIC_FILES).joinpath("index.html").read_text()

    app.get("/g/{group_slug}/r/{recipe_slug}", include_in_schema=False)(serve_recipe_with_meta)
    app.get("/g/{group_slug}/shared/r/{token_id}", include_in_schema=False)(serve_shared_recipe_with_meta)
    app.get("/manifest.webmanifest", include_in_schema=False)(serve_manifest)
    app.mount("/", SPAStaticFiles(directory=__app_settings.STATIC_FILES, html=True), name="spa")
