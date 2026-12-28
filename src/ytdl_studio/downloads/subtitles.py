"""Subtitle metadata parsing, selection validation, and argument helpers.

The functions in this module are pure and shared by the UI, the metadata
extractor, the argument builder, and tests. They never spawn processes.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from ytdl_studio.core.exceptions import ValidationError
from ytdl_studio.downloads.models import SubtitleOptions

# Formats yt-dlp can write/convert subtitles to. ``--convert-subs`` accepts
# only the first four; the rest are valid input/format preference values.
SUPPORTED_SUBTITLE_FORMATS: tuple[str, ...] = (
    "srt",
    "vtt",
    "ass",
    "lrc",
    "ttml",
    "json3",
    "srv1",
    "srv2",
    "srv3",
)
CONVERTIBLE_SUBTITLE_FORMATS: tuple[str, ...] = ("srt", "vtt", "ass", "lrc")
ALLOWED_SUB_FORMATS: frozenset[str] = frozenset(
    {*SUPPORTED_SUBTITLE_FORMATS, "best", "any", "dfxp", "sbv", "sami", "ttml"}
)
SUBTITLE_MODES: tuple[str, ...] = ("manual", "auto", "both")

# Human-readable names for common subtitle/caption language codes. yt-dlp
# reports language codes as keys, sometimes with a region or extension such as
# ``en-US``, ``es-419`` or ``en-orig``. Unknown codes still display cleanly.
LANGUAGE_NAMES: dict[str, str] = {
    "af": "Afrikaans",
    "ar": "Arabic",
    "bg": "Bulgarian",
    "bn": "Bengali",
    "ca": "Catalan",
    "cs": "Czech",
    "da": "Danish",
    "de": "German",
    "el": "Greek",
    "en": "English",
    "es": "Spanish",
    "et": "Estonian",
    "fa": "Persian",
    "fi": "Finnish",
    "fr": "French",
    "he": "Hebrew",
    "hi": "Hindi",
    "hr": "Croatian",
    "hu": "Hungarian",
    "id": "Indonesian",
    "it": "Italian",
    "ja": "Japanese",
    "ko": "Korean",
    "lt": "Lithuanian",
    "lv": "Latvian",
    "ms": "Malay",
    "nl": "Dutch",
    "no": "Norwegian",
    "pl": "Polish",
    "pt": "Portuguese",
    "ro": "Romanian",
    "ru": "Russian",
    "sk": "Slovak",
    "sl": "Slovenian",
    "sr": "Serbian",
    "sv": "Swedish",
    "ta": "Tamil",
    "te": "Telugu",
    "th": "Thai",
    "tr": "Turkish",
    "uk": "Ukrainian",
    "ur": "Urdu",
    "vi": "Vietnamese",
    "zh": "Chinese",
}

_LANG_CODE_RE = re.compile(r"^[A-Za-z0-9_.*^$+?\-\[\]]+$")


def language_name(code: str) -> str:
    """Best-effort display name for a language code."""

    raw = (code or "").strip()
    if not raw:
        return "Unknown language"
    base = re.split(r"[-_]", raw, maxsplit=1)[0].lower()
    name = LANGUAGE_NAMES.get(base)
    if not name:
        return raw
    if raw.lower() != base:
        suffix = raw[len(base):].lstrip("-_")
        if suffix:
            return f"{name} ({suffix.upper()})"
    return name


@dataclass(frozen=True)
class SubtitleFormatInfo:
    """One concrete subtitle/caption file format reported by yt-dlp."""

    ext: str
    name: str = ""
    url: str = ""

    @property
    def label(self) -> str:
        return self.name or self.ext.upper()


@dataclass(frozen=True)
class SubtitleTrack:
    """A language entry combining manual and automatic caption availability."""

    language: str
    name: str
    is_manual: bool
    is_automatic: bool
    manual_formats: tuple[str, ...]
    automatic_formats: tuple[str, ...]

    @property
    def formats(self) -> tuple[str, ...]:
        seen: list[str] = []
        for fmt in (*self.manual_formats, *self.automatic_formats):
            if fmt and fmt not in seen:
                seen.append(fmt)
        return tuple(seen)

    @property
    def label(self) -> str:
        display = language_name(self.language)
        code = self.language
        if display.lower() == code.lower():
            return code
        return f"{display} ({code})"

    @property
    def source_flags(self) -> tuple[str, ...]:
        flags: list[str] = []
        if self.is_manual:
            flags.append("manual")
        if self.is_automatic:
            flags.append("auto")
        return tuple(flags)

    @property
    def kind_label(self) -> str:
        if self.is_manual and self.is_automatic:
            return "manual + auto"
        if self.is_manual:
            return "manual"
        if self.is_automatic:
            return "auto"
        return "unavailable"

    @property
    def description(self) -> str:
        parts = [self.label, self.kind_label]
        formats = self.formats
        if formats:
            parts.append("/".join(f.upper() for f in formats))
        return " · ".join(parts)


def _parse_format_entries(value: Any) -> tuple[str, ...]:
    formats: list[str] = []
    if isinstance(value, str):
        candidates: Sequence[Any] = [value]
    elif isinstance(value, list):
        candidates = value
    else:
        candidates = []
    for item in candidates:
        if isinstance(item, str):
            ext = item.strip().lower()
        elif isinstance(item, Mapping):
            ext = str(item.get("ext") or "").strip().lower()
        else:
            ext = ""
        if ext and ext not in formats:
            formats.append(ext)
    return tuple(formats)


def parse_subtitle_tracks(
    subtitles: Any,
    automatic: Any,
) -> tuple[SubtitleTrack, ...]:
    """Combine manual ``subtitles`` and ``automatic_captions`` into tracks."""

    manual: dict[str, tuple[str, ...]] = {}
    auto: dict[str, tuple[str, ...]] = {}
    if isinstance(subtitles, Mapping):
        for lang, entries in subtitles.items():
            code = str(lang).strip()
            if code:
                manual[code] = _parse_format_entries(entries)
    if isinstance(automatic, Mapping):
        for lang, entries in automatic.items():
            code = str(lang).strip()
            if code:
                auto[code] = _parse_format_entries(entries)
    language_order = [*manual.keys(), *[code for code in auto if code not in manual]]
    tracks: list[SubtitleTrack] = []
    for code in language_order:
        manual_formats = manual.get(code, ())
        auto_formats = auto.get(code, ())
        tracks.append(
            SubtitleTrack(
                language=code,
                name=language_name(code),
                is_manual=code in manual,
                is_automatic=code in auto,
                manual_formats=manual_formats,
                automatic_formats=auto_formats,
            )
        )
    return tuple(tracks)


def subtitle_formats_from_raw(subtitles: Any, automatic: Any) -> tuple[str, ...]:
    """Return every real subtitle format reported by yt-dlp, ordered."""

    formats: list[str] = []
    for source in (subtitles, automatic):
        if not isinstance(source, Mapping):
            continue
        for entries in source.values():
            for fmt in _parse_format_entries(entries):
                if fmt not in formats:
                    formats.append(fmt)
    return tuple(formats)


def normalize_language_list(value: str | Sequence[str] | None) -> tuple[str, ...]:
    """Normalize a comma/space separated language field without duplicates."""

    if value is None:
        return ()
    if isinstance(value, str):
        tokens = [token.strip() for token in re.split(r"[,\s]+", value.strip()) if token.strip()]
    else:
        tokens = [str(token).strip() for token in value if str(token).strip()]
    result: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        if "\x00" in token:
            raise ValidationError("Subtitle languages contain invalid characters.")
        lowered = token.lower()
        if lowered in {"none", "null"}:
            raise ValidationError("Enter a valid subtitle language code, or enable “All languages”.")
        if lowered not in seen:
            seen.add(lowered)
            result.append(token)
    return tuple(result)


def language_list_text(languages: Sequence[str]) -> str:
    return ",".join(languages)


def mode_from_flags(write_subs: bool, write_auto_subs: bool) -> str:
    if write_subs and write_auto_subs:
        return "both"
    if write_auto_subs:
        return "auto"
    return "manual"


def normalize_mode(options: SubtitleOptions) -> str:
    mode = (options.mode or "").strip().lower()
    if mode in SUBTITLE_MODES:
        return mode
    return mode_from_flags(options.write_subs, options.write_auto_subs)


def subtitle_request_active(options: SubtitleOptions) -> bool:
    return bool(
        options.write_subs
        or options.write_auto_subs
        or options.embed
        or options.all_languages
        or options.skip_download
        or options.convert_format.strip()
    )


def validate_subtitle_options(options: SubtitleOptions) -> None:
    """Validate a subtitle options block and raise a friendly error."""

    mode = (options.mode or "").strip().lower()
    if mode and mode not in SUBTITLE_MODES:
        raise ValidationError(
            f"Unknown subtitle mode “{options.mode}”. Choose manual, auto, or both."
        )
    if options.sub_format.strip():
        raw = options.sub_format.strip().lower()
        if "/" in raw or "," in raw:
            separator = "/" if "/" in raw else ","
            tokens = raw.split(separator)
            if any(not token.strip() for token in tokens):
                raise ValidationError(
                    f"Invalid preferred subtitle format “{options.sub_format}”. Use e.g. srt or srt/vtt."
                )
        else:
            tokens = [raw]
        for token in tokens:
            candidate = token.strip()
            if not candidate or candidate.startswith("+"):
                continue
            if candidate not in ALLOWED_SUB_FORMATS:
                raise ValidationError(
                    f"Unsupported subtitle format “{candidate}”. "
                    f"Available formats include {', '.join(f.upper() for f in SUPPORTED_SUBTITLE_FORMATS)}."
                )
    if options.convert_format.strip():
        target = options.convert_format.strip().lower()
        if target not in CONVERTIBLE_SUBTITLE_FORMATS:
            raise ValidationError(
                f"Unsupported subtitle conversion target “{options.convert_format}”. "
                "yt-dlp can convert subtitles to SRT, VTT, ASS, or LRC."
            )
    wants_files = bool(
        options.write_subs
        or options.write_auto_subs
        or options.embed
        or options.all_languages
    )
    if options.convert_format.strip() and not wants_files:
        raise ValidationError(
            "Choose manual, auto, or embedded subtitles before converting subtitle files."
        )
    if options.skip_download and options.embed:
        raise ValidationError(
            "Subtitle-only mode cannot embed subtitles into a video. Disable embedding or include the video."
        )
    if options.skip_download and not (wants_files or options.write_subs or options.write_auto_subs):
        raise ValidationError(
            "Subtitle-only mode needs manual or automatic subtitles enabled."
        )
    if not options.all_languages and not options.languages.strip() and wants_files:
        # Empty is allowed and defaults to en in the builder for backwards
        # compatibility, but reject explicit malformed separators.
        pass
    normalize_language_list(options.languages)


def _pattern_matches(pattern: str, language: str) -> bool:
    """Match yt-dlp style language selectors such as ``en.*`` or ``all``."""

    if pattern.lower() == "all":
        return True
    if pattern.lower() == language.lower():
        return True
    if pattern.startswith("-"):
        return False
    if any(ch in pattern for ch in ".*?[]^$+{}()|"):
        try:
            return re.fullmatch(pattern, language, flags=re.IGNORECASE) is not None
        except re.error:
            return False
    return False


def selected_language_codes(
    options: SubtitleOptions,
    tracks: Sequence[SubtitleTrack] | None = None,
) -> tuple[str, ...]:
    if options.all_languages:
        if tracks:
            return tuple(track.language for track in tracks)
        return ("all",)
    if options.languages.strip():
        return normalize_language_list(options.languages)
    return ("en",)


def resolve_tracks_for_options(
    options: SubtitleOptions,
    tracks: Sequence[SubtitleTrack] | None,
) -> tuple[tuple[SubtitleTrack, ...], tuple[str, ...], bool, bool]:
    """Resolve requested language patterns to tracks and effective flags.

    Returns ``(matched_tracks, unmatched_selectors, write_manual, write_auto)``.
    When manual subtitles are requested for languages that only have automatic
    captions, the automatic flag is turned on as a fallback.
    """

    requested_mode = normalize_mode(options)
    manual = options.write_subs or options.mode == "manual"
    auto = options.write_auto_subs or options.mode == "auto"
    if options.mode == "both":
        manual = auto = True
    if not manual and not auto:
        # embed/all imply manual when no mode was chosen.
        manual = bool(options.embed or options.all_languages)
    if tracks is None:
        return (), (), manual, auto

    selectors = selected_language_codes(options, tracks)
    matched: list[SubtitleTrack] = []
    unmatched: list[str] = []
    for selector in selectors:
        if selector.lower() == "all":
            for track in tracks:
                if track not in matched:
                    matched.append(track)
            continue
        if selector.startswith("-"):
            # Negative selectors are advanced yt-dlp syntax; leave them to
            # yt-dlp rather than marking them missing.
            continue
        hits = [track for track in tracks if _pattern_matches(selector, track.language)]
        if not hits:
            unmatched.append(selector)
        for track in hits:
            if track not in matched:
                matched.append(track)

    if not matched and not options.all_languages:
        return (), tuple(unmatched), manual, auto

    if requested_mode == "manual":
        has_manual = any(track.is_manual for track in matched)
        has_auto = any(track.is_automatic for track in matched)
        if not has_manual and has_auto:
            manual, auto = False, True
        elif has_auto and any(
            not track.is_manual and track.is_automatic for track in matched
        ):
            # Mixed selection: include automatic fallback for those languages.
            auto = True
    elif requested_mode == "auto":
        manual = False
        auto = True
    else:
        manual = True
        auto = True
    return tuple(matched), tuple(unmatched), manual, auto


def validate_subtitle_selection_against_tracks(
    options: SubtitleOptions,
    tracks: Sequence[SubtitleTrack] | None,
    available_formats: Sequence[str] = (),
) -> str:
    """Validate options against inspected metadata.

    Returns a short note when automatic fallback is used. Raises
    :class:`ValidationError` for missing languages or unsupported formats.
    """

    validate_subtitle_options(options)
    if not tracks:
        if subtitle_request_active(options):
            raise ValidationError(
                "This media does not report any manual or automatic subtitles."
            )
        return ""
    requested_mode = normalize_mode(options)
    if options.all_languages:
        return ""
    if not options.languages.strip() and requested_mode == "auto":
        return ""
    matched, unmatched, manual, auto = resolve_tracks_for_options(options, tracks)
    if unmatched:
        available = ", ".join(track.language for track in tracks[:12])
        raise ValidationError(
            f"Subtitle language(s) not available for this media: {', '.join(unmatched)}. "
            f"Available languages: {available}{'…' if len(tracks) > 12 else ''}."
        )
    if not matched:
        raise ValidationError("No subtitle languages were selected.")
    if requested_mode == "manual" and auto and (
        not manual
        or any(not track.is_manual and track.is_automatic for track in matched)
    ):
        if not manual:
            return "No manual subtitles exist for the selected language(s); using automatic captions instead."
        return (
            "Some selected languages only have automatic captions; "
            "manual and automatic captions will both be requested."
        )
    if requested_mode == "auto" and not any(track.is_automatic for track in matched):
        raise ValidationError(
            "The selected language(s) have no automatic captions. Choose manual subtitles or both."
        )
    if options.sub_format.strip() and available_formats:
        tokens = re.split(r"[/,]", options.sub_format.strip().lower())
        wanted = [t for t in tokens if t and not t.startswith("+")]
        if wanted and not any(t in {"best", "any"} or t in available_formats for t in wanted):
            raise ValidationError(
                f"Preferred subtitle format “{options.sub_format}” is not available. "
                f"Reported formats: {', '.join(f.upper() for f in available_formats)}."
            )
    return ""


def subtitle_format_choices(
    available_formats: Sequence[str] = (),
) -> list[tuple[str, str]]:
    """Ordered (value, label) choices for the format selector."""

    ordered = list(dict.fromkeys(available_formats)) or list(SUPPORTED_SUBTITLE_FORMATS)
    # Put commonly used text formats first while preserving real data order.
    preferred = ["srt", "vtt", "ass", "lrc", "ttml", "json3"]
    order_map = {fmt: index for index, fmt in enumerate(ordered)}
    ordered.sort(
        key=lambda fmt: (
            preferred.index(fmt) if fmt in preferred else len(preferred),
            order_map.get(fmt, 0),
        )
    )
    return [("", "Any (best)")] + [
        (fmt, fmt.upper()) for fmt in ordered if fmt
    ]
