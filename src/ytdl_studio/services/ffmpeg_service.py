"""FFmpeg / FFprobe discovery and capability inspection."""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from ytdl_studio.core.config import BUNDLED_FFMPEG_NAMES, BUNDLED_FFPROBE_NAMES
from ytdl_studio.core.exceptions import YtdlStudioError
from ytdl_studio.engine.process_manager import ProcessManager
from ytdl_studio.engine.version_manager import is_executable_file

logger = logging.getLogger(__name__)

# Which FFmpeg audio encoders can satisfy each --audio-format value.
AUDIO_FORMAT_ENCODERS: dict[str, frozenset[str]] = {
    "mp3": frozenset({"libmp3lame", "libshine", "mp3"}),
    "m4a": frozenset({"aac"}),
    "aac": frozenset({"aac"}),
    "flac": frozenset({"flac"}),
    "wav": frozenset({"pcm_s16le", "pcm_s24le", "pcm_s32le"}),
    "opus": frozenset({"libopus", "opus"}),
    "vorbis": frozenset({"libvorbis", "vorbis"}),
    "alac": frozenset({"alac"}),
}

_ENCODER_LINE_RE = re.compile(r"^\s*A\S*\s+(\S+)\s+", re.MULTILINE)
_VERSION_RE = re.compile(r"^(?:ffmpeg|ffprobe) version (\S+)", re.IGNORECASE)


@dataclass(frozen=True)
class FFmpegInfo:
    ffmpeg_path: Path | None = None
    ffprobe_path: Path | None = None
    ffmpeg_version: str = ""
    ffprobe_version: str = ""
    available: bool = False
    ffprobe_available: bool = False
    source: str = "missing"
    error: str = ""
    audio_encoders: frozenset[str] = frozenset()

    @property
    def status_label(self) -> str:
        if not self.available:
            return "FFmpeg not found"
        label = f"FFmpeg {self.ffmpeg_version or 'detected'}"
        if not self.ffprobe_available:
            label += " · FFprobe missing"
        return label

    @property
    def detail_label(self) -> str:
        if not self.available:
            return self.error or "FFmpeg is required for merging, conversion, embedding, and SponsorBlock removal."
        parts = [f"FFmpeg {self.ffmpeg_version or 'unknown version'}", str(self.ffmpeg_path)]
        if self.ffprobe_available:
            parts.append(f"FFprobe {self.ffprobe_version or 'detected'}")
        else:
            parts.append("FFprobe not found")
        return " · ".join(parts)

    @property
    def program(self) -> str:
        return str(self.ffmpeg_path) if self.ffmpeg_path else ""

    def supports_audio_format(self, audio_format: str) -> bool:
        """Whether yt-dlp can convert audio to this format with this FFmpeg."""

        fmt = audio_format.strip().lower()
        if not self.available:
            return False
        if not fmt or fmt == "best":
            return True
        required = AUDIO_FORMAT_ENCODERS.get(fmt)
        if required is None:
            return True  # yt-dlp accepts extra format expressions; let FFmpeg decide.
        if not self.audio_encoders:
            return True  # Encoder list could not be inspected; do not falsely block.
        return bool(required & self.audio_encoders)

    def support_map(self) -> dict[str, bool]:
        return {fmt: self.supports_audio_format(fmt) for fmt in (*AUDIO_FORMAT_ENCODERS.keys(), "best")}


def parse_ffmpeg_version(first_line: str) -> str:
    line = (first_line or "").strip()
    match = _VERSION_RE.match(line)
    if match:
        return match.group(1)
    return line[:60]


def parse_audio_encoders(text: str) -> frozenset[str]:
    return frozenset(_ENCODER_LINE_RE.findall(text or ""))


def _bundle_roots() -> list[Path]:
    roots: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        roots.extend([Path(meipass), Path(meipass) / "bin", Path(meipass) / "ffmpeg"])
    exe_dir = Path(sys.executable).resolve().parent
    roots.extend([exe_dir, exe_dir / "bin", exe_dir / "ffmpeg"])
    if not getattr(sys, "frozen", False):
        project = Path(__file__).resolve().parents[3]
        roots.extend([project / "bin", project / "vendor", project / "vendor" / "ffmpeg"])
    # Preserve order, drop duplicates.
    unique: list[Path] = []
    for root in roots:
        if root not in unique:
            unique.append(root)
    return unique


