# Release audit · baseline 9fa0353

The initial checkout also included untracked downloads.py and test_download_ui.py. A local archive of source, tests and build inputs was taken before edits. Static inventory covered Python syntax, class boundaries, package data and entry points. This is a risk-based review, not line-by-line certification.

|Priority|Observed problem|Action or gate|
|---|---|---|
|Critical|Persistent task and global arguments can include authentication values. URL query credentials reach structured logs.|Reject recognized secrets at persistence boundaries, test redaction. Review older profiles and exports before distribution.|
|High|Home page absent from shell. Its imports and settings do not match HEAD.|Integrate with existing navigation and keep advanced workflows.|
|High|Default fixup check rejects ordinary single-file downloads without FFmpeg.|Exercise real local HTTP transfer.|
|High|Malformed ports raise during deduplication.|Validate ports before scheduling.|
|High|Missing release scripts, README and native verification.|Build locally, gate publication on platform matrix.|
|Medium|Full lists rebuild for queue transitions. Heavy views eagerly initialized.|Limit refresh on progress and measure large histories before release.|
|Medium|Settings and navigation expose technical choices early.|Provide a focused first screen and retain separate tools.|
|Low|SVG strokes render black and theme contrast varies.|Correct paint substitution and inspect captures.|

## Feature verification matrix

The baseline is the local checkout before this audit. Evidence references tests under tests/ or explicit build checks. “Open” identifies the next gate, including work outside this environment.

|Area and intended result|Baseline and change|Observed evidence|Open verification or fix|
|---|---|---|---|
|One URL → saved file|Detached quick form integrated with manager|test_transfer_restart compared source bytes with final file via real yt-dlp|Run authorized public extractor cases, restricted content and network interruptions|
|Multiple URLs and duplicates|Batch form retained. Port validation corrected.|test_batch and three jobs over HTTP|Paste and import large lists through native GUI|
|Video and preview|Show actual resolutions and combined size when known. Unknown codecs remain usable.|test_preview_queue_history, test_numbers, test_args|Compare adaptive-stream choices, estimates, merging and container compatibility|
|Audio conversion|Quick picker checks available encoders. FFmpeg check no longer requires default fixups.|test_audio_conversion creates silent video, converts to MP3, decodes output|Exercise all codecs, cover art, FFprobe, unavailable encoder feedback|
|Subtitles|Quick checkbox uses preferred language or first available. Batch has detailed controls.|Code inspected only|Verify manual and automatic tracks, format conversion and missing languages|
|Playlists and channels|Batch ranges and item controls retained|Code inspected only|Test real playlist item selection, partial failure, channel size limits|
|Queue and lifecycle|Two slots, reorder, cancellation, pause/resume, owned timers|test_queue, test_transfer_restart, test_timeout_nested_event_loop, test_process_timeout|Test long pauses, partial file continuation, Windows child cleanup and shutdown under load|
|Recovery and retry|SQLite interrupted jobs requeued. Newer schema rejected.|test_retry_limit, test_interrupted_work_recovered, test_no_schema_downgrade|Migration from historical profiles, corruption recovery and disk exhaustion|
|Advanced and CLI|Separate tools, explicit custom run confirmation and safer preview|test_args, test_short_options and real CLI --version|Inspect scripts, unsupported flags, authentication and proxy combinations|
|History and library|Reusable completed rows, retained history filters, library and exports|test_export, test_preview_queue_history, test_transfer_restart|Exercise open/reveal on native systems, deletions, large result sets and M3U consumers|
|Dependencies|PATH and configurable executables. Confirmation for manual update.|Real probes and diagnostic output|Managed installs, update failures, interrupted update and signature policy|
|Security|Credential patterns screened at save boundaries, CSV formula escaping, relative output templates|test_secrets, test_export, test_output_boundary and rejected global password|Independent review of custom arguments, legacy data, cookies, file deletion and unrecognized secret formats|
|UI and accessibility|Grouped navigation, narrower sidebar, responsive History filters, timer cleanup|test_preview_queue_history switched all views at five sizes and checked host scroll ranges|Native DPI, keyboard-only journeys, screen readers and nested widgets|
|Packaging|New native scripts and candidate workflow|See RELEASE.md|Run native CI, verify dependencies and sign each candidate|

## Regression notes

A PySide timeout could corrupt memory when the process manager lost its final reference during deferred deletion. A minimal nested event-loop reproduction failed before the lifetime fix. The released wrapper is now owned by the application until deferred deletion, and the original waitSignal scenario is retained alongside the direct signal test. A later navigation sweep exposed refresh timers querying SQLite after closing a temporary profile. Window closure now stops owned timers. Re-run both cases on the target Qt versions.
