from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx

from mealie.core.root_logger import get_logger

TAPLINE_API_URL = "https://api.tapline.sh"
TAPLINE_USER_AGENT = "mealie-video-import"
TAPLINE_TIMEOUT = 60

logger = get_logger()


@dataclass
class TaplineVideo:
    title: str
    description: str
    thumbnail_url: str | None
    transcript_vtt: str | None
    audio_url: str | None


def is_on_domain(url: str, domain: str) -> bool:
    host = urlparse(url).hostname or ""
    return host == domain or host.endswith(f".{domain}")


def parse_instagram_post(data: dict[str, Any]) -> TaplineVideo:
    post = data["post"]
    media = post["media"][0] if post.get("media") else {}
    images = media.get("images") or []

    return TaplineVideo(
        title=post.get("title") or "",
        description=(post.get("caption") or {}).get("text") or "",
        thumbnail_url=images[0]["url"] if images else None,
        transcript_vtt=None,
        audio_url=media.get("audio_url"),
    )


def parse_tiktok_video(data: dict[str, Any]) -> TaplineVideo:
    video = data["video"]
    cover_urls = video["media"]["cover"]["url_list"]

    return TaplineVideo(
        title="",
        description=video.get("description") or "",
        thumbnail_url=cover_urls[0] if cover_urls else None,
        transcript_vtt=data.get("transcript"),
        audio_url=None,
    )


def fetch_video(url: str, api_key: str) -> TaplineVideo | None:
    """
    Fetches an Instagram or TikTok post through the Tapline API.
    Returns None for other URLs and on any failure, so the caller can fall back to yt-dlp.
    """

    if is_on_domain(url, "instagram.com"):
        path, params, parse = "/v1/instagram/post", {"url": url, "include_play_count": "false"}, parse_instagram_post
    elif is_on_domain(url, "tiktok.com"):
        path, params, parse = "/v1/tiktok/video", {"url": url, "get_transcript": "true"}, parse_tiktok_video
    else:
        return None

    try:
        with httpx.Client(
            base_url=TAPLINE_API_URL,
            headers={"X-API-Key": api_key, "User-Agent": TAPLINE_USER_AGENT},
            timeout=TAPLINE_TIMEOUT,
        ) as client:
            response = client.get(path, params=params)
            response.raise_for_status()
            return parse(response.json())
    except Exception:
        logger.exception(f"Tapline request failed for {url}, falling back to yt-dlp")
        return None
