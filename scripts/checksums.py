"""Generate SHA-256 checksums for final YTDock distribution artifacts.

Only the releaseable platform packages are included; Python build outputs,
frozen application directories, and intermediate executables are excluded.
"""

from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_SEMVER = r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)"
_ARTIFACT_PATTERNS = (
    re.compile(rf"^YTDock-{_SEMVER}-linux-x86_64\.AppImage$"),
    re.compile(rf"^YTDock-{_SEMVER}-windows-x64-setup\.exe$"),
    re.compile(rf"^YTDock-{_SEMVER}-macos-(?:arm64|x86_64)\.dmg$"),
)


def distribution_artifacts(directory: Path) -> list[Path]:
    """Return final distribution files in deterministic order."""

    return sorted(
        path
        for path in directory.iterdir()
        if path.is_file() and any(pattern.fullmatch(path.name) for pattern in _ARTIFACT_PATTERNS)
    )


def main() -> int:
    directory = ROOT / "dist"
    artifacts = distribution_artifacts(directory)
    if not artifacts:
        print("No YTDock distribution artifacts found in dist/.", file=sys.stderr)
        return 1
    with (directory / "SHA256SUMS").open("w", encoding="utf-8", newline="\n") as checksums:
        for path in artifacts:
            with path.open("rb") as source:
                digest = hashlib.file_digest(source, "sha256").hexdigest()
            print(digest, path.name, sep="  ", file=checksums)
            print(f"{digest}  {path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
