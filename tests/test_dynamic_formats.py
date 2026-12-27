"""Unit tests for dynamic format discovery, selector generation, and errors."""

from __future__ import annotations

import json

import pytest
from PySide6.QtCore import QObject, Signal

import ytdl_studio.engine.metadata_extractor as metadata_module
from ytdl_studio.downloads.format_selector import (
    FormatPreferences,
    build_format_catalog,
    build_format_detail,
    exact_format_selector,
    format_choice_summary,
    format_selector_for_format_id,
    normalize_audio_quality,
    normalize_resolution,
    ytdlp_audio_quality,
)
from ytdl_studio.downloads.models import DownloadOptions
from ytdl_studio.engine import js_runtime
from ytdl_studio.engine.argument_builder import (
    BuildContext,
    build_command,
    build_managed_download_args,
    build_metadata_args,
)
from ytdl_studio.engine.error_classifier import classify_error
from ytdl_studio.engine.metadata_extractor import (
    FormatInfo,
    MediaMetadata,
    MetadataExtractor,
)

URL = "https://example.org/watch?v=demo"


def _formats() -> list[dict[str, object]]:
    return [
        {
            "format_id": "137",
            "ext": "mp4",
            "width": 1920,
            "height": 1080,
            "fps": 60,
            "vcodec": "avc1.64002a",
            "acodec": "none",
            "vbr": 5000,
            "filesize": 100 * 1024 * 1024,
            "dynamic_range": "HDR10",
        },
        {
            "format_id": "247",
            "ext": "webm",
            "width": 1280,
            "height": 720,
            "fps": 30,
            "vcodec": "vp9",
            "acodec": "none",
            "vbr": 2500,
            "filesize": 40 * 1024 * 1024,
        },
        {
            "format_id": "22",
            "ext": "mp4",
            "width": 1280,
            "height": 720,
            "fps": 30,
            "vcodec": "avc1.64001f",
            "acodec": "mp4a.40.2",
            "tbr": 1500,
            "filesize": 25 * 1024 * 1024,
        },
        {
            "format_id": "140",
            "ext": "m4a",
            "vcodec": "none",
            "acodec": "mp4a.40.2",
            "abr": 128,
            "filesize": 2 * 1024 * 1024,
        },
        {
            "format_id": "251",
            "ext": "webm",
            "vcodec": "none",
            "acodec": "opus",
            "abr": 160,
            "filesize": 3 * 1024 * 1024,
        },
    ]


def test_catalog_groups_only_discovered_resolutions():
    catalog = build_format_catalog(_formats())
    assert catalog.available_heights == (1080, 720)
    assert [choice.key for choice in catalog.video_choices] == [
        "height:1080",
        "height:720",
    ]
    assert all(choice.height not in {2160, 1440, 480, 360} for choice in catalog.video_choices)
    assert catalog.choice_for_key("best").selector == "bv*+ba/b"
    assert catalog.audio_choice is not None
    assert catalog.audio_choice.selector == "ba/b"
    assert catalog.choice_for_key("height:1080").selector.startswith(
        "bv*[height<=1080]+ba/b[height<=1080]"
    )
    assert "height<=720" in catalog.choice_for_key("height:720").selector
    assert {choice.format_id for choice in catalog.other_choices} == {
        "137",
        "247",
        "22",
        "140",
        "251",
    }


def test_catalog_metadata_and_duplicate_resolution_collapse():
    catalog = build_format_catalog(_formats())
    best = catalog.choice_for_key("best")
    assert "1080p" in best.detail
    assert "60 FPS" in best.detail
    assert "H.264" in best.detail
    assert "100.0 MB" in best.detail
    assert "HDR10" in best.detail

    choices_720 = [c for c in catalog.choices if c.key == "height:720"]
    assert len(choices_720) == 1
    assert "VP9" in choices_720[0].detail
    assert "30 FPS" in choices_720[0].detail
    # Both concrete 720p formats remain selectable under Other.
    assert catalog.choice_for_key("format:247") is not None
    assert catalog.choice_for_key("format:22") is not None

    audio = catalog.audio_choice
    assert "Opus" in audio.detail
    assert "160 kbps" in audio.detail
    assert "3.0 MB" in audio.detail
    assert format_choice_summary(audio).startswith("Audio only")


