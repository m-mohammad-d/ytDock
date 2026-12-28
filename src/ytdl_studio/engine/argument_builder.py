"""Build yt-dlp argument lists from structured options.

The builder is pure and deterministic. It returns a list of standalone argv
tokens—never a shell string—and never invokes a shell. User-supplied extra
arguments are appended verbatim at the end so application-managed options are
clearly separated from manually supplied ones.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import PureWindowsPath
from typing import Any

from ytdl_studio.core.config import DEFAULT_FORMAT, DEFAULT_OUTPUT_TEMPLATE
from ytdl_studio.core.exceptions import ValidationError
from ytdl_studio.downloads.format_selector import ytdlp_audio_quality
from ytdl_studio.downloads.models import DownloadOptions
from ytdl_studio.downloads.playlist_selection import (
    canonicalize_playlist_items,
    validate_playlist_options,
)
from ytdl_studio.downloads.subtitles import (
    language_list_text,
    normalize_language_list,
    validate_subtitle_options,
)
from ytdl_studio.engine.options import build_advanced_args, clean_advanced_values
from ytdl_studio.engine.progress_parser import (
    FILE_TEMPLATE,
    ITEM_TEMPLATE,
    PROGRESS_TEMPLATE,
    SUBTITLE_FILE_TEMPLATE,
)
from ytdl_studio.utils.redaction import redact_args, redact_text

# Categories that can influence metadata extraction (authentication, network,
# and extractor behaviour). Other advanced options are intentionally excluded
# from inspection so that flags like --simulate or --exec cannot interfere.
METADATA_ADVANCED_CATEGORIES: frozenset[str] = frozenset({
    "Network", "Authentication", "Extractor Configuration",
})


@dataclass(frozen=True)
class BuildContext:
    """Global values needed to build a command (snapshot at build time)."""

    default_output_dir: str
    default_output_template: str = DEFAULT_OUTPUT_TEMPLATE
    default_format: str = DEFAULT_FORMAT
    temp_directory: str = ""
    ffmpeg_path: str = ""
    ignore_config: bool = True
    advanced_values: Mapping[str, Any] = field(default_factory=dict)
    global_extra_args: tuple[str, ...] = ()
    progress_delta: str = ""
    verbose: bool = False
    # Automatically detected yt-dlp --js-runtimes values. Ignored when the
    # user configured ``advanced_values["js_runtimes"]`` explicitly.
    auto_js_runtimes: tuple[str, ...] = ()


@dataclass(frozen=True)
class BuiltCommand:
    """A generated argv list plus a categorized view for the UI."""

    program: str
    managed_args: tuple[str, ...]
    advanced_args: tuple[str, ...]
    user_args: tuple[str, ...]
    url: str

    @property
    def args(self) -> list[str]:
        return [*self.managed_args, *self.advanced_args, *self.user_args] + ([self.url] if self.url else [])

    @property
    def argv(self) -> list[str]:
        return [self.program, *self.args]

    def display(self) -> str:
        from ytdl_studio.utils.redaction import format_command

        return format_command(self.args, executable=self.program)


def _has_explicit_js_runtimes(values: Mapping[str, Any]) -> bool:
    raw = values.get("js_runtimes")
    if isinstance(raw, str):
        return bool(raw.strip())
    if isinstance(raw, (list, tuple)):
        return any(str(item).strip() for item in raw)
    return bool(raw)


def _advanced_args_for(
    context: BuildContext,
    *,
    categories: set[str] | None = None,
    clean: bool = False,
) -> list[str]:
    values = dict(context.advanced_values)
    prepared = clean_advanced_values(values) if clean else values
    args = build_advanced_args(prepared, categories=categories)
    if (
        context.auto_js_runtimes
        and (categories is None or "Extractor Configuration" in categories)
        and not _has_explicit_js_runtimes(values)
    ):
        for runtime in context.auto_js_runtimes:
            token = str(runtime).strip()
            if token:
                args.extend(["--js-runtimes", token])
    return args


def effective_output_dir(options: DownloadOptions, context: BuildContext) -> str:
    return options.output_dir.strip() or context.default_output_dir


def effective_output_template(options: DownloadOptions, context: BuildContext) -> str:
    return options.output_template.strip() or context.default_output_template


def effective_format(options: DownloadOptions, context: BuildContext) -> str:
    if options.raw_cli:
        return ""
    selector = options.format_selector.strip()
    if options.audio_only and selector in {"", DEFAULT_FORMAT, "bestvideo*+bestaudio/best"}:
        return "ba/b"
    if selector:
        return selector
    if options.audio_only:
        return "ba/b"
    return context.default_format


def build_managed_download_args(options: DownloadOptions, context: BuildContext) -> list[str]:
    """Application-managed arguments derived from structured options."""

    args: list[str] = []
    if context.ignore_config:
        args.append("--ignore-config")

    # Structured, machine-readable progress. Keep every template field free of
    # user-controlled text (titles are handled separately by ITEM_TEMPLATE).
    args.extend([
        "--newline",
        "--progress",
        "--progress-template", PROGRESS_TEMPLATE,
        "--print", ITEM_TEMPLATE,
        "--print", FILE_TEMPLATE,
        "--print", SUBTITLE_FILE_TEMPLATE,
        # --print implies --simulate and --quiet; explicitly restore real
        # downloads and normal stderr logging. Advanced/user arguments are
        # appended later, so an explicit --simulate there still takes effect.
        "--no-simulate",
        "--no-quiet",
    ])
    if context.progress_delta.strip():
        args.extend(["--progress-delta", context.progress_delta.strip()])

    output_dir = effective_output_dir(options, context)
    if output_dir:
        args.extend(["-P", output_dir])
    template = effective_output_template(options, context)
    if template:
        path = PureWindowsPath(template)
        if path.anchor or ".." in path.parts or "\x00" in template or template.startswith("~"):
            raise ValidationError("Use a relative file name template inside the download folder.")
        args.extend(["-o", template])
    if context.temp_directory.strip():
        args.extend(["--paths", f"temp:{context.temp_directory.strip()}"])

    if context.ffmpeg_path.strip():
        args.extend(["--ffmpeg-location", context.ffmpeg_path.strip()])

    subtitles_only = bool(options.subtitles.skip_download)
    if not subtitles_only:
        fmt = effective_format(options, context)
        if fmt:
            args.extend(["-f", fmt])
        if options.format_sort.strip():
            args.extend(["-S", options.format_sort.strip()])
        if options.merge_output_format.strip():
            args.extend(["--merge-output-format", options.merge_output_format.strip()])
        if options.recode_video.strip():
            args.extend(["--recode-video", options.recode_video.strip()])
        if options.remux_video.strip():
            args.extend(["--remux-video", options.remux_video.strip()])

        if options.audio_only:
            args.append("--extract-audio")
            audio_format = options.audio_format.strip().lower()
            if audio_format and audio_format != "best":
                args.extend(["--audio-format", audio_format])
            if options.audio_quality.strip() != "":
                args.extend(["--audio-quality", ytdlp_audio_quality(options.audio_quality)])

        if options.embed_thumbnail:
            args.append("--embed-thumbnail")
        if options.embed_metadata:
            args.append("--embed-metadata")
        if options.write_thumbnail:
            args.append("--write-thumbnail")
        if options.write_description:
            args.append("--write-description")
        if options.write_info_json:
            args.append("--write-info-json")

    _append_subtitle_args(options, args)
    _append_playlist_args(options, args)
    return args


def _append_subtitle_args(options: DownloadOptions, args: list[str]) -> None:
    subs = options.subtitles
    validate_subtitle_options(subs)
    mode = (subs.mode or "").strip().lower()
    if mode == "manual":
        manual, auto = True, False
    elif mode == "auto":
        manual, auto = False, True
    elif mode == "both":
        manual, auto = True, True
    else:
        manual, auto = subs.write_subs, subs.write_auto_subs
    if not manual and not auto and (subs.embed or subs.all_languages):
        # Embedding / "all languages" without an explicit mode defaults to
        # manual subtitles, preserving the legacy behavior.
        manual = True
    wants_files = manual or auto or subs.embed or subs.all_languages
    if not wants_files and not subs.skip_download:
        return

    if manual:
        args.append("--write-subs")
    if auto:
        args.append("--write-auto-subs")
    if wants_files:
        if subs.all_languages:
            languages = "all"
        else:
            tokens = normalize_language_list(subs.languages)
            languages = language_list_text(tokens) if tokens else "en"
        args.extend(["--sub-langs", languages])
    if subs.skip_download:
        args.append("--skip-download")
    if subs.embed:
        args.append("--embed-subs")
    if subs.sub_format.strip():
        args.extend(["--sub-format", subs.sub_format.strip().lower()])
    if subs.convert_format.strip():
        args.extend(["--convert-subs", subs.convert_format.strip().lower()])


def _append_playlist_args(options: DownloadOptions, args: list[str]) -> None:
    playlist = options.playlist
    selected = validate_playlist_options(playlist)
    has_explicit = bool(playlist.items.strip() or playlist.selected_items)
    if has_explicit:
        selector = canonicalize_playlist_items(selected)
        if selector:
            args.extend(["--playlist-items", selector])
    else:
        if playlist.start is not None:
            args.extend(["--playlist-start", str(int(playlist.start))])
        if playlist.end is not None:
            args.extend(["--playlist-end", str(int(playlist.end))])
    if playlist.reverse:
        args.append("--playlist-reverse")
    if playlist.random:
        args.append("--playlist-random")
    if playlist.max_downloads is not None:
        args.extend(["--max-downloads", str(int(playlist.max_downloads))])
    if playlist.match_filter.strip():
        args.extend(["--match-filters", playlist.match_filter.strip()])
    if playlist.break_on_existing:
        args.append("--break-on-existing")
    if playlist.ignore_errors:
        args.append("--ignore-errors")
    if playlist.download_archive.strip():
        args.extend(["--download-archive", playlist.download_archive.strip()])


def build_command(
    url: str,
    options: DownloadOptions,
    context: BuildContext,
    *,
    program: str = "yt-dlp",
) -> BuiltCommand:
    """Build the complete argv for one structured (or raw) download."""

    if options.raw_cli:
        user_args = tuple(options.extra_args)
        return BuiltCommand(
            program=program, managed_args=(), advanced_args=(), user_args=user_args, url=""
        )

    managed = build_managed_download_args(options, context)
    advanced = _advanced_args_for(context)
    global_extra = tuple(str(token) for token in context.global_extra_args)
    user = tuple(options.extra_args)
    return BuiltCommand(
        program=program,
        managed_args=tuple(managed),
        advanced_args=tuple(advanced),
        user_args=global_extra + user,
        url=url,
    )


def build_download_argv(
    url: str,
    options: DownloadOptions,
    context: BuildContext,
    *,
    program: str = "yt-dlp",
) -> list[str]:
    command = build_command(url, options, context, program=program)
    return command.args


def build_metadata_args(
    url: str,
    context: BuildContext,
    *,
    program: str = "yt-dlp",
) -> list[str]:
    """Arguments for ``--dump-single-json`` metadata inspection."""

    args: list[str] = []
    if context.ignore_config:
        args.append("--ignore-config")
    args.extend([
        "--dump-single-json",
        "--flat-playlist",
        "--skip-download",
        "--color", "never",
    ])
    args.extend(
        _advanced_args_for(context, categories=set(METADATA_ADVANCED_CATEGORIES), clean=True)
    )
    args.append(url)
    return args


def build_metadata_command(
    url: str,
    context: BuildContext,
    *,
    program: str = "yt-dlp",
) -> BuiltCommand:
    args = build_metadata_args(url, context, program=program)
    # put URL at end via url field; remove from generic user list
    return BuiltCommand(program=program, managed_args=tuple(args[:-1]), advanced_args=(), user_args=(), url=url)


def redacted_args(args: Sequence[str]) -> list[str]:
    """Redact a command for logs or previews."""

    return redact_args([redact_text(str(token)) for token in args])
