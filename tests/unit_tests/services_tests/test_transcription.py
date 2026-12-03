from unittest.mock import Mock

import httpx
import pytest
import yt_dlp

import mealie.services.openai.transcription as transcription_module
from mealie.services.openai import tapline, transcription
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
    TAPLINE_API_KEY: str | None = None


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
    last_url: str | None = None

    def __init__(self, opts: dict):
        _FakeYoutubeDL.last_opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def extract_info(self, url: str, download: bool = True):
        _FakeYoutubeDL.last_url = url
        return {"title": "Fake Title", "description": "Fake Description", "thumbnail": None}


@pytest.fixture()
def fake_yt_dlp(monkeypatch):
    _FakeYoutubeDL.last_opts = None
    _FakeYoutubeDL.last_url = None
    monkeypatch.setattr("yt_dlp.YoutubeDL", _FakeYoutubeDL)
    return _FakeYoutubeDL


def test_download_video_omits_cookiefile_by_default(settings_stub, fake_yt_dlp, tmp_path):
    transcription_module.download_video("https://example.com/video", tmp_path)

    assert "cookiefile" not in fake_yt_dlp.last_opts


def test_download_video_passes_configured_cookiefile(settings_stub, fake_yt_dlp, tmp_path):
    settings_stub.YTDLP_COOKIEFILE = "/data/cookies.txt"

    transcription_module.download_video("https://example.com/video", tmp_path)

    assert fake_yt_dlp.last_opts["cookiefile"] == "/data/cookies.txt"


class _FakeTaplineClient:
    """Stands in for httpx.Client, capturing the Tapline request and returning a scripted response."""

    last_call: dict | None = None

    def __init__(self, response: httpx.Response, **client_kwargs):
        self._response = response
        self._client_kwargs = client_kwargs

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, path: str, params: dict):
        _FakeTaplineClient.last_call = {**self._client_kwargs, "path": path, "params": params}
        self._response.request = httpx.Request("GET", f"{tapline.TAPLINE_API_URL}{path}")
        return self._response


def _patch_tapline(monkeypatch, status_code: int, json_data: dict):
    _FakeTaplineClient.last_call = None
    response = httpx.Response(status_code, json=json_data)
    monkeypatch.setattr(tapline.httpx, "Client", lambda **kwargs: _FakeTaplineClient(response, **kwargs))


_TIKTOK_VIDEO = {
    "video": {
        "description": "MasterChef Potatoes",
        "media": {"cover": {"url_list": ["https://p16.tiktokcdn.com/cover.jpeg"]}},
    },
    "transcript": (
        "WEBVTT\n\n"
        "00:00:00.000 --> 00:00:02.560\nSlice the potatoes thin\n\n"
        "00:00:02.640 --> 00:00:04.160\nFry them twice"
    ),
}

_INSTAGRAM_POST = {
    "post": {
        "title": None,
        "caption": {"text": "Almond Biscotti recipe"},
        "media": [
            {
                "images": [{"url": "https://scontent.cdninstagram.com/thumb.jpg"}],
                "audio_url": "https://instagram.fbcdn.net/audio.mp4",
            }
        ],
    }
}


def test_download_video_skips_tapline_without_api_key(settings_stub, fake_yt_dlp, monkeypatch, tmp_path):
    _patch_tapline(monkeypatch, 200, _TIKTOK_VIDEO)

    transcription_module.download_video("https://www.tiktok.com/@chef/video/1", tmp_path)

    assert _FakeTaplineClient.last_call is None
    assert fake_yt_dlp.last_url == "https://www.tiktok.com/@chef/video/1"


def test_download_video_uses_tapline_tiktok_captions(settings_stub, fake_yt_dlp, monkeypatch, tmp_path):
    settings_stub.TAPLINE_API_KEY = "test-key"
    _patch_tapline(monkeypatch, 200, _TIKTOK_VIDEO)

    video_data = transcription_module.download_video("https://www.tiktok.com/@chef/video/1", tmp_path)

    call = _FakeTaplineClient.last_call
    assert call["path"] == "/v1/tiktok/video"
    assert call["params"] == {"url": "https://www.tiktok.com/@chef/video/1", "get_transcript": "true"}
    assert call["headers"] == {"X-API-Key": "test-key", "User-Agent": tapline.TAPLINE_USER_AGENT}
    assert video_data["transcription"] == "Slice the potatoes thin Fry them twice"
    assert video_data["description"] == "MasterChef Potatoes"
    assert video_data["thumbnail_url"] == "https://p16.tiktokcdn.com/cover.jpeg"
    assert fake_yt_dlp.last_url is None


def test_download_video_downloads_tapline_instagram_audio(settings_stub, fake_yt_dlp, monkeypatch, tmp_path):
    settings_stub.TAPLINE_API_KEY = "test-key"
    _patch_tapline(monkeypatch, 200, _INSTAGRAM_POST)

    video_data = transcription_module.download_video("https://www.instagram.com/reel/DgarjJyhyML/", tmp_path)

    assert _FakeTaplineClient.last_call["path"] == "/v1/instagram/post"
    assert fake_yt_dlp.last_url == "https://instagram.fbcdn.net/audio.mp4"
    assert video_data["title"] == ""
    assert video_data["description"] == "Almond Biscotti recipe"
    assert video_data["thumbnail_url"] == "https://scontent.cdninstagram.com/thumb.jpg"
    assert video_data["transcription"] == ""


def test_download_video_falls_back_to_yt_dlp_on_tapline_error(settings_stub, fake_yt_dlp, monkeypatch, tmp_path):
    settings_stub.TAPLINE_API_KEY = "test-key"
    _patch_tapline(monkeypatch, 402, {"code": "insufficient_credits"})

    video_data = transcription_module.download_video("https://www.instagram.com/reel/DgarjJyhyML/", tmp_path)

    assert fake_yt_dlp.last_url == "https://www.instagram.com/reel/DgarjJyhyML/"
    assert video_data["title"] == "Fake Title"


def test_download_video_skips_tapline_for_other_sites(settings_stub, fake_yt_dlp, monkeypatch, tmp_path):
    settings_stub.TAPLINE_API_KEY = "test-key"
    _patch_tapline(monkeypatch, 200, _TIKTOK_VIDEO)

    transcription_module.download_video("https://www.youtube.com/watch?v=dQw4w9WgXcQ", tmp_path)

    assert _FakeTaplineClient.last_call is None
    assert fake_yt_dlp.last_url == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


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