def test_duplicate_heights_differing_by_codec_and_fps_show_strongest_variant():
    formats = [
        {"format_id": "a", "height": 1080, "fps": 30, "vcodec": "avc1", "acodec": "none"},
        {"format_id": "b", "height": 1080, "fps": 60, "vcodec": "vp9", "acodec": "none"},
    ]
    catalog = build_format_catalog(formats)
    assert catalog.available_heights == (1080,)
    choice = catalog.video_choices[0]
    assert choice.fps == 60
    assert choice.vcodec == "vp9"
    assert choice.format_id == ""  # a resolution group, not one concrete format
    assert "60 FPS" in choice.detail and "VP9" in choice.detail
    assert {c.format_id for c in catalog.other_choices} == {"a", "b"}


def test_combined_only_source():
    formats = [
        {
            "format_id": "18",
            "ext": "mp4",
            "height": 360,
            "fps": 30,
            "vcodec": "avc1",
            "acodec": "mp4a",
            "filesize": 8 * 1024 * 1024,
        }
    ]
    catalog = build_format_catalog(formats)
    assert catalog.available_heights == (360,)
    assert catalog.choice_for_key("best").selector == "bv*+ba/b"
    assert catalog.audio_choice is not None
    assert catalog.audio_choice.selector == "ba/b"
    assert catalog.choice_for_key("height:360") is not None
    assert "H.264" in catalog.choice_for_key("best").detail

    no_ffmpeg = build_format_catalog(formats, ffmpeg_available=False)
    assert no_ffmpeg.choice_for_key("best").selector == "b/bv*"
    assert "+" not in no_ffmpeg.choice_for_key("height:360").selector
    assert no_ffmpeg.choice_for_key("height:360").selector == (
        "b[height<=360]/bv*[height<=360]"
    )


def test_video_only_source_has_no_audio_option():
    formats = [
        {
            "format_id": "137",
            "height": 1080,
            "fps": 60,
            "vcodec": "avc1",
            "acodec": "none",
            "filesize": 90 * 1024 * 1024,
        }
    ]
    catalog = build_format_catalog(formats)
    assert catalog.available_heights == (1080,)
    assert catalog.audio_choice is None
    best = catalog.choice_for_key("best")
    assert best.selector == "bv*/b"
    assert "No audio stream detected" in best.detail
    assert catalog.choice_for_key("height:1080").selector.startswith(
        "bv*[height<=1080]+ba/b[height<=1080]"
    )
    assert catalog.resolve("audio") == (best, True)


def test_audio_only_source():
    formats = [
        {
            "format_id": "140",
            "ext": "m4a",
            "vcodec": "none",
            "acodec": "mp4a.40.2",
            "abr": 128,
            "filesize": 2 * 1024 * 1024,
        }
    ]
    catalog = build_format_catalog(formats)
    assert catalog.available_heights == ()
    assert catalog.video_choices == ()
    assert catalog.choice_for_key("best").selector == "ba/b"
    assert catalog.audio_choice is not None
    assert "AAC" in catalog.choice_for_key("best").detail
    assert catalog.resolve("height:1080")[1] is True
    assert catalog.resolve("audio") == (catalog.audio_choice, False)


def test_missing_metadata_is_tolerated():
    formats = [
        {"format_id": "plain", "ext": "mp4"},
        {
            "format_id": "resonly",
            "resolution": "640x360",
            "fps": "NA",
            "filesize": "NA",
            "vcodec": None,
            "acodec": None,
        },
        {"format_id": "approx", "height": 480, "vcodec": "vp9", "filesize_approx": 1234567},
    ]
    catalog = build_format_catalog(formats)
    assert catalog.available_heights == (480, 360)
    approx = catalog.choice_for_key("height:480")
    assert approx.filesize == 1234567
    assert "1.2 MB" in approx.detail
    plain = catalog.choice_for_key("format:plain")
    assert plain is not None and "MP4" in plain.detail
    resonly = catalog.choice_for_key("format:resonly")
    assert resonly is not None and resonly.selector == "resonly/b"


def test_resolve_exact_and_fallback_semantics():
    catalog = build_format_catalog(_formats())
    found, fell_back = catalog.resolve("height:720")
    assert found is not None and found.key == "height:720" and not fell_back
    fallback, fell_back = catalog.resolve("height:2160")
    assert fallback is not None and fallback.key == "best" and fell_back
    best, fell_back = catalog.resolve("best")
    assert best is not None and best.key == "best" and not fell_back
    best_again, fell_back = catalog.resolve("does-not-exist")
    assert best_again is not None and best_again.key == "best" and fell_back
    best_none, fell_back = catalog.resolve(None)
    assert best_none is not None and best_none.key == "best" and not fell_back
    assert build_format_catalog([]).is_empty


