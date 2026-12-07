"""One-time upload URLs that let MCP clients send recipe images outside of the MCP conversation."""

import json
import secrets
import threading
import time
from io import BytesIO
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from PIL import Image, UnidentifiedImageError
from starlette.concurrency import run_in_threadpool

from mealie.core import exceptions
from mealie.core.config import get_app_settings
from mealie.db.db_setup import session_context
from mealie.db.models.server.mcp import McpGrant
from mealie.lang.providers import get_locale_provider
from mealie.mcp.oauth import _active_user, mcp_enabled
from mealie.pkgs import img
from mealie.repos.all_repositories import get_repositories
from mealie.schema.user import PrivateUser
from mealie.services.recipe.recipe_service import RecipeService

UPLOAD_PATH = "/api/mcp/recipe-images"
UPLOAD_TTL_SECONDS = 10 * 60
MAX_IMAGE_BYTES = 20 * 1024 * 1024
# Pillow format names that differ from the file extension Mealie expects
IMAGE_FORMAT_EXTENSIONS = {"jpeg": "jpg", "mpo": "jpg", "heif": "heic", "tiff": "tif"}

router = APIRouter(include_in_schema=False)

_used_nonces: dict[str, float] = {}
_used_nonces_lock = threading.Lock()


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_app_settings().SECRET, salt="mealie-mcp-recipe-image")


def create_upload_token(recipe_id: UUID, user_id: UUID, household_id: str, grant_id: int) -> str:
    payload = {
        "r": str(recipe_id),
        "u": str(user_id),
        "h": household_id,
        "g": grant_id,
        "n": secrets.token_urlsafe(16),
    }
    return str(_serializer().dumps(payload))


def image_extension(content: bytes) -> str:
    try:
        with Image.open(BytesIO(content)) as image:
            image_format = (image.format or "").lower()
    except UnidentifiedImageError as e:
        raise ValueError("The data is not a supported image") from e
    extension = IMAGE_FORMAT_EXTENSIONS.get(image_format, image_format)
    if f".{extension}" not in img.IMAGE_EXTENSIONS:
        raise ValueError(f"Unsupported image type '{image_format}'")
    return extension


def _claim_nonce(nonce: str) -> bool:
    now = time.monotonic()
    with _used_nonces_lock:
        for key in [key for key, expires in _used_nonces.items() if expires <= now]:
            del _used_nonces[key]
        if nonce in _used_nonces:
            return False
        _used_nonces[nonce] = now + UPLOAD_TTL_SECONDS
        return True


def _store_image(payload: dict[str, Any], content: bytes, extension: str) -> dict:
    with session_context() as session:
        grant = session.get(McpGrant, payload["g"])
        if (
            not mcp_enabled(session)
            or not grant
            or grant.revoked_at
            or "recipes:write" not in json.loads(grant.scopes_json)
            or str(grant.user_id) != payload["u"]
            or str(grant.household_id) != payload["h"]
        ):
            raise HTTPException(status_code=403, detail="This upload URL is no longer valid")
        user_model = _active_user(session, grant)
        if not user_model:
            raise HTTPException(status_code=403, detail="This upload URL is no longer valid")

        user = PrivateUser.model_validate(user_model)
        repos = get_repositories(session, group_id=user.group_id, household_id=user.household_id)
        household = repos.households.get_one(user.household_id)
        recipe = repos.recipes.get_one(UUID(payload["r"]), "id")
        if household is None or recipe is None:
            raise HTTPException(status_code=404, detail="Recipe not found in this household")

        service = RecipeService(repos, user, household, get_locale_provider("en-US"))
        try:
            image = service.update_recipe_image(recipe.slug, content, extension)
        except exceptions.PermissionDenied as e:
            raise HTTPException(status_code=403, detail="You do not have permission to edit this recipe") from e
        except UnidentifiedImageError as e:
            raise HTTPException(status_code=400, detail="The data is not a supported image") from e
        return {"slug": recipe.slug, "image": image}


@router.put(UPLOAD_PATH + "/{upload_token}")
async def upload_recipe_image(upload_token: str, request: Request) -> dict:
    try:
        payload = _serializer().loads(upload_token, max_age=UPLOAD_TTL_SECONDS)
    except SignatureExpired as e:
        raise HTTPException(status_code=410, detail="This upload URL has expired") from e
    except BadSignature as e:
        raise HTTPException(status_code=404, detail="Upload URL not found") from e

    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail=f"The image must be at most {MAX_IMAGE_BYTES // 2**20} MB")
    content = bytes(body)
    if not content:
        raise HTTPException(status_code=400, detail="The request body is empty")
    try:
        extension = image_extension(content)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    if not _claim_nonce(payload["n"]):
        raise HTTPException(status_code=409, detail="This upload URL was already used")
    return await run_in_threadpool(_store_image, payload, content, extension)
