"""Generate checksums for release files, excluding unpacked builds."""

import hashlib
from pathlib import Path

directory = Path("dist")
with (directory / "SHA256SUMS").open("w", encoding="utf-8", newline="\n") as checksums:
    for path in sorted(directory.iterdir()):
        if path.is_file() and path.name.endswith(
            (".whl", ".tar.gz", ".AppImage", ".dmg", ".exe")
        ):
            with path.open("rb") as source:
                digest = hashlib.file_digest(source, "sha256").hexdigest()
            print(digest, path.name, sep="  ", file=checksums)