def test_exact_format_selector_and_compat_wrapper():
    combined = {"format_id": "22", "vcodec": "avc1", "acodec": "mp4a", "height": 720}
    video_only = {"format_id": "137", "vcodec": "avc1", "acodec": "none", "height": 1080}
    audio_only = {"format_id": "140", "vcodec": "none", "acodec": "mp4a"}
    unknown = {"format_id": "x"}
    assert exact_format_selector(combined) == "22/bv*+ba/b"
    assert exact_format_selector(combined, ffmpeg_available=False) == "22/b"
    assert exact_format_selector(video_only) == "137+ba/137/bv*+ba/b"
    assert exact_format_selector(video_only, ffmpeg_available=False) == "137/b"
    assert exact_format_selector(audio_only) == "140/ba/b"
    assert exact_format_selector(unknown) == "x/b"
    assert exact_format_selector({}) == "bv*+ba/b"
    assert exact_format_selector({}, ffmpeg_available=False) == "b/bv*"
    assert format_selector_for_format_id(combined) == exact_format_selector(combined)
    assert format_selector_for_format_id(format_info_from(combined)) == exact_format_selector(combined)


def format_info_from(data: dict[str, object]) -> FormatInfo:
    return MediaMetadata.from_ytdlp({"formats": [data]}, URL).formats[0]


def test_legacy_preferences_emit_modern_smart_expressions():
    assert FormatPreferences().build_selector() == "bv*+ba/b"
    audio = FormatPreferences(mode="audio_only").build_selector()
    assert audio == "ba/b"
    assert "bestaudio" not in audio
    limited = FormatPreferences(mode="resolution", resolution=1080).build_selector()
    assert "bv*[height<=1080]+ba" in limited
    assert "bestvideo" not in limited and "bestaudio" not in limited
    no_ffmpeg = FormatPreferences(
        mode="best", resolution=720, video_codec="h264"
    ).build_selector(ffmpeg_available=False)
    assert "+" not in no_ffmpeg
    assert "b[height<=720]" in no_ffmpeg
    filtered = FormatPreferences(
        mode="audio_only", audio_codec="opus", audio_quality="192"
    ).build_selector()
    assert filtered.startswith("ba[acodec^=opus][abr<=192]")
    assert "/ba/b" in filtered or filtered.endswith("/ba/b")
    video_only = FormatPreferences(mode="video_only", resolution=720).build_selector()
    assert video_only.startswith("bv[height<=720]")
    assert "bestvideo" not in video_only
    custom = FormatPreferences(mode="custom", custom_selector="").build_selector()
    assert custom == "bv*+ba/b"


def test_audio_quality_and_resolution_normalization():
    assert normalize_resolution("1080p (Full HD)") == 1080
    assert normalize_resolution("Best available") is None
    assert normalize_audio_quality("320 kbps") == "320"
    assert normalize_audio_quality("0") == ""
    assert ytdlp_audio_quality("0") == "0"
    assert ytdlp_audio_quality("7") == "7"
    assert ytdlp_audio_quality("320") == "320K"
    assert build_format_detail(ext="mp4") == "MP4"


def test_media_metadata_parses_format_capabilities_and_fallbacks():
    meta = MediaMetadata.from_ytdlp(
        {
            "title": "Example",
            "formats": [
                {
                    "format_id": "137",
                    "vcodec": "avc1",
                    "acodec": "none",
                    "height": 1080,
                    "fps": "60",
                    "filesize_approx": 5000,
                    "dynamic_range": "HDR10",
                },
                {"format_id": "140", "vcodec": "none", "acodec": "mp4a", "abr": "128"},
                {"format_id": "18", "vcodec": "avc1", "acodec": "mp4a", "height": 360},
                {"format_id": "unknown", "vcodec": "unknown", "acodec": "unknown"},
            ],
        },
        URL,
    )
    video, audio, combined, unknown = meta.formats
    assert video.is_video_only and video.has_video and not video.has_audio
    assert video.filesize == 5000 and video.dynamic_range == "HDR10"
    assert video.kind == "Video only"
    assert video.resolution_label == "1080p"
    assert audio.is_audio_only and audio.has_audio and not audio.has_video
    assert audio.kind == "Audio only"
    assert audio.resolution_label == "Audio only"
    assert audio.bitrate == 128
    assert combined.is_combined and combined.kind == "Video + Audio"
    assert not unknown.has_video and not unknown.has_audio
    assert unknown.kind == "Unknown"
    assert unknown.vcodec_label == "—" and unknown.acodec_label == "—"


