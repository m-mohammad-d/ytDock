"""yt-dlp installation discovery, version comparison, and --help parsing."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from ytdl_studio.core.config import BUNDLED_YTDLP_NAMES


@dataclass(frozen=True)
class HelpOption:
    """One yt-dlp CLI option parsed from ``--help``."""

    flag: str
    aliases: tuple[str, ...]
    arg_hint: str
    description: str
    category: str

    @property
    def all_flags(self) -> tuple[str, ...]:
        return (self.flag, *self.aliases)

    @property
    def search_text(self) -> str:
        return f"{' '.join(self.all_flags)} {self.arg_hint} {self.description} {self.category}".lower()


@dataclass(frozen=True)
class HelpCatalog:
    """Structured view of the installed yt-dlp's full CLI reference."""

    categories: tuple[str, ...] = ()
    options: tuple[HelpOption, ...] = ()
    raw_text: str = ""
    loaded: bool = False
    error: str = ""

    @property
    def by_flag(self) -> dict[str, HelpOption]:
        mapping: dict[str, HelpOption] = {}
        for option in self.options:
            for flag in option.all_flags:
                mapping.setdefault(flag, option)
        return mapping

    def option_for_flag(self, flag: str) -> HelpOption | None:
        return self.by_flag.get(flag)


_CATEGORY_RE = re.compile(r"^  (?P<name>[A-Z][A-Za-z0-9 /&(),.'-]{1,60}):\s*$")
_OPTION_RE = re.compile(r"^    (?P<flags>-\S.*?)\s{2,}(?P<desc>\S.*)$")
_LONG_FLAG_RE = re.compile(r"--[A-Za-z0-9][A-Za-z0-9._-]*")
_SHORT_FLAG_RE = re.compile(r"(?<![\w-])(-[A-Za-z0-9?])(?=[,\s]|$)")


def parse_help_text(text: str) -> HelpCatalog:
    """Parse yt-dlp ``--help`` output into categories and options.

    yt-dlp's help layout is stable (wrapped descriptions at column 36). Any
    unrecognised lines are ignored for the structured view but remain in
    ``raw_text`` so the full reference is always available.
    """

    category = "General Options"
    categories: list[str] = []
    options: list[HelpOption] = []
    pending: dict[str, object] | None = None

    def flush() -> None:
        nonlocal pending
        if pending is not None:
            options.append(
                HelpOption(
                    flag=str(pending["flag"]),
                    aliases=tuple(pending["aliases"]),  # type: ignore[arg-type]
                    arg_hint=str(pending["arg_hint"]),
                    description=str(pending["description"]).strip(),
                    category=str(pending["category"]),
                )
            )
        pending = None

    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        category_match = _CATEGORY_RE.match(line)
        if category_match:
            flush()
            category = category_match.group("name").strip()
            # The trailing "Preset Aliases" section lists example commands, not
            # option definitions, so it must not be parsed as options.
            if category.lower().startswith("preset alias"):
                break
            if category not in categories:
                categories.append(category)
            continue
        option_match = _OPTION_RE.match(line)
        if option_match and option_match.group("flags").lstrip().startswith("-"):
            flush()
            flags_part = option_match.group("flags").strip()
            description = option_match.group("desc").strip()
            long_flags = _LONG_FLAG_RE.findall(flags_part)
            short_flags = [f for f in _SHORT_FLAG_RE.findall(flags_part) if f not in long_flags]
            if not long_flags and not short_flags:
                continue
            primary = long_flags[0] if long_flags else short_flags[0]
            aliases: list[str] = []
            for flag in [*long_flags, *short_flags]:
                if flag != primary and flag not in aliases:
                    aliases.append(flag)
            hint = " ".join(token for token in flags_part.split() if not token.startswith("-") and not token.endswith(","))
            # Remove alias commas that stick to short flags.
            hint = " ".join(t.strip(",") for t in hint.split() if t.strip(","))
            pending = {
                "flag": primary,
                "aliases": aliases,
                "arg_hint": hint,
                "description": description,
                "category": category,
            }
            continue
        if pending is not None and line.startswith(" " * 20) and line.strip():
            pending["description"] = f"{pending['description']} {line.strip()}"
            continue
        if not line.strip():
            flush()
    flush()
    return HelpCatalog(
        categories=tuple(categories),
        options=tuple(options),
        raw_text=text,
        loaded=bool(options),
        error="" if options else "No options could be parsed from yt-dlp --help.",
    )


def parse_version(value: str) -> tuple[int, ...]:
    """Numeric components of a yt-dlp version string (best effort)."""

    numbers = [int(part) for part in re.findall(r"\d+", value or "")]
    return tuple(numbers) if numbers else (0,)


def is_newer_version(candidate: str, current: str) -> bool:
    """Return True if ``candidate`` is newer than ``current``."""

    candidate_parts = parse_version(candidate)
    current_parts = parse_version(current)
    length = max(len(candidate_parts), len(current_parts))
    candidate_parts += (0,) * (length - len(candidate_parts))
    current_parts += (0,) * (length - len(current_parts))
    return candidate_parts > current_parts


