# YTDL Studio 1.0.0 · candidate assessment

## 1. Product improvements

Home opens the quick form. Batch & formats, queue states and activity have their own tabs. Library, History, Advanced, CLI and Settings remain reachable. The sidebar compacts in narrow windows. Screenshots in README are offscreen Qt renders with no account or seeded production data.

## 2. Implemented functionality

Quick analysis, quality selection, subtitle and embedding controls, location prompt, queue actions, completion search and sorting use the existing application context. The [matrix](AUDIT.md) distinguishes exercised behavior from code inspection.

## 3. Bugs fixed

Fixed the detached quick page, broken icon tint, malformed port handling, non-finite fields, missing preview URL, default fixup preflight without FFmpeg, timer callbacks after close and deferred Qt process cleanup. History no longer removes a record if the user dismisses the choice without selecting an action.

## 4. Architecture and cleanup

Kept the PySide6, SQLAlchemy and QProcess architecture. Added grouped views, incremental task-row reuse, managed timers and a newer-schema guard. Removed unused imports and redundant logic. Packaging uses PySide6 Essentials. The distribution and app still use the repository's existing 1.0.0 version.

## 5. Security

Recognized sensitive links and options are rejected at several persistent boundaries. Redaction covers more token forms. Quick command previews include the target, with masking. Manual updates and custom CLI runs require confirmation. Structured templates reject absolute and parent-relative paths. CSV cells with formula prefixes are escaped. Custom yt-dlp arguments remain powerful, including external process execution. Local history is plaintext. This review does not certify third-party code or previously saved data.

## 6. Tests

Linux x86-64, Python 3.14.4, PySide6 Essentials 6.10.2, SQLAlchemy 2.0.59, pytest 9.2.0, yt-dlp 2026.12.12 and FFmpeg 7.0.2-static. Final integration-enabled run used an isolated home, Qt offscreen and a loopback server. **36 passed, 0 failed, 0 skipped.** Earlier crash and test failures are described in the audit. Real downloads used local fixtures including a generated silent video. No external media or credentials were used.

Ruff check over src, scripts and tests, pip check and git diff --check passed locally. No static type-checker, dedicated security scanner, long-duration resource trace or native accessibility suite was completed. The five sizes tested were 800×560, 1280×720, 1366×768, 1600×900 and 1920×1080. The assertions cover outer horizontal scrollbars and navigation, not every child control.

## 7. Platforms

|Platform|Build|Install and run|
|---|---|---|
|Linux x86-64|Wheel, sdist, PyInstaller directory and AppImage|Fresh virtual environment, wheel entry point, engine detection and local transfer exercised. Extracted AppImage smoke check only. Native display and FUSE mounting unverified.|
|Windows|Standalone EXE and Inno Setup recipes only|Build, installation, upgrade and runtime unverified|
|macOS|App and DMG workflow only|Intel, Apple Silicon, installation, signing, notarization and runtime unverified|

## 8. Candidate files

Under dist/ look for YTDLStudio-1.0.0-linux-x86_64.AppImage, YTDLStudio/, ytdl_studio-1.0.0-py3-none-any.whl, ytdl_studio-1.0.0.tar.gz and SHA256SUMS. No release was published. The Linux build used PyInstaller 6.22.3 and local XCB libraries extracted from packages checked against Ubuntu repository metadata. The AppImage runtime was checked against its upstream SHA256 digest. yt-dlp, FFmpeg and FFprobe are external.

## 9. Remaining issues

- **Critical verification gate** — Independent review of secret handling, custom commands, external tooling and destructive file operations remains outstanding. No claim of comprehensive security coverage.
- **High** — Native desktop and upgrade testing, Windows and macOS binaries, release signing, third-party notices and a clean distribution matrix remain open. No live YouTube, playlist, private media or subtitle extraction evidence. Real adaptive merges, resume after interruption and large queue stress need further tests.
- **Medium** — The Linux host uses recent glibc. A missing libtiff.so.5 affects the optional Qt TIFF plugin. FFprobe was unavailable. Check alternate encoders, unusual filenames, proxies, disk errors, focus behavior, DPI, nested layout overflow and screen readers. Existing profiles are not scrubbed. The release workflow has not run on GitHub.
- **Low** — More visual refinement, localized text and keyboard/accessibility review are needed. Dependency ranges and a pinned continuous AppImage runtime digest require maintenance.

## 10. Decision

**NOT READY FOR RELEASE**. Use these files for internal validation. Native platform, media workflow and security gates remain open.
