"""Playlist item selection parsing and validation.

Supported syntax mirrors yt-dlp's ``--playlist-items`` with canonical colon
ranges: ``1:3,5,8:10``. Single indices, ranges, stepped ranges, ``all`` and
``last`` are accepted. Hyphen ranges (``1-3``) are accepted for backwards
compatibility and canonicalized to colon form. Invalid input, duplicates,
out-of-range indices, and unavailable items are rejected with readable errors.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from ytdl_studio.core.exceptions import ValidationError
from ytdl_studio.downloads.models import PlaylistOptions

_SINGLE_RE = re.compile(r"^\d+$")
_RANGE_RE = re.compile(r"^(\d+)\s*[:\-]\s*(\d+)$")
_STEP_RANGE_RE = re.compile(r"^(\d+)\s*:\s*(\d+)\s*:\s*(\d+)$")


def _parse_single(token: str, total_items: int | None) -> int:
    if token.lower() == "last":
        if total_items is None:
            raise ValidationError(
                "“last” requires the playlist size. Inspect the playlist first or enter a numeric index."
            )
        return total_items
    if not _SINGLE_RE.fullmatch(token):
        if token.startswith("-"):
            raise ValidationError(
                f"Playlist item index “{token}” is invalid. Indices start at 1 and cannot be negative."
            )
        raise ValidationError(
            f"Invalid playlist item “{token}”. Use numbers (5), ranges (1:3), or a comma-separated list (1:3,5,8:10)."
        )
    value = int(token)
    if value <= 0:
        raise ValidationError(
            f"Playlist item index “{token}” is invalid. Indices start at 1."
        )
    return value


def parse_playlist_items(
    spec: str,
    *,
    total_items: int | None = None,
    unavailable: Mapping[int, str] | Sequence[int] | set[int] | None = None,
) -> tuple[int, ...]:
    """Parse a playlist selection string into sorted, unique indices."""

    text = (spec or "").strip()
    if not text:
        return ()
    if text.lower() == "all":
        if total_items is None or total_items <= 0:
            raise ValidationError(
                "“all” requires a known, non-empty playlist. Inspect the playlist first."
            )
        indices = list(range(1, total_items + 1))
        _check_unavailable(indices, unavailable)
        return tuple(indices)

    raw_parts = text.split(",")
    if any(not part.strip() for part in raw_parts):
        raise ValidationError(
            "Playlist selection contains an empty item. Remove extra commas, e.g. use 1:3,5."
        )
    selected: list[int] = []
    seen: set[int] = set()
    for raw_part in raw_parts:
        token = raw_part.strip()
        if not token:
            raise ValidationError("Playlist selection contains an empty item.")
        if token.startswith("-"):
            raise ValidationError(
                f"Playlist item index “{token}” is invalid. Indices start at 1 and cannot be negative."
            )
        if "/" in token or " " in token or ";" in token or ".." in token:
            raise ValidationError(
                f"Malformed playlist selection “{token}”. Use 1:3,5,8:10."
            )
        if token.lower() == "all":
            if total_items is None or total_items <= 0:
                raise ValidationError(
                    "“all” requires a known, non-empty playlist. Inspect the playlist first."
                )
            values = list(range(1, total_items + 1))
        elif (match := _STEP_RANGE_RE.fullmatch(token)) is not None:
            start, end, step = (int(group) for group in match.groups())
            if start <= 0 or end <= 0:
                raise ValidationError(
                    f"Playlist range “{token}” is invalid. Indices start at 1."
                )
            if end < start:
                raise ValidationError(
                    f"Playlist range “{token}” is invalid: the end index is before the start index."
                )
            if step <= 0:
                raise ValidationError(
                    f"Playlist range “{token}” is invalid: the step must be at least 1."
                )
            values = list(range(start, end + 1, step))
        elif (match := _RANGE_RE.fullmatch(token)) is not None:
            start, end = (int(group) for group in match.groups())
            if start <= 0 or end <= 0:
                raise ValidationError(
                    f"Playlist range “{token}” is invalid. Indices start at 1."
                )
            if end < start:
                raise ValidationError(
                    f"Playlist range “{token}” is invalid: the end index is before the start index."
                )
            values = list(range(start, end + 1))
        elif "-" in token or ":" in token:
            raise ValidationError(
                f"Invalid playlist range “{token}”. Use a single range such as 1:3 or a stepped range 1:9:2."
            )
        else:
            values = [_parse_single(token, total_items)]
        if total_items is not None:
            for value in values:
                if value > total_items:
                    raise ValidationError(
                        f"Playlist item {value} is out of range. This playlist has {total_items} item"
                        f"{'s' if total_items != 1 else ''}."
                    )
        for value in values:
            if value in seen:
                raise ValidationError(
                    f"Playlist item {value} is selected more than once. Remove duplicate indices or overlapping ranges."
                )
            seen.add(value)
            selected.append(value)
    _check_unavailable(selected, unavailable)
    return tuple(sorted(selected))


def _check_unavailable(
    indices: Sequence[int],
    unavailable: Mapping[int, str] | Sequence[int] | set[int] | None,
) -> None:
    if not unavailable:
        return
    if isinstance(unavailable, Mapping):
        hits = [(index, str(unavailable[index])) for index in indices if index in unavailable]
    else:
        lookup = set(unavailable)
        hits = [(index, "unavailable") for index in indices if index in lookup]
    if not hits:
        return
    details = "; ".join(
        f"item {index} ({reason or 'unavailable'})" for index, reason in hits
    )
    raise ValidationError(
        f"Cannot download unavailable playlist item{'s' if len(hits) != 1 else ''}: {details}. "
        "Deselect unavailable entries or choose other items."
    )


def canonicalize_playlist_items(indices: Sequence[int]) -> str:
    """Compress sorted indices into ``1:3,5,8:10`` form."""

    values = sorted(dict.fromkeys(int(index) for index in indices))
    if not values:
        return ""
    if any(value <= 0 for value in values):
        raise ValidationError("Playlist indices start at 1.")
    parts: list[str] = []
    start = previous = values[0]
    for value in values[1:]:
        if value == previous + 1:
            previous = value
            continue
        parts.append(f"{start}" if start == previous else f"{start}:{previous}")
        start = previous = value
    parts.append(f"{start}" if start == previous else f"{start}:{previous}")
    return ",".join(parts)


def validate_playlist_options(
    options: PlaylistOptions,
    *,
    total_items: int | None = None,
    unavailable: Mapping[int, str] | Sequence[int] | set[int] | None = None,
) -> tuple[int, ...]:
    """Validate a :class:`PlaylistOptions` block.

    Returns the explicit selected indices. An empty tuple means "no explicit
    selection" (download the whole playlist / apply start-end).
    """

    if options.start is not None:
        if options.start <= 0:
            raise ValidationError("Playlist start must be 1 or greater.")
        if total_items is not None and options.start > total_items:
            raise ValidationError(
                f"Playlist start {options.start} is out of range. This playlist has {total_items} item"
                f"{'s' if total_items != 1 else ''}."
            )
    if options.end is not None:
        if options.end <= 0:
            raise ValidationError("Playlist end must be 1 or greater.")
        if options.start is not None and options.end < options.start:
            raise ValidationError(
                f"Playlist range {options.start}:{options.end} is invalid: the end is before the start."
            )
        if total_items is not None and options.end > total_items:
            raise ValidationError(
                f"Playlist end {options.end} is out of range. This playlist has {total_items} item"
                f"{'s' if total_items != 1 else ''}."
            )
    if options.max_downloads is not None and options.max_downloads <= 0:
        raise ValidationError("Max downloads must be 1 or greater.")

    if options.items.strip():
        return parse_playlist_items(
            options.items, total_items=total_items, unavailable=unavailable
        )
    if options.selected_items:
        explicit = parse_playlist_items(
            ",".join(str(int(i)) for i in options.selected_items),
            total_items=total_items,
            unavailable=unavailable,
        )
        return explicit
    if total_items is None:
        return ()
    start = options.start or 1
    end = options.end if options.end is not None else total_items
    end = min(end, total_items)
    if start > total_items or end < start:
        raise ValidationError(
            f"Playlist range {start}:{end} does not select any items in this {total_items}-item playlist."
        )
    indices = list(range(start, end + 1))
    _check_unavailable(indices, unavailable)
    return tuple(indices)
