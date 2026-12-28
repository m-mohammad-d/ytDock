"""Shared packaging metadata, artifact names, and build-version resolution.

The default version lives in ``src/ytdl_studio/_version.py``. Setting the
``YTDOCK_BUILD_VERSION`` environment variable to a semantic version such as
``1.2.3`` overrides it for a build without changing tracked files. The
``resolve-version latest`` command keeps the source default; any other value
must be ``MAJOR.MINOR.PATCH`` (each component 0-65535).
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from ytdl_studio._version import __version__ as DEFAULT_VERSION
from ytdl_studio.core.config import (
    APP_COPYRIGHT,
    APP_DESCRIPTION,
    APP_ID,
    APP_NAME,
    APP_PUBLISHER,
    MACOS_MIN_VERSION,
)

BUILD_VERSION_ENV = "YTDOCK_BUILD_VERSION"
_SEMANTIC_VERSION = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


def resolve_version(requested: str | None = None) -> str:
    """Return a validated build version from an argument, environment, or source."""

    raw = requested if requested is not None else os.environ.get(BUILD_VERSION_ENV, "")
    value = raw.strip()
    if not value or value.lower() == "latest":
        return DEFAULT_VERSION
    match = _SEMANTIC_VERSION.fullmatch(value)
    if match is None:
        raise ValueError(
            f"Invalid version {value!r}. Use 'latest' or a semantic version "
            "MAJOR.MINOR.PATCH such as 1.2.3."
        )
    parts = tuple(int(part) for part in match.groups())
    if any(part > 65535 for part in parts):
        raise ValueError("Version components must be between 0 and 65535.")
    return value


def artifact_name(platform: str, version: str, arch: str | None = None) -> str:
    """Return the final distribution filename for a platform."""

    if platform == "linux":
        return f"{APP_NAME}-{version}-linux-x86_64.AppImage"
    if platform == "windows":
        return f"{APP_NAME}-{version}-windows-x64-setup.exe"
    if platform == "macos":
        if arch not in {"arm64", "x86_64"}:
            raise ValueError("macOS architecture must be arm64 or x86_64.")
        return f"{APP_NAME}-{version}-macos-{arch}.dmg"
    raise ValueError(f"Unsupported platform: {platform!r}")


def windows_version_info(version: str) -> str:
    """Return a PyInstaller Windows version-resource file for ``version``."""

    major, minor, patch = (int(part) for part in version.split("."))
    fields = {
        "CompanyName": APP_PUBLISHER,
        "FileDescription": APP_DESCRIPTION,
        "FileVersion": version,
        "InternalName": APP_NAME,
        "LegalCopyright": APP_COPYRIGHT,
        "OriginalFilename": f"{APP_NAME}.exe",
        "ProductName": APP_NAME,
        "ProductVersion": version,
    }
    strings = ",\n".join(
        f"        StringStruct({key!r}, {value!r})" for key, value in fields.items()
    )
    return f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=({major}, {minor}, {patch}, 0),
    prodvers=({major}, {minor}, {patch}, 0),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '040904B0',
        [
{strings}
        ])
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def macos_info_plist(version: str) -> dict[str, object]:
    """Return the Info.plist additions for the YTDock macOS app bundle."""

    return {
        "CFBundleDisplayName": APP_NAME,
        "CFBundleName": APP_NAME,
        "CFBundleExecutable": APP_NAME,
        "CFBundleIdentifier": APP_ID,
        "CFBundleIconFile": "icon.icns",
        "CFBundleShortVersionString": version,
        "CFBundleVersion": version,
        "LSMinimumSystemVersion": MACOS_MIN_VERSION,
        "NSHighResolutionCapable": True,
        "NSHumanReadableCopyright": APP_COPYRIGHT,
    }


def appimage_desktop_entry(version: str) -> str:
    """Return the freedesktop entry used at the root of the AppImage AppDir."""

    return f"""[Desktop Entry]
Type=Application
Version=1.0
Name={APP_NAME}
Comment={APP_DESCRIPTION}
Exec={APP_NAME}
Icon={APP_ID}
Terminal=false
Categories=AudioVideo;Network;
StartupWMClass={APP_NAME}
X-AppImage-Identifier={APP_ID}
X-AppImage-Name={APP_NAME}
X-AppImage-Version={version}
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="YTDock build metadata helper")
    subparsers = parser.add_subparsers(dest="command", required=True)

    resolve = subparsers.add_parser("resolve-version", help="Resolve latest or a semantic version")
    resolve.add_argument("requested", nargs="?", default=None)

    subparsers.add_parser("app-name", help="Print the application and executable name")
    subparsers.add_parser("app-id", help="Print the Linux/macOS application identifier")

    artifact = subparsers.add_parser("artifact-name", help="Print a final artifact filename")
    artifact.add_argument("platform", choices=("linux", "windows", "macos"))
    artifact.add_argument("version", nargs="?", default=None)
    artifact.add_argument("arch", nargs="?", default=None)

    desktop = subparsers.add_parser("desktop-entry", help="Print the AppImage desktop entry")
    desktop.add_argument("version", nargs="?", default=None)

    version_info = subparsers.add_parser("windows-version-info", help="Print Windows version metadata")
    version_info.add_argument("version", nargs="?", default=None)

    args = parser.parse_args(argv)
    try:
        if args.command == "resolve-version":
            print(resolve_version(args.requested))
            return 0
        if args.command == "app-name":
            print(APP_NAME)
            return 0
        if args.command == "app-id":
            print(APP_ID)
            return 0
        version = resolve_version(args.version)
        if args.command == "artifact-name":
            print(artifact_name(args.platform, version, args.arch))
        elif args.command == "desktop-entry":
            print(appimage_desktop_entry(version), end="")
        elif args.command == "windows-version-info":
            print(windows_version_info(version), end="")
    except ValueError as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
