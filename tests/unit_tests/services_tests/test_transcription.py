from unittest.mock import Mock

import pytest
import yt_dlp

import mealie.services.openai.transcription as transcription_module
from mealie.services.openai import transcription
from mealie.services.recipe.import_workflow.compilers.transcription import TranscriptionCompiler


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", True),
        ("https://www.facebook.com/reel/1433866715330175/", True),
        ("https://www.facebook.com/share/r/1DWziuVHRi/", False),
        ("https://example.com/recipe", False),
        ("", False),
    ],
)
def test_is_video_url(url: str, expected: bool):
    """
    yt-dlp's Facebook extractor matches /reel/ but not /share/r/ share links.
    Those are handled by following redirects in the import workflow.
    """

    assert transcription.is_video_url(url) is expected


def test_transcription_compiler_uses_resolved_url(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        transcription,
        "is_video_url",
        lambda url: url == "https://www.facebook.com/reel/1433866715330175/",
    )

    ctx = Mock()
    ctx.input.url = "https://www.facebook.com/share/r/1DWziuVHRi/"
    ctx.resolved_url = "https://www.facebook.com/reel/1433866715330175/"
    ctx.ai.provider_settings.audio_provider_enabled = True

    compiler = TranscriptionCompiler(ctx)
    assert compiler.can_compile() is True
    assert compiler._url() == ctx.resolved_url


class _SettingsStub:
    YTDLP_COOKIEFILE: str | None = None


@pytest.fixture()
def settings_stub(monkeypatch):
    s = _SettingsStub()

    def _fake_get_app_settings():
        return s

    monkeypatch.setattr(transcription_module, "get_app_settings", _fake_get_app_settings)
    return s


class _FakeYoutubeDL:
    """Records the ydl_opts it was constructed with instead of hitting the network."""

    last_opts: dict | None = None

    def __init__(self, opts: dict):
        _FakeYoutubeDL.last_opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def extract_info(self, url: str, download: bool = True):
        return {"title": "Fake Title", "description": "Fake Description", "thumbnail": None}


@pytest.fixture()
def fake_yt_dlp(monkeypatch):
    _FakeYoutubeDL.last_opts = None
    monkeypatch.setattr("yt_dlp.YoutubeDL", _FakeYoutubeDL)
    return _FakeYoutubeDL


def test_download_video_omits_cookiefile_by_default(settings_stub, fake_yt_dlp, tmp_path):
    transcription_module.download_video("https://example.com/video", tmp_path)

    assert "cookiefile" not in fake_yt_dlp.last_opts


def test_download_video_passes_configured_cookiefile(settings_stub, fake_yt_dlp, tmp_path):
    settings_stub.YTDLP_COOKIEFILE = "/data/cookies.txt"

    transcription_module.download_video("https://example.com/video", tmp_path)

    assert fake_yt_dlp.last_opts["cookiefile"] == "/data/cookies.txt"


_RealYoutubeDL = yt_dlp.YoutubeDL


def _format(format_id: str, vcodec: str, acodec: str, ext: str, tbr: int) -> dict:
    return {
        "format_id": format_id,
        "ext": ext,
        "vcodec": vcodec,
        "acodec": acodec,
        "tbr": tbr,
        "url": f"https://example.com/{format_id}",
        "protocol": "https",
    }


def _tiktok_formats() -> list[dict]:
    return [
        _format("audio", "none", "aac", "m4a", 128),
        _format("download", "h264", "aac", "mp4", 900),
        _format("bytevc1_540p_773910-0", "h265", "aac", "mp4", 773),
        _format("h264_720p_1335847-0", "h264", "aac", "mp4", 1335),
        _format("bytevc1_1080p_2229843-0", "h265", "aac", "mp4", 2229),
    ]


def _youtube_formats() -> list[dict]:
    return [
        _format("251", "none", "opus", "webm", 130),
        _format("18", "avc1", "mp4a", "mp4", 500),
    ]


