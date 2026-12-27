"""Discover JavaScript runtimes used by recent yt-dlp YouTube support.

Recent yt-dlp releases solve YouTube's JavaScript challenges with an external
runtime. Only Deno is enabled by yt-dlp by default, so machines with Node.js
(or Bun/QuickJS) installed otherwise fail with "Requested format is not
available". This module locates an installed runtime without invoking it.
"""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from ytdl_studio.engine.version_manager import parse_version

# yt-dlp runtime identifiers in its own priority order.
_RUNTIME_EXECUTABLES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("deno", ("deno",)),
    ("node", ("node",)),
    ("quickjs", ("qjs", "quickjs")),
    ("bun", ("bun",)),
)


@dataclass(frozen=True)
class JsRuntime:
    """One JavaScript runtime yt-dlp can use for challenge solving."""

    name: str
    path: Path
    in_path: bool = False

    @property
    def argument(self) -> str:
        """Value for yt-dlp's ``--js-runtimes`` option."""

        return self.name if self.in_path else f"{self.name}:{self.path}"


def _is_executable(path: Path) -> bool:
    if not path.is_file():
        return False
    if os.name == "nt":
        return True
    return os.access(path, os.X_OK)


def _fallback_candidates(runtime: str, home: Path) -> list[Path]:
    if runtime == "deno":
        return [home / ".deno" / "bin" / "deno"]
    if runtime == "node":
        paths: list[Path] = [
            home / ".volta" / "bin" / "node",
        ]
        nvm_versions = home / ".nvm" / "versions" / "node"
        if nvm_versions.is_dir():
            # Newest installed Node version first.
            for version_dir in sorted(
                nvm_versions.iterdir(), key=lambda path: parse_version(path.name), reverse=True
            ):
                paths.append(version_dir / "bin" / "node")
        fnm_versions = home / ".fnm" / "node-versions"
        if fnm_versions.is_dir():
            for version_dir in sorted(
                fnm_versions.iterdir(), key=lambda path: parse_version(path.name), reverse=True
            ):
                paths.append(version_dir / "installation" / "bin" / "node")
        return paths
    if runtime == "quickjs":
        return [home / ".local" / "bin" / "qjs", home / ".local" / "bin" / "quickjs"]
    if runtime == "bun":
        return [home / ".bun" / "bin" / "bun"]
    return []


def find_js_runtimes(
    *,
    path_env: str | None = None,
    home: Path | None = None,
) -> tuple[JsRuntime, ...]:
    """Return detected runtimes in yt-dlp's priority order.

    ``path_env`` and ``home`` are injectable for tests. Paths outside ``PATH``
    (notably nvm/Volta/fnm installations) are passed explicitly to yt-dlp so
    GUI launches with a minimal environment still work.
    """

    home_dir = home if home is not None else Path.home()
    effective_path = os.environ.get("PATH", "") if path_env is None else path_env
    found: list[JsRuntime] = []
    for runtime, executable_names in _RUNTIME_EXECUTABLES:
        detected: JsRuntime | None = None
        for executable in executable_names:
            located = shutil.which(executable, path=effective_path)
            if located:
                detected = JsRuntime(runtime, Path(located), in_path=True)
                break
        if detected is None:
            candidates = _fallback_candidates(runtime, home_dir)
            if sys.platform == "darwin" and runtime == "node":
                candidates.append(Path("/opt/homebrew/bin/node"))
            for candidate in candidates:
                if _is_executable(candidate):
                    detected = JsRuntime(runtime, candidate, in_path=False)
                    break
        if detected is not None:
            found.append(detected)
    return tuple(found)


def js_runtime_arguments() -> tuple[str, ...]:
    """Return ``--js-runtimes`` values for every detected runtime."""

    return tuple(runtime.argument for runtime in find_js_runtimes())