def ffmpeg_candidates(configured: str = "") -> list[tuple[Path, str]]:
    configured = configured.strip()
    if configured:
        path = Path(configured).expanduser()
        if not path.is_absolute() and len(path.parts) == 1:
            found = shutil.which(configured)
            if found:
                return [(Path(found), "configured")]
        return [(path, "configured")]
    candidates: list[tuple[Path, str]] = []
    seen: set[str] = set()
    for root in _bundle_roots():
        for name in BUNDLED_FFMPEG_NAMES:
            path = root / name
            if path.exists() and str(path).lower() not in seen:
                seen.add(str(path).lower())
                candidates.append((path, "bundled"))
    for name in ("ffmpeg", "ffmpeg.exe"):
        found = shutil.which(name)
        if found:
            path = Path(found)
            if str(path).lower() not in seen:
                candidates.append((path, "path"))
            break
    return candidates


def ffprobe_candidates(configured_ffprobe: str, ffmpeg_path: Path) -> list[tuple[Path, str]]:
    configured = configured_ffprobe.strip()
    if configured:
        path = Path(configured).expanduser()
        if not path.is_absolute() and len(path.parts) == 1:
            found = shutil.which(configured)
            if found:
                return [(Path(found), "configured")]
        return [(path, "configured")]
    candidates: list[tuple[Path, str]] = []
    seen: set[str] = set()
    for name in BUNDLED_FFPROBE_NAMES:
        sibling = ffmpeg_path.parent / name
        if sibling.exists() and str(sibling).lower() not in seen:
            seen.add(str(sibling).lower())
            candidates.append((sibling, "sibling"))
    for root in _bundle_roots():
        for name in BUNDLED_FFPROBE_NAMES:
            path = root / name
            if path.exists() and str(path).lower() not in seen:
                seen.add(str(path).lower())
                candidates.append((path, "bundled"))
    for name in ("ffprobe", "ffprobe.exe"):
        found = shutil.which(name)
        if found:
            path = Path(found)
            if str(path).lower() not in seen:
                candidates.append((path, "path"))
            break
    return candidates


