# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller definition for YTDock.

Run through ``scripts/freeze.py`` so the resolved build version is shared
across package metadata, executable metadata, and the frozen bundle.
"""

import sys
from pathlib import Path

SPEC_DIR = Path(SPECPATH).resolve()
ROOT = SPEC_DIR.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_config  # noqa: E402

VERSION = build_config.resolve_version()
APP_NAME = build_config.APP_NAME
RESOURCES = ROOT / "src" / "ytdl_studio" / "resources"

build_dir = ROOT / "build"
build_dir.mkdir(parents=True, exist_ok=True)
build_version_file = build_dir / "build_version.txt"
build_version_file.write_text(f"{VERSION}\n", encoding="utf-8")
version_info_file = build_dir / "windows_version.txt"
version_info_file.write_text(build_config.windows_version_info(VERSION), encoding="utf-8")

# Runtime assets only. Platform icons are embedded by EXE/BUNDLE and by the
# installer/AppImage recipes, so they do not need to be duplicated in every
# frozen bundle.
datas = [
    (str(ROOT / "LICENSE"), "."),
    (str(RESOURCES / "icon.png"), "ytdl_studio/resources"),
    (str(build_version_file), "."),
]
excludes = ["pytest", "yt_dlp", "imageio_ffmpeg"]

a = Analysis(
    [str(ROOT / "src" / "ytdl_studio" / "main.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

if sys.platform == "win32":
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name=APP_NAME,
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        upx_exclude=[],
        runtime_tmpdir=None,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon=str(RESOURCES / "icon.ico"),
        version=str(version_info_file),
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name=APP_NAME,
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        upx_exclude=[],
        runtime_tmpdir=None,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name=APP_NAME,
    )

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name=f"{APP_NAME}.app",
        icon=str(RESOURCES / "icon.icns"),
        bundle_identifier=build_config.APP_ID,
        version=VERSION,
        info_plist=build_config.macos_info_plist(VERSION),
    )
