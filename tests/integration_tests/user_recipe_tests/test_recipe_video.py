import json
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from mealie.core.exceptions import VideoDownloadError
from mealie.pkgs import safehttp
from mealie.schema.recipe.recipe import RecipeOut
from mealie.services.openai import transcription
from mealie.services.recipe.recipe_data_service import RecipeDataService
from tests import data
from tests.utils import api_routes
from tests.utils.fixture_schemas import TestUser

MP4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomavc1" + b"\x00" * 100
MOV = b"\x00\x00\x00\x14ftypqt  \x00\x00\x02\x00qt  " + b"\x00" * 100
WEBM = b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01\x42\x82\x84webm" + b"\x00" * 100
MKV = b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01\x42\x82\x88matroska" + b"\x00" * 100
HEIC = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + b"\x00" * 100


def upload(api_client: TestClient, user: TestUser, slug: str, content: bytes = MP4):
    return api_client.put(api_routes.recipes_slug_video(slug), files={"video": content}, headers=user.token)


def get_recipe(api_client: TestClient, user: TestUser, slug: str) -> dict:
    return api_client.get(api_routes.recipes_slug(slug), headers=user.token).json()


@pytest.mark.parametrize(
    ("content", "media_type"), [(MP4, "video/mp4"), (MOV, "video/quicktime"), (WEBM, "video/webm")]
)
def test_recipe_video_upload(
    api_client: TestClient, unique_user: TestUser, recipe_ingredient_only: RecipeOut, content: bytes, media_type: str
):
    recipe = recipe_ingredient_only
    assert get_recipe(api_client, unique_user, recipe.slug)["video"] is None

    response = upload(api_client, unique_user, recipe.slug, content)
    assert response.status_code == 200
    assert get_recipe(api_client, unique_user, recipe.slug)["video"] == response.json()["video"]

    response = api_client.get(api_routes.media_recipes_recipe_id_video(recipe.id))
    assert response.status_code == 200
    assert response.content == content
    assert response.headers["content-type"] == media_type
    assert response.headers["x-content-type-options"] == "nosniff"


def test_recipe_video_supports_seeking(
    api_client: TestClient, unique_user: TestUser, recipe_ingredient_only: RecipeOut
):
    recipe = recipe_ingredient_only
    upload(api_client, unique_user, recipe.slug)

    response = api_client.get(
        api_routes.media_recipes_recipe_id_video(recipe.id),
        headers={"Range": "bytes=4-11", "Accept-Encoding": "identity"},
    )
    assert response.status_code == 206
    assert response.content == b"ftypisom"


def test_recipe_video_replaces_video_of_another_type(
    api_client: TestClient, unique_user: TestUser, recipe_ingredient_only: RecipeOut
):
    recipe = recipe_ingredient_only
    upload(api_client, unique_user, recipe.slug, MP4)
    upload(api_client, unique_user, recipe.slug, WEBM)

    assert [f.name for f in RecipeDataService(recipe.id).dir_video.iterdir()] == ["original.webm"]


@pytest.mark.parametrize("content", [b"", b"<script>alert(1)</script>", MKV, HEIC])
def test_recipe_video_rejects_unsupported_file(
    api_client: TestClient, unique_user: TestUser, recipe_ingredient_only: RecipeOut, content: bytes
):
    recipe = recipe_ingredient_only
    video = upload(api_client, unique_user, recipe.slug).json()["video"]

    response = upload(api_client, unique_user, recipe.slug, content)
    assert response.status_code == 400
    assert "Unsupported video file" in response.json()["detail"]["message"]

    # the previous video is untouched
    assert get_recipe(api_client, unique_user, recipe.slug)["video"] == video
    assert api_client.get(api_routes.media_recipes_recipe_id_video(recipe.id)).content == MP4


def test_recipe_video_delete(api_client: TestClient, unique_user: TestUser, recipe_ingredient_only: RecipeOut):
    recipe = recipe_ingredient_only
    upload(api_client, unique_user, recipe.slug)

    response = api_client.delete(api_routes.recipes_slug_video(recipe.slug), headers=unique_user.token)
    assert response.status_code == 200
    assert get_recipe(api_client, unique_user, recipe.slug)["video"] is None
    assert api_client.get(api_routes.media_recipes_recipe_id_video(recipe.id)).status_code == 404


def test_recipe_update_without_video_field_keeps_video(
    api_client: TestClient, unique_user: TestUser, recipe_ingredient_only: RecipeOut
):
    slug = recipe_ingredient_only.slug
    video = upload(api_client, unique_user, slug).json()["video"]

    recipe = get_recipe(api_client, unique_user, slug)
    del recipe["video"]
    response = api_client.put(api_routes.recipes_slug(slug), json=recipe, headers=unique_user.token)

    assert response.status_code == 200
    assert response.json()["video"] == video


def test_recipe_duplicate_copies_video(
    api_client: TestClient, unique_user: TestUser, recipe_ingredient_only: RecipeOut
):
    slug = recipe_ingredient_only.slug
    upload(api_client, unique_user, slug)

    response = api_client.post(api_routes.recipes_slug_duplicate(slug), json={}, headers=unique_user.token)
    assert response.status_code == 201

    duplicate = response.json()
    assert duplicate["video"]
    assert api_client.get(api_routes.media_recipes_recipe_id_video(duplicate["id"])).content == MP4


