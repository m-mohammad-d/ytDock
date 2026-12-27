"""Typed application event bus.

The bus is a thin Qt signal hub. Domain services emit events; UI widgets
subscribe to them. No business logic belongs here, and emitting never blocks.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal


class EventBus(QObject):
    """Cross-component notifications.

    All signals are emitted from the GUI thread because process I/O is
    delivered through Qt's event loop (QProcess). Objects carried by signals
    are immutable snapshots, so receivers cannot mutate manager state.
    """

    download_added = Signal(object)        # DownloadTask
    download_updated = Signal(object)      # DownloadTask
    download_removed = Signal(str)         # task id
    queue_changed = Signal()
    stats_changed = Signal()
    settings_changed = Signal(str)         # key
    engine_changed = Signal()
    task_log = Signal(str, str, str)       # task id, stream, line
    notification = Signal(str, str, str)   # level, title, message
    metadata_state = Signal(str, str)      # request id, state label
    cli_output = Signal(str, str)          # stream, line
    cli_finished = Signal(int, str)        # exit code, status
    thumbnail_ready = Signal(str, str)     # cache key, local file path