def _audio_only_formats() -> list[dict]:
    return [
        _format("251", "none", "opus", "webm", 130),
        _format("140", "none", "mp4a", "m4a", 128),
    ]


def _select_format(selector: str, formats: list[dict]) -> dict:
    info = {
        "id": "test",
        "title": "test",
        "extractor": "test",
        "webpage_url": "https://example.com/video",
        "formats": [dict(f) for f in formats],
    }
    with _RealYoutubeDL({"format": selector, "quiet": True}) as ydl:
        return ydl.process_video_result(info, download=False)


@pytest.mark.parametrize(
    "formats",
    [_tiktok_formats(), _youtube_formats()],
    ids=["tiktok", "youtube"],
)
def test_download_video_selects_format_with_video_and_audio(settings_stub, fake_yt_dlp, tmp_path, formats):
    transcription_module.download_video("https://example.com/video", tmp_path)

    selected = _select_format(fake_yt_dlp.last_opts["format"], formats)

    assert selected["vcodec"] != "none"
    assert selected["acodec"] != "none"


def test_download_video_falls_back_to_audio_only_format(settings_stub, fake_yt_dlp, tmp_path):
    transcription_module.download_video("https://example.com/video", tmp_path)

    selected = _select_format(fake_yt_dlp.last_opts["format"], _audio_only_formats())

    assert selected["vcodec"] == "none"
    assert selected["acodec"] != "none"


def _carousel_entry(entry_id: str, formats: list[dict]) -> dict:
    return {
        "id": entry_id,
        "title": "Post by test",
        "formats": formats,
        "thumbnails": [
            {"url": f"https://example.com/{entry_id}-small.jpg", "width": 150, "height": 150},
            {"url": f"https://example.com/{entry_id}.jpg", "width": 1080, "height": 1080},
        ],
    }


def _process_carousel(entries: list[dict]) -> dict:
    """Runs a carousel post through the real yt-dlp, in the shape that its Instagram extractor returns."""

    info = {
        "_type": "playlist",
        "id": "test",
        "title": "Post by test",
        "extractor": "Instagram",
        "extractor_key": "Instagram",
        "webpage_url": "https://www.instagram.com/p/test/",
        "entries": entries,
    }
    with _RealYoutubeDL({"quiet": True, "ignoreerrors": True}) as ydl:
        return ydl.process_ie_result(info, download=False)


@pytest.mark.parametrize(
    ("entries", "expected"),
    [
        pytest.param(
            [_carousel_entry("video1", _youtube_formats()), _carousel_entry("video2", _youtube_formats())],
            "https://example.com/video1.jpg",
            id="videos-only",
        ),
        pytest.param(
            [_carousel_entry("photo", []), _carousel_entry("video", _youtube_formats())],
            "https://example.com/video.jpg",
            id="photo-before-video",
        ),
        pytest.param([_carousel_entry("photo", [])], None, id="photos-only"),
    ],
)
def test_download_video_uses_thumbnail_of_carousel_item(
    settings_stub, fake_yt_dlp, tmp_path, monkeypatch, entries, expected
):
    info = _process_carousel(entries)
    assert not info.get("thumbnail")
    monkeypatch.setattr(fake_yt_dlp, "extract_info", lambda *args, **kwargs: info)

    video_data = transcription_module.download_video("https://www.instagram.com/p/test/", tmp_path)

    assert video_data["thumbnail_url"] == expected


def test_download_video_prefers_thumbnail_of_post(settings_stub, fake_yt_dlp, tmp_path, monkeypatch):
    info = {
        "thumbnail": "https://example.com/post.jpg",
        "entries": [{"thumbnail": "https://example.com/item.jpg"}],
    }
    monkeypatch.setattr(fake_yt_dlp, "extract_info", lambda *args, **kwargs: info)

    video_data = transcription_module.download_video("https://example.com/video", tmp_path)

    assert video_data["thumbnail_url"] == "https://example.com/post.jpg"
