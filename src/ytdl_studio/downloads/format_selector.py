"""yt-dlp format-selector construction and quality option metadata.

The desktop UI never asks regular users to write yt-dlp selector syntax. It
collects high-level choices (maximum resolution, frame rate, codec preferences,
audio quality and container) and this module turns them into a safe ``-f``
expression with graceful fallbacks. Everything here is pure and unit-testable
without Qt or a running yt-dlp.
"""

from __future__ import annotations

from dataclasses import dataclass

# Audio formats where yt-dlp's --embed-thumbnail post-processor can add cover
# art without re-encoding. Values are as passed to ``--audio-format``.
EMBEDDABLE_AUDIO_FORMATS: frozenset[str] = frozenset({"mp3", "m4a", "opus", "flac"})

# Post-processing features that require FFmpeg/FFprobe.
FFMPEG_REQUIRED_AUDIO_FORMATS: frozenset[str] = frozenset({"mp3", "m4a", "flac", "wav", "opus", "aac", "vorbis", "alac"})
FFMPEG_REQUIRED_CONTAINERS: frozenset[str] = frozenset({"mp4", "mkv", "webm", "mov", "avi", "flv"})

# --------------------------------------------------------------------- choices
# Values are canonical machine values; labels are what regular users see.
RESOLUTION_CHOICES: tuple[tuple[int | None, str], ...] = (
    (None, "Best Available"),
    (4320, "4320p (8K)"),
    (2160, "2160p (4K)"),
    (1440, "1440p (2K)"),
    (1080, "1080p (Full HD)"),
    (720, "720p (HD)"),
    (480, "480p"),
    (360, "360p"),
    (240, "240p"),
    (144, "144p"),
)

# Stored setting values intentionally keep the historical "1080p" / "Best
# available" spelling so existing databases and the quick-download composer
# continue to work.
RESOLUTION_SETTING_CHOICES: tuple[tuple[str, str], ...] = (
    ("Best available", "Best available"),
    ("4320p", "4320p (8K)"),
    ("2160p", "2160p (4K)"),
    ("1440p", "1440p (2K)"),
    ("1080p", "1080p (Full HD)"),
    ("720p", "720p (HD)"),
    ("480p", "480p"),
    ("360p", "360p"),
    ("240p", "240p"),
    ("144p", "144p"),
)

FRAME_RATE_CHOICES: tuple[tuple[int | None, str], ...] = (
    (None, "Auto"),
    (24, "24 FPS"),
    (30, "30 FPS"),
    (50, "50 FPS"),
    (60, "60 FPS"),
)

VIDEO_CODEC_CHOICES: tuple[tuple[str, str], ...] = (
    ("", "Auto"),
    ("h264", "H.264 / AVC"),
    ("vp9", "VP9"),
    ("av1", "AV1"),
    ("h265", "H.265 / HEVC"),
)

AUDIO_QUALITY_CHOICES: tuple[tuple[str, str], ...] = (
    ("0", "Best Available"),
    ("320", "320 kbps"),
    ("256", "256 kbps"),
    ("192", "192 kbps"),
    ("128", "128 kbps"),
)

AUDIO_CODEC_CHOICES: tuple[tuple[str, str], ...] = (
    ("", "Auto"),
    ("aac", "AAC"),
    ("opus", "Opus"),
    ("mp3", "MP3"),
    ("vorbis", "Vorbis"),
)

CONTAINER_CHOICES: tuple[tuple[str, str], ...] = (
    ("", "Auto"),
    ("mp4", "MP4"),
    ("mkv", "MKV"),
    ("webm", "WebM"),
)

_RESOLUTION_LABELS: dict[int, str] = {value: label for value, label in RESOLUTION_CHOICES if value is not None}
_VIDEO_CODEC_LABELS: dict[str, str] = dict(VIDEO_CODEC_CHOICES)
_AUDIO_CODEC_LABELS: dict[str, str] = dict(AUDIO_CODEC_CHOICES)
_AUDIO_QUALITY_LABELS: dict[str, str] = dict(AUDIO_QUALITY_CHOICES)
_CONTAINER_LABELS: dict[str, str] = dict(CONTAINER_CHOICES)


# ------------------------------------------------------------------ normalize
def _canonical_codec(value: object, mapping: dict[str, str]) -> str:
    text = str(value or "").strip().lower()
    if not text or text in {"auto", "any", "none", "default"}:
        return ""
    return mapping.get(text, mapping.get(text.split(".", 1)[0], ""))


def normalize_resolution(value: object) -> int | None:
    """Return a positive integer height, or None for Best Available."""

    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = int(value)
        return number if number > 0 else None
    text = str(value).strip().lower()
    if not text or text in {"best", "best available", "auto", "any", "none", "highest"}:
        return None
    # Accept "1080", "1080p", "1080p (Full HD)" and similar labels.
    token = text.split()[0].split("(", 1)[0].rstrip("p")
    try:
        number = int(token)
    except ValueError:
        return None
    return number if number > 0 else None


