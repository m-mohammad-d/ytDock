import csv
import sys

import pytest

from ytdl_studio.downloads.models import DownloadOptions, DownloadStatus, DownloadTask
from ytdl_studio.downloads.queue_manager import QueueManager
from ytdl_studio.downloads.scheduler import RetryPolicy
from ytdl_studio.engine.argument_builder import (
    BuildContext,
    build_command,
    build_download_argv,
)
from ytdl_studio.engine.metadata_extractor import MediaMetadata
from ytdl_studio.engine.process_manager import ProcessManager
from ytdl_studio.engine.progress_parser import parse_progress_fields
from ytdl_studio.services.cli_runner import is_preset_safe
from ytdl_studio.services.export_service import ExportService
from ytdl_studio.utils.redaction import contains_credentials, redact_text
from ytdl_studio.utils.validation import is_valid_url, normalize_url, split_urls


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "https://",
        "https://host:xyz/a",
        "https://example.org:65536",
        "https://[::",
        "https://a/b c",
        "--version",
        "file:///etc/hosts",
    ],
)
def test_invalid(bad):
    assert not is_valid_url(bad)
    normalize_url(bad)


def test_batch():
    assert split_urls("https://Example.org:443/a https://example.org/a bad") == (
        ["https://Example.org:443/a"],
        ["bad"],
    )


@pytest.mark.parametrize(
    "text",
    [
        "https://user:private@example.org",
        "https://host/?access_token=private",
        "Cookie: private",
        "Authorization: Bearer private",
        "https://host/?X-Amz-Signature=private",
    ],
)
def test_secrets(text):
    assert contains_credentials([text])
    assert not is_preset_safe([text])[0]
    assert "private" not in redact_text(text)


def test_args():
    u = "https://example.org/?a=2&b=3"
    args = (
        u,
        DownloadOptions(audio_only=True, audio_format="mp3"),
        BuildContext("A folder"),
    )
    command = build_command(*args)
    assert command.args == build_download_argv(*args)
    assert command.args[-1] == u and u in command.display()
    assert "A folder" in command.args and "--audio-format" in command.args


def test_queue():
    q = QueueManager(["a", "b", "a", "c"])
    assert q.move_up("b") and q.ids() == ["b", "a", "c"]
    assert q.next_ready({"b"}) == "a"
    assert q.remove("b") and q.next_ready() == "a"


def test_retry_limit():
    policy = RetryPolicy.from_settings(True, 2)
    assert policy.should_retry(retryable=True, retries_used=1)
    assert not policy.should_retry(retryable=True, retries_used=2)
    assert not policy.should_retry(retryable=False, retries_used=0)


@pytest.mark.parametrize("bad", ["NaN", "inf", "-inf", "1e9999", "NA", "unknown"])
def test_numbers(bad):
    progress, _, ok = parse_progress_fields(
        ["downloading", "50", "100", "NA", bad, bad, "NA", "NA"]
    )
    assert (
        ok
        and progress.percent == 50
        and progress.speed is None
        and progress.eta is None
    )
    meta = MediaMetadata.from_ytdlp(
        {"duration": bad, "view_count": bad}, "https://example.org"
    )
    assert meta.duration is None and meta.view_count is None


def test_export(tmp_path):
    task = DownloadTask(
        "1",
        "https://host/?token=private",
        "=1+1",
        DownloadStatus.COMPLETED,
        DownloadOptions(),
    )
    file = ExportService().export_history([task], tmp_path / "history.csv")
    with file.open(encoding="utf-8-sig") as handle:
        row = next(csv.DictReader(handle))
    assert row["title"] == "'=1+1" and "private" not in row["url"]


def test_process_timeout(qtbot):
    manager = ProcessManager()
    completed = []
    manager.process_finished.connect(lambda *args: completed.append(args))
    proc = manager.start(
        "test", sys.executable, ["-c", "import time;time.sleep(20)"], timeout_ms=200
    )
    qtbot.waitUntil(lambda: bool(completed), timeout=6000)
    assert proc.timed_out
    assert len(completed) == 1 and not manager.active_keys()


@pytest.mark.parametrize(
    "template", ["../out", "/tmp/out", r"C:\out", r"folder\..\out"]
)
def test_output_boundary(template):
    from ytdl_studio.core.exceptions import ValidationError

    with pytest.raises(ValidationError):
        build_command(
            "https://example.org",
            DownloadOptions(output_template=template),
            BuildContext("downloads"),
        )


def test_timeout_nested_event_loop(qtbot):
    manager = ProcessManager()
    with qtbot.waitSignal(manager.process_finished, timeout=6000):
        proc = manager.start(
            "test", sys.executable, ["-c", "import time;time.sleep(20)"], timeout_ms=200
        )
    assert proc.timed_out
    assert not manager.active_keys()


def test_interrupted_work_recovered(qapp, tmp_path):
    import sqlite3

    from ytdl_studio.core.application import ApplicationContext
    from ytdl_studio.database.database import Database
    from ytdl_studio.database.repositories.downloads import DownloadRepository
    from ytdl_studio.utils.paths import AppPaths

    paths = AppPaths(tmp_path / "data", tmp_path / "cache", tmp_path / "downloads")
    paths.ensure()
    db = Database(paths.database_path)
    repo = DownloadRepository(db)
    for status in (
        DownloadStatus.PAUSED,
        DownloadStatus.DOWNLOADING,
        DownloadStatus.COMPLETED,
    ):
        repo.add(
            DownloadTask(
                status.value,
                "https://example.org/" + status.value,
                "Coast",
                status,
                DownloadOptions(),
                progress=75,
            )
        )
    db.dispose()
    context = ApplicationContext(paths)
    try:
        assert {t.id for t in context.downloads.pending_tasks()} == {
            "paused",
            "downloading",
        }
        assert (
            context.downloads.get_task("completed").status == DownloadStatus.COMPLETED
        )
        assert context.downloads.get_task("paused").progress == 0
    finally:
        context.shutdown()
    with sqlite3.connect(paths.database_path) as db:
        assert db.execute("pragma integrity_check").fetchone() == ("ok",)
    db.close()


def test_no_schema_downgrade(tmp_path):
    import sqlite3

    from ytdl_studio.core.exceptions import DatabaseError
    from ytdl_studio.database.database import Database

    path = tmp_path / "future.db"
    db = sqlite3.connect(path)
    db.execute("PRAGMA user_version=42")
    db.close()
    with pytest.raises(DatabaseError):
        Database(path)
    db = sqlite3.connect(path)
    assert db.execute("PRAGMA user_version").fetchone() == (42,)
    db.close()


def test_short_options():
    from ytdl_studio.utils.redaction import redact_args

    assert not contains_credentials(["-P", "Downloads", "-U"])
    assert contains_credentials(["-pprivate"])
    assert "private" not in str(redact_args(["-uprivate", "-pprivate"]))
