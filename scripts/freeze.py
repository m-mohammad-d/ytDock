#!/usr/bin/env python3
"""Freeze YTDock with PyInstaller using the repository's shared build config.

Outputs:
- Linux: ``dist/YTDock/`` (consumed by ``scripts/appimage.sh``)
- Windows: single-file ``dist/YTDock.exe`` (consumed by ``scripts/installer.iss``)
- macOS: ``dist/YTDock.app`` (consumed by the DMG workflow)
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_config  # noqa: E402


def main() -> int:
    version = build_config.resolve_version()
    env = os.environ.copy()
    env[build_config.BUILD_VERSION_ENV] = version
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--distpath",
        str(ROOT / "dist"),
        "--workpath",
        str(ROOT / "build" / "pyinstaller"),
        str(ROOT / "packaging" / "YTDock.spec"),
    ]
    subprocess.run(command, cwd=ROOT, env=env, check=True)
    print(f"Frozen {build_config.APP_NAME} {version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