def normalize_frame_rate(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = int(value)
        return number if number > 0 else None
    text = str(value).strip().lower()
    if not text or text in {"auto", "any", "none"}:
        return None
    token = text.split()[0].rstrip("p").replace("fps", "")
    try:
        number = int(float(token))
    except ValueError:
        return None
    return number if number > 0 else None


def normalize_video_codec(value: object) -> str:
    mapping = {
        "h264": "h264", "avc": "h264", "avc1": "h264", "x264": "h264",
        "vp9": "vp9", "vp09": "vp9", "vp9.0": "vp9",
        "av1": "av1", "av01": "av1",
        "h265": "h265", "hevc": "h265", "hev1": "h265", "hvc1": "h265", "x265": "h265",
    }
    text = str(value or "").strip().lower()
    if not text or text in {"auto", "any", "none"}:
        return ""
    return mapping.get(text, mapping.get(text.split(".", 1)[0], ""))


def normalize_audio_codec(value: object) -> str:
    mapping = {
        "aac": "aac", "mp4a": "aac",
        "opus": "opus",
        "mp3": "mp3", "mpga": "mp3",
        "vorbis": "vorbis", "ogg": "vorbis",
    }
    text = str(value or "").strip().lower()
    if not text or text in {"auto", "any", "none"}:
        return ""
    return mapping.get(text, mapping.get(text.split(".", 1)[0], ""))


def normalize_audio_quality(value: object) -> str:
    """Normalise an audio quality choice to a bitrate cap in kbps or ''.

    Best Available and the legacy yt-dlp VBR scale (0-10) have no bitrate cap.
    New choices like 320 or "320 kbps" return "320".
    """

    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, (int, float)):
        number = int(value)
        return str(number) if number >= 32 else ""
    text = str(value).strip().lower()
    if not text or text in {"best", "best available", "auto", "any", "none", "0"}:
        return ""
    token = text.split()[0].replace("kbps", "").replace("k", "")
    try:
        number = int(float(token))
    except ValueError:
        return ""
    if number <= 10 or number <= 0:
        return ""
    return str(number)


def ytdlp_audio_quality(value: object) -> str:
    """Return the value passed to yt-dlp ``--audio-quality``.

    Historical settings store 0-10 VBR values directly. The new bitrate
    choices store values like 320 and are converted to yt-dlp's "320K" form.
    """

    if value is None:
        return "0"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = int(value)
        return str(number) if number <= 10 else f"{number}K"
    text = str(value).strip()
    if not text or text.lower() in {"best", "best available", "auto", "any"}:
        return "0"
    lowered = text.lower()
    if lowered.endswith("k"):
        lowered = lowered[:-1].strip()
    try:
        number = int(float(lowered))
    except ValueError:
        return "0"
    if number <= 10:
        return str(max(0, number))
    return f"{number}K"


def normalize_container(value: object) -> str:
    text = str(value or "").strip().lower()
    if not text or text in {"auto", "any", "none"}:
        return ""
    return text.lstrip(".")


def resolution_label(value: object) -> str:
    height = normalize_resolution(value)
    if height is None:
        return "Best Available"
    return _RESOLUTION_LABELS.get(height, f"{height}p")


def resolution_setting_value(value: object) -> str:
    """Return the legacy setting spelling used by ``download.quality``."""

    height = normalize_resolution(value)
    return "Best available" if height is None else f"{height}p"


def video_codec_label(value: object) -> str:
    return _VIDEO_CODEC_LABELS.get(normalize_video_codec(value), "Auto")


def audio_codec_label(value: object) -> str:
    return _AUDIO_CODEC_LABELS.get(normalize_audio_codec(value), "Auto")


def audio_quality_label(value: object) -> str:
    if isinstance(value, str) and value in _AUDIO_QUALITY_LABELS:
        return _AUDIO_QUALITY_LABELS[value]
    cap = normalize_audio_quality(value)
    return _AUDIO_QUALITY_LABELS.get(cap or "0", "Best Available")


def container_label(value: object) -> str:
    return _CONTAINER_LABELS.get(normalize_container(value), "Auto")


def _codec_prefix(codec: str) -> str:
    normalized = codec.strip().lower()
    return {
        "h264": "avc1",
        "avc": "avc1",
        "avc1": "avc1",
        "h265": "hev1",
        "hevc": "hev1",
        "vp9": "vp9",
        "vp09": "vp9",
        "av1": "av01",
        "av01": "av01",
        "aac": "mp4a",
        "mp4a": "mp4a",
        "mp3": "mp3",
        "opus": "opus",
        "vorbis": "vorbis",
    }.get(normalized, normalized)


# -------------------------------------------------------------------- builder
@dataclass(frozen=True)
class FormatSelection:
    """Result of translating high-level quality choices into yt-dlp options."""

    selector: str
    merge_output_format: str = ""
    audio_only: bool = False
    requires_ffmpeg: bool = False
    summary: str = ""


