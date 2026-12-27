"""yt-dlp format-selector construction and option validation.

Pure functions so they can be unit-tested without Qt or a running yt-dlp.
"""

from __future__ import annotations

from dataclasses import dataclass

# Audio formats where yt-dlp's --embed-thumbnail post-processor can add cover
# art without re-encoding. Values are as passed to ``--audio-format``.
EMBEDDABLE_AUDIO_FORMATS: frozenset[str] = frozenset({"mp3", "m4a", "opus", "flac"})

# Post-processing features that require FFmpeg/FFprobe.
FFMPEG_REQUIRED_AUDIO_FORMATS: frozenset[str] = frozenset({"mp3", "m4a", "flac", "wav", "opus", "aac", "vorbis", "alac"})
FFMPEG_REQUIRED_CONTAINERS: frozenset[str] = frozenset({"mp4", "mkv", "webm", "mov", "avi", "flv"})


@dataclass(frozen=True)
class FormatPreferences:
    """High-level inputs from the New Download format panel."""

    mode: str = "best"                 # best | video_audio | video_only | audio_only | resolution | custom
    resolution: int | None = None      # max height, e.g. 1080
    container: str = ""                # preferred container for merged output / format filtering
    video_codec: str = ""              # avc1/h264 | vp9 | av01/av1 | "" (any)
    audio_codec: str = ""              # aac | mp3 | opus | vorbis | "" (any)
    custom_selector: str = ""

    def build_selector(self) -> str:
        """Return a yt-dlp ``-f`` expression for this preset.

        The expressions intentionally include ``/best`` fallbacks so that a
        download still works when a site does not offer the requested codec or
        container. The user can always replace the expression with a custom
        selector, or pick an exact format ID from the inspected list.
        """

        if self.mode == "audio_only":
            return "bestaudio/best"
        if self.mode == "custom":
            return self.custom_selector.strip() or "bestvideo*+bestaudio/best"
        if self.mode == "best":
            return "bestvideo*+bestaudio/best"

        video_filters: list[str] = []
        if self.video_codec:
            video_filters.append(f"vcodec^={_codec_prefix(self.video_codec)}")
        if self.mode in {"video_audio", "resolution"} and self.resolution:
            video_filters.append(f"height<=?{int(self.resolution)}")

        audio_filters: list[str] = []
        if self.audio_codec:
            audio_filters.append(f"acodec^={_codec_prefix(self.audio_codec)}")

        video = "bestvideo" + "".join(f"[{flt}]" for flt in video_filters)
        audio = "bestaudio" + "".join(f"[{flt}]" for flt in audio_filters)

        if self.mode == "video_only":
            video_only = video + "/best"
            if self.container:
                video_only = f"{video}[ext={self.container}]/{video}/best[ext={self.container}]/best"
            return video_only

        combined = f"{video}+{audio}"
        if self.mode == "resolution":
            fallback = f"best[height<=?{int(self.resolution)}]"
            if self.video_codec:
                fallback = f"best[height<=?{int(self.resolution)}][vcodec^={_codec_prefix(self.video_codec)}]/{fallback}"
            return f"{combined}/{fallback}/best"
        # video_audio: no hard resolution cap unless explicitly selected.
        return f"{combined}/bestvideo+bestaudio/best"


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


def format_selector_for_format_id(format_info: dict[str, object]) -> str:
    """Build a selector from a row in the inspected formats table.

    * combined A/V format -> exact format id with best fallback
    * video-only format -> that video + best matching audio (or best audio)
    * audio-only format -> that audio, plus best fallback
    """

    format_id = str(format_info.get("format_id") or "").strip()
    if not format_id:
        return "bestvideo*+bestaudio/best"
    vcodec = str(format_info.get("vcodec") or "none")
    acodec = str(format_info.get("acodec") or "none")
    has_video = vcodec.lower() != "none"
    has_audio = acodec.lower() != "none"
    if has_video and has_audio:
        return f"{format_id}+bestaudio/{format_id}"
    if has_video and not has_audio:
        return f"{format_id}+bestaudio/{format_id}"
    if has_audio and not has_video:
        return f"{format_id}/bestaudio/best"
    return format_id


def audio_format_requires_ffmpeg(audio_format: str) -> bool:
    return audio_format.strip().lower() in FFMPEG_REQUIRED_AUDIO_FORMATS


def supports_embedded_thumbnail(audio_format: str) -> bool:
    """Whether yt-dlp can embed cover art for this extracted audio format."""

    return audio_format.strip().lower() in EMBEDDABLE_AUDIO_FORMATS


def normalize_audio_format(value: str) -> str:
    cleaned = value.strip().lower()
    return cleaned if cleaned else "best"