def is_executable_file(path: Path) -> bool:
    if not path.is_file():
        return False
    if os.name == "nt":
        return True
    return os.access(path, os.X_OK)


def _bundled_candidates() -> list[Path]:
    roots: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        roots.append(Path(meipass))
        roots.append(Path(meipass) / "bin")
    roots.append(Path(sys.executable).resolve().parent)
    roots.append(Path(sys.executable).resolve().parent / "bin")
    if not getattr(sys, "frozen", False):
        # Source checkout convenience: ./bin/yt-dlp and ./vendor/yt-dlp.
        project = Path(__file__).resolve().parents[3]
        roots.extend([project / "bin", project / "vendor"])
    candidates: list[Path] = []
    for root in roots:
        for name in BUNDLED_YTDLP_NAMES:
            candidate = root / name
            if candidate not in candidates:
                candidates.append(candidate)
    return candidates


def candidate_paths(configured_path: str = "") -> list[tuple[Path, str]]:
    """Return ordered ``(path, source)`` candidates for yt-dlp."""

    configured = configured_path.strip()
    if configured:
        expanded = Path(configured).expanduser()
        if not expanded.is_absolute() and len(expanded.parts) == 1:
            found = shutil.which(configured)
            if found:
                return [(Path(found), "configured")]
        return [(expanded, "configured")]

    candidates: list[tuple[Path, str]] = []
    seen: set[str] = set()
    for path in _bundled_candidates():
        key = str(path).lower()
        if key not in seen and path.exists():
            seen.add(key)
            candidates.append((path, "bundled"))
    for name in ("yt-dlp", "yt-dlp.exe"):
        found = shutil.which(name)
        if found:
            path = Path(found)
            key = str(path).lower()
            if key not in seen:
                seen.add(key)
                candidates.append((path, "path"))
            break
    if not candidates:
        exe_dir = Path(sys.executable).resolve().parent
        for folder in (exe_dir, exe_dir / "Scripts", exe_dir / "bin"):
            for name in ("yt-dlp", "yt-dlp.exe"):
                path = folder / name
                if path.exists() and str(path).lower() not in seen:
                    seen.add(str(path).lower())
                    candidates.append((path, "path"))
    return candidates


@dataclass(frozen=True)
class YtDlpInfo:
    """Snapshot of the detected yt-dlp installation."""

    path: Path | None = None
    version: str = ""
    source: str = "missing"  # configured | bundled | path | missing
    available: bool = False
    error: str = ""
    executable: bool = False
    help_catalog: HelpCatalog = field(default_factory=HelpCatalog)

    @property
    def program(self) -> str:
        return str(self.path) if self.path else ""

    @property
    def source_label(self) -> str:
        return {
            "configured": "Configured path",
            "bundled": "Bundled with YTDL Studio",
            "path": "System PATH",
            "missing": "Not found",
        }.get(self.source, self.source)

    @property
    def status_label(self) -> str:
        if not self.available:
            return "yt-dlp unavailable"
        return f"yt-dlp {self.version}" if self.version else "yt-dlp detected"


def decode_process_output(data: bytes | str) -> str:
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    return data


def detect_ytdlp_sync(configured_path: str = "", *, timeout: float = 6.0) -> YtDlpInfo:
    """Synchronous detection used by tests and headless tooling.

    The GUI uses :class:`YtDlpManager`'s asynchronous QProcess path instead.
    """

    candidates = candidate_paths(configured_path)
    if not candidates:
        return YtDlpInfo(
            error="yt-dlp was not found. Install it or choose the executable in Settings → Dependencies."
        )
    errors: list[str] = []
    chosen: tuple[Path, str] | None = None
    for path, source in candidates:
        if not path.exists():
            errors.append(f"File not found: {path}")
            continue
        if not path.is_file():
            errors.append(f"Not a file: {path}")
            continue
        if not is_executable_file(path):
            errors.append(f"File is not executable: {path}")
            continue
        chosen = (path, source)
        break
    if chosen is None:
        detail = "; ".join(errors) if errors else "No usable yt-dlp executable was found."
        return YtDlpInfo(error=detail)

    path, source = chosen
    try:
        completed = subprocess.run(
            [str(path), "--version"],
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return YtDlpInfo(path=path, source=source, error=f"Could not run yt-dlp: {exc}")
    stdout = decode_process_output(completed.stdout).strip()
    stderr = decode_process_output(completed.stderr).strip()
    if completed.returncode != 0 or not stdout:
        return YtDlpInfo(
            path=path,
            source=source,
            error=f"yt-dlp --version failed (exit {completed.returncode}). {stderr or stdout}".strip(),
        )
    version = stdout.splitlines()[0].strip()
    try:
        help_completed = subprocess.run(
            [str(path), "--help"], capture_output=True, timeout=timeout, check=False
        )
        help_text = decode_process_output(help_completed.stdout)
    except (OSError, subprocess.SubprocessError):
        help_text = ""
    catalog = parse_help_text(help_text) if help_text else HelpCatalog(error="yt-dlp --help did not return output.")
    return YtDlpInfo(
        path=path,
        version=version,
        source=source,
        available=True,
        executable=True,
        help_catalog=catalog,
    )