@dataclass(frozen=True)
class FormatPreferences:
    """High-level inputs from the Format & Quality panel.

    The original fields keep their names and defaults so existing callers and
    saved configurations remain compatible. New controls (frame rate and audio
    quality) are appended to preserve positional construction.
    """

    mode: str = "best"                 # best | video_audio | video_only | audio_only | resolution | custom
    resolution: int | None = None      # maximum height, e.g. 1080
    container: str = ""                # preferred container for merged output
    video_codec: str = ""              # h264/avc | vp9 | av1/av01 | h265/hevc | "" (any)
    audio_codec: str = ""              # aac | mp3 | opus | vorbis | "" (any)
    custom_selector: str = ""
    frame_rate: int | None = None      # maximum frame rate, e.g. 60
    audio_quality: str = ""            # maximum audio bitrate in kbps, "" / "0" = best

    def _normalized(self) -> tuple[int | None, int | None, str, str, str, str]:
        mode = self.mode.strip().lower() or "best"
        resolution = normalize_resolution(self.resolution)
        if mode != "audio_only" and mode not in {"resolution", "video_audio", "video_only", "best"}:
            resolution = normalize_resolution(self.resolution)
        frame_rate = normalize_frame_rate(self.frame_rate)
        video_codec = normalize_video_codec(self.video_codec)
        audio_codec = normalize_audio_codec(self.audio_codec)
        audio_quality = normalize_audio_quality(self.audio_quality)
        container = normalize_container(self.container)
        return resolution, frame_rate, video_codec, audio_codec, audio_quality, container

    def build_selection(self, *, ffmpeg_available: bool = True) -> FormatSelection:
        """Build a complete selection, including merge container and summary."""

        mode = self.mode.strip().lower() or "best"
        resolution, frame_rate, video_codec, audio_codec, audio_quality, container = self._normalized()

        if mode == "custom":
            selector = self.custom_selector.strip() or ("bv*+ba/b" if ffmpeg_available else "b/bv*")
            if not ffmpeg_available and "+" in selector and "/" not in selector:
                selector = "b/bv*"
            return FormatSelection(
                selector=selector,
                merge_output_format=container,
                audio_only=False,
                requires_ffmpeg="+" in selector,
                summary=_describe(
                    mode="custom", resolution=resolution, frame_rate=frame_rate,
                    video_codec=video_codec, audio_codec=audio_codec,
                    audio_quality=audio_quality, container=container,
                    ffmpeg_available=ffmpeg_available, custom=True,
                ),
            )
        if self.custom_selector.strip() and mode != "audio_only":
            # A non-empty custom selector always means an explicit override.
            selector = self.custom_selector.strip()
            return FormatSelection(
                selector=selector,
                merge_output_format=container,
                audio_only=False,
                requires_ffmpeg="+" in selector,
                summary=_describe(
                    mode="custom", resolution=resolution, frame_rate=frame_rate,
                    video_codec=video_codec, audio_codec=audio_codec,
                    audio_quality=audio_quality, container=container,
                    ffmpeg_available=ffmpeg_available, custom=True,
                ),
            )

        if mode == "audio_only":
            selector = _build_audio_selector(audio_codec, audio_quality)
            return FormatSelection(
                selector=selector,
                merge_output_format="",
                audio_only=True,
                requires_ffmpeg=True,
                summary=_describe(
                    mode="audio_only", resolution=resolution, frame_rate=frame_rate,
                    video_codec=video_codec, audio_codec=audio_codec,
                    audio_quality=audio_quality, container=container,
                    ffmpeg_available=ffmpeg_available, custom=False,
                ),
            )

        if mode == "video_only":
            selector = _build_video_only_selector(
                resolution, frame_rate, video_codec, container, ffmpeg_available
            )
            return FormatSelection(
                selector=selector,
                merge_output_format="",
                audio_only=False,
                requires_ffmpeg=False,
                summary=_describe(
                    mode="video_only", resolution=resolution, frame_rate=frame_rate,
                    video_codec=video_codec, audio_codec=audio_codec,
                    audio_quality=audio_quality, container=container,
                    ffmpeg_available=ffmpeg_available, custom=False,
                ),
            )

        selector = _build_video_audio_selector(
            resolution, frame_rate, video_codec, audio_codec, audio_quality, ffmpeg_available
        )
        merge = container if (container and ffmpeg_available) else ""
        return FormatSelection(
            selector=selector,
            merge_output_format=merge,
            audio_only=False,
            requires_ffmpeg="+" in selector,
            summary=_describe(
                mode=mode, resolution=resolution, frame_rate=frame_rate,
                video_codec=video_codec, audio_codec=audio_codec,
                audio_quality=audio_quality, container=container,
                ffmpeg_available=ffmpeg_available, custom=False,
            ),
        )

    def build_selector(self, *, ffmpeg_available: bool = True) -> str:
        """Return a yt-dlp ``-f`` expression for these preferences.

        Every expression starts with the most specific match and falls back
        step-by-step to broader choices. Resolution is always kept as an upper
        bound (yt-dlp naturally picks the best lower available stream), while
        codec/frame-rate/bitrate preferences are relaxed only when unavailable.
        """

        return self.build_selection(ffmpeg_available=ffmpeg_available).selector


def _filter_token(filters: list[str]) -> str:
    return "".join(f"[{item}]" for item in filters if item)


def _video_filters(resolution: int | None, frame_rate: int | None, video_codec: str, container: str = "") -> list[str]:
    filters: list[str] = []
    if resolution:
        filters.append(f"height<={resolution}")
    if frame_rate:
        filters.append(f"fps<={frame_rate}")
    if video_codec:
        filters.append(f"vcodec^={_codec_prefix(video_codec)}")
    if container:
        filters.append(f"ext={container}")
    return filters