def test_recipe_zip_import_drops_video_key(
    api_client: TestClient, unique_user: TestUser, recipe_ingredient_only: RecipeOut
):
    upload(api_client, unique_user, recipe_ingredient_only.slug)
    recipe = get_recipe(api_client, unique_user, recipe_ingredient_only.slug)
    assert recipe["video"]

    archive = BytesIO()
    with ZipFile(archive, "w") as myzip:
        myzip.writestr("recipe.json", json.dumps(recipe))

    response = api_client.post(
        api_routes.recipes_create_zip, files={"archive": archive.getvalue()}, headers=unique_user.token
    )
    assert response.status_code == 201
    assert get_recipe(api_client, unique_user, response.json())["video"] is None


def test_other_group_cannot_change_video(
    api_client: TestClient,
    unique_user: TestUser,
    g2_user: TestUser,
    recipe_ingredient_only: RecipeOut,
    monkeypatch: pytest.MonkeyPatch,
):
    async def fail_download(*args, **kwargs):
        raise AssertionError("must not download")

    monkeypatch.setattr(RecipeDataService, "scrape_video", fail_download)
    slug = recipe_ingredient_only.slug
    route = api_routes.recipes_slug_video(slug)
    video = upload(api_client, unique_user, slug).json()["video"]

    assert upload(api_client, g2_user, slug, WEBM).status_code == 404
    assert api_client.delete(route, headers=g2_user.token).status_code == 404
    assert api_client.post(route, json={"url": "https://example.com"}, headers=g2_user.token).status_code == 404
    assert get_recipe(api_client, unique_user, slug)["video"] == video


def test_locked_recipe_video_is_forbidden_for_other_household(
    api_client: TestClient, unique_user: TestUser, h2_user: TestUser, recipe_ingredient_only: RecipeOut
):
    slug = recipe_ingredient_only.slug
    recipe = get_recipe(api_client, unique_user, slug)
    recipe["settings"]["locked"] = True
    assert api_client.put(api_routes.recipes_slug(slug), json=recipe, headers=unique_user.token).status_code == 200

    route = api_routes.recipes_slug_video(slug)
    assert upload(api_client, h2_user, slug).status_code == 403
    assert api_client.delete(route, headers=h2_user.token).status_code == 403
    assert api_client.post(route, json={"url": "https://example.com"}, headers=h2_user.token).status_code == 403
    assert not any(RecipeDataService(recipe_ingredient_only.id).dir_video.iterdir())


def mock_fetch(monkeypatch: pytest.MonkeyPatch, content: bytes | None):
    async def mock_resilient_fetch(url: str, **kwargs):
        if content is None:
            return None
        return safehttp.FetchResult(content=content, status_code=200, url=url, headers={}, encoding=None)

    monkeypatch.setattr(safehttp, "resilient_fetch", mock_resilient_fetch)


def test_recipe_video_from_file_url(
    api_client: TestClient, unique_user: TestUser, recipe_ingredient_only: RecipeOut, monkeypatch: pytest.MonkeyPatch
):
    mock_fetch(monkeypatch, MP4)
    recipe = recipe_ingredient_only

    response = api_client.post(
        api_routes.recipes_slug_video(recipe.slug),
        json={"url": "https://example.com/pancakes.mp4"},
        headers=unique_user.token,
    )
    assert response.status_code == 200
    assert get_recipe(api_client, unique_user, recipe.slug)["video"] == response.json()["video"]
    assert api_client.get(api_routes.media_recipes_recipe_id_video(recipe.id)).content == MP4


@pytest.mark.parametrize("content", [None, data.images_test_image_1.read_bytes()])
def test_recipe_video_from_bad_url(
    api_client: TestClient,
    unique_user: TestUser,
    recipe_ingredient_only: RecipeOut,
    monkeypatch: pytest.MonkeyPatch,
    content: bytes | None,
):
    mock_fetch(monkeypatch, content)
    slug = recipe_ingredient_only.slug

    response = api_client.post(
        api_routes.recipes_slug_video(slug), json={"url": "https://example.com/a"}, headers=unique_user.token
    )
    assert response.status_code == 400
    assert get_recipe(api_client, unique_user, slug)["video"] is None


@pytest.mark.parametrize("fails", [False, True])
def test_recipe_video_from_video_site(
    api_client: TestClient,
    unique_user: TestUser,
    recipe_ingredient_only: RecipeOut,
    monkeypatch: pytest.MonkeyPatch,
    fails: bool,
):
    def mock_download(url: str, temp_path: Path, max_bytes: int) -> Path:
        if fails:
            raise VideoDownloadError("unavailable")
        video = temp_path / "video.mp4"
        video.write_bytes(MP4)
        return video

    monkeypatch.setattr(transcription, "download_video_file", mock_download)
    slug = recipe_ingredient_only.slug

    response = api_client.post(
        api_routes.recipes_slug_video(slug),
        json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
        headers=unique_user.token,
    )
    assert response.status_code == (400 if fails else 200)
    assert bool(get_recipe(api_client, unique_user, slug)["video"]) is not fails
