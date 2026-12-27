# YTDL Studio

A Qt desktop client for yt-dlp. Paste a link, inspect available video or audio formats, and follow transfers from the queue. Use media you have permission to download.

**Pre-release** · Linux x86-64 has local test evidence. Windows and macOS builds are unverified. Read the [release report](docs/RELEASE.md) and [changes](CHANGELOG.md) before installation.

![Home with an empty queue, before engine setup](docs/dashboard.png)

## Install

Install [yt-dlp](https://github.com/yt-dlp/yt-dlp/releases) separately. Install [FFmpeg and FFprobe](https://ffmpeg.org/download.html) for audio conversion, merging and embedding. The app can use tools on PATH or explicit paths in **Settings → Dependencies**. Use trusted executable files. The app runs them with your user permissions.

For the Linux test candidate, compare the SHA256SUMS entry with the file, then run the following in the artifact directory.

```sh
sha256sum YTDLStudio-1.0.0-linux-x86_64.AppImage
chmod +x YTDLStudio-1.0.0-linux-x86_64.AppImage
./YTDLStudio-1.0.0-linux-x86_64.AppImage
```

If FUSE is unavailable, extract into a fresh directory with enough free space using the AppImage's `--appimage-extract` option and run `./squashfs-root/AppRun`. This build was produced on a recent Linux host. Older glibc versions may be incompatible.

For a Python installation, use Python 3.13 or 3.14 and a virtual environment. From the project root run the following.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install .
ytdl-studio
```

In Windows PowerShell, activate with `.venv\Scripts\Activate.ps1`. A wheel can replace the dot in the install command.

## First download

1. Confirm the engine is detected and choose a destination under **Settings → Downloads**.
2. On **Home**, paste one URL and click **Analyze**. Select Video or Audio. Video resolutions are upper bounds. The source and available tools determine the actual result.
3. Choose options and click **Download**. Open **Downloads** to reorder waiting jobs, check active transfers or open completed files.
4. Use **History** to find results, review failures and export data. Review exports before sharing them. They can contain source links and local paths.

![Settings](docs/settings.png)

**Home → Batch & formats** exposes playlists, output templates, subtitles and advanced format controls. **Advanced** sets shared options. **CLI Console** runs custom yt-dlp arguments. Treat pasted commands as code. Options can invoke other programs and change files. Avoid credentials in links, presets and commands. The database and exports are local plaintext. Some authentication fields are session-only. Re-enter these after restarting.

Use Ctrl+N for Home, Ctrl+Enter to analyze a focused quick download, and Ctrl+, for settings. Qt maps Ctrl shortcuts to Command on macOS. Live suspension is POSIX-specific. Partial file continuation depends on server support.

## Troubleshooting

- If analysis fails, check the URL, site access and engine version. Check for yt-dlp updates under Dependencies. Package-managed installations may require their package manager.
- If the requested format is unavailable, check FFmpeg, try Best available or inspect the source formats in Batch & formats.
- Run `ytdl-studio-cli --diagnostics` to locate the database and logs. Back up the data directory with the app closed before upgrading. Keep diagnostics private.
- For an isolated profile, set YTDL_STUDIO_DATA_DIR, YTDL_STUDIO_CACHE_DIR and YTDL_STUDIO_DOWNLOAD_DIR to separate new folders.

## Development and packaging

```sh
python3 -m pip install -e '.[dev]' build ruff
python3 -m ruff check --select F,I src tests scripts
QT_QPA_PLATFORM=offscreen python3 -m pytest -q
YTDL_STUDIO_INTEGRATION=1 QT_QPA_PLATFORM=offscreen python3 -m pytest -q
python3 -m build
python3 scripts/freeze.py
bash scripts/appimage.sh
python3 scripts/checksums.py
```

The optional integration run uses a loopback HTTP server and a real yt-dlp on PATH. The Linux packaging step requires x86-64, curl and squashfs-tools. The runtime digest is pinned. If the upstream continuous build rotates, verify a replacement independently before changing the digest or supply a matching file via RUNTIME. Work in a clean checkout because freezing replaces existing build output.

Use native runners in [.github/workflows/build.yml](.github/workflows/build.yml) for Windows (PyInstaller and Inno Setup), macOS (app bundle and DMG) and Linux (AppImage). CI builds candidates only. Before publication verify the version, dependency notices, signing, native installation, upgrades, supported extractors and checksums. No signing keys are stored in the repository.

[MIT license](LICENSE) covers the project. Qt, Python, packaging tools and external executables have their own licensing terms.