def _audio_filters(audio_codec: str, audio_quality: str) -> list[str]:
    filters: list[str] = []
    if audio_codec:
        filters.append(f"acodec^={_codec_prefix(audio_codec)}")
    if audio_quality:
        filters.append(f"abr<={audio_quality}")
    return filters


def _video_variants(
    resolution: int | None,
    frame_rate: int | None,
    video_codec: str,
    container: str = "",
) -> list[list[str]]:
    """Ordered, de-duplicated filter variants from strict to relaxed.

    Resolution is never removed: it is a maximum, not a preference.
    """

    full = _video_filters(resolution, frame_rate, video_codec, container)
    variants: list[list[str]] = [full]

    def add(frame: int | None, codec: str, ext: str = "") -> None:
        candidate = _video_filters(resolution, frame, codec, ext)
        if candidate not in variants:
            variants.append(candidate)

    if container:
        # Relax the container extension first, then the other preferences.
        add(frame_rate, video_codec, "")
    if frame_rate and video_codec:
        add(None, video_codec, "")
        add(frame_rate, "", "")
        add(None, "", "")
    elif frame_rate:
        add(None, video_codec, "")
    elif video_codec:
        add(frame_rate, "", "")
    return variants


def _audio_variants(audio_codec: str, audio_quality: str) -> list[list[str]]:
    """Ordered audio filter variants; baseline (empty filters) is always last."""

    full = _audio_filters(audio_codec, audio_quality)
    variants: list[list[str]] = [full]

    def add(codec: str, quality: str) -> None:
        candidate = _audio_filters(codec, quality)
        if candidate not in variants:
            variants.append(candidate)

    if audio_codec and audio_quality:
        # Keep the bitrate ceiling before dropping it so a preferred codec is
        # tried within the requested bitrate first.
        add(audio_codec, "")
        add("", audio_quality)
    if audio_codec or audio_quality:
        add("", "")
    return variants


def _combined_best_fallbacks(
    resolution: int | None,
    frame_rate: int | None,
    video_codec: str,
    audio_codec: str,
    audio_quality: str,
) -> list[str]:
    optional = [
        ("fps", f"fps<={frame_rate}" if frame_rate else ""),
        ("vc", f"vcodec^={_codec_prefix(video_codec)}" if video_codec else ""),
        ("ac", f"acodec^={_codec_prefix(audio_codec)}" if audio_codec else ""),
        ("aq", f"abr<={audio_quality}" if audio_quality else ""),
    ]
    active = [(key, token) for key, token in optional if token]
    candidates: list[str] = []
    # Start with every optional filter, then drop from least to most important
    # while always keeping the resolution ceiling.
    for keep_count in range(len(active), -1, -1):
        tokens = [token for _, token in active[:keep_count]]
        if resolution:
            tokens.insert(0, f"height<={resolution}")
        candidate = "b" + _filter_token(tokens)
        if candidate not in candidates:
            candidates.append(candidate)
    if resolution:
        # No combined format matched the ceiling; keep the resolution limit
        # and prefer a video-only stream instead of failing completely.
        video_only = "bv*" + _filter_token([f"height<={resolution}"])
        if video_only not in candidates:
            candidates.append(video_only)
    return candidates


def _build_video_audio_selector(
    resolution: int | None,
    frame_rate: int | None,
    video_codec: str,
    audio_codec: str,
    audio_quality: str,
    ffmpeg_available: bool,
) -> str:
    if not ffmpeg_available:
        # Without FFmpeg, separate streams cannot be merged. Select a single
        # combined stream and still honour the resolution ceiling.
        fallbacks = _combined_best_fallbacks(
            resolution, frame_rate, video_codec, audio_codec, audio_quality
        )
        if not resolution and "bv*" not in fallbacks:
            # Best without FFmpeg still needs a fallback for video-only sources.
            fallbacks.append("bv*")
        return "/".join(fallbacks)

    video_variants = _video_variants(resolution, frame_rate, video_codec)
    audio_variants = _audio_variants(audio_codec, audio_quality)
    candidates: list[str] = []
    for video in video_variants:
        for audio in audio_variants:
            candidate = f"bv*{_filter_token(video)}+ba{_filter_token(audio)}"
            if candidate not in candidates:
                candidates.append(candidate)
    for fallback in _combined_best_fallbacks(resolution, frame_rate, video_codec, audio_codec, audio_quality):
        if fallback not in candidates:
            candidates.append(fallback)
    return "/".join(candidates)


def _build_audio_selector(audio_codec: str, audio_quality: str) -> str:
    candidates: list[str] = []
    for filters in _audio_variants(audio_codec, audio_quality):
        candidate = f"ba{_filter_token(filters)}"
        if candidate not in candidates:
            candidates.append(candidate)
    for fallback in ("ba", "b"):
        if fallback not in candidates:
            candidates.append(fallback)
    return "/".join(candidates)


