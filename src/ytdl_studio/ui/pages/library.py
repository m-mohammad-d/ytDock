"""Media Library page: completed downloads that still exist on disk, shown as cards."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ytdl_studio.core.application import ApplicationContext
from ytdl_studio.downloads.models import DownloadItem, DownloadStatus, DownloadTask
from ytdl_studio.ui.components.common import (
    Badge,
    EmptyState,
    IconButton,
    IconTile,
    PageHeader,
    SearchInput,
    ThumbnailWidget,
    label,
)
from ytdl_studio.ui.desktop import open_containing_folder, open_local_path
from ytdl_studio.ui.theme import ThemeManager
from ytdl_studio.utils.formatting import format_bytes, format_duration, truncate

_SORT_OPTIONS: tuple[tuple[str, str], ...] = (
    ("Newest first", "newest"),
    ("Oldest first", "oldest"),
    ("Title A–Z", "title"),
    ("Largest first", "size"),
    ("Longest duration", "duration"),
)

_MEDIA_EXTENSIONS = frozenset({
    ".mp4", ".mkv", ".webm", ".mov", ".avi", ".flv", ".mp3", ".m4a",
    ".flac", ".wav", ".opus", ".aac", ".ogg", ".vorbis",
})

_YOUTUBE_CHANNEL_ROOTS = frozenset({"channel", "c", "user"})
_GENERIC_CHANNEL_ROOTS = frozenset({"channel", "channels", "c", "user", "users"})
_HANDLE_RE = re.compile(r"^@[^/]+$")


def _looks_like_channel_url(task: DownloadTask) -> bool:
    """Best-effort detection of channel/creator URLs across yt-dlp extractors."""

    raw_url = (task.url or "").strip()
    if not raw_url:
        return False
    try:
        parsed = urlsplit(raw_url)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    segments = [segment for segment in (parsed.path or "").split("/") if segment]
    first = segments[0].lower() if segments else ""

    if host == "youtube.com" or host.endswith(".youtube.com"):
        # Watch links, playlists, shorts and search queries keep their own
        # collection type; channel tabs start with /@handle or /channel|/c|/user.
        if not segments:
            return False
        return _HANDLE_RE.match(segments[0]) is not None or first in _YOUTUBE_CHANNEL_ROOTS

    extractor = (task.extractor or "").lower()
    if "channel" in extractor:
        return True
    if any(_HANDLE_RE.match(segment) for segment in segments):
        return True
    if len(segments) >= 2 and first in _GENERIC_CHANNEL_ROOTS:
        return True
    if host.endswith("twitch.tv"):
        return bool(segments) and first not in {
            "videos", "directory", "downloads", "p", "search", "settings", "login",
        }
    if host.endswith("soundcloud.com"):
        if not segments or first in {"discover", "stream", "you", "search", "upload", "sets"}:
            return False
        return len(segments) == 1 or segments[1].lower() in {
            "tracks", "popular-tracks", "reposts", "albums", "sets", "likes",
        }
    return False


def collection_kind_for_task(task: DownloadTask) -> str:
    """Return ``"channel"``, ``"playlist"``, or ``""`` for a plain download."""

    if not (task.items or task.is_playlist):
        return ""
    return "channel" if _looks_like_channel_url(task) else "playlist"


def _normalized_host(host: str) -> str:
    host = host.lower()
    for prefix in ("www.", "m.", "mobile."):
        if host.startswith(prefix):
            return host[len(prefix):]
    return host


def _canonical_channel_identity(task: DownloadTask) -> str:
    """Return a stable per-channel key so tabs/runs of one channel merge.

    YouTube channel URLs are keyed by handle or channel id (ignoring the active
    tab such as ``/videos`` or ``/shorts``).  Other platforms fall back to the
    creator path segment, then to the uploader name when the URL itself has no
    stable creator identifier.
    """

    raw_url = (task.url or "").strip()
    try:
        parsed = urlsplit(raw_url) if raw_url else urlsplit("")
    except ValueError:
        parsed = urlsplit("")
    host = _normalized_host(parsed.hostname or "")
    segments = [segment for segment in (parsed.path or "").split("/") if segment]
    first = segments[0].lower() if segments else ""

    key = ""
    if host == "youtube.com" or host.endswith(".youtube.com"):
        if segments and segments[0].startswith("@"):
            key = f"youtube:{segments[0].lower()}"
        elif len(segments) >= 2 and first in _YOUTUBE_CHANNEL_ROOTS:
            key = f"youtube:{first}:{segments[1].lower()}"
    elif host.endswith("twitch.tv"):
        if first and first not in {
            "videos", "directory", "downloads", "p", "search", "settings", "login",
        }:
            key = f"twitch:{first}"
    elif host.endswith("soundcloud.com"):
        if first and first not in {
            "discover", "stream", "you", "search", "upload", "sets",
        }:
            key = f"soundcloud:{first}"
    elif segments:
        handle = next((seg for seg in segments if _HANDLE_RE.match(seg)), "")
        if handle:
            key = f"{host}:{handle.lower()}"
        elif len(segments) >= 2 and first in _GENERIC_CHANNEL_ROOTS:
            key = f"{host}:{first}:{segments[1].lower()}"
    if key:
        return key

    uploader = (task.uploader or "").strip().casefold()
    if uploader:
        return f"{host or 'unknown'}:uploader:{uploader}"
    extractor = (task.extractor or "").strip().casefold()
    if extractor:
        return f"{host or 'unknown'}:extractor:{extractor}"
    return f"task:{task.id}"


def _channel_display_name(task: DownloadTask) -> str:
    uploader = (task.uploader or "").strip()
    if uploader:
        return uploader
    try:
        parsed = urlsplit((task.url or "").strip())
    except ValueError:
        return task.display_title
    segments = [segment for segment in (parsed.path or "").split("/") if segment]
    if segments:
        first = segments[0]
        if first.startswith("@"):
            return first
        if first.lower() in {"channel", "c", "user"} and len(segments) >= 2:
            return segments[1]
    return task.display_title


def _video_identity(task: DownloadTask, item: DownloadItem) -> str:
    """Stable identity for one video, used to collapse repeat channel picks."""

    media_id = (item.video_id or "").strip()
    if media_id:
        return f"id:{media_id.casefold()}"

    raw_url = (item.url or "").strip()
    if raw_url:
        try:
            parsed = urlsplit(raw_url)
        except ValueError:
            parsed = urlsplit("")
        host = _normalized_host(parsed.hostname or "")
        segments = [segment for segment in (parsed.path or "").split("/") if segment]
        if host == "youtube.com" or host.endswith(".youtube.com"):
            query_video = parse_qs(parsed.query).get("v", [""])[0]
            if query_video:
                return f"yt:{query_video.casefold()}"
            if len(segments) >= 2 and segments[0].lower() in {
                "shorts", "live", "embed", "v",
            }:
                return f"yt:{segments[1].casefold()}"
        if host == "youtu.be" and segments:
            return f"yt:{segments[0].casefold()}"
        normalized = f"{host}{parsed.path.rstrip('/')}"
        if parsed.query:
            normalized += f"?{parsed.query}"
        return f"url:{normalized.casefold()}"

    if item.output_paths:
        return f"file:{Path(item.output_paths[0]).name.casefold()}"
    return f"{task.id}:{item.index}"


def _entry_video_identity(entry: LibraryEntry) -> str:
    if entry.item is None:
        return ""
    return _video_identity(entry.task, entry.item)


def _unique_item_count(
    tasks: Iterable[DownloadTask],
    entries: Iterable[LibraryEntry],
    *,
    channel_identity: str = "",
) -> int:
    """Count distinct selected items across all download runs in a group."""

    task_list = list(tasks)
    entry_list = list(entries)
    seen: set[tuple[str, str]] = set()
    for task in task_list:
        if task.items:
            scope = channel_identity if channel_identity else task.id
            for item in task.items:
                identity = _video_identity(task, item)
                seen.add((scope, identity))
        else:
            own_entries = [entry for entry in entry_list if entry.task.id == task.id]
            for entry in own_entries:
                identity = _entry_video_identity(entry) or f"entry:{entry.key}"
                seen.add((task.id, identity))
    return len(seen) if seen else len(entry_list)


def _collection_display_title(tasks: Iterable[DownloadTask], entries: Iterable[LibraryEntry]) -> str:
    task_list = list(tasks)
    for task in task_list:
        if (task.uploader or "").strip():
            return task.uploader.strip()
    for entry in entries:
        if entry.item is not None and entry.item.uploader.strip():
            return entry.item.uploader.strip()
    if task_list:
        return _channel_display_name(task_list[0])
    return ""


@dataclass(frozen=True)
class LibraryEntry:
    """One card in the library: a standalone download or one playlist item."""

    task: DownloadTask
    item: DownloadItem | None = None
    group_index: int | None = None

    @property
    def key(self) -> str:
        return f"{self.task.id}:{self.item.index}" if self.item is not None else self.task.id

    @property
    def is_playlist_item(self) -> bool:
        return self.item is not None

    @property
    def title(self) -> str:
        if self.item is not None:
            return self.item.display_title
        return self.task.display_title

    @property
    def url(self) -> str:
        if self.item is not None and self.item.url.strip():
            return self.item.url.strip()
        return self.task.url

    @property
    def thumbnail_url(self) -> str:
        if self.item is not None and self.item.thumbnail_url.strip():
            return self.item.thumbnail_url.strip()
        return self.task.thumbnail_url

    @property
    def uploader(self) -> str:
        if self.item is not None and self.item.uploader.strip():
            return self.item.uploader.strip()
        return self.task.uploader or self.task.extractor

    @property
    def duration(self) -> float | None:
        if self.item is not None:
            return self.item.duration
        return self.task.duration

    @property
    def output_paths(self) -> tuple[str, ...]:
        if self.item is not None:
            return self.item.output_paths
        return self.task.output_paths

    @property
    def primary_output(self) -> str:
        paths = list(self.output_paths)
        live = [path for path in paths if Path(path).is_file()]
        pool = live or paths
        for path in pool:
            if Path(path).suffix.lower() in _MEDIA_EXTENSIONS:
                return path
        return pool[0] if pool else ""

    @property
    def size_bytes(self) -> int:
        if self.item is not None:
            if self.item.downloaded_bytes:
                return int(self.item.downloaded_bytes)
        elif self.task.downloaded_bytes:
            return int(self.task.downloaded_bytes)
        total = 0
        for path_str in self.output_paths:
            try:
                path = Path(path_str)
                if path.is_file():
                    total += path.stat().st_size
            except OSError:
                continue
        return total

    @property
    def media_kind(self) -> str:
        return self.task.media_kind

    @property
    def file_type(self) -> str:
        primary = self.primary_output
        suffix = Path(primary).suffix.lower().lstrip(".") if primary else ""
        return suffix or self.task.effective_file_type

    @property
    def playlist_title(self) -> str:
        return self.task.display_title if self.item is not None else ""

    @property
    def collection_title(self) -> str:
        return self.playlist_title

    @property
    def collection_kind(self) -> str:
        if self.item is None:
            return ""
        return collection_kind_for_task(self.task)

    @property
    def collection_key(self) -> str:
        if self.item is None:
            return ""
        if self.collection_kind == "channel":
            return f"channel:{_canonical_channel_identity(self.task)}"
        return self.task.id

    @property
    def playlist_index(self) -> int | None:
        return self.item.index if self.item is not None else None

    @property
    def collection_index(self) -> int | None:
        if self.group_index is not None:
            return self.group_index
        return self.playlist_index

    def as_export_task(self) -> DownloadTask:
        """Return a task-shaped record for M3U export of this single entry."""

        if self.item is None:
            return self.task
        primary = self.primary_output
        return self.task.with_changes(
            id=self.key,
            title=self.title,
            uploader=self.uploader,
            url=self.url,
            output_paths=(primary,) if primary else (),
            items=(),
        )


def _entries_for_task(task: DownloadTask) -> list[LibraryEntry]:
    if task.items:
        item_entries = [
            LibraryEntry(task, item)
            for item in task.items
            if item.status == DownloadStatus.COMPLETED
            and any(Path(path).is_file() for path in item.output_paths)
        ]
        if item_entries:
            return item_entries
    if any(Path(path).is_file() for path in task.output_paths):
        # Legacy playlist records may predate per-item output tracking. Keep
        # them visible as a single task card instead of hiding the download.
        return [LibraryEntry(task)]
    return []


def expand_library_tasks(tasks: Iterable[DownloadTask]) -> list[LibraryEntry]:
    """Expand completed playlist tasks into one library entry per video.

    Repeated channel downloads are collapsed into one logical collection and
    the same video picked more than once is shown only once.
    """

    entries: list[LibraryEntry] = []
    seen_channel_videos: set[tuple[str, str]] = set()
    for task in tasks:
        if task.status != DownloadStatus.COMPLETED:
            continue
        task_entries = _entries_for_task(task)
        if collection_kind_for_task(task) == "channel" and task.items:
            channel_key = _canonical_channel_identity(task)
            filtered: list[LibraryEntry] = []
            for entry in task_entries:
                if entry.item is not None:
                    video_key = _entry_video_identity(entry)
                    dedup_key = (channel_key, video_key)
                    if video_key and dedup_key in seen_channel_videos:
                        continue
                    if video_key:
                        seen_channel_videos.add(dedup_key)
                filtered.append(entry)
            task_entries = filtered
        entries.extend(task_entries)
    return entries


class MediaCard(QFrame):
    """One completed media item with thumbnail and quick actions."""

    def __init__(
        self,
        app: ApplicationContext,
        theme: ThemeManager,
        entry: LibraryEntry | DownloadTask,
        *,
        on_open: Callable[[LibraryEntry], None],
        on_folder: Callable[[LibraryEntry], None],
        on_details: Callable[[LibraryEntry], None],
        on_remove: Callable[[LibraryEntry], None] | None = None,
        show_uploader: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if isinstance(entry, DownloadTask):
            entry = LibraryEntry(entry)
        self._entry = entry
        self._task = entry.task
        self._on_open = on_open
        self._on_folder = on_folder
        self.setProperty("role", "card_hover")
        self.setMinimumWidth(264)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(9)

        thumb_holder = QHBoxLayout()
        thumb_holder.setContentsMargins(0, 0, 0, 0)
        self.thumb = ThumbnailWidget(app.thumbnails, theme, 264, 148, radius=10)
        thumb_holder.addWidget(self.thumb, 0, Qt.AlignmentFlag.AlignHCenter)
        thumb_holder.addStretch(0)
        layout.addLayout(thumb_holder)
        self.thumb.set_media(entry.thumbnail_url, entry.media_kind)

        title = label(truncate(entry.title, 58), "h3")
        collection_label = "Channel" if entry.collection_kind == "channel" else "Playlist"
        title_tip = entry.title
        if entry.playlist_title:
            title_tip = f"{entry.title}\n{collection_label}: {entry.playlist_title}"
        title.setToolTip(title_tip)
        layout.addWidget(title)

        meta_parts = [part for part in (
            entry.uploader if show_uploader else "",
            format_duration(entry.duration) if entry.duration else "",
            format_bytes(entry.size_bytes) if entry.size_bytes else "",
        ) if part]
        meta = label("  ·  ".join(meta_parts) or entry.url, "faint")
        meta.setToolTip(entry.url)
        layout.addWidget(meta)

        badges = QHBoxLayout()
        badges.setSpacing(6)
        if entry.collection_index is not None:
            badges.addWidget(Badge(f"{collection_label} #{entry.collection_index}", "info"))
        badges.addWidget(Badge(entry.file_type.upper(), "accent"))
        badges.addWidget(Badge("Audio" if entry.media_kind == "audio" else "Video", "purple" if entry.media_kind == "audio" else "cyan"))
        primary = Path(entry.primary_output)
        if primary and not primary.is_file():
            badges.addWidget(Badge("File missing", "warning"))
        badges.addStretch(1)
        layout.addLayout(badges)
        layout.addStretch(1)

        actions = QHBoxLayout()
        actions.setSpacing(4)
        open_button = QPushButton("Open")
        open_button.setProperty("variant", "secondary")
        open_button.clicked.connect(lambda _checked=False: on_open(self._entry))
        actions.addWidget(open_button)
        folder_button = IconButton("", "folder", theme, color_key="text_muted", variant="icon", icon_only=True, tooltip="Open containing folder")
        folder_button.clicked.connect(lambda _checked=False: on_folder(self._entry))
        actions.addWidget(folder_button)
        details_button = IconButton("", "file_text", theme, color_key="text_muted", variant="icon", icon_only=True, tooltip="Details & log")
        details_button.clicked.connect(lambda _checked=False: on_details(self._entry))
        actions.addWidget(details_button)
        actions.addStretch(1)
        if on_remove is not None:
            remove_button = IconButton("", "trash", theme, color_key="danger", variant="icon_danger", icon_only=True, tooltip="Remove from library (keeps the file)")
            remove_button.clicked.connect(lambda _checked=False: on_remove(self._entry))
            actions.addWidget(remove_button)
        layout.addLayout(actions)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        self._on_open(self._entry)
        super().mouseDoubleClickEvent(event)


class PlaylistGroupWidget(QFrame):
    """A collapsible playlist section containing one card per downloaded video."""

    def __init__(
        self,
        app: ApplicationContext,
        theme: ThemeManager,
        task: DownloadTask,
        entries: list[LibraryEntry],
        columns: int,
        *,
        collapsed: bool,
        on_toggle: Callable[[str, bool], None],
        on_open: Callable[[LibraryEntry], None],
        on_folder: Callable[[LibraryEntry], None],
        on_details: Callable[[LibraryEntry], None],
        on_remove_playlist: Callable[[DownloadTask | list[DownloadTask]], None],
        tasks: list[DownloadTask] | None = None,
        group_key: str | None = None,
        collection_title: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.task = task
        self.tasks = list(tasks) if tasks else [task]
        self.entries = list(entries)
        self.collection_kind = collection_kind_for_task(task) or "playlist"
        if any(collection_kind_for_task(item_task) == "channel" for item_task in self.tasks):
            self.collection_kind = "channel"
        self.collection_label = "Channel" if self.collection_kind == "channel" else "Playlist"
        self.group_key = group_key or task.id
        self.collection_title = collection_title or task.display_title
        self._on_toggle = on_toggle
        self._collapsed = bool(collapsed)
        self.setProperty("role", "panel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(10)
        header.addWidget(
            IconTile("list", theme, color_key="info", tile_key="info_soft", size=34, icon_size=17)
        )
        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title = label(truncate(self.collection_title, 72), "h3")
        title.setToolTip(f"{self.collection_title}\n{self.collection_label}")
        title_row.addWidget(title)
        title_row.addWidget(Badge(self.collection_label, "info"), 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)
        text_col.addLayout(title_row)

        if self.collection_kind == "channel":
            total_items = _unique_item_count(
                self.tasks, self.entries,
                channel_identity=_canonical_channel_identity(task),
            )
        else:
            total_items = len(task.items) if task.items else len(entries)
        total_items = max(total_items, len(entries))
        stats: list[str] = []
        if len(entries) < total_items:
            stats.append(f"Showing {len(entries)} of {total_items} items")
        else:
            stats.append(f"{len(entries)} item{'s' if len(entries) != 1 else ''}")
        total_size = sum(entry.size_bytes for entry in entries)
        if total_size:
            stats.append(format_bytes(total_size))
        uploader = next(
            (item_task.uploader.strip() for item_task in self.tasks if item_task.uploader.strip()),
            "",
        )
        if uploader and uploader != self.collection_title:
            stats.append(uploader)
        elif not uploader and task.extractor:
            stats.append(task.extractor)
        text_col.addWidget(label("  ·  ".join(stats), "muted"))
        header.addLayout(text_col, 1)

        self.details_button = IconButton(
            "", "file_text", theme, color_key="text_muted", variant="icon",
            icon_only=True, tooltip=f"{self.collection_label} details & log",
        )
        self.details_button.clicked.connect(
            lambda _checked=False: on_details(LibraryEntry(task))
        )
        header.addWidget(self.details_button)
        self.remove_button = IconButton(
            "", "trash", theme, color_key="danger", variant="icon_danger",
            icon_only=True, tooltip=f"Remove {self.collection_label.lower()} from library (keeps files)",
        )
        remove_target: DownloadTask | list[DownloadTask] = (
            self.task if len(self.tasks) == 1 else self.tasks
        )
        self.remove_button.clicked.connect(
            lambda _checked=False: on_remove_playlist(remove_target)
        )
        header.addWidget(self.remove_button)
        self.toggle_button = IconButton(
            "", "chevron_up", theme, color_key="accent", variant="icon",
            icon_only=True, tooltip=f"Collapse {self.collection_label.lower()}",
        )
        self.toggle_button.clicked.connect(self._toggle)
        header.addWidget(self.toggle_button)
        layout.addLayout(header)

        self.body = QWidget()
        self.grid = QGridLayout(self.body)
        self.grid.setContentsMargins(0, 2, 0, 0)
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(14)
        cols = max(1, columns)
        self.cards: list[MediaCard] = []
        channel_group = self.collection_kind == "channel"
        for index, entry in enumerate(self.entries):
            card_entry = entry
            if channel_group and entry.item is not None:
                card_entry = LibraryEntry(entry.task, entry.item, group_index=index + 1)
            card = MediaCard(
                app, theme, card_entry,
                on_open=on_open,
                on_folder=on_folder,
                on_details=on_details,
                on_remove=None,
                show_uploader=not channel_group,
            )
            self.cards.append(card)
            self.grid.addWidget(card, index // cols, index % cols, Qt.AlignmentFlag.AlignTop)
        for column in range(cols):
            self.grid.setColumnStretch(column, 1)
        layout.addWidget(self.body)
        self.set_collapsed(self._collapsed)

    @property
    def is_collapsed(self) -> bool:
        return self._collapsed

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = bool(collapsed)
        self.body.setVisible(not self._collapsed)
        self.toggle_button.set_icon(
            "chevron_down" if self._collapsed else "chevron_up",
            "text_muted" if self._collapsed else "accent",
        )
        noun = self.collection_label.lower()
        self.toggle_button.setToolTip(
            f"Expand {noun}" if self._collapsed else f"Collapse {noun}"
        )
        self.toggle_button.setAccessibleName(
            f"Expand {noun}" if self._collapsed else f"Collapse {noun}"
        )

    def _toggle(self, _checked: bool = False) -> None:
        collapsed = not self._collapsed
        self.set_collapsed(collapsed)
        self._on_toggle(self.group_key, collapsed)


class LibraryPage(QWidget):
    navigate_requested = Signal(str)
    details_requested = Signal(str)

    def __init__(self, app: ApplicationContext, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._app = app
        self._theme = theme
        self._all_tasks: list[DownloadTask] = []
        self._all_entries: list[LibraryEntry] = []
        self._tasks: list[LibraryEntry] = []
        self._collapsed_playlists: set[str] = set()
        self._columns = 0
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(180)
        self._refresh_timer.timeout.connect(self.refresh)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(200)
        self._search_timer.timeout.connect(self._apply_filters)
        self._build()
        self._connect()
        self.refresh()

    # ===================================================================== build
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        header_wrap = QWidget()
        head = QVBoxLayout(header_wrap)
        head.setContentsMargins(28, 24, 28, 14)
        head.setSpacing(14)
        self.refresh_button = IconButton("", "refresh", self._theme, color_key="text_muted", variant="icon", icon_only=True, tooltip="Re-scan completed files on disk")
        self.refresh_button.clicked.connect(self.refresh)
        self.export_button = IconButton("Export playlist (.m3u)", "list", self._theme, color_key="text", variant="secondary", size=14)
        self.export_button.clicked.connect(self._export_m3u)
        head.addWidget(PageHeader(
            "Media Library",
            "Completed downloads that are still on disk — playlists and channels are expanded into their individual videos. Files removed outside the app disappear from here on refresh.",
            self._theme,
            actions=[self.refresh_button, self.export_button],
        ))

        filter_card = QFrame()
        filter_card.setProperty("role", "card")
        fl = QHBoxLayout(filter_card)
        fl.setContentsMargins(12, 10, 12, 10)
        fl.setSpacing(8)
        self.search_input = SearchInput(self._theme, "Search library by title, uploader, channel, playlist, or file name…")
        self.search_input.textChanged.connect(lambda _t: self._search_timer.start())
        fl.addWidget(self.search_input, 1)
        self.kind_combo = QComboBox()
        for text, value in (("All media", ""), ("Video", "video"), ("Audio", "audio")):
            self.kind_combo.addItem(text, value)
        self.kind_combo.currentIndexChanged.connect(self._apply_filters)
        fl.addWidget(self.kind_combo)
        self.sort_combo = QComboBox()
        for text, value in _SORT_OPTIONS:
            self.sort_combo.addItem(text, value)
        self.sort_combo.currentIndexChanged.connect(self._apply_filters)
        fl.addWidget(self.sort_combo)
        head.addWidget(filter_card)
        self.count_label = label("", "muted")
        head.addWidget(self.count_label)
        outer.addWidget(header_wrap)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_content = QWidget()
        self.scroll_content.setObjectName("PageScrollContent")
        scroll_root = QVBoxLayout(self.scroll_content)
        scroll_root.setContentsMargins(28, 4, 28, 28)
        scroll_root.setSpacing(14)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(14)
        scroll_root.addLayout(self.grid)
        self.empty_state = EmptyState(
            self._theme, "library", "Your library is empty",
            "Completed downloads appear here with thumbnails, duration, and quick access to the file and its folder.",
            "New Download", lambda: self.navigate_requested.emit("new_download"),
        )
        scroll_root.addWidget(self.empty_state)
        scroll_root.addStretch(1)
        self.scroll.setWidget(self.scroll_content)
        outer.addWidget(self.scroll, 1)

    # =================================================================== signals
    def _connect(self) -> None:
        bus = self._app.events
        bus.download_updated.connect(self._on_task_event)
        bus.download_removed.connect(lambda _id: self._schedule())
        bus.queue_changed.connect(self._schedule)

    def _on_task_event(self, task: DownloadTask) -> None:
        if task.status.is_terminal or task.id in {t.id for t in self._all_tasks}:
            self._schedule()

    def _schedule(self, *_args) -> None:
        if self.isVisible():
            self._refresh_timer.start()

    def on_show(self) -> None:
        self.refresh()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        cols = self._preferred_columns()
        if cols != self._columns and self._tasks:
            self._columns = cols
            self._rebuild_grid()

    def _preferred_columns(self) -> int:
        available = max(300, self.scroll.viewport().width() - 56)
        return max(1, min(5, available // 296))

    # ==================================================================== refresh
    def refresh(self) -> None:
        self._all_tasks = self._app.downloads.library()
        self._all_entries = expand_library_tasks(self._all_tasks)
        live_keys = {task.id for task in self._all_tasks}
        for task in self._all_tasks:
            if collection_kind_for_task(task) == "channel":
                live_keys.add(f"channel:{_canonical_channel_identity(task)}")
        self._collapsed_playlists &= live_keys
        self._apply_filters()

    @staticmethod
    def _timestamp(entry: LibraryEntry) -> float:
        value = entry.task.completed_at or entry.task.created_at
        try:
            return value.timestamp() if value is not None else 0.0
        except (AttributeError, OSError, OverflowError, ValueError):
            return 0.0

    def _apply_filters(self, *_args) -> None:
        search = self.search_input.text().strip().lower()
        kind = str(self.kind_combo.currentData() or "")
        sort_key = str(self.sort_combo.currentData() or "newest")
        entries: list[LibraryEntry] = []
        for entry in self._all_entries:
            if kind == "audio" and entry.media_kind != "audio":
                continue
            if kind == "video" and entry.media_kind == "audio":
                continue
            if search:
                parts = [
                    entry.title,
                    entry.task.title,
                    entry.uploader,
                    entry.task.extractor,
                    entry.url,
                    entry.task.url,
                    entry.playlist_title,
                    " ".join(Path(path).name for path in entry.output_paths),
                ]
                if entry.item is not None:
                    parts.append(entry.item.video_id)
                if search not in " ".join(parts).lower():
                    continue
            entries.append(entry)
        if sort_key == "oldest":
            entries.sort(key=lambda e: (
                self._timestamp(e),
                e.playlist_index if e.playlist_index is not None else 0,
                e.title.casefold(),
            ))
        elif sort_key == "title":
            entries.sort(key=lambda e: (
                e.title.casefold(),
                e.playlist_title.casefold(),
                e.playlist_index if e.playlist_index is not None else 0,
            ))
        elif sort_key == "size":
            entries.sort(key=lambda e: (-e.size_bytes, e.title.casefold()))
        elif sort_key == "duration":
            entries.sort(key=lambda e: (-(e.duration or 0.0), e.title.casefold()))
        else:
            entries.sort(key=lambda e: (
                -self._timestamp(e),
                e.playlist_index if e.playlist_index is not None else 0,
                e.title.casefold(),
            ))
        self._tasks = entries
        self._columns = self._preferred_columns()
        self._rebuild_grid()
        self._update_summary()

    def _rebuild_grid(self) -> None:
        while self.grid.count():
            item = self.grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                # Leave the widget parented to the scroll content until Qt
                # processes deleteLater(). Detaching it first transfers
                # ownership to Python and can cause a double free.
                widget.hide()
                widget.deleteLater()
        # Tests and older callers may assign raw DownloadTask snapshots to
        # ``_tasks`` directly. Normalize them to entries so card rendering and
        # summary label math keep working.
        self._tasks = [
            item if isinstance(item, LibraryEntry) else LibraryEntry(item)
            for item in self._tasks
        ]
        cols = max(1, self._columns)
        for column in range(5):
            self.grid.setColumnStretch(column, 1 if column < cols else 0)
        if not self._tasks:
            self.empty_state.setVisible(True)
            filters_active = bool(self.search_input.text().strip() or self.kind_combo.currentIndex() > 0)
            if self._all_tasks and filters_active:
                self.empty_state.title_label.setText("No library items match")
                self.empty_state.desc_label.setText("Try a different search term or media type filter.")
                if self.empty_state.action_button is not None:
                    self.empty_state.action_button.hide()
            else:
                self.empty_state.title_label.setText("Your library is empty")
                self.empty_state.desc_label.setText(
                    "Completed downloads appear here with thumbnails, duration, and quick access to the file and its folder."
                )
                if self.empty_state.action_button is not None:
                    self.empty_state.action_button.show()
            return
        self.empty_state.setVisible(False)

        groups: dict[str, list[LibraryEntry]] = {}
        for entry in self._tasks:
            if entry.item is not None and entry.collection_kind == "channel":
                group_key = entry.collection_key
            elif entry.item is not None:
                group_key = entry.task.id
            else:
                group_key = f"entry:{entry.key}"
            groups.setdefault(group_key, []).append(entry)

        row = 0
        column = 0
        for group_key, entries in groups.items():
            task = entries[0].task
            has_item_cards = any(entry.item is not None for entry in entries)
            collection_kind = entries[0].collection_kind if has_item_cards else ""
            is_collection_group = has_item_cards and (
                collection_kind == "channel" or len(entries) > 1 or task.is_playlist
            )
            if is_collection_group:
                if column:
                    row += 1
                    column = 0
                tasks: list[DownloadTask] = []
                seen_task_ids: set[str] = set()
                for entry in entries:
                    if entry.task.id not in seen_task_ids:
                        seen_task_ids.add(entry.task.id)
                        tasks.append(entry.task)
                if collection_kind == "channel":
                    channel_key = _canonical_channel_identity(task)
                    for candidate in self._all_tasks:
                        if (
                            candidate.id not in seen_task_ids
                            and collection_kind_for_task(candidate) == "channel"
                            and _canonical_channel_identity(candidate) == channel_key
                        ):
                            seen_task_ids.add(candidate.id)
                            tasks.append(candidate)
                    collection_title = _collection_display_title(tasks, entries)
                    collapsed_key = group_key
                else:
                    collection_title = task.display_title
                    collapsed_key = task.id
                group = PlaylistGroupWidget(
                    self._app, self._theme, task, entries, cols,
                    collapsed=collapsed_key in self._collapsed_playlists,
                    on_toggle=self._on_playlist_toggled,
                    on_open=self._open_file,
                    on_folder=self._open_folder,
                    on_details=self._emit_details,
                    on_remove_playlist=self._remove,
                    tasks=tasks,
                    group_key=group_key,
                    collection_title=collection_title,
                )
                self.grid.addWidget(group, row, 0, 1, cols, Qt.AlignmentFlag.AlignTop)
                row += 1
                continue
            for entry in entries:
                card = MediaCard(
                    self._app, self._theme, entry,
                    on_open=self._open_file,
                    on_folder=self._open_folder,
                    on_details=self._emit_details,
                    on_remove=self._remove_entry,
                )
                self.grid.addWidget(card, row, column, Qt.AlignmentFlag.AlignTop)
                column += 1
                if column >= cols:
                    column = 0
                    row += 1

    def _on_playlist_toggled(self, task_id: str, collapsed: bool) -> None:
        if collapsed:
            self._collapsed_playlists.add(task_id)
        else:
            self._collapsed_playlists.discard(task_id)

    def _update_summary(self) -> None:
        tasks = [
            entry if isinstance(entry, LibraryEntry) else LibraryEntry(entry)
            for entry in self._tasks
        ]
        total_all = len(self._all_entries)
        shown = len(tasks)
        size = sum(entry.size_bytes for entry in tasks)
        if total_all == shown:
            text = f"{shown} item{'s' if shown != 1 else ''}"
        else:
            text = f"Showing {shown} of {total_all} item{'s' if total_all != 1 else ''}"
        channels = len({
            _canonical_channel_identity(entry.task) for entry in tasks
            if entry.item is not None and entry.collection_kind == "channel"
        })
        playlists = len({
            entry.task.id for entry in tasks
            if entry.item is not None and entry.collection_kind != "channel"
        })
        if playlists:
            text += f"  ·  {playlists} playlist{'s' if playlists != 1 else ''}"
        if channels:
            text += f"  ·  {channels} channel{'s' if channels != 1 else ''}"
        if size:
            text += f"  ·  {format_bytes(size)} on disk"
        self.count_label.setText(text)
        self.export_button.setEnabled(bool(tasks))

    # ==================================================================== actions
    def _emit_details(self, entry: LibraryEntry) -> None:
        self.details_requested.emit(entry.task.id)

    def _open_file(self, entry: LibraryEntry) -> None:
        primary = entry.primary_output
        path = primary if primary and Path(primary).is_file() else next(
            (p for p in entry.output_paths if Path(p).is_file()), ""
        )
        if not path:
            self._app.events.notification.emit("warning", "File not found", "The output file no longer exists on disk. Refreshing the library.")
            self.refresh()
            return
        ok, message = open_local_path(path)
        if not ok:
            self._app.events.notification.emit("warning", "Could not open file", message)

    def _open_folder(self, entry: LibraryEntry) -> None:
        primary = entry.primary_output
        target = primary if primary and Path(primary).is_file() else next(
            (p for p in entry.output_paths if Path(p).is_file()), ""
        )
        if not target and primary:
            target = str(Path(primary).parent)
        target = target or entry.task.output_dir or entry.task.options.output_dir
        ok, message = open_containing_folder(target)
        if not ok:
            self._app.events.notification.emit("warning", "Could not open folder", message)

    def _remove_entry(self, entry: LibraryEntry) -> None:
        self._remove(entry.task)

    def _remove(self, target: DownloadTask | list[DownloadTask]) -> None:
        from ytdl_studio.ui.dialogs import confirm

        raw_tasks = [target] if isinstance(target, DownloadTask) else list(target)
        tasks: list[DownloadTask] = []
        seen_ids: set[str] = set()
        for item_task in raw_tasks:
            if item_task.id not in seen_ids:
                seen_ids.add(item_task.id)
                tasks.append(item_task)
        if not tasks:
            return
        task = tasks[0]
        collection_kind = next(
            (kind for kind in (collection_kind_for_task(t) for t in tasks) if kind),
            "",
        )
        if collection_kind == "channel":
            title = truncate(_collection_display_title(tasks, []), 60)
        else:
            title = truncate(task.display_title, 60)
        if collection_kind:
            entries_for_tasks = [
                entry for entry in self._all_entries if entry.task.id in seen_ids
            ]
            if collection_kind == "channel":
                item_count = _unique_item_count(
                    tasks, entries_for_tasks,
                    channel_identity=_canonical_channel_identity(task),
                )
            else:
                item_count = len(task.items) or task.total_items or len(entries_for_tasks)
            collection_label = "channel" if collection_kind == "channel" else "playlist"
            message = (
                f"Remove the {collection_label} “{title}” "
                f"({item_count} item{'s' if item_count != 1 else ''}) "
                "from the library and history?\n\nAll downloaded files stay on disk."
            )
            confirm_text = "Remove channel" if collection_kind == "channel" else "Remove playlist"
        else:
            message = (
                f"Remove “{title}” from the library and history?\n\n"
                "The downloaded file stays on disk."
            )
            confirm_text = "Remove entry"
        if not confirm(
            self, "Remove from library", message, confirm_text=confirm_text,
        ):
            return
        removed_any = False
        last_message = ""
        for item_task in tasks:
            try:
                ok, item_message = self._app.downloads.delete_history(
                    item_task.id, delete_file=False,
                )
            except Exception as exc:  # noqa: BLE001
                self._app.events.notification.emit(
                    "warning", "Could not remove library item", str(exc),
                )
                return
            if ok:
                removed_any = True
            if item_message:
                last_message = item_message
        if removed_any:
            if len(tasks) > 1:
                last_message = f"Removed {len(tasks)} download records from history."
            self._app.events.notification.emit("success", "Removed from library", last_message)
        else:
            self._app.events.notification.emit(
                "warning", "Could not remove library item", last_message,
            )
        self.refresh()

    def _export_m3u(self) -> None:
        if not self._tasks:
            return
        default_dir = Path(self._app.settings.get_str("download.directory")).expanduser()
        path, _filter = QFileDialog.getSaveFileName(
            self, "Export library playlist", str(default_dir / "ytdl-studio-library.m3u"),
            "M3U playlists (*.m3u)",
        )
        if not path:
            return
        chosen = Path(path)
        if not chosen.suffix:
            chosen = chosen.with_suffix(".m3u")
        exported = [
            entry.as_export_task() if isinstance(entry, LibraryEntry) else entry
            for entry in self._tasks
        ]
        try:
            written = self._app.export_service.export_library_m3u(exported, chosen)
        except Exception as exc:  # noqa: BLE001
            self._app.events.notification.emit("error", "Export failed", str(exc))
            return
        self._app.events.notification.emit(
            "success", "Playlist exported",
            f"{len(exported)} item(s) written to {written}",
        )
