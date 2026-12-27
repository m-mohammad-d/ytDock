"""Small desktop-integration helpers (open files, folders, clipboard)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication


def open_local_path(path: str | Path) -> tuple[bool, str]:
    candidate = Path(str(path)).expanduser()
    if not candidate.exists():
        return False, f"The file or folder no longer exists:\n{candidate}"
    ok = QDesktopServices.openUrl(QUrl.fromLocalFile(str(candidate)))
    return (True, "") if ok else (False, f"No application is available to open:\n{candidate}")


def open_containing_folder(path: str | Path) -> tuple[bool, str]:
    candidate = Path(str(path)).expanduser()
    folder = candidate if candidate.is_dir() else candidate.parent
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    if not folder.exists() or not folder.is_dir():
        return False, f"The containing folder could not be found for:\n{candidate}"
    ok = QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
    return (True, "") if ok else (False, f"Could not open the folder:\n{folder}")


def copy_to_clipboard(text: str) -> None:
    clipboard = QGuiApplication.clipboard()
    if clipboard is not None:
        clipboard.setText(text or "")