def _build_video_only_selector(
    resolution: int | None,
    frame_rate: int | None,
    video_codec: str,
    container: str,
    ffmpeg_available: bool,
) -> str:
    del ffmpeg_available  # A video-only stream never needs merging.
    candidates: list[str] = []
    for filters in _video_variants(resolution, frame_rate, video_codec, container):
        candidate = f"bv{_filter_token(filters)}"
        if candidate not in candidates:
            candidates.append(candidate)
    combined = "b" + _filter_token([f"height<={resolution}"] if resolution else [])
    if combined not in candidates:
        candidates.append(combined)
    return "/".join(candidates)


def _describe(
    *,
    mode: str,
    resolution: int | None,
    frame_rate: int | None,
    video_codec: str,
    audio_codec: str,
    audio_quality: str,
    container: str,
    ffmpeg_available: bool,
    custom: bool,
) -> str:
    if custom:
        parts = ["Custom selector"]
        if container:
            parts.append(f"{container.upper()} container")
        return " · ".join(parts)

    parts: list[str] = []
    if mode == "audio_only":
        parts.append("Audio only")
        parts.append(
            f"Up to {audio_quality} kbps" if audio_quality else "Best available audio"
        )
        if audio_codec:
            parts.append(audio_codec_label(audio_codec))
        else:
            parts.append("Auto audio codec")
        return " · ".join(parts)

    if mode == "video_only":
        parts.append("Video only")
    if resolution:
        parts.append(f"Up to {resolution_label(resolution)}")
    else:
        parts.append("Best available resolution")
    if frame_rate:
        parts.append(f"Up to {frame_rate} FPS")
    if video_codec:
        parts.append(video_codec_label(video_codec))
    else:
        parts.append("Auto video codec")
    if mode != "video_only":
        if audio_quality:
            parts.append(f"Audio up to {audio_quality} kbps")
        else:
            parts.append("Best available audio")
        if audio_codec:
            parts.append(audio_codec_label(audio_codec))
        else:
            parts.append("Auto audio codec")
    if container:
        parts.append(f"{container.upper()} container")
    elif mode != "video_only" and ffmpeg_available:
        parts.append("Auto container")
    return " · ".join(parts)


def format_selector_for_format_id(
    format_info: object,
    *,
    ffmpeg_available: bool = True,
) -> str:
    """Build a selector from a row in the inspected formats table.

    Accepts either a raw yt-dlp format dictionary or a ``FormatInfo``. This is
    kept as a public compatibility wrapper around :func:`exact_format_selector`.
    """

    return exact_format_selector(format_info, ffmpeg_available=ffmpeg_available)


def audio_format_requires_ffmpeg(audio_format: str) -> bool:
    return audio_format.strip().lower() in FFMPEG_REQUIRED_AUDIO_FORMATS


def supports_embedded_thumbnail(audio_format: str) -> bool:
    """Whether yt-dlp can embed cover art for this extracted audio format."""

    return audio_format.strip().lower() in EMBEDDABLE_AUDIO_FORMATS


def normalize_audio_format(value: str) -> str:
    cleaned = value.strip().lower()
    return cleaned if cleaned else "best"


# ------------------------------------------------------- dynamic format catalog
@dataclass(frozen=True)
class FormatChoice:
    """One selectable quality/format option derived from inspected formats.

    ``key`` is stable across refreshes (for example ``height:1080`` or
    ``format:137``) so the UI can preserve a selection when possible and fall
    back to ``best`` when a format disappears.
    """

    key: str
    category: str                    # best | video | audio | other
    label: str
    selector: str
    detail: str = ""
    height: int | None = None
    fps: float | None = None
    vcodec: str = ""
    acodec: str = ""
    ext: str = ""
    filesize: int | None = None
    bitrate: float | None = None
    dynamic_range: str = ""
    format_id: str = ""
    media_kind: str = ""             # combined | video_only | audio_only | unknown
    requires_ffmpeg: bool = False


@dataclass(frozen=True)
class FormatCatalog:
    """Quality choices grouped from the formats reported by yt-dlp."""

    choices: tuple[FormatChoice, ...] = ()

    def choice_for_key(self, key: str | None) -> FormatChoice | None:
        if not key:
            return None
        for choice in self.choices:
            if choice.key == key:
                return choice
        return None

    def resolve(self, key: str | None) -> tuple[FormatChoice | None, bool]:
        """Return ``(choice, fell_back)``, falling back to Best available."""

        found = self.choice_for_key(key)
        if found is not None:
            return found, False
        best = self.choice_for_key("best")
        if best is None and self.choices:
            best = self.choices[0]
        return best, bool(key and key != "best" and best is not None)

    @property
    def default_choice(self) -> FormatChoice | None:
        return self.choice_for_key("best") or (self.choices[0] if self.choices else None)

    @property
    def video_choices(self) -> tuple[FormatChoice, ...]:
        return tuple(choice for choice in self.choices if choice.category == "video")

    @property
    def audio_choice(self) -> FormatChoice | None:
        for choice in self.choices:
            if choice.category == "audio":
                return choice
        return None

    @property
    def other_choices(self) -> tuple[FormatChoice, ...]:
        return tuple(choice for choice in self.choices if choice.category == "other")

    @property
    def available_heights(self) -> tuple[int, ...]:
        return tuple(choice.height for choice in self.video_choices if choice.height)

    @property
    def is_empty(self) -> bool:
        return not self.choices


