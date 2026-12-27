"""Domain-specific exceptions with user-presentable messages."""

from __future__ import annotations


class YtdlStudioError(Exception):
    """Base class for recoverable application errors."""

    def __init__(self, message: str, *, code: str = "error") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


class ValidationError(YtdlStudioError):
    """Invalid user input or invalid arguments."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="validation_error")


class EngineNotFoundError(YtdlStudioError):
    """yt-dlp executable could not be located or fails to run."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="engine_not_found")


class EngineError(YtdlStudioError):
    """yt-dlp returned an error or could not be started."""


class MetadataExtractionError(YtdlStudioError):
    """Metadata could not be extracted for a URL."""


class TaskNotFoundError(YtdlStudioError):
    """A download task identifier is unknown."""

    def __init__(self, task_id: str) -> None:
        super().__init__(f"Download task not found: {task_id}", code="task_not_found")


class InvalidTaskStateError(YtdlStudioError):
    """An operation is not valid for the task's current state."""


class FFmpegNotFoundError(YtdlStudioError):
    """FFmpeg is required for the requested operation but is unavailable."""


class ProcessStartError(YtdlStudioError):
    """A child process could not be started."""


class DatabaseError(YtdlStudioError):
    """Persistence layer failure."""
