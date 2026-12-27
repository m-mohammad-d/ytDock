"""Structured metadata for advanced yt-dlp options.

This registry powers the Advanced Options page. It is deliberately data-driven
so new yt-dlp flags can be exposed by adding a single :class:`OptionSpec`, while
the CLI Reference and CLI Console automatically support *every* option the
installed yt-dlp prints in ``--help``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ytdl_studio.core.exceptions import ValidationError

CATEGORY_ORDER: tuple[str, ...] = (
    "Network",
    "Authentication",
    "Download Behavior",
    "Format Selection",
    "Metadata",
    "Post-processing",
    "SponsorBlock",
    "Extractor Configuration",
    "Logging & Diagnostics",
)

CATEGORY_DESCRIPTIONS: dict[str, str] = {
    "Network": "Proxy, headers, rate limits, retries, timeouts, and connection behaviour.",
    "Authentication": "Cookies, accounts, netrc, and client certificates. Secret values are never shown in previews or logs.",
    "Download Behavior": "Filesystem, overwrite, archive, output naming, selection filters, and external downloaders.",
    "Format Selection": "Global format sorting and merging overrides applied after the per-download format choice.",
    "Metadata": "Sidecar metadata files, descriptions, thumbnails, comments, and embedding metadata.",
    "Post-processing": "Remuxing, recoding, chapter handling, and custom FFmpeg post-processor arguments.",
    "SponsorBlock": "Mark or remove sponsor segments and configure the SponsorBlock API endpoint.",
    "Extractor Configuration": "Extractor arguments, plugins, JavaScript runtimes, and extractor-specific switches.",
    "Logging & Diagnostics": "Verbosity, simulation, printing, and yt-dlp debugging output.",
}


@dataclass(frozen=True)
class OptionSpec:
    """One advanced option bound to a yt-dlp flag.

    ``kind`` controls the editor widget and how values are converted to argv:
    ``bool``, ``text``, ``secret``, ``int``, ``path``, ``choice``, ``multi``.
    """

    key: str
    category: str
    label: str
    flag: str
    kind: str = "text"
    help: str = ""
    placeholder: str = ""
    choices: tuple[str, ...] = ()
    value_prefix: str = ""
    secret: bool = False
    # Secrets marked memory_only are never written to the SQLite settings
    # store; they live for the current session only and are re-entered on
    # restart. Non-secret paths (e.g. a cookie file location) can still be
    # masked in previews while being persisted.
    memory_only: bool = False
    conflicts: tuple[str, ...] = field(default_factory=tuple)


def _b(key: str, category: str, label: str, flag: str, help: str = "", *, conflicts: tuple[str, ...] = ()) -> OptionSpec:
    return OptionSpec(key=key, category=category, label=label, flag=flag, kind="bool", help=help, conflicts=conflicts)


def _t(key: str, category: str, label: str, flag: str, help: str = "", placeholder: str = "", *, prefix: str = "") -> OptionSpec:
    return OptionSpec(key=key, category=category, label=label, flag=flag, kind="text", help=help, placeholder=placeholder, value_prefix=prefix)


def _s(key: str, category: str, label: str, flag: str, help: str = "", placeholder: str = "") -> OptionSpec:
    return OptionSpec(
        key=key, category=category, label=label, flag=flag, kind="secret",
        secret=True, memory_only=True, help=help, placeholder=placeholder,
    )


def _i(key: str, category: str, label: str, flag: str, help: str = "") -> OptionSpec:
    return OptionSpec(key=key, category=category, label=label, flag=flag, kind="int", help=help)


def _p(key: str, category: str, label: str, flag: str, help: str = "", *, secret: bool = False, prefix: str = "") -> OptionSpec:
    return OptionSpec(key=key, category=category, label=label, flag=flag, kind="path", secret=secret, help=help, value_prefix=prefix)


def _c(key: str, category: str, label: str, flag: str, choices: tuple[str, ...], help: str = "") -> OptionSpec:
    return OptionSpec(key=key, category=category, label=label, flag=flag, kind="choice", choices=choices, help=help)


def _m(key: str, category: str, label: str, flag: str, help: str = "", placeholder: str = "", *, prefix: str = "", secret: bool = False, memory_only: bool = False) -> OptionSpec:
    return OptionSpec(
        key=key, category=category, label=label, flag=flag, kind="multi", help=help,
        placeholder=placeholder, value_prefix=prefix, secret=secret, memory_only=memory_only,
    )


_NET = "Network"
_AUTH = "Authentication"
_BEHAV = "Download Behavior"
_FMT = "Format Selection"
_META = "Metadata"
_POST = "Post-processing"
_SB = "SponsorBlock"
_EXT = "Extractor Configuration"
_LOG = "Logging & Diagnostics"

ADVANCED_SPECS: tuple[OptionSpec, ...] = (
    # ------------------------------------------------------------------ Network
    _s("proxy", _NET, "Proxy URL", "--proxy", "HTTP/HTTPS/SOCKS proxy, e.g. socks5://127.0.0.1:1080. Masked in previews and logs."),
    _i("socket_timeout", _NET, "Socket timeout (seconds)", "--socket-timeout", "Time to wait before giving up on a network operation."),
    _t("source_address", _NET, "Source address", "--source-address", "Client-side IP address to bind to.", "0.0.0.0"),
    _t("impersonate", _NET, "Impersonate client", "--impersonate", "Client to impersonate, e.g. chrome or chrome:windows-10.", "chrome"),
    _t("user_agent", _NET, "User-Agent", "--add-headers", "Sent as an added “User-Agent: …” HTTP header.", "Mozilla/5.0 …", prefix="User-Agent: "),
    _t("referer", _NET, "Referer", "--add-headers", "Sent as an added “Referer: …” HTTP header.", "https://example.com/", prefix="Referer: "),
    _m("custom_headers", _NET, "Custom HTTP headers", "--add-headers", "One “Field: Value” header per line. Values are masked in previews and kept for this session only (headers can contain credentials).", "X-Custom: value\nAccept-Language: en-US", secret=True, memory_only=True),
    _b("force_ipv4", _NET, "Force IPv4", "--force-ipv4", "Make all connections via IPv4.", conflicts=("force_ipv6",)),
    _b("force_ipv6", _NET, "Force IPv6", "--force-ipv6", "Make all connections via IPv6.", conflicts=("force_ipv4",)),
    _s("geo_verification_proxy", _NET, "Geo-verification proxy", "--geo-verification-proxy", "Proxy used to verify the IP address for geo-restricted sites."),
    _t("xff", _NET, "X-Forwarded-For", "--xff", "How to fake the X-Forwarded-For header (default, never, or an IP/CIDR).", "default"),
    _t("limit_rate", _NET, "Rate limit", "--limit-rate", "Maximum download rate, e.g. 500K or 4.2M.", "4M"),
    _t("throttled_rate", _NET, "Throttled rate", "--throttled-rate", "Skip a format if download speed stays below this rate.", "100K"),
    _i("concurrent_fragments", _NET, "Concurrent fragments", "--concurrent-fragments", "Fragments of DASH/HLS downloads to fetch in parallel (default 1)."),
    _i("retries", _NET, "Retries", "--retries", "Number of download retries (default 10), or “infinite” via -1 in CLI mode."),
    _i("fragment_retries", _NET, "Fragment retries", "--fragment-retries", "Number of retries for each fragment (default 10)."),
    _i("file_access_retries", _NET, "File access retries", "--file-access-retries", "Retries when a file cannot be accessed while downloading."),
    _i("extractor_retries", _NET, "Extractor retries", "--extractor-retries", "Retries for known extractor errors (default 3)."),
    _m("retry_sleep", _NET, "Retry sleep expressions", "--retry-sleep", "One expression per line, e.g. fragment:exp=1:20. See yt-dlp help for syntax.", "fragment:exp=1:20"),
    _t("buffer_size", _NET, "Download buffer size", "--buffer-size", "Buffer size for downloading, e.g. 1024 or 16K.", "1024"),
    _t("http_chunk_size", _NET, "HTTP chunk size", "--http-chunk-size", "Chunk size for chunked HTTP downloads, e.g. 10M.", "10M"),
    _t("sleep_requests", _NET, "Sleep between requests (s)", "--sleep-requests", "Seconds to sleep between requests during data extraction.", "1"),
    _t("sleep_interval", _NET, "Minimum sleep per download (s)", "--sleep-interval", "Minimum seconds to sleep before each download.", "5"),
    _t("max_sleep_interval", _NET, "Maximum sleep per download (s)", "--max-sleep-interval", "Maximum seconds to sleep before each download; requires minimum sleep.", "10"),
    _t("sleep_subtitles", _NET, "Sleep before subtitles (s)", "--sleep-subtitles", "Seconds to sleep before downloading each subtitle file.", "1"),

    # ----------------------------------------------------------- Authentication
    _p("cookies", _AUTH, "Cookie file (Netscape)", "--cookies", "Read cookies from a Netscape-formatted cookie file. Path is masked in previews.", secret=True),
    _t("cookies_from_browser", _AUTH, "Cookies from browser", "--cookies-from-browser", "Browser and optional profile: chrome, firefox, edge, brave, chromium, safari, vivaldi, opera, whale, or BROWSER[+KEYRING][:PROFILE][::CONTAINER].", "chrome"),
    _s("username", _AUTH, "Account username / ID", "--username", "Login account ID for sites that support authentication."),
    _s("password", _AUTH, "Account password", "--password", "Account password. Stored locally and always masked in command previews and logs."),
    _s("twofactor", _AUTH, "Two-factor code", "--twofactor", "Two-factor authentication code (TWOFACTOR)."),
    _s("video_password", _AUTH, "Video password", "--video-password", "Password for password-protected videos."),
    _b("netrc", _AUTH, "Use .netrc authentication", "--netrc", "Read credentials from the user's .netrc file."),
    _p("netrc_location", _AUTH, ".netrc location", "--netrc-location", "Path to a .netrc file (defaults to ~/.netrc).", secret=True),
    _s("netrc_cmd", _AUTH, "netrc command", "--netrc-cmd", "yt-dlp runs this command to print netrc credentials to stdout. Only set this if you understand the command being executed."),
    _p("client_certificate", _AUTH, "Client certificate (PEM)", "--client-certificate", "Path to a PEM client certificate.", secret=True),
    _p("client_certificate_key", _AUTH, "Client certificate key", "--client-certificate-key", "Path to the client certificate private key.", secret=True),
    _s("client_certificate_password", _AUTH, "Client certificate password", "--client-certificate-password", "Password for the client certificate key."),
    _t("ap_mso", _AUTH, "Adobe Pass MSO", "--ap-mso", "Adobe Pass multiple-system operator identifier. Use --ap-list-mso in CLI Console to list values."),
    _s("ap_username", _AUTH, "Adobe Pass username", "--ap-username", "Adobe Pass account login."),
    _s("ap_password", _AUTH, "Adobe Pass password", "--ap-password", "Adobe Pass account password."),

    # ---------------------------------------------------------- Download Behavior
    _b("restrict_filenames", _BEHAV, "Restrict filenames to ASCII", "--restrict-filenames", "Restrict filenames to only ASCII characters and avoid spaces."),
    _b("windows_filenames", _BEHAV, "Windows-compatible filenames", "--windows-filenames", "Force filenames to be compatible with Windows."),
    _i("trim_filenames", _BEHAV, "Filename length limit", "--trim-filenames", "Limit filename length (excluding extension)."),
    _t("output_na_placeholder", _BEHAV, "Unavailable-field placeholder", "--output-na-placeholder", "Text used for unavailable fields in output templates.", "NA"),
    _b("no_overwrites", _BEHAV, "Never overwrite files", "--no-overwrites", "Do not overwrite any existing files.", conflicts=("force_overwrites",)),
    _b("force_overwrites", _BEHAV, "Force overwrite files", "--force-overwrites", "Overwrite video and metadata files. Use with care.", conflicts=("no_overwrites",)),
    _b("no_continue", _BEHAV, "Do not resume partial files", "--no-continue", "Restart partial downloads from scratch instead of resuming."),
    _b("no_part", _BEHAV, "Do not use .part files", "--no-part", "Write directly to the target file instead of using .part files."),
    _b("mtime", _BEHAV, "Set file modification time", "--mtime", "Use the Last-Modified header to set the file's timestamp."),
    _b("ignore_errors", _BEHAV, "Ignore download errors", "--ignore-errors", "Continue after download/post-processing errors (exit code may still be 0)."),
    _p("download_archive", _BEHAV, "Download archive file", "--download-archive", "Record IDs of downloaded videos here and skip them on future runs."),
    _b("break_on_existing", _BEHAV, "Stop at first archived item", "--break-on-existing", "Stop when encountering a video already listed in the download archive."),
    _b("break_per_input", _BEHAV, "Reset limits per input URL", "--break-per-input", "Apply max-downloads/break-on-existing limits separately for each input URL."),
    _i("skip_playlist_after_errors", _BEHAV, "Skip playlist after N errors", "--skip-playlist-after-errors", "Allow this many failures before skipping the rest of a playlist."),
    _b("no_playlist", _BEHAV, "Never download playlists", "--no-playlist", "Download only the video when a URL refers to both a video and a playlist."),
    _m("match_filters", _BEHAV, "Match filters", "--match-filters", "One yt-dlp match-filter expression per line. See yt-dlp README for syntax.", "duration < 3600\nduration > 60"),
    _t("min_filesize", _BEHAV, "Minimum filesize", "--min-filesize", "Skip media smaller than SIZE, e.g. 50K or 44.6M.", "50K"),
    _t("max_filesize", _BEHAV, "Maximum filesize", "--max-filesize", "Skip media larger than SIZE, e.g. 500M.", "500M"),
    _t("date", _BEHAV, "Uploaded on date", "--date", "Only download videos uploaded on this date (YYYYMMDD or today/yesterday relative forms).", "YYYYMMDD"),
    _t("datebefore", _BEHAV, "Uploaded on or before", "--datebefore", "Only download videos uploaded on or before this date.", "YYYYMMDD"),
    _t("dateafter", _BEHAV, "Uploaded on or after", "--dateafter", "Only download videos uploaded on or after this date.", "YYYYMMDD"),
    _i("age_limit", _BEHAV, "Age limit (years)", "--age-limit", "Only download videos suitable for the given age."),
    _m("download_sections", _BEHAV, "Download sections", "--download-sections", "One time-range or chapter regex per line, e.g. *10:15-inf or *00:01:00-00:02:00.", "*00:00:30-*00:01:00"),
    _b("live_from_start", _BEHAV, "Download livestreams from start", "--live-from-start", "Attempt to download livestreams from the beginning (extractor support required)."),
    _t("wait_for_video", _BEHAV, "Wait for scheduled stream (s)", "--wait-for-video", "Minimum[-maximum] seconds to wait between checks for scheduled streams.", "60-300"),
    _b("lazy_playlist", _BEHAV, "Lazy playlist processing", "--lazy-playlist", "Process playlist entries as they are received instead of waiting for the whole list."),
    _b("hls_use_mpegts", _BEHAV, "Use MPEG-TS for HLS", "--hls-use-mpegts", "Use the MPEG-TS container for HLS videos, including fragmented ones."),
    _b("keep_fragments", _BEHAV, "Keep downloaded fragments", "--keep-fragments", "Keep fragments on disk after the download has finished."),
    _b("skip_unavailable_fragments", _BEHAV, "Skip unavailable fragments", "--skip-unavailable-fragments", "Skip missing fragments for DASH/HLS/ISM downloads."),
    _t("downloader", _BEHAV, "External downloader", "--downloader", "Name or path of an external downloader, e.g. aria2c or native. yt-dlp will execute it when used.", "aria2c"),
    _m("downloader_args", _BEHAV, "External downloader arguments", "--downloader-args", "One “NAME:ARGS” entry per line, e.g. aria2c: -x 16 -s 16.", "aria2c: -x 16 -s 16"),
    _p("cache_dir", _BEHAV, "yt-dlp cache directory", "--cache-dir", "Directory yt-dlp uses for caching."),
    _b("no_cache_dir", _BEHAV, "Disable yt-dlp cache", "--no-cache-dir", "Disable filesystem caching in yt-dlp."),
    _p("paths_temp", _BEHAV, "Temporary path override", "--paths", "Override the temporary download directory passed as “temp:PATH”.", prefix="temp:"),

    # ------------------------------------------------------------ Format Selection
    _t("format_sort", _FMT, "Global format sort override", "--format-sort", "Appended after the per-download format choice, e.g. res:1080,fps,br. Leave empty to use per-download/default sorting.", "res:1080,fps,br"),
    _b("format_sort_force", _FMT, "Force format sorting", "--format-sort-force", "Make user-specified format sort fields take precedence over default fields."),
    _b("format_sort_reset", _FMT, "Reset format sorting", "--format-sort-reset", "Disregard previously specified format sort order before applying overrides."),
    _c("merge_output_format", _FMT, "Merge container override", "--merge-output-format", ("mp4", "mkv", "webm", "mov", "avi", "flv"), "Overrides the container used when merging separate video and audio streams."),
    _b("video_multistreams", _FMT, "Allow video multistreams", "--video-multistreams", "Allow multiple video streams to be merged."),
    _b("audio_multistreams", _FMT, "Allow audio multistreams", "--audio-multistreams", "Allow multiple audio streams to be merged."),
    _b("prefer_free_formats", _FMT, "Prefer free formats", "--prefer-free-formats", "Prefer free containers (WebM/Ogg) when choosing formats of similar quality."),
    _b("check_formats", _FMT, "Validate selected formats", "--check-formats", "Ensure selected formats are actually downloadable before starting.", conflicts=("check_all_formats",)),
    _b("check_all_formats", _FMT, "Validate all formats", "--check-all-formats", "Check all formats for whether they are downloadable.", conflicts=("check_formats",)),

    # ------------------------------------------------------------------ Metadata
    _b("write_description", _META, "Write description (.description)", "--write-description", "Write the video description to a sidecar file."),
    _b("write_info_json", _META, "Write info JSON (.info.json)", "--write-info-json", "Write video metadata to a sidecar JSON file."),
    _b("write_playlist_metafiles", _META, "Write playlist metafiles", "--write-playlist-metafiles", "Also write playlist metadata when using metadata sidecar options."),
    _b("clean_info_json", _META, "Clean info JSON", "--clean-info-json", "Remove internal metadata from the info JSON."),
    _b("write_comments", _META, "Write comments", "--write-comments", "Retrieve comments and store them in the info JSON (implies writing info JSON)."),
    _b("write_all_thumbnails", _META, "Write all thumbnails", "--write-all-thumbnails", "Write all thumbnail formats to disk."),
    _b("write_link", _META, "Write internet shortcut", "--write-link", "Write a platform-appropriate internet shortcut (.url/.webloc/.desktop)."),
    _b("embed_chapters", _META, "Embed chapters", "--embed-chapters", "Add chapter markers to the media file."),
    _b("embed_info_json", _META, "Embed info JSON", "--embed-info-json", "Embed the info JSON as an attachment in mkv/mka/webm files."),
    _b("xattrs", _META, "Write extended attributes", "--xattrs", "Write metadata to the file's extended attributes (xattrs)."),
    _m("parse_metadata", _META, "Parse metadata", "--parse-metadata", "One [WHEN:]FROM:TO expression per line for metadata parsing.", "playlist_index:%(track_number)s"),
    _t("convert_thumbnails", _META, "Convert thumbnails to", "--convert-thumbnails", "Convert thumbnails to another format, e.g. jpg or png.", "jpg"),

    # ------------------------------------------------------------- Post-processing
    _p("ffmpeg_location", _POST, "FFmpeg location override", "--ffmpeg-location", "Location of the FFmpeg binary or its containing directory. Overrides the Settings value."),
    _t("remux_video", _POST, "Remux video into", "--remux-video", "Remux into another container without re-encoding when codecs are compatible, e.g. mp4/mkv>mp4.", "mp4"),
    _t("recode_video", _POST, "Recode video into", "--recode-video", "Re-encode into another format when required, e.g. mp4 or mkv>mp4. Requires FFmpeg.", "mp4"),
    _b("keep_video", _POST, "Keep intermediate video", "--keep-video", "Keep the intermediate video file on disk after post-processing."),
    _b("post_overwrites", _POST, "Overwrite post-processed files", "--post-overwrites", "Overwrite post-processed files (yt-dlp default).", conflicts=("no_post_overwrites",)),
    _b("no_post_overwrites", _POST, "Never overwrite post-processed files", "--no-post-overwrites", "Do not overwrite existing post-processed files.", conflicts=("post_overwrites",)),
    _m("postprocessor_args", _POST, "Post-processor arguments", "--postprocessor-args", "One “NAME:ARGS” entry per line, e.g. ExtractAudio+ffmpeg_o:-b:a 192K or Merger+ffmpeg_i1:-v quiet.", "ExtractAudio+ffmpeg_o:-b:a 192K"),
    _b("split_chapters", _POST, "Split video by chapters", "--split-chapters", "Split the video into multiple files based on internal chapters."),
    _m("remove_chapters", _POST, "Remove chapters matching regex", "--remove-chapters", "One chapter-title regex per line to remove from the media.", "Sponsored"),
    _b("force_keyframes_at_cuts", _POST, "Force keyframes at cuts", "--force-keyframes-at-cuts", "Force keyframes around cuts when splitting/removing chapters (re-encodes)."),
    _m("use_postprocessor", _POST, "Use postprocessor", "--use-postprocessor", "One NAME[:ARGS] postprocessor invocation per line (plugin or built-in).", "ModifyChapters:never"),
    _c("concat_playlist", _POST, "Concatenate playlist policy", "--concat-playlist", ("never", "always", "multi_video"), "Concatenate playlist entries into one video where supported."),
    _t("fixup", _POST, "Fixup policy", "--fixup", "Automatically correct known faults: never, warn, detect_or_warn (default), force.", "detect_or_warn"),

    # ---------------------------------------------------------------- SponsorBlock
    _m("sponsorblock_mark", _SB, "SponsorBlock mark categories", "--sponsorblock-mark", "One category per line to mark as chapters (e.g. sponsor, intro, outro, all, default).", "sponsor\nintro"),
    _m("sponsorblock_remove", _SB, "SponsorBlock remove categories", "--sponsorblock-remove", "One category per line to cut out of the media (requires FFmpeg).", "sponsor"),
    _t("sponsorblock_chapter_title", _SB, "SponsorBlock chapter title", "--sponsorblock-chapter-title", "Output template for SponsorBlock chapter titles.", "[SponsorBlock]: %(category_names)l"),
    _t("sponsorblock_api", _SB, "SponsorBlock API URL", "--sponsorblock-api", "SponsorBlock API location. Defaults to https://sponsor.ajay.app.", "https://sponsor.ajay.app"),
    _b("no_sponsorblock", _SB, "Disable SponsorBlock", "--no-sponsorblock", "Disable both SponsorBlock marking and removal."),

    # ------------------------------------------------------- Extractor Configuration
    _m("extractor_args", _EXT, "Extractor arguments", "--extractor-args", "One “IE_KEY:ARGS” entry per line, e.g. youtube:player_client=web.", "youtube:player_client=web"),
    _t("use_extractors", _EXT, "Use extractors", "--use-extractors", "Comma-separated extractor names/regexes, or all/default. Prefix with - to exclude.", "default"),
    _m("plugin_dirs", _EXT, "Plugin directories", "--plugin-dirs", "One plugin directory per line. Use “default” for yt-dlp's default plugin directories.", "~/yt-dlp-plugins"),
    _m("js_runtimes", _EXT, "JavaScript runtimes", "--js-runtimes", "One RUNTIME[:PATH] entry per line, e.g. deno, node, bun, quickjs.", "deno"),
    _m("remote_components", _EXT, "Remote components", "--remote-components", "Allow official yt-dlp remote components, e.g. ejs:github or ejs:npm. Only enable if you accept component downloads.", "ejs:github"),
    _b("ignore_dynamic_mpd", _EXT, "Ignore dynamic DASH manifests", "--ignore-dynamic-mpd", "Do not process dynamic DASH manifests."),
    _b("hls_split_discontinuity", _EXT, "Split HLS discontinuities", "--hls-split-discontinuity", "Split HLS playlists into separate formats at discontinuities."),
    _t("default_search", _EXT, "Default search prefix", "--default-search", "Prefix for unqualified URLs, e.g. ytsearch5, auto, error, or fixup_error.", "auto"),
    _b("flat_playlist", _EXT, "Flat playlist extraction", "--flat-playlist", "Do not extract playlist entries fully; may speed up extraction and bypass downloading for some playlists."),
    _t("compat_options", _EXT, "Compatibility options", "--compat-options", "Comma-separated compatibility switches for youtube-dl/youtube-dlc configs. See yt-dlp help.", "no-youtube-unavailable-videos"),

    # ----------------------------------------------------- Logging & Diagnostics
    _b("verbose", _LOG, "Verbose output", "--verbose", "Print various debugging information from yt-dlp."),
    _b("quiet", _LOG, "Quiet mode", "--quiet", "Suppress yt-dlp output (unless verbose is also set)."),
    _b("no_warnings", _LOG, "Suppress warnings", "--no-warnings", "Ignore warnings from yt-dlp."),
    _b("simulate", _LOG, "Simulate (no download)", "--simulate", "Do not download the video or write files to disk."),
    _b("skip_download", _LOG, "Skip download", "--skip-download", "Do not download the video but write requested sidecar files."),
    _b("dump_json", _LOG, "Dump JSON per video", "--dump-json", "Print JSON information for each video instead of downloading."),
    _b("dump_single_json", _LOG, "Dump single JSON", "--dump-single-json", "Print one JSON object for all videos instead of downloading."),
    _m("print_template", _LOG, "Print template", "--print", "One [WHEN:]TEMPLATE entry per line. Implies quiet mode.", "title: %(title)s"),
    _b("print_traffic", _LOG, "Print HTTP traffic", "--print-traffic", "Display sent and read HTTP traffic (debugging)."),
    _t("progress_delta", _LOG, "Progress delta (seconds)", "--progress-delta", "Minimum time between progress output lines.", "0.5"),
    _c("color", _LOG, "Console color policy", "--color", ("always", "auto", "never", "no_color"), "Control ANSI color codes in yt-dlp output."),
    _b("force_write_archive", _LOG, "Force write archive entries", "--force-write-archive", "Force download archive entries to be written even if not downloading."),
    _b("ignore_no_formats_error", _LOG, "Ignore no-formats error", "--ignore-no-formats-error", "Ignore the “No video formats” error; useful with --skip-download."),
)

SPECS_BY_KEY: dict[str, OptionSpec] = {spec.key: spec for spec in ADVANCED_SPECS}
SECRET_FLAGS: frozenset[str] = frozenset(spec.flag for spec in ADVANCED_SPECS if spec.secret)


def specs_for_category(category: str) -> list[OptionSpec]:
    return [spec for spec in ADVANCED_SPECS if spec.category == category]


def normalize_advanced_value(spec: OptionSpec, value: Any) -> Any:
    """Return a clean stored value for a spec (used by service and builder)."""

    if spec.kind == "bool":
        return bool(value)
    if spec.kind == "multi":
        if value is None:
            return []
        if isinstance(value, str):
            return [line.strip() for line in value.splitlines() if line.strip()]
        if isinstance(value, (list, tuple)):
            return [str(item).strip() for item in value if str(item).strip()]
        return [str(value).strip()] if str(value).strip() else []
    if value is None:
        return ""
    return str(value)


MEMORY_ONLY_KEYS: frozenset[str] = frozenset(spec.key for spec in ADVANCED_SPECS if spec.memory_only)


def clean_advanced_values(values: dict[str, Any] | None) -> dict[str, Any]:
    """Normalise a value mapping, dropping empty/default entries."""

    if not values:
        return {}
    cleaned: dict[str, Any] = {}
    for key, raw in values.items():
        spec = SPECS_BY_KEY.get(key)
        if spec is None:
            continue
        value = normalize_advanced_value(spec, raw)
        if spec.kind == "bool":
            if value:
                cleaned[key] = True
        elif spec.kind == "multi":
            if value:
                cleaned[key] = value
        elif str(value).strip():
            cleaned[key] = str(value).strip()
    return cleaned


def _resolve_value(spec: OptionSpec, raw: Any) -> str | None:
    if spec.kind == "bool":
        return None
    if spec.kind == "multi":
        items = normalize_advanced_value(spec, raw)
        if not items:
            return None
        return None
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if "\x00" in text:
        raise ValidationError(f"Option “{spec.label}” contains an invalid NUL character.")
    if spec.kind == "int":
        try:
            int(text)
        except ValueError as exc:
            raise ValidationError(f"Option “{spec.label}” requires a whole number.") from exc
    return text


def validate_advanced_values(values: dict[str, Any] | None) -> list[str]:
    """Return user-facing warnings for unknown keys, bad values, and conflicts."""

    if not values:
        return []
    warnings: list[str] = []
    for key, raw in values.items():
        spec = SPECS_BY_KEY.get(key)
        if spec is None:
            if raw not in (None, "", False, [], {}, 0):
                warnings.append(f"Unknown advanced option key “{key}” will be ignored.")
            continue
        try:
            _resolve_value(spec, raw)
        except ValidationError as exc:
            warnings.append(exc.message)
        for other_key in spec.conflicts:
            if spec.kind == "bool" and bool(raw) and bool(values.get(other_key)):
                other = SPECS_BY_KEY.get(other_key)
                label = other.label if other else other_key
                warnings.append(f"“{spec.label}” conflicts with “{label}”.")
    return sorted(set(warnings))


def _args_for_spec(spec: OptionSpec, raw: Any) -> list[str]:
    if spec.kind == "bool":
        return [spec.flag] if bool(raw) else []
    if spec.kind == "multi":
        items = normalize_advanced_value(spec, raw)
        args: list[str] = []
        for item in items:
            if "\x00" in item:
                raise ValidationError(f"Option “{spec.label}” contains an invalid NUL character.")
            args.extend([spec.flag, f"{spec.value_prefix}{item}"])
        return args
    value = _resolve_value(spec, raw)
    if value is None:
        return []
    return [spec.flag, f"{spec.value_prefix}{value}"]


def build_advanced_args(
    values: dict[str, Any] | None,
    *,
    categories: set[str] | None = None,
    strict: bool = True,
) -> list[str]:
    """Convert stored advanced values into yt-dlp argv tokens.

    Unknown keys with non-empty values raise ``ValidationError`` when
    ``strict`` is True so unsupported configuration is never silently dropped.
    """

    if not values:
        return []
    unknown = [
        key for key, raw in values.items()
        if key not in SPECS_BY_KEY and raw not in (None, "", False, [], {}, 0)
    ]
    if unknown and strict:
        raise ValidationError(
            "Unsupported advanced option(s) in saved configuration: " + ", ".join(sorted(unknown))
        )
    args: list[str] = []
    for spec in ADVANCED_SPECS:
        if categories is not None and spec.category not in categories:
            continue
        if spec.key not in values:
            continue
        args.extend(_args_for_spec(spec, values[spec.key]))
    return args