class FFmpegService(QObject):
    """Asynchronously detects FFmpeg/FFprobe and exposes their capabilities."""

    changed = Signal()

    def __init__(self, process_manager: ProcessManager, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._pm = process_manager
        self._info = FFmpegInfo(error="FFmpeg detection has not run yet.")
        self._configured_ffmpeg = ""
        self._configured_ffprobe = ""
        self._generation = 0
        self._probing = False
        self._probe_keys: set[str] = set()
        self._state: dict[str, object] = {}

    @property
    def info(self) -> FFmpegInfo:
        return self._info

    @property
    def is_probing(self) -> bool:
        return self._probing

    def set_info_for_testing(self, info: FFmpegInfo) -> None:
        self._info = info
        self.changed.emit()

    def refresh(self, configured_ffmpeg: str = "", configured_ffprobe: str = "") -> None:
        self._configured_ffmpeg = configured_ffmpeg.strip()
        self._configured_ffprobe = configured_ffprobe.strip()
        self._generation += 1
        generation = self._generation
        for key in list(self._probe_keys):
            self._pm.terminate(key, grace_ms=400)
        self._probe_keys.clear()
        self._probing = True
        candidates = ffmpeg_candidates(self._configured_ffmpeg)
        self._state = {"candidates": candidates, "errors": [], "generation": generation}
        self._try_ffmpeg(generation, 0)

    def _try_ffmpeg(self, generation: int, index: int) -> None:
        if generation != self._generation:
            return
        candidates: list[tuple[Path, str]] = self._state.get("candidates", [])  # type: ignore[assignment]
        errors: list[str] = self._state.get("errors", [])  # type: ignore[assignment]
        if index >= len(candidates):
            message = "; ".join(errors) if errors else (
                "FFmpeg was not found. Install FFmpeg/FFprobe or set their paths in Settings → Dependencies. "
                "You can still download a single combined format without FFmpeg."
            )
            self._finish(FFmpegInfo(error=message), generation)
            return
        path, source = candidates[index]
        if not path.exists() or not path.is_file():
            errors.append(f"FFmpeg not found at {path}")
            self._try_ffmpeg(generation, index + 1)
            return
        if not is_executable_file(path):
            errors.append(f"FFmpeg file is not executable: {path}")
            self._try_ffmpeg(generation, index + 1)
            return
        key = f"ffmpeg:version:{generation}:{index}"
        self._probe_keys.add(key)
        stdout: list[str] = []
        stderr: list[str] = []
        try:
            proc = self._pm.start(key, str(path), ["-version"], timeout_ms=5000)
        except (YtdlStudioError, OSError, RuntimeError, ValueError, TypeError) as exc:
            errors.append(f"Could not start FFmpeg at {path}: {exc}")
            self._try_ffmpeg(generation, index + 1)
            return

        def on_line(stream: str, text: str) -> None:
            (stdout if stream == "stdout" else stderr).append(text)

        def on_finished(code: int, status: str) -> None:
            self._probe_keys.discard(key)
            if generation != self._generation:
                return
            if code != 0 or not stdout:
                detail = " ".join(stderr).strip()
                errors.append(f"{path} failed version check (exit {code}){': ' + detail if detail else ''}")
                self._try_ffmpeg(generation, index + 1)
                return
            version = parse_ffmpeg_version(stdout[0])
            self._state.update({"ffmpeg_path": path, "ffmpeg_source": source, "ffmpeg_version": version})
            self._probe_ffprobe(generation, path)

        proc.line.connect(on_line)
        proc.finished.connect(on_finished)

    def _probe_ffprobe(self, generation: int, ffmpeg_path: Path) -> None:
        if generation != self._generation:
            return
        candidates = ffprobe_candidates(self._configured_ffprobe, ffmpeg_path)
        ffprobe: Path | None = None
        for candidate, source in candidates:
            if candidate.exists() and candidate.is_file() and is_executable_file(candidate):
                ffprobe = candidate
                break
        self._state["ffprobe_path"] = ffprobe
        self._state["pending"] = 1 if ffprobe is None else 2
        self._state["ffprobe_version"] = ""
        self._state["encoders"] = frozenset()
        self._start_encoders_probe(generation, ffmpeg_path)
        if ffprobe is not None:
            self._start_ffprobe_probe(generation, ffprobe)

    def _start_encoders_probe(self, generation: int, ffmpeg_path: Path) -> None:
        key = f"ffmpeg:encoders:{generation}"
        self._probe_keys.add(key)
        stdout: list[str] = []
        try:
            proc = self._pm.start(key, str(ffmpeg_path), ["-hide_banner", "-encoders"], timeout_ms=6000)
        except (YtdlStudioError, OSError, RuntimeError, ValueError, TypeError):
            self._component_done(generation, key)
            return

        def on_line(stream: str, text: str) -> None:
            if stream == "stdout":
                stdout.append(text)

        def on_finished(code: int, status: str) -> None:
            if generation == self._generation and code == 0:
                self._state["encoders"] = parse_audio_encoders("\n".join(stdout))
            self._component_done(generation, key)

        proc.line.connect(on_line)
        proc.finished.connect(on_finished)

    def _start_ffprobe_probe(self, generation: int, ffprobe_path: Path) -> None:
        key = f"ffmpeg:ffprobe:{generation}"
        self._probe_keys.add(key)
        stdout: list[str] = []
        try:
            proc = self._pm.start(key, str(ffprobe_path), ["-version"], timeout_ms=5000)
        except (YtdlStudioError, OSError, RuntimeError, ValueError, TypeError):
            self._component_done(generation, key)
            return

        def on_line(stream: str, text: str) -> None:
            if stream == "stdout":
                stdout.append(text)

        def on_finished(code: int, status: str) -> None:
            if generation == self._generation and code == 0 and stdout:
                self._state["ffprobe_version"] = parse_ffmpeg_version(stdout[0])
            self._component_done(generation, key)

        proc.line.connect(on_line)
        proc.finished.connect(on_finished)

    def _component_done(self, generation: int, key: str) -> None:
        self._probe_keys.discard(key)
        if generation != self._generation:
            return
        remaining = int(self._state.get("pending", 1)) - 1
        self._state["pending"] = remaining
        if remaining > 0:
            return
        ffmpeg_path: Path = self._state["ffmpeg_path"]  # type: ignore[assignment]
        ffprobe_path: Path | None = self._state.get("ffprobe_path")  # type: ignore[assignment]
        info = FFmpegInfo(
            ffmpeg_path=ffmpeg_path,
            ffprobe_path=ffprobe_path,
            ffmpeg_version=str(self._state.get("ffmpeg_version", "")),
            ffprobe_version=str(self._state.get("ffprobe_version", "")),
            available=True,
            ffprobe_available=bool(ffprobe_path and self._state.get("ffprobe_version")),
            source=str(self._state.get("ffmpeg_source", "path")),
            error="" if ffprobe_path else "FFprobe was not found; some media processing features may be unavailable.",
            audio_encoders=self._state.get("encoders", frozenset()),  # type: ignore[arg-type]
        )
        self._finish(info, generation)

    def _finish(self, info: FFmpegInfo, generation: int) -> None:
        if generation != self._generation:
            return
        self._info = info
        self._probing = False
        if info.available:
            logger.info("FFmpeg detected: %s at %s", info.ffmpeg_version, info.ffmpeg_path)
        else:
            logger.info("FFmpeg not available: %s", info.error)
        self.changed.emit()


def _run_sync(args: list[str], timeout: float = 5.0) -> tuple[int, str, str]:
    try:
        completed = subprocess.run(args, capture_output=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return -1, "", str(exc)
    return (
        completed.returncode,
        completed.stdout.decode("utf-8", errors="replace"),
        completed.stderr.decode("utf-8", errors="replace"),
    )


def detect_ffmpeg_sync(configured_ffmpeg: str = "", configured_ffprobe: str = "") -> FFmpegInfo:
    """Blocking detection helper for tests and headless tooling."""

    errors: list[str] = []
    for path, source in ffmpeg_candidates(configured_ffmpeg):
        if not path.is_file() or not is_executable_file(path):
            errors.append(f"FFmpeg not found or not executable: {path}")
            continue
        code, stdout, _stderr = _run_sync([str(path), "-version"])
        if code != 0 or not stdout:
            errors.append(f"{path} failed version check (exit {code})")
            continue
        version = parse_ffmpeg_version(stdout.splitlines()[0])
        ffprobe_path: Path | None = None
        for candidate, _ in ffprobe_candidates(configured_ffprobe, path):
            if candidate.is_file() and is_executable_file(candidate):
                ffprobe_path = candidate
                break
        ffprobe_version = ""
        if ffprobe_path is not None:
            probe_code, probe_out, _ = _run_sync([str(ffprobe_path), "-version"])
            if probe_code == 0 and probe_out:
                ffprobe_version = parse_ffmpeg_version(probe_out.splitlines()[0])
            else:
                ffprobe_path = None
        enc_code, enc_out, _ = _run_sync([str(path), "-hide_banner", "-encoders"])
        encoders = parse_audio_encoders(enc_out) if enc_code == 0 else frozenset()
        return FFmpegInfo(
            ffmpeg_path=path,
            ffprobe_path=ffprobe_path,
            ffmpeg_version=version,
            ffprobe_version=ffprobe_version,
            available=True,
            ffprobe_available=bool(ffprobe_path and ffprobe_version),
            source=source,
            error="" if ffprobe_path else "FFprobe was not found; some media processing features may be unavailable.",
            audio_encoders=encoders,
        )
    return FFmpegInfo(error="; ".join(errors) if errors else "FFmpeg was not found.")
