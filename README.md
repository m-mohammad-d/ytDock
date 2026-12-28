# YTDock

**YTDock** is the application and packaging name used across every platform: Python package `ytdock`, GUI command `ytdock`, console command `ytdock-cli`, frozen executable `YTDock`, and distribution artifacts named `YTDock-*`.

A cross-platform Qt desktop front end for [yt-dlp](https://github.com/yt-dlp/yt-dlp): inspect links, choose formats, queue and monitor downloads, and manage completed media locally.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.13 | 3.14](https://img.shields.io/badge/Python-3.13%20%7C%203.14-blue.svg)](pyproject.toml)


## Screenshots

![YTDock Home page with the Quick download form and an empty queue; yt-dlp is not detected](docs/dashboard.png)

*Home → Quick download with an empty queue, shown before yt-dlp is configured. This and the following image are offscreen Qt renders with no account or production data.*

![YTDock Settings page on the General tab](docs/settings.png)

*Settings → General. Changes on this page are saved immediately.*

## Table of Contents

- [YTDock](#ytdock)
  - [Screenshots](#screenshots)
  - [Table of Contents](#table-of-contents)
  - [Overview](#overview)
    - [Release status and platform coverage](#release-status-and-platform-coverage)
  - [Features](#features)
    - [Download workflows](#download-workflows)
    - [Queue, library, and history](#queue-library-and-history)
    - [Configuration and tooling](#configuration-and-tooling)
    - [Safety and data-handling controls](#safety-and-data-handling-controls)
  - [Technology Stack](#technology-stack)
  - [Requirements](#requirements)
    - [Application and external tools](#application-and-external-tools)
    - [JavaScript runtimes](#javascript-runtimes)
  - [Installation](#installation)
    - [Linux AppImage (candidate build only)](#linux-appimage-candidate-build-only)
    - [Python package from source](#python-package-from-source)
    - [Command-line options](#command-line-options)
  - [Usage Guide](#usage-guide)
    - [Navigation and shortcuts](#navigation-and-shortcuts)
    - [Quick download](#quick-download)
    - [Batch and formats](#batch-and-formats)
    - [Queue and active downloads](#queue-and-active-downloads)
    - [Library, History, and Activity](#library-history-and-activity)
    - [Advanced options](#advanced-options)
    - [CLI Console](#cli-console)
    - [Settings](#settings)
  - [Authentication and Cookies](#authentication-and-cookies)
  - [Local Data and Security](#local-data-and-security)
    - [Storage locations](#storage-locations)
    - [Security boundaries and limitations](#security-boundaries-and-limitations)
  - [Known Limitations and Unverified Areas](#known-limitations-and-unverified-areas)
  - [Troubleshooting](#troubleshooting)
  - [Development and Testing](#development-and-testing)
    - [Building candidate artifacts](#building-candidate-artifacts)
    - [Recorded test evidence](#recorded-test-evidence)
    - [Continuous integration](#continuous-integration)
  - [Project Structure](#project-structure)
  - [Contributing](#contributing)
  - [License](#license)

## Overview

YTDock wraps an external `yt-dlp` executable in a PySide6 desktop interface and stores its queue, history, and settings in a local SQLite database. It can analyze links asynchronously, build yt-dlp argument lists directly without a shell, run transfers through managed child processes, and display progress, logs, thumbnails, and results. A separate **CLI Console** exposes raw yt-dlp arguments, and an **Advanced** page exposes structured yt-dlp options that do not fit the standard form.

The application does **not** bundle yt-dlp, FFmpeg, FFprobe, or a JavaScript runtime by default. Those are separate tools that you install and point the app to when they are not found automatically. Download only media you own or have permission to download, and follow the terms of the sites you use.

### Release status and platform coverage

| Platform | Distribution format | Verification status |
|---|---|---|
| Linux x86-64 | AppImage only | Unit and UI tests, local frozen build, AppImage build, `--version`, and extracted launch checks were exercised locally. Native display and FUSE mounting are unverified. |
| Windows x64 | Inno Setup installer EXE only | Installer and metadata configuration validated locally; native build, installation, upgrade, and runtime are unverified. |
| macOS arm64 / x86_64 | Application bundle in DMG only | Bundle metadata and DMG workflow configuration validated locally; native Intel/Apple Silicon builds, installation, signing, notarization, and runtime are unverified. |

## Features

### Download workflows

- **Home → Quick download** accepts one URL and provides **Paste**, **Analyze**, **Video**/**Audio** selection, a metadata-driven quality list, and a **Download** button. **Options** reveals **Subtitles**, **Embed metadata**, and **Embed thumbnail**. The form requires a working yt-dlp for analysis. Audio mode and embedding controls require FFmpeg; video mode can still download a single-file format without it.
- **Home → Batch & formats** opens the **New Download** page with **Inspect link**, **Formats**, **Playlist**, and **Details** tabs. It includes **Format & quality**, **Audio only**, **Output & naming**, **Audio extraction & post-processing**, **Subtitles**, **Extra files & metadata**, **Per-task arguments**, and **Raw CLI mode** sections. A **Command preview (credentials redacted)** shows the resulting yt-dlp arguments before submission.
- **Submission choices:** **Download first** inserts a task at the front of the queue and opens **Active**; **Add to Queue** appends it and opens **Queued**. **Save as defaults** stores reusable form defaults, and **Reset** clears the page.
- **Format selection** uses high-level preferences such as resolution, frame rate, video codec, container, audio quality, and audio codec rather than requiring selector syntax. Resolution choices act as upper bounds, codec preferences fall back when unavailable, and the actual result depends on the source and available tools.
- **Playlist selection** supports `all`, `last`, single indices, comma-separated ranges such as `1:3,5,8:10`, stepped ranges such as `1:10:2`, and legacy hyphen ranges. Invalid, duplicate, out-of-range, or unavailable explicitly selected items are rejected. Selected playlists expand into per-item tasks, and a task with some failed entries is reported as **Completed with errors**.
- **Subtitles** provides **Off**, **Manual subtitles**, **Auto-generated captions**, and **Manual + auto-generated** modes, language selection, **All available languages**, **Embed subtitles into video**, and **Subtitles only (skip video/audio)**. Subtitle conversion to `srt`, `vtt`, `ass`, or `lrc` is available with FFmpeg; preferred formats can also include `ttml`, `json3`, and `srv1`/`srv2`/`srv3`.
- **Raw CLI mode** passes per-task arguments verbatim instead of managed options. It handles one task at a time, ignores the managed subtitle controls, and skips managed URL, progress-template, and history file tracking; include the target URL in the arguments if needed. This mode is powerful and unmanaged.

### Queue, library, and history

- **Downloads → Queued** lists pending tasks with **Move up**, **Move down**, **Start next**, and **Remove from queue**, plus pending/running/paused/speed statistics. Concurrent downloads default to 3 and can be configured from 1 to 10.
- **Downloads → Active** shows live progress and per-task **Pause**, **Resume**, **Cancel**, and **Details & log** actions. Live suspension is POSIX-only; Windows displays “Pausing is not supported on Windows. Cancel the download and retry it later; partial files resume.” Resuming partial files also depends on server and yt-dlp support.
- **Downloads → Completed** provides search and sorting for finished tasks and access to open files or manage records.
- **Recovery and retries:** on startup, tasks left active or paused are reset to queued and re-dispatched. Failed downloads can retry automatically up to 3 times by default; the retry limit is configurable from 0 to 20. Queue and history records persist in SQLite.
- **Library** shows completed downloads whose files still exist on disk as cards with thumbnails, duration, and size. It supports search, type and sort filters, opening a file or its folder, viewing details, collapsing grouped playlist/channel records, exporting an M3U playlist, and removing an entry from the library and history while keeping the file on disk.
- **History** provides search, status filters, sorting, URL copying, retrying, redownloading, **Details & log**, **Export JSON**, **Export CSV**, and removal. When output files exist, removal offers **Keep files & remove entry** or **Delete files too**; **Clear history** removes history records but keeps files on disk.
- **History → Activity** summarizes download activity with completed/failed counts for the last 14 days, recent downloads, engine status, and throughput/storage information.

### Configuration and tooling

- **Settings** has **General**, **Downloads**, **Dependencies**, **Diagnostics**, and **About** tabs. Changes are saved immediately.
  - **General:** **Appearance & startup** (theme, startup page, toast notifications, language) and **Logging** (log level and recording yt-dlp informational output). The interface ships in English only.
  - **Downloads:** **Folders** (default download and temporary folders, default media type, preferred resolution), **Queue & defaults** (concurrency, retry, **Ask where to save each download**, `--ignore-config`), and **Audio & subtitles defaults**. Defaults include output template `%(title)s [%(id)s].%(ext)s`, format `bv*+ba/b`, automatic retry on, and `--ignore-config` on.
  - **Dependencies:** yt-dlp and FFmpeg/FFprobe detection, executable paths, **Use automatic** / **Use automatic paths**, **Check for updates**, **Update yt-dlp now**, and encoder information.
  - **Diagnostics:** live environment details, **Copy diagnostics**, **Open log folder**, **Open data folder**, **Clear thumbnail cache**, and **Reset all settings…**. Resetting restores defaults, clears session-only secrets, and leaves download history and files untouched.
  - **About:** version, stack, license, and project links.
- **Advanced** exposes 136 structured yt-dlp options across nine categories: **Network**, **Authentication**, **Download Behavior**, **Format Selection**, **Metadata**, **Post-processing**, **SponsorBlock**, **Extractor Configuration**, and **Logging & Diagnostics**. It includes search, per-category reset, conflict notices, **Save changes**, **Discard**, and a **CLI reference** tab that reads installed `yt-dlp --help` output and can **Insert in CLI Console**. Options that conflict with managed settings are marked.
- **CLI Console** runs custom yt-dlp arguments without a shell. It offers **Run**, **Stop**, **Quick templates** (Version, List formats, Inspect metadata, Best MP4, MP3 audio, Embed subtitles, SponsorBlock, Update yt-dlp), **Saved presets**, **Output**, **Auto-scroll**, **Copy output**, **Clear**, and preset save/delete controls. Credential-bearing commands are masked in output and cannot be saved as presets; runs are not added to download history.
- **yt-dlp handling:** the app detects a configured executable, bundled candidates, `PATH`, and common install locations. Update checks query the official yt-dlp GitHub releases and download nothing until you confirm an update; updating runs the executable's own `-U` self-update, which works only for self-updating builds with write access.
- **FFmpeg/FFprobe handling:** both are detected automatically or set explicitly. FFmpeg is required for merging separate streams, audio conversion, embedding metadata/thumbnails/subtitles, subtitle conversion, and SponsorBlock removal; FFprobe is looked up next to the configured FFmpeg.
- **JavaScript runtime detection:** recent yt-dlp releases use an external JavaScript runtime to solve some site challenges, including YouTube JavaScript challenges. The app searches for `deno`, `node`, `quickjs` (`qjs`/`quickjs`), and `bun` and passes detected runtimes to yt-dlp when its help advertises `--js-runtimes`, unless you configured `js_runtimes` yourself.

### Safety and data-handling controls

- Subprocesses receive argument lists directly through `QProcess`; user input is never passed to a shell by the application.
- URLs, options, and presets carrying recognized credentials are rejected at persistence boundaries. Command previews, logs, and CLI output mask or redact credentials, cookies, and tokens.
- Sensitive advanced fields such as `password`, `twofactor`, `video_password`, `custom_headers`, and proxy URLs are kept in memory for the current session only. Other sensitive path fields are persisted but masked in previews.
- CSV exports escape cells that begin with formula prefixes. Destructive operations such as deleting files, clearing history, resetting settings, updating yt-dlp, and running custom CLI commands require confirmation.
- Custom yt-dlp arguments, raw CLI mode, and the CLI Console remain unsandboxed: options can invoke external programs, write or delete files, and change yt-dlp behavior. Treat pasted commands as code.

## Technology Stack

| Layer | Technology |
|---|---|
| Language | Python `>=3.13`; classifiers for 3.13 and 3.14 |
| Desktop UI | PySide6-Essentials `>=6.8,<6.11` (Qt 6) |
| Persistence | SQLAlchemy `>=2.0,<2.1` with SQLite in WAL mode |
| Download engine | External `yt-dlp` executable, invoked with argv lists through `QProcess` |
| Media processing | External `ffmpeg` and `ffprobe` (for merging, conversion, embedding, and SponsorBlock removal) |
| JavaScript runtimes | Optional external `deno`, `node`, `quickjs`/`qjs`, or `bun`, detected automatically |
| Packaging | setuptools `>=77,<82`, PyInstaller `>=6.11,<7`, Pillow `>=11,<13`, AppImage type-2 runtime, Inno Setup recipe |
| Tests and linting | pytest `>=8,<10`, pytest-qt, pytest-cov, ruff (installed separately in development) |
| CI | GitHub Actions candidate builds on Ubuntu 24.04, Windows 2025, macOS 15, and macOS 15 Intel |

## Requirements

### Application and external tools

- **Operating system:** Linux, Windows, or macOS. Only Linux x86-64 has local test evidence; Windows and macOS remain unverified (see [Release status](#release-status-and-platform-coverage)).
- **Python installation:** Python 3.13 or 3.14 with `pip` and a virtual environment. Python is not needed when running a frozen build.
- **yt-dlp:** required for link analysis, managed downloads, and raw yt-dlp arguments. It is external and not bundled by default. Linux AppImage and frozen builds also require a separate yt-dlp installation or a configured executable path.
- **FFmpeg/FFprobe:** external and optional for simple single-file downloads. Required for separate video/audio stream merging, audio extraction/conversion, embedding metadata, thumbnails, or subtitles, subtitle conversion, and SponsorBlock removal. FFprobe is expected next to FFmpeg or set explicitly.
- **Linux AppImage:** x86-64 Linux with FUSE for direct mounting, or `--appimage-extract` as a fallback. The candidate was built on a recent Linux host; older glibc versions may be incompatible. The AppImage bundles neither yt-dlp nor FFmpeg.

Install yt-dlp and FFmpeg using trusted packages or official builds for your platform. Configure explicit paths under **Settings → Dependencies** if automatic detection fails. The app runs these executables with your user permissions.

### JavaScript runtimes

Recent yt-dlp releases require a JavaScript runtime for some YouTube challenges. Only Deno is enabled by yt-dlp by default, so a machine with Node.js, Bun, or QuickJS can otherwise fail with “Requested format is not available”.

YTDock detects runtimes in this order:

1. `deno`
2. `node`
3. `quickjs` (executable names `qjs` or `quickjs`)
4. `bun`

It checks `PATH` first, then common user locations: `~/.deno/bin/deno`, `~/.volta/bin/node`, nvm and fnm Node installations, `~/.local/bin/qjs`, `~/.local/bin/quickjs`, `~/.bun/bin/bun`, and `/opt/homebrew/bin/node` on macOS. Runtimes outside `PATH` are passed with an explicit path. Detection is automatic unless you set the **JavaScript runtimes** option in **Advanced → Extractor Configuration**. Installing any one supported runtime is usually sufficient.

## Installation

There is no published release or PyPI package. Use a local candidate build, a CI artifact, or install from source.

### Linux AppImage (candidate build only)

After building locally or obtaining a trusted CI candidate artifact, the files live under `dist/`:

- `YTDock-1.0.0-linux-x86_64.AppImage`
- `SHA256SUMS`

Verify the checksum before running the file. From the directory containing the artifact and `SHA256SUMS`:

```sh
sha256sum -c SHA256SUMS --ignore-missing
chmod +x YTDock-1.0.0-linux-x86_64.AppImage
./YTDock-1.0.0-linux-x86_64.AppImage
```

If FUSE is unavailable, extract the AppImage into a fresh directory with enough free space and run the extracted `AppRun`:

```sh
mkdir -p /tmp/ytdock-appimage
cd /tmp/ytdock-appimage
/path/to/YTDock-1.0.0-linux-x86_64.AppImage --appimage-extract
./squashfs-root/AppRun
```

Only local command-line and extracted smoke checks have been performed. Native display, FUSE mounting, and older Linux distributions are unverified. The optional Qt TIFF image plugin may need `libtiff.so.5` on the host. Windows installer and macOS DMG packaging inputs are configured in the build scripts and workflow.

### Python package from source

Use Python 3.13 or 3.14 and a virtual environment. From the repository root on Linux or macOS:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
ytdock
```

On Windows PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install .
ytdock
```

`python -m pip install .` installs the project from the local checkout; no PyPI release is available. A locally built wheel can be installed with `pip` instead. The GUI command is `ytdock`; `ytdock-cli` launches the same application with console logging. On Windows, `ytdock` is a windowed GUI entry point without console log output, while `ytdock-cli` is the console-script equivalent.

### Command-line options

Both entry points accept the same application options and forward unrecognized arguments to Qt:

| Option | Behavior |
|---|---|
| `ytdock` | Start the GUI with console logging disabled on Windows. |
| `ytdock-cli` | Start the application with console logging enabled. |
| `--version` | Print `YTDock 1.0.0` and exit. |
| `--diagnostics` | Detect engines, print an environment/configuration diagnostics report, and exit without opening a window. |
| `--data-dir PATH` | Use `PATH` for the database, logs, and settings by setting `YTDOCK_DATA_DIR` for this process. |
| `-h`, `--help` | Show application argument help. |

## Usage Guide

### Navigation and shortcuts

The sidebar is grouped into **Workspace** and **Tools**. Some sidebar destinations show sub-tabs directly below the top bar.

| Sidebar destination | Views or tabs | Purpose |
|---|---|---|
| **Home** | **Quick download**, **Batch & formats** | Paste a single link for a fast download, or open the detailed **New Download** form. |
| **Downloads** | **Queued**, **Active**, **Completed** | Reorder pending work, monitor or control running tasks, and browse finished results. |
| **Library** | — | Browse completed media that still exists on disk. |
| **History** | **History**, **Activity** | Review records, retry or remove entries, export data, and view activity summaries. |
| **Advanced** | **Structured options**, **CLI reference** | Configure shared yt-dlp options and inspect the installed engine's help. |
| **CLI Console** | — | Run arbitrary yt-dlp arguments directly. |
| **Settings** | **General**, **Downloads**, **Dependencies**, **Diagnostics**, **About** | Configure folders, defaults, engines, and maintenance actions. Settings is available from the sidebar and the top bar. |

The sidebar compacts into an icon rail in narrow windows. The top bar shows the current page title, engine warning chip when yt-dlp is missing, live speed/activity chip, theme toggle, and Settings shortcut.

| Shortcut | Action |
|---|---|
| `Ctrl+N` | Go to **Home**. |
| `Ctrl+Enter` or `Ctrl+Return` | Analyze the focused Quick download field. |
| `Ctrl+,` | Open **Settings**. |
| `Ctrl+1` … `Ctrl+9` | Go to Home, New Download (**Batch & formats**), Queued, Active, History, Library, Advanced, CLI Console, and Settings respectively. |

Qt maps `Ctrl` shortcuts to `Command` on macOS.

### Quick download

1. Open **Home → Quick download**. If the sidebar or top bar reports **yt-dlp not detected**, install yt-dlp or configure it under **Settings → Dependencies** first.
2. Paste one video or playlist URL into the field and click **Analyze**. **Paste** reads the clipboard. Analysis is required before the format controls and **Download** become available.
3. Choose **Video** or **Audio** and select a quality from the metadata-driven list. Video resolutions are maximums; yt-dlp falls back to the best available match.
4. Click **Options** to reveal **Subtitles**, **Embed metadata**, and **Embed thumbnail**. Embedding requires FFmpeg; the thumbnail option additionally requires a thumbnail and a compatible audio/container format.
5. If **Ask where to save each download** is enabled in Settings, choose a folder. Click **Download** to enqueue the task. It appears in the **Download queue** section below on Home; open **Downloads** for the full **Queued**, **Active**, and **Completed** views.

FFmpeg is not required for a single-file video download, but **Download** is disabled for audio mode without FFmpeg, and post-processing options remain unavailable without it.

### Batch and formats

Open **Home → Batch & formats** (or press `Ctrl+2`) for the **New Download** page.

1. Paste one or more valid links. **Inspect link** is enabled only when exactly one valid link is present and fetches its title, formats, and playlist metadata; multiple valid links can still be queued together in one batch. Unrecognized tokens are reported and skipped.
2. Use the tabs:
   - **Formats** — choose format quality, audio-only mode, container/codecs, output naming, temporary files, and post-processing. Sections include **Format & quality**, **Output & naming**, **Audio only**, **Audio extraction & post-processing**, **Subtitles**, and **Extra files & metadata**.
   - **Playlist** — inspect entries and specify the selection expression. Supported expressions include `all`, `last`, `1:3,5,8:10`, stepped ranges such as `1:10:2`, and hyphen ranges such as `1-3`. Selected items expand into individual download rows; unavailable explicitly chosen items block submission.
   - **Details** — review parsed metadata before downloading.
3. Expand **Per-task arguments** for arguments specific to this task. Enable **Raw CLI mode** only if you want to bypass managed arguments; it supports one task at a time and disables managed URL, progress-template, and subtitle handling.
4. Review **Command preview (credentials redacted)**. Credential-bearing extra arguments are rejected before a task is persisted.
5. Use **Save as defaults** to reuse the current form defaults, **Reset** to clear the form, **Download first** to insert the task at the front of the queue, or **Add to Queue** to append it.

Subtitle mode **Manual subtitles** or **Manual + auto-generated** can embed subtitles or produce subtitle-only output. Conversion targets are `srt`, `vtt`, `ass`, and `lrc`; preferred-format lists also accept `ttml`, `json3`, `srv1`, `srv2`, `srv3`, `best`, and `any`. Subtitle conversion and embedding require FFmpeg.

### Queue and active downloads

- **Downloads → Queued** shows tasks waiting for a free slot. Use **Move up**, **Move down**, **Start next**, and the remove control to adjust order. **View active downloads** opens the running view.
- **Downloads → Active** shows progress, speed, and ETA per task. Use **Pause**/**Resume**, **Cancel**, and **Details & log**. Live suspension is supported only on POSIX platforms; on Windows the UI reports that pausing is not supported and suggests canceling and retrying later.
- Tasks interrupted by a crash or exit are requeued at startup and run again in their recovered order. Partial file continuation depends on yt-dlp and the server.
- Automatic retries default to a maximum of 3 and can be set from 0 to 20 under **Settings → Downloads → Queue & defaults**. Concurrency defaults to 3 and can be set from 1 to 10.
- **Downloads → Completed** lists finished downloads with search, sort, open-file, and management actions.

### Library, History, and Activity

- **Library** shows completed downloads whose output files still exist. Filter by kind, search, and sort; open the file or containing folder; view details; collapse or expand grouped playlist/channel entries; and **Export playlist (.m3u)**. Removing an entry from the library removes its library and history record but keeps the downloaded file on disk.
- **History → History** lists terminal records with search, status filtering, and sorting. Actions include copying the source URL, retrying or redownloading, **Details & log**, **Export JSON**, **Export CSV**, and removing entries. Removing a record that still has files lets you choose **Keep files & remove entry**, **Delete files too**, or **Cancel**. **Clear history** removes all terminal records but keeps files on disk.
- **History → Activity** shows completed and failed counts for the last 14 days, recent downloads, engine status, and throughput/storage details.
- Exports contain source links, titles, and local file paths. Review exported JSON, CSV, and M3U files before sharing them.

### Advanced options

**Advanced → Structured options** edits shared yt-dlp settings that apply to managed downloads. Use the search box or category filter, enable an option, and click **Save changes**; **Discard** reverts unsaved edits and **Clear category** resets that category. Options that conflict with managed settings display a conflict notice.

The page covers 136 options in **Network**, **Authentication**, **Download Behavior**, **Format Selection**, **Metadata**, **Post-processing**, **SponsorBlock**, **Extractor Configuration**, and **Logging & Diagnostics**. The following options are session-only and are never written to the settings database: `proxy`, `geo_verification_proxy`, `custom_headers`, `username`, `password`, `twofactor`, `video_password`, `netrc_cmd`, `client_certificate_password`, `ap_username`, and `ap_password`. Re-enter them after restarting the app.

The **CLI reference** tab shows the installed yt-dlp's help output, supports copying a flag, and provides **Insert in CLI Console**. Use the refresh control to re-read `yt-dlp --help` after updating yt-dlp.

The **Global extra arguments** field on this page applies raw yt-dlp flags to every structured download and metadata check. Per-task arguments belong on the **New Download** page. Both fields are powerful: recognized credentials are rejected, but other flags can still change files or launch programs.

### CLI Console

**CLI Console** runs custom yt-dlp arguments against the configured executable. Commands are tokenized without a shell, so quoting groups tokens but shell operators are not interpreted.

1. Enter arguments (for example, `-F "https://…"` or `--dump-single-json --flat-playlist "URL"`), or choose a **Quick template**.
2. Click **Run** and confirm. Use **Stop** to terminate the process.
3. Review **Output**; **Auto-scroll** follows new output, **Copy output** copies it, and **Clear** empties the view.
4. Use **Save current…** to store a reusable preset and the delete control to remove the selected preset. Commands containing credential-bearing options are masked in output and rejected for preset saving. Presets are loaded into the console only, not executed automatically.

CLI runs are separate from managed downloads and are not added to download history. They can invoke external programs and modify files; run only commands you understand.

### Settings

- **General → Appearance & startup** sets the theme (Dark by default), startup page (Home by default, with an option to return to the last opened page), and toast notifications. The interface language is English only; no translation catalog is included.
- **General → Logging** sets the log level and whether to record yt-dlp informational output in the application log. Logs use JSON lines with rotating files and redact credentials, cookies, and tokens before writing.
- **Downloads → Folders** sets the default download folder and temporary folder, plus the default media type and preferred resolution. **Queue & defaults** sets concurrency, automatic retry, retry count, and `--ignore-config` (on by default). **Audio & subtitles defaults** sets the default audio format/quality and subtitle languages.
- **Dependencies** detects yt-dlp and FFmpeg/FFprobe, accepts explicit executable paths, and shows versions and encoder support. **Check for updates** queries official yt-dlp GitHub releases without downloading anything; **Update yt-dlp now** runs the configured executable's self-update after confirmation.
- **Diagnostics** shows live environment and storage details. **Copy diagnostics** copies the report; **Open log folder** and **Open data folder** open local locations; **Clear thumbnail cache** removes cached thumbnails; **Reset all settings…** restores defaults, clears session secrets, and preserves history, files, and the last opened page.
- **About** shows version, stack information, links, and license notes.

## Authentication and Cookies

Authentication is configured under **Advanced → Authentication**. The app passes these values to yt-dlp; it does not implement site logins itself.

| Option | Behavior and validation |
|---|---|
| **Cookies from browser** | Passes `--cookies-from-browser`. Accepts browser names `brave`, `chrome`, `chromium`, `edge`, `firefox`, `opera`, `safari`, `vivaldi`, and `whale`, optionally with yt-dlp profile/keyring/container syntax. |
| **Cookie file (Netscape)** | Passes `--cookies`. Before a download starts, the file must exist, be readable, and look like a Netscape/HTTP cookie file (header or tab-separated content). The path is persisted and masked in previews. |
| **Account username / ID**, **Account password**, **Two-factor code**, **Video password** | Passed as yt-dlp login/video password options. These fields are session-only and cleared on restart. |
| **Use .netrc authentication**, **.netrc location**, **netrc command** | Reads credentials from `.netrc` or a configured path. A configured `.netrc` path must exist. The command option can execute a program, and `netrc_cmd` is session-only. |
| **Client certificate (PEM)**, **Client certificate key**, **Client certificate password** | Passed as client-certificate options. Certificate and key paths must exist, and a key requires a certificate. Paths are persisted and masked; the password is session-only. |
| **Adobe Pass username** / **Adobe Pass password** | Passed as Adobe Pass credentials; both are session-only. |

Validation runs before a download is dispatched and blocks the task with a readable message if a configured cookie file, `.netrc`, certificate, or key is invalid. Browser cookies and cookie files can be used together. The app never stores cookie contents; it passes the configured path or browser name to yt-dlp.

Sensitive values are masked in command previews, logs, and CLI output. Fields marked session-only must be re-entered after restarting the application. URLs or arguments containing recognized credentials are rejected when persisting tasks or presets. Treat cookie files, `.netrc`, and client keys as secrets outside the app, and review yt-dlp's documentation for the exact semantics of each authentication option.

## Local Data and Security

### Storage locations

| Data | Environment override | Default location |
|---|---|---|
| Settings database and logs | `YTDOCK_DATA_DIR` or `--data-dir PATH` | Linux: `${XDG_DATA_HOME:-~/.local/share}/ytdock` · Windows: `%APPDATA%\YTDock` · macOS: `~/Library/Application Support/YTDock` |
| Thumbnail cache | `YTDOCK_CACHE_DIR` | Linux: `${XDG_CACHE_HOME:-~/.cache}/ytdock` · Windows: `%LOCALAPPDATA%\YTDock\cache` · macOS: `~/Library/Caches/YTDock` |
| Default downloads | `YTDOCK_DOWNLOAD_DIR` | Linux: XDG download directory + `/YTDock` (fallback `~/Downloads/YTDock`) · Windows: `%USERPROFILE%\Downloads\YTDock` · macOS: `~/Downloads/YTDock` |

- The data directory contains `ytdock.db` (SQLite with WAL mode) and `logs/` (JSON-line rotating log files).
- The cache directory contains `thumbnails/`. Thumbnail files are fetched over HTTP(S) from media metadata sources and cached under hashed names.
- On POSIX platforms, the app makes a best-effort attempt to create data/cache directories with `0700` permissions and the database with `0600`.
- The database and exports are local **plaintext**. They can contain source URLs, titles, output paths, per-task arguments, and settings. Back up the data directory with the app closed before upgrades, and keep diagnostics, logs, and exports private.
- Existing profiles created before the security fixes are not automatically scrubbed; review older history entries, settings, and exports before sharing or redistributing a data directory.
- The app has no account system or cloud sync. Network requests come from yt-dlp downloads/analysis, thumbnail fetching, and yt-dlp update checks against the official GitHub releases API.

### Security boundaries and limitations

- Argument lists are passed directly to `QProcess`; the app does not invoke a shell.
- Recognized sensitive values are rejected at task, settings, and CLI preset persistence boundaries, and redaction is applied to logs, diagnostics, previews, and CLI output. This is not a comprehensive security certification
- Managed downloads inherit the permissions of the user running the app. yt-dlp, FFmpeg, and configured JavaScript runtimes are external executables; install trusted copies.
- Custom yt-dlp arguments, raw CLI mode, the CLI Console, post-processors, and `netrc_cmd` can execute external programs or modify files without sandboxing.

## Known Limitations and Unverified Areas

These are explicit gaps from the candidate assessment, not planned features:

- **Release gate:** No release is published; the repository contains only a candidate build workflow, and no release publishing or signing workflow has been exercised.
- **Platforms:** Linux x86-64 has limited local evidence. Windows and macOS packaging, installation, upgrade, signing, notarization, and runtime behavior are unverified.
- **Media coverage:** There is no live YouTube, private-media, or subtitle-extraction evidence in the recorded tests. Real adaptive merges, resume after interruption, and large-queue stress need further testing.
- **AppImage:** Only an extracted smoke check was performed. Native display and FUSE mounting are unverified; the build host uses recent glibc, and a missing `libtiff.so.5` can affect the optional Qt TIFF plugin. FFprobe was unavailable on the test host.
- **Security review:** Independent review of secret handling, custom commands, external tooling, and destructive file operations is outstanding. Existing profiles are not scrubbed of older data. No dedicated security scanner has been run.
- **Quality coverage:** No static type-checker, long-duration resource trace, or native accessibility/screen-reader suite was completed. Keyboard/accessibility review, localization, and further visual refinement remain open.
- **Platform-specific behavior:** Live pause/resume is POSIX-only; Windows explicitly does not support pausing running transfers. Partial-file continuation depends on the server and yt-dlp.
- **Language:** The interface is English-only; no translation catalog is included.
- **External-tool dependence:** yt-dlp, FFmpeg/FFprobe, and JavaScript runtimes are not bundled by default. Package-managed yt-dlp installations may not support the in-app self-update.

## Troubleshooting

- **“yt-dlp not detected” or analysis does not start.** Install yt-dlp or choose its executable under **Settings → Dependencies**, then use **Use automatic** or browse to the binary. Check version and help probes in the same tab. If analysis still fails, verify the URL, site access, and yt-dlp version; update yt-dlp where supported.
- **“Requested format is not available” or a YouTube format error.** Install or update yt-dlp and ensure a supported JavaScript runtime (`deno`, `node`, `qjs`/`quickjs`, or `bun`) is available. The app auto-detects common locations unless **Advanced → Extractor Configuration → JavaScript runtimes** is set manually.
- **Audio, merging, embedding, or subtitle conversion is unavailable.** Install FFmpeg and FFprobe or set their paths under **Settings → Dependencies**. Single-file video downloads can work without FFmpeg; audio extraction, stream merging, embedding, subtitle conversion, and SponsorBlock removal cannot. Confirm encoder support in the Dependencies tab.
- **A download fails or finishes with errors.** Open **Downloads → Active** or **History** and choose **Details & log**. Failed tasks may retry automatically up to the configured limit. For playlists, **Completed with errors** means some items failed; inspect the task items and log.
- **A paused or interrupted task does not resume cleanly.** Pause is POSIX-only, and partial resumption depends on the server. Cancel and retry, or let startup recovery requeue interrupted tasks. Check the task log for HTTP or extraction errors.
- **The AppImage does not start.** Confirm the file is executable, verify its checksum, and ensure it is x86-64. If FUSE is unavailable, use the `--appimage-extract` procedure above. Older glibc versions and missing host libraries can prevent startup.
- **Where are the database and logs?** Run `ytdock-cli --diagnostics` to print detected engines, paths, and environment information, or use **Settings → Diagnostics → Open data folder** / **Open log folder**. Keep diagnostics private because they describe local paths and configuration.
- **Reset or isolate the application.** Use **Settings → Diagnostics → Reset all settings…** to restore defaults without deleting history or files. For a separate profile, set `YTDOCK_DATA_DIR`, `YTDOCK_CACHE_DIR`, and `YTDOCK_DOWNLOAD_DIR` to new empty folders before launching, or pass `--data-dir PATH` for the database/log/settings directory. Back up the data directory with the app closed before upgrading.
- **An update check fails or an update does not install.** Checks use the GitHub releases API and require network access. **Update yt-dlp now** runs `yt-dlp -U` and only works for self-updating builds the user can write to; in that case update yt-dlp with the package manager or installer that provided it.

## Development and Testing

Python 3.13 or 3.14 is required. From the repository root:

```sh
python3 -m pip install -e '.[dev,packaging]' build ruff
python3 -m ruff check --select F,I src tests scripts
QT_QPA_PLATFORM=offscreen python3 -m pytest -q
YTDOCK_INTEGRATION=1 QT_QPA_PLATFORM=offscreen python3 -m pytest -q
```

- Unit and UI tests run with the Qt `offscreen` platform plugin, so no display is required. The test suite covers core behavior, transfer logic, dynamic format handling, download UI, and library UI.
- Integration tests are opt-in with `YTDOCK_INTEGRATION=1`. They use a loopback HTTP server and external executables on `PATH`; tests are skipped unless the variable is set and the required `yt-dlp` (and `ffmpeg`, where applicable) is available.
- On a minimal Linux environment, Qt may need additional system libraries such as `libegl1`, `libxkbcommon0`, `libxkbcommon-x11-0`, `libxcb-cursor0`, `libxcb-icccm4`, `libxcb-keysyms1`, and `libxcb-xkb1`.
- There is no static type-checking configuration in this repository.

### Building candidate artifacts

```sh
python3 -m pip install -e '.[dev,packaging]' build ruff
python3 -m build
python3 scripts/freeze.py
bash scripts/appimage.sh
python3 scripts/checksums.py
```

- Set `YTDOCK_BUILD_VERSION=MAJOR.MINOR.PATCH` to override the source default in `src/ytdl_studio/_version.py` without editing tracked files. The override flows into Python package metadata, the frozen executable, platform packages, and `--version`. Without it, `latest` resolves to the source default.
- `python3 -m build` produces the sdist and wheel under `dist/` to validate Python package metadata. Those files are not platform distribution artifacts and are not uploaded by CI.
- `python3 scripts/freeze.py` runs PyInstaller into `dist/YTDock/` on Linux, single-file `dist/YTDock.exe` on Windows, and `dist/YTDock.app` on macOS. The frozen bundle includes `LICENSE`, the runtime PNG icon, and the build-version file, and excludes `yt_dlp`, `pytest`, and `imageio_ffmpeg`. Platform icons are embedded in the Windows executable, macOS bundle, Windows installer, and Linux AppImage. Work in a clean checkout because freezing replaces existing build output.
- `bash scripts/appimage.sh` requires Linux x86-64, `curl`, and `squashfs-tools`, and expects the frozen `dist/YTDock` directory. It produces only `dist/YTDock-{VERSION}-linux-x86_64.AppImage` with application ID `com.ytdock.YTDock`, the `.desktop` entry, `.DirIcon`, and icon files. It pins the AppImage type-2 runtime to SHA-256 `617aa77314d57c8b8e4fae9c3f0b35af7b30d5529cb69e98f64f92510ed98a46`. If the upstream continuous runtime rotates, verify a replacement independently before changing the digest, or supply a matching file with the `RUNTIME` environment variable.
- `scripts/installer.iss` is the Inno Setup recipe for the single Windows distribution artifact, `dist/YTDock-{VERSION}-windows-x64-setup.exe`; build it with `ISCC.exe /DVersion=<VERSION> scripts\installer.iss`. It embeds `icon.ico`, creates Start menu/optional desktop shortcuts with the application icon, registers the uninstaller, and installs only the frozen executable and `LICENSE`.
- The macOS DMG workflow packages `dist/YTDock.app` plus an `/Applications` shortcut as `dist/YTDock-{VERSION}-macos-{arm64|x86_64}.dmg`. The bundle uses `com.ytdock.YTDock`, `CFBundleExecutable=YTDock`, and `icon.icns`. Signing and notarization are not configured.
- `python3 scripts/checksums.py` writes `dist/SHA256SUMS` for final distribution packages only (`.AppImage`, Windows setup `.exe`, and `.dmg`), excluding wheels, sdists, frozen directories, and standalone executables.

### Recorded test evidence

The latest integration-enabled Linux x86-64 run passed **111 tests, 0 failed, 0 skipped** with Python 3.14.4, PySide6 Essentials 6.10.3, SQLAlchemy 2.0.59, pytest 9.2.0, yt-dlp 2026.12.12, and FFmpeg 8.0.1-3ubuntu2, using local fixtures and a loopback server. Ruff F/I checks, `pip check`, and `git diff --check` passed locally, along with Linux frozen/AppImage build and extracted smoke checks. These results are limited to that environment and do not close the release gates above.

### Continuous integration

[`.github/workflows/build.yml`](.github/workflows/build.yml) runs on `workflow_dispatch` and pull requests across Ubuntu 24.04, Windows 2025, macOS 15, and macOS 15 Intel with Python 3.14. The manual `version` input defaults to `latest` (the source default) and accepts `MAJOR.MINOR.PATCH`; the resolved version is exported as `YTDOCK_BUILD_VERSION` for every build step so package metadata, frozen executables, installers, bundles, DMG filenames, and `--version` agree. Each job installs dependencies, runs ruff and pytest, builds the Python distribution for metadata validation, freezes the app, builds and verifies the platform package (AppImage, Windows installer EXE, or macOS DMG), generates `SHA256SUMS`, and uploads only the final platform package plus checksums, `LICENSE`, and `README.md`. It does not upload intermediate executables or Python distributions, and it does not publish a release.

## Project Structure

```text
.
├── assets/                      # Project icons used for packaging
├── docs/                        # Screenshots and audit notes
│   ├── dashboard.png
│   └── settings.png
├── packaging/
│   └── YTDock.spec              # Shared PyInstaller definition
├── scripts/
│   ├── appimage.sh              # AppImage assembly and runtime checksum
│   ├── build_config.py          # Shared branding, version, and artifact naming
│   ├── checksums.py             # dist/SHA256SUMS generation
│   ├── freeze.py                # PyInstaller build wrapper
│   ├── generate_icons.py        # PNG/ICO/ICNS icon generation helper
│   └── installer.iss            # Inno Setup recipe
├── src/ytdl_studio/
│   ├── app.py, main.py          # Launch argument handling and entry points
│   ├── core/                    # Application context, config, events, exceptions
│   ├── database/                # SQLAlchemy models and repository
│   ├── downloads/               # Queue, scheduler, models, formats, subtitles, playlists
│   ├── engine/                  # yt-dlp/FFmpeg discovery, arguments, process and progress parsing
│   ├── services/                # Settings, cookies, FFmpeg, thumbnails, export, updates, CLI runner
│   ├── ui/                      # Main window, theme, dialogs, components, pages
│   ├── utils/                   # Paths, validation, redaction, formatting, logging
│   └── resources/               # Application icons
├── tests/                       # pytest unit, UI, transfer, and integration tests
├── .github/workflows/build.yml  # Cross-platform package build matrix
├── LICENSE
├── MANIFEST.in
├── pyproject.toml
├── setup.py                     # Applies build-time version override to package metadata
└── README.md
```

## Contributing

This is a pre-release project with open release gates. Before large changes, open an issue describing the problem and proposed behavior so scope and verification can be agreed first.

- Keep changes focused and consistent with the existing PySide6/SQLAlchemy structure.
- Run `python3 -m ruff check --select F,I src tests scripts` and the offscreen test suite before submitting; add tests for behavior changes.
- Do not commit credentials, cookie files, `.netrc`, private keys, downloaded media, local databases, logs, or real account URLs. Review screenshots and diagnostics before attaching them to an issue.
- Changes involving secret handling, custom commands, external tools, or file deletion should describe the security impact and manual verification performed.

## License

YTDock is released under the [MIT License](LICENSE). Copyright (c) 2026 YTDock Contributors.

Qt/PySide6, Python, setuptools, PyInstaller, Pillow, pytest, yt-dlp, FFmpeg, AppImage tooling, and JavaScript runtimes are separate projects with their own licensing terms. yt-dlp is Unlicense-based; FFmpeg licensing depends on the build you install.
