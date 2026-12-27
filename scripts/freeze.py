"""Run from the repository root in an isolated build environment."""

import subprocess
import sys
import tomllib
from pathlib import Path

version = tomllib.loads(Path("pyproject.toml").read_text())["project"]["version"]
icon = {"darwin": "icns", "win32": "ico"}.get(sys.platform, "png")
cmd = [
    sys.executable,
    "-m",
    "PyInstaller",
    "--noconfirm",
    "--windowed",
    "--name",
    "YTDLStudio",
    "--paths",
    "src",
    "--add-data",
    f"{Path('LICENSE').resolve()}:.",
    "--exclude-module",
    "imageio_ffmpeg",
    "--add-data",
    f"{Path('src/ytdl_studio/resources').resolve()}:ytdl_studio/resources",
    "--icon",
    str(Path(f"src/ytdl_studio/resources/icon.{icon}").resolve()),
    "--specpath",
    "build",
    "--exclude-module",
    "pytest",
    "--exclude-module",
    "yt_dlp",
]
if sys.platform == "win32":
    cmd.append("--onefile")
if sys.platform == "darwin":
    cmd.extend(["--osx-bundle-identifier", "com.ytdlstudio.desktop"])
subprocess.run([*cmd, "src/ytdl_studio/main.py"], check=True)
print("Frozen YTDL Studio", version)