def test_download_argument_defaults_use_modern_selectors():
    context = BuildContext("Downloads")
    assert build_managed_download_args(DownloadOptions(), context)[
        build_managed_download_args(DownloadOptions(), context).index("-f") + 1
    ] == "bv*+ba/b"
    audio_args = build_managed_download_args(
        DownloadOptions(audio_only=True, audio_format="mp3"), context
    )
    assert audio_args[audio_args.index("-f") + 1] == "ba/b"
    assert "--extract-audio" in audio_args
    legacy = build_managed_download_args(
        DownloadOptions(format_selector="bestvideo*+bestaudio/best"), context
    )
    assert legacy[legacy.index("-f") + 1] == "bestvideo*+bestaudio/best"


@pytest.mark.parametrize(
    ("raw", "code", "title_part"),
    [
        ("ERROR: [generic] Unsupported URL: https://example.org/x", "unsupported_url", "Unsupported"),
        ("ERROR: [youtube] abc: No video formats found!", "no_formats", "No formats"),
        ("ERROR: [youtube] abc: Private video. Sign in if you've been granted access", "authentication", "Sign-in"),
        (
            "ERROR: Unable to download webpage: <urlopen error [Errno -3] Temporary failure in name resolution>",
            "network",
            "Network",
        ),
        ("ERROR: The media URL has expired", "expired_url", "expired"),
        ("ERROR: [youtube] abc: Requested format is not available", "format_unavailable", "Format not available"),
        (
            (
                "WARNING: [youtube] abc: n challenge solving failed: Some (or all) formats may be missing. "
                "Ensure you have a supported JavaScript runtime\n"
                "ERROR: [youtube] abc: Requested format is not available"
            ),
            "js_runtime_missing",
            "JavaScript",
        ),
        ("ERROR: [generic] HTTP Error 403: Forbidden", "access_denied", "denied"),
    ],
)
def test_error_classification_is_readable_and_keeps_diagnostics(raw, code, title_part):
    info = classify_error(raw)
    assert info.code == code
    assert title_part.lower() in info.title.lower()
    assert "ERROR:" not in info.message
    assert "ERROR:" not in info.title
    assert "ERROR:" in info.detail


def test_error_diagnostics_are_redacted():
    info = classify_error(
        "ERROR: Unable to download webpage https://user:secret@example.org/?token=private"
    )
    assert info.code == "network"
    assert "secret" not in info.detail and "private" not in info.detail