def _attr(source: object, name: str, default: object = None) -> object:
    if isinstance(source, dict):
        return source.get(name, default)
    return getattr(source, name, default)


def _int_value(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = int(float(str(value).strip()))
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number > 0 else None


def _float_value(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number > 0 else None


def _text_value(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _friendly_video_codec(raw: str) -> str:
    lowered = raw.lower()
    if not lowered or lowered in {"none", "unknown"}:
        return ""
    if lowered.startswith(("avc", "h264", "x264")):
        return "H.264"
    if lowered.startswith(("hev", "hvc", "h265", "hevc", "x265")):
        return "H.265"
    if lowered.startswith(("vp9", "vp09")):
        return "VP9"
    if lowered.startswith(("av01", "av1")):
        return "AV1"
    if lowered.startswith(("vp8", "vp08")):
        return "VP8"
    return raw.split(".", 1)[0].upper()


def _friendly_audio_codec(raw: str) -> str:
    lowered = raw.lower()
    if not lowered or lowered in {"none", "unknown"}:
        return ""
    if lowered.startswith(("mp4a", "aac")):
        return "AAC"
    if lowered.startswith("opus"):
        return "Opus"
    if lowered.startswith(("mp3", "mpga")):
        return "MP3"
    if lowered.startswith(("vorbis", "ogg")):
        return "Vorbis"
    if lowered.startswith("flac"):
        return "FLAC"
    return raw.split(".", 1)[0].upper()


def _human_size(value: float | None) -> str:
    if not value or value <= 0:
        return ""
    size = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return ""


def _format_kind(has_video: bool, has_audio: bool) -> str:
    if has_video and has_audio:
        return "combined"
    if has_video:
        return "video_only"
    if has_audio:
        return "audio_only"
    return "unknown"


def _format_label(kind: str) -> str:
    return {
        "combined": "Video + audio",
        "video_only": "Video only",
        "audio_only": "Audio only",
        "unknown": "Format",
    }.get(kind, "Format")


def _count_label(count: int, noun: str) -> str:
    return f"{noun} {count}"


def build_format_detail(
    *,
    height: int | None = None,
    fps: float | None = None,
    vcodec: str = "",
    acodec: str = "",
    ext: str = "",
    filesize: int | None = None,
    bitrate: float | None = None,
    dynamic_range: str = "",
    label: str = "",
) -> str:
    """Readable metadata summary for a quality option or concrete format."""

    parts: list[str] = []
    if label:
        parts.append(label)
    if height:
        parts.append(f"{height}p")
    if fps:
        parts.append(f"{fps:g} FPS")
    if vcodec:
        parts.append(_friendly_video_codec(vcodec) or vcodec)
    if acodec:
        converted = _friendly_audio_codec(acodec)
        if converted:
            parts.append(converted)
    if ext:
        parts.append(ext.upper())
    if bitrate:
        parts.append(f"{bitrate:.0f} kbps")
    if filesize:
        size = _human_size(filesize)
        if size:
            parts.append(size)
    if dynamic_range and dynamic_range.lower() not in {"sdr", "none"}:
        parts.append(dynamic_range)
    return " · ".join(dict.fromkeys(part for part in parts if part))


def format_choice_summary(choice: FormatChoice | None) -> str:
    if choice is None:
        return "No format selected"
    if choice.detail:
        return f"{choice.label} — {choice.detail}"
    return choice.label


def exact_format_selector(
    format_info: object,
    *,
    ffmpeg_available: bool = True,
    audio_available: bool = True,
) -> str:
    """Selector for one concrete inspected format id, with graceful fallback."""

    format_id = _text_value(_attr(format_info, "format_id", ""))
    if not format_id:
        return "bv*+ba/b" if ffmpeg_available else "b/bv*"
    vcodec = _text_value(_attr(format_info, "vcodec", "none"))
    acodec = _text_value(_attr(format_info, "acodec", "none"))
    resolution = _text_value(_attr(format_info, "resolution", ""))
    resolution_height = (
        _height_from_resolution(resolution)
        if resolution and "audio" not in resolution.lower()
        else None
    )
    has_video = (
        vcodec.lower() not in {"", "none", "unknown"}
        or _int_value(_attr(format_info, "height")) is not None
        or _int_value(_attr(format_info, "width")) is not None
        or resolution_height is not None
    )
    has_audio = acodec.lower() not in {"", "none", "unknown"}
    if has_video and has_audio:
        fallback = "bv*+ba/b" if ffmpeg_available else "b"
        return f"{format_id}/{fallback}"
    if has_video:
        if ffmpeg_available and audio_available:
            return f"{format_id}+ba/{format_id}/bv*+ba/b"
        return f"{format_id}/b"
    if has_audio:
        return f"{format_id}/ba/b"
    return f"{format_id}/b"


def _height_from_resolution(text: str) -> int | None:
    lowered = text.strip().lower()
    if "x" in lowered:
        _, _, tail = lowered.partition("x")
        digits = "".join(ch for ch in tail if ch.isdigit())
        value = _int_value(digits)
        if value:
            return value
    digits = "".join(ch for ch in lowered if ch.isdigit())
    return _int_value(digits)


def _format_raw_value(item: object, key: str) -> object:
    raw = item if isinstance(item, dict) else _attr(item, "raw", None)
    if isinstance(raw, dict):
        return raw.get(key)
    return _attr(item, key, None)


def build_format_catalog(
    formats: object,
    *,
    ffmpeg_available: bool = True,
) -> FormatCatalog:
    """Group yt-dlp formats into Best, Video, Audio-only and Other options.

    Resolution groups are derived only from heights actually present in
    ``formats``; nothing is hardcoded. Duplicate heights with different
    codecs/FPS collapse into one resolution group (showing the best variant's
    metadata), while every concrete format remains selectable under Other.
    """

    items: list[object] = list(formats or [])  # type: ignore[arg-type]
    parsed: list[dict[str, object]] = []
    for index, item in enumerate(items):
        vcodec = _text_value(_attr(item, "vcodec", "none")) or "none"
        acodec = _text_value(_attr(item, "acodec", "none")) or "none"
        height = _int_value(_attr(item, "height"))
        width = _int_value(_attr(item, "width"))
        fps = _float_value(_attr(item, "fps"))
        abr = _float_value(_attr(item, "abr"))
        vbr = _float_value(_attr(item, "vbr"))
        tbr = _float_value(_attr(item, "tbr"))
        filesize = _int_value(_attr(item, "filesize"))
        format_id = _text_value(_attr(item, "format_id", ""))
        ext = _text_value(_attr(item, "ext", "")).lower()
        dynamic_range = _text_value(_attr(item, "dynamic_range", ""))
        if not dynamic_range:
            dynamic_range = _text_value(_format_raw_value(item, "dynamic_range"))
        resolution = _text_value(_attr(item, "resolution", ""))
        if not height and resolution:
            height = _height_from_resolution(resolution) if "audio" not in resolution.lower() else None
        if filesize is None:
            filesize = _int_value(_format_raw_value(item, "filesize_approx"))
        has_video = vcodec.lower() not in {"", "none", "unknown"} or height is not None or width is not None
        has_audio = acodec.lower() not in {"", "none", "unknown"}
        kind = _format_kind(has_video, has_audio)
        parsed.append({
            "index": index,
            "format_id": format_id,
            "ext": ext,
            "height": height,
            "width": width,
            "fps": fps,
            "vcodec": "" if vcodec.lower() in {"none", "unknown"} else vcodec,
            "acodec": "" if acodec.lower() in {"none", "unknown"} else acodec,
            "abr": abr,
            "vbr": vbr,
            "tbr": tbr,
            "bitrate": abr or tbr or vbr,
            "filesize": filesize,
            "dynamic_range": dynamic_range,
            "resolution": resolution,
            "has_video": has_video,
            "has_audio": has_audio,
            "kind": kind,
            "raw": item,
        })
    if not parsed:
        return FormatCatalog()

    video_items = [item for item in parsed if item["has_video"] and item["height"]]
    video_only_items = [item for item in parsed if item["kind"] == "video_only"]
    any_audio_items = [item for item in parsed if item["has_audio"]]
    any_video_items = [item for item in parsed if item["has_video"]]
    has_video = bool(any_video_items)
    has_audio = bool(any_audio_items)

    choices: list[FormatChoice] = []

    # Best available metadata describes the top video stream (or audio stream
    # for audio-only media). The selector itself stays simple and robust.
    top_video = max(
        video_items or any_video_items or parsed,
        key=lambda item: (
            item["height"] or 0,
            item["fps"] or 0,
            item["bitrate"] or 0,
            item["filesize"] or 0,
        ),
        default=None,
    )
    best_detail = ""
    if top_video is not None:
        best_detail = build_format_detail(
            height=top_video["height"],
            fps=top_video["fps"],
            vcodec=str(top_video["vcodec"]),
            acodec=str(top_video["acodec"]),
            ext=str(top_video["ext"]),
            filesize=top_video["filesize"],
            bitrate=top_video["bitrate"],
            dynamic_range=str(top_video["dynamic_range"]),
        )
        if not has_audio:
            best_detail = " · ".join(part for part in (best_detail, "No audio stream detected") if part)
    if ffmpeg_available:
        if has_video and has_audio:
            best_selector = "bv*+ba/b"
        elif has_video:
            best_selector = "bv*/b"
        elif has_audio:
            best_selector = "ba/b"
        else:
            best_selector = "b"
    elif has_video:
        best_selector = "b/bv*"
    elif has_audio:
        best_selector = "ba/b"
    else:
        best_selector = "b"
    choices.append(FormatChoice(
        key="best",
        category="best",
        label="Best Available",
        selector=best_selector,
        detail=best_detail,
        height=top_video["height"] if top_video and top_video["height"] else None,
        fps=top_video["fps"] if top_video else None,
        vcodec=str(top_video["vcodec"]) if top_video else "",
        acodec=str(top_video["acodec"]) if top_video else "",
        ext=str(top_video["ext"]) if top_video else "",
        filesize=top_video["filesize"] if top_video else None,
        bitrate=top_video["bitrate"] if top_video else None,
        dynamic_range=str(top_video["dynamic_range"]) if top_video else "",
        media_kind=str(top_video["kind"]) if top_video else "",
        requires_ffmpeg=bool(video_only_items and any_audio_items),
    ))

    # Video resolution choices: only heights present in the metadata, highest
    # first. At each height pick the best stream for its detail metadata.
    heights = sorted({int(item["height"]) for item in video_items if item["height"]}, reverse=True)
    for height in heights:
        variants = [item for item in video_items if item["height"] == height]
        best = max(
            variants,
            key=lambda item: (
                (1 if item["has_audio"] else 0) if not ffmpeg_available else 0,
                item["fps"] or 0,
                item["bitrate"] or 0,
                item["filesize"] or 0,
                1 if item["has_audio"] else 0,
                str(item["format_id"]),
            ),
        )
        if ffmpeg_available:
            selector = (
                f"bv*[height<={height}]+ba/b[height<={height}]/bv*[height<={height}]"
            )
        else:
            selector = f"b[height<={height}]/bv*[height<={height}]"
        detail = build_format_detail(
            fps=best["fps"],
            vcodec=str(best["vcodec"]),
            acodec=str(best["acodec"]),
            ext=str(best["ext"]),
            filesize=best["filesize"],
            bitrate=best["bitrate"],
            dynamic_range=str(best["dynamic_range"]),
        )
        if not has_audio:
            detail = " · ".join(part for part in (detail, "No audio stream detected") if part)
        choices.append(FormatChoice(
            key=f"height:{height}",
            category="video",
            label=f"{height}p",
            selector=selector,
            detail=detail,
            height=height,
            fps=best["fps"],
            vcodec=str(best["vcodec"]),
            acodec=str(best["acodec"]),
            ext=str(best["ext"]),
            filesize=best["filesize"],
            bitrate=best["bitrate"],
            dynamic_range=str(best["dynamic_range"]),
            media_kind=str(best["kind"]),
            requires_ffmpeg=bool(
                any(item["kind"] == "video_only" for item in variants)
                and any_audio_items
            ),
        ))

    # Audio-only group exists only when an audio stream is actually offered.
    if any_audio_items:
        best_audio = max(
            any_audio_items,
            key=lambda item: (
                1 if item["kind"] == "audio_only" else 0,
                item["bitrate"] or 0,
                item["filesize"] or 0,
            ),
        )
        audio_detail = build_format_detail(
            acodec=str(best_audio["acodec"]),
            ext=str(best_audio["ext"]),
            filesize=best_audio["filesize"],
            bitrate=best_audio["bitrate"],
        )
        choices.append(FormatChoice(
            key="audio",
            category="audio",
            label="Audio only",
            selector="ba/b",
            detail=audio_detail,
            acodec=str(best_audio["acodec"]),
            ext=str(best_audio["ext"]),
            filesize=best_audio["filesize"],
            bitrate=best_audio["bitrate"],
            media_kind="audio_only",
            requires_ffmpeg=False,
        ))

    # Concrete formats for "Other available formats", including duplicate
    # resolutions that differ by codec/FPS or container.
    def other_sort_key(item: dict[str, object]) -> tuple[object, ...]:
        sort_height = item["height"] or 0
        sort_kind = 0 if item["has_video"] else 1
        return (
            sort_kind,
            -int(sort_height),
            -(item["fps"] or 0),
            -(item["bitrate"] or 0),
            -(item["filesize"] or 0),
            str(item["format_id"]),
            int(item["index"]),
        )

    seen_other: set[str] = set()
    for item in sorted(parsed, key=other_sort_key):
        format_id = str(item["format_id"])
        if not format_id:
            continue
        key = f"format:{format_id}"
        if key in seen_other:
            continue
        seen_other.add(key)
        kind = str(item["kind"])
        label = f"{format_id} · {_format_label(kind)}"
        detail = build_format_detail(
            height=item["height"],
            fps=item["fps"],
            vcodec=str(item["vcodec"]),
            acodec=str(item["acodec"]),
            ext=str(item["ext"]),
            filesize=item["filesize"],
            bitrate=item["bitrate"],
            dynamic_range=str(item["dynamic_range"]),
        )
        if not detail:
            detail = _format_label(kind)
        selector = exact_format_selector(
            {
                "format_id": format_id,
                "vcodec": item["vcodec"] or "none",
                "acodec": item["acodec"] or "none",
                "height": item["height"],
                "width": item["width"],
                "resolution": item["resolution"],
            },
            ffmpeg_available=ffmpeg_available,
            audio_available=has_audio,
        )
        requires_ffmpeg = bool(kind == "video_only" and any_audio_items)
        choices.append(FormatChoice(
            key=key,
            category="other",
            label=label,
            selector=selector,
            detail=detail,
            height=item["height"],
            fps=item["fps"],
            vcodec=str(item["vcodec"]),
            acodec=str(item["acodec"]),
            ext=str(item["ext"]),
            filesize=item["filesize"],
            bitrate=item["bitrate"],
            dynamic_range=str(item["dynamic_range"]),
            format_id=format_id,
            media_kind=kind,
            requires_ffmpeg=requires_ffmpeg,
        ))

    return FormatCatalog(choices=tuple(choices))