def test_js_runtime_discovery_uses_path_and_home_fallbacks(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    node = bin_dir / "node"
    node.write_text("#!/bin/sh\n", encoding="utf-8")
    node.chmod(0o755)
    deno = tmp_path / ".deno" / "bin" / "deno"
    deno.parent.mkdir(parents=True)
    deno.write_text("#!/bin/sh\n", encoding="utf-8")
    deno.chmod(0o755)

    found = js_runtime.find_js_runtimes(path_env=str(bin_dir), home=tmp_path)
    assert [runtime.name for runtime in found] == ["deno", "node"]
    assert found[0].in_path is False
    assert found[0].argument == f"deno:{deno}"
    assert found[1].in_path is True
    assert found[1].argument == "node"


def test_js_runtime_discovery_finds_nvm_node_without_path(tmp_path):
    nvm_node = tmp_path / ".nvm" / "versions" / "node" / "v22.23.5" / "bin" / "node"
    nvm_node.parent.mkdir(parents=True)
    nvm_node.write_text("#!/bin/sh\n", encoding="utf-8")
    nvm_node.chmod(0o755)
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()

    found = js_runtime.find_js_runtimes(path_env=str(empty_bin), home=tmp_path)
    assert [runtime.name for runtime in found] == ["node"]
    assert found[0].in_path is False
    assert found[0].argument == f"node:{nvm_node}"


def test_build_context_injects_auto_js_runtimes_and_respects_explicit_choice():
    context = BuildContext("Downloads", auto_js_runtimes=("node:/opt/node/bin/node",))
    command = build_command(URL, DownloadOptions(), context, program="yt-dlp")
    assert command.args.count("--js-runtimes") == 1
    assert command.args[command.args.index("--js-runtimes") + 1] == "node:/opt/node/bin/node"
    metadata_args = build_metadata_args(URL, context, program="yt-dlp")
    assert metadata_args.count("--js-runtimes") == 1
    assert metadata_args[metadata_args.index("--js-runtimes") + 1] == "node:/opt/node/bin/node"

    explicit = BuildContext(
        "Downloads",
        advanced_values={"js_runtimes": ["deno"]},
        auto_js_runtimes=("node:/opt/node/bin/node",),
    )
    explicit_command = build_command(URL, DownloadOptions(), explicit, program="yt-dlp")
    assert explicit_command.args.count("--js-runtimes") == 1
    assert explicit_command.args[explicit_command.args.index("--js-runtimes") + 1] == "deno"
    explicit_metadata = build_metadata_args(URL, explicit, program="yt-dlp")
    assert explicit_metadata.count("--js-runtimes") == 1
    assert explicit_metadata[explicit_metadata.index("--js-runtimes") + 1] == "deno"


def test_download_manager_context_auto_enables_supported_js_runtime(qapp, tmp_path, monkeypatch):
    from pathlib import Path

    import ytdl_studio.downloads.download_manager as dm_module
    from ytdl_studio.core.application import ApplicationContext
    from ytdl_studio.engine.version_manager import HelpCatalog, HelpOption, YtDlpInfo
    from ytdl_studio.utils.paths import AppPaths

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(dm_module, "js_runtime_arguments", lambda: ("node:/fake/node",))
    paths = AppPaths(tmp_path / "data", tmp_path / "cache", tmp_path / "downloads")
    app = ApplicationContext(paths)
    try:
        option = HelpOption(
            flag="--js-runtimes",
            aliases=(),
            arg_hint="RUNTIME[:PATH]",
            description="Additional JavaScript runtime to enable",
            category="Extractor Configuration",
        )
        app.ytdlp.set_info_for_testing(
            YtDlpInfo(
                path=Path("/fake/yt-dlp"),
                version="2026.12.12",
                source="configured",
                available=True,
                executable=True,
                help_catalog=HelpCatalog(options=(option,), loaded=True),
            )
        )
        context = app.downloads.build_context()
        assert context.auto_js_runtimes == ("node:/fake/node",)
        command = build_command(URL, DownloadOptions(), context, program="/fake/yt-dlp")
        assert command.args[command.args.index("--js-runtimes") + 1] == "node:/fake/node"
        metadata_args = build_metadata_args(URL, context, program="/fake/yt-dlp")
        assert metadata_args[metadata_args.index("--js-runtimes") + 1] == "node:/fake/node"

        # An explicit Advanced Options choice wins over auto-detection.
        app.settings.set("advanced.values", {"js_runtimes": ["deno"]})
        explicit_context = app.downloads.build_context()
        assert explicit_context.auto_js_runtimes == ()

        # Older yt-dlp versions without --js-runtimes are left untouched.
        app.settings.set("advanced.values", {})
        app.ytdlp.set_info_for_testing(
            YtDlpInfo(
                path=Path("/fake/yt-dlp"),
                version="2024.01.01",
                source="configured",
                available=True,
                executable=True,
                help_catalog=HelpCatalog(options=(), loaded=True),
            )
        )
        legacy_context = app.downloads.build_context()
        assert legacy_context.auto_js_runtimes == ()
    finally:
        app.shutdown()


# --------------------------------------------------------- metadata extractor
class _FakeProc(QObject):
    line = Signal(str, str)
    finished = Signal(int, str)

    def __init__(self) -> None:
        super().__init__()
        self.timed_out = False


class _FakeProcessManager:
    def __init__(self) -> None:
        self.starts: list[tuple[str, str, list[str], _FakeProc]] = []
        self.terminated: list[str] = []

    def start(self, key: str, program: str, args: list[str], *, timeout_ms: int = 120_000):
        proc = _FakeProc()
        self.starts.append((key, program, args, proc))
        return proc

    def terminate(self, key: str, *, grace_ms: int = 1000) -> bool:
        self.terminated.append(key)
        for start_key, _program, _args, proc in self.starts:
            if start_key == key:
                proc.finished.emit(-15, "crashed")
                break
        return True


class _FakeYtDlp:
    def program(self) -> str:
        return "/fake/yt-dlp"


def _extractor():
    pm = _FakeProcessManager()
    extractor = MetadataExtractor(pm, _FakeYtDlp())  # type: ignore[arg-type]
    return pm, extractor


def _payload() -> dict[str, object]:
    return {
        "id": "demo",
        "title": "Demo title",
        "extractor": "Generic",
        "extractor_key": "Generic",
        "duration": 61,
        "formats": _formats(),
    }


def test_metadata_extractor_metadata_args_and_cache(qtbot, monkeypatch):
    pm, extractor = _extractor()
    started: list[tuple[str, str]] = []
    finished: list[tuple[str, MediaMetadata]] = []
    extractor.started.connect(lambda rid, url: started.append((rid, url)))
    extractor.finished.connect(lambda rid, meta: finished.append((rid, meta)))
    context = BuildContext("Downloads")
    assert "--dump-single-json" in build_metadata_args(URL, context)
    assert "--flat-playlist" in build_metadata_args(URL, context)
    assert "--skip-download" in build_metadata_args(URL, context)

    first = extractor.extract(URL, context)
    assert first is not None
    assert len(pm.starts) == 1 and len(started) == 1
    _key, program, args, proc = pm.starts[0]
    assert program == "/fake/yt-dlp" and "--dump-single-json" in args and args[-1] == URL
    proc.line.emit("stdout", json.dumps(_payload()))
    proc.finished.emit(0, "normal")
    assert len(finished) == 1
    rid, meta = finished[0]
    assert rid == first and meta.title == "Demo title" and len(meta.formats) == 5
    assert extractor.cached_for(URL) is meta

    # A second request is served from the cache without spawning yt-dlp.
    second = extractor.extract(URL, context)
    assert second is not None and second != first
    assert len(pm.starts) == 1
    qtbot.waitUntil(lambda: len(finished) == 2, timeout=2000)
    assert finished[-1][0] == second and finished[-1][1] is meta

    # Force refresh bypasses the cache.
    third = extractor.extract(URL, context, force_refresh=True)
    assert third is not None and len(pm.starts) == 2

    # Expired cache entries are not returned.
    monkeypatch.setattr(metadata_module, "_METADATA_CACHE_TTL_SECONDS", -1.0)
    assert extractor.cached_for(URL) is None


def test_metadata_extractor_failures_and_cancellation(qtbot):
    pm, extractor = _extractor()
    failed: list[tuple[str, object]] = []
    finished: list[tuple[str, MediaMetadata]] = []
    extractor.failed.connect(lambda rid, error: failed.append((rid, error)))
    extractor.finished.connect(lambda rid, meta: finished.append((rid, meta)))
    context = BuildContext("Downloads")

    auth_request = extractor.extract(URL + "&a", context)
    assert auth_request is not None
    _key, _program, _args, proc = pm.starts[-1]
    proc.line.emit(
        "stderr",
        "ERROR: [youtube] abc: Private video. Sign in if you've been granted access",
    )
    proc.finished.emit(1, "normal")
    assert failed[-1][0] == auth_request
    error = failed[-1][1]
    assert error.code == "authentication"
    assert "ERROR:" not in error.message
    assert "Private video" in error.detail

    parse_request = extractor.extract(URL + "&b", context)
    assert parse_request is not None
    _key, _program, _args, proc = pm.starts[-1]
    proc.line.emit("stdout", "not json at all")
    proc.finished.emit(0, "normal")
    assert failed[-1][0] == parse_request
    assert failed[-1][1].code == "metadata_parse"

    cancel_request = extractor.extract(URL + "&c", context)
    assert cancel_request is not None
    count_before = len(finished) + len(failed)
    extractor.cancel(cancel_request)
    assert pm.terminated
    assert len(finished) + len(failed) == count_before

    # Cancelling a cached replay prevents its queued signal from firing.
    pm1, extractor1 = _extractor()
    first = extractor1.extract(URL, context)
    assert first is not None
    _key, _program, _args, proc = pm1.starts[0]
    proc.line.emit("stdout", json.dumps(_payload()))
    proc.finished.emit(0, "normal")
    cached_request = extractor1.extract(URL, context)
    assert cached_request is not None
    extractor1.cancel(cached_request)
    seen: list[object] = []
    extractor1.finished.connect(lambda rid, meta: seen.append(rid))
    qtbot.wait(30)
    assert seen == []
