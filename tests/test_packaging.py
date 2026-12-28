"""Validation for shared YTDock branding and packaging metadata."""

from __future__ import annotations

import importlib.util
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_script(name: str):
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"ytdock_{name}_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


build_config = _load_script("build_config")


def test_branding_constants():
    from ytdl_studio.core import config

    assert config.APP_NAME == "YTDock"
    assert config.APP_ID == "com.ytdock.YTDock"
    assert config.APP_DESCRIPTION == "A desktop interface for yt-dlp"
    assert config.APP_URL == "https://github.com/m-mohammad-d/ytDock"


def test_resolve_version_latest_and_override(monkeypatch):
    from ytdl_studio._version import __version__ as default_version

    monkeypatch.delenv(build_config.BUILD_VERSION_ENV, raising=False)
    assert build_config.resolve_version() == default_version
    assert build_config.resolve_version("latest") == default_version
    monkeypatch.setenv(build_config.BUILD_VERSION_ENV, "2.3.4")
    assert build_config.resolve_version() == "2.3.4"
    assert build_config.resolve_version("1.2.3") == "1.2.3"


@pytest.mark.parametrize("value", ["1.2", "v1.2.3", "1.2.3.4", "01.2.3", "1.70000.3"])
def test_resolve_version_rejects_invalid(value):
    with pytest.raises(ValueError):
        build_config.resolve_version(value)


def test_resolve_version_cli_environment_precedence(monkeypatch, capsys):
    from ytdl_studio._version import __version__ as default_version

    monkeypatch.setenv(build_config.BUILD_VERSION_ENV, "2.3.4")
    assert build_config.main(["resolve-version"]) == 0
    assert capsys.readouterr().out.strip() == "2.3.4"
    assert build_config.main(["resolve-version", "latest"]) == 0
    assert capsys.readouterr().out.strip() == default_version
    assert build_config.main(["artifact-name", "linux"]) == 0
    assert capsys.readouterr().out.strip() == (
        "YTDock-2.3.4-linux-x86_64.AppImage"
    )


def test_artifact_names():
    assert (
        build_config.artifact_name("linux", "1.2.3")
        == "YTDock-1.2.3-linux-x86_64.AppImage"
    )
    assert (
        build_config.artifact_name("windows", "1.2.3")
        == "YTDock-1.2.3-windows-x64-setup.exe"
    )
    assert (
        build_config.artifact_name("macos", "1.2.3", "arm64")
        == "YTDock-1.2.3-macos-arm64.dmg"
    )
    assert (
        build_config.artifact_name("macos", "1.2.3", "x86_64")
        == "YTDock-1.2.3-macos-x86_64.dmg"
    )
    with pytest.raises(ValueError):
        build_config.artifact_name("macos", "1.2.3", "amd64")


def test_platform_metadata():
    version_info = build_config.windows_version_info("1.2.3")
    assert "StringStruct('ProductName', 'YTDock')" in version_info
    assert "StringStruct('FileVersion', '1.2.3')" in version_info
    assert "StringStruct('OriginalFilename', 'YTDock.exe')" in version_info
    assert "StringStruct('FileDescription', 'A desktop interface for yt-dlp')" in version_info

    plist = build_config.macos_info_plist("1.2.3")
    assert plist["CFBundleDisplayName"] == "YTDock"
    assert plist["CFBundleName"] == "YTDock"
    assert plist["CFBundleExecutable"] == "YTDock"
    assert plist["CFBundleIdentifier"] == "com.ytdock.YTDock"
    assert plist["CFBundleIconFile"] == "icon.icns"
    assert plist["CFBundleShortVersionString"] == "1.2.3"
    assert plist["CFBundleVersion"] == "1.2.3"

    desktop = build_config.appimage_desktop_entry("1.2.3")
    for expected in (
        "Name=YTDock",
        "Exec=YTDock",
        "Icon=com.ytdock.YTDock",
        "StartupWMClass=YTDock",
        "X-AppImage-Identifier=com.ytdock.YTDock",
        "X-AppImage-Name=YTDock",
        "X-AppImage-Version=1.2.3",
    ):
        assert expected in desktop


def test_cli_version_output(capsys):
    from ytdl_studio.app import run_gui
    from ytdl_studio.core import config

    assert run_gui(["YTDock", "--version"]) == 0
    assert capsys.readouterr().out == f"{config.APP_NAME} {config.APP_VERSION}\n"


def test_windows_windowed_streams_restore_redirected_output(monkeypatch, tmp_path):
    import ctypes
    import os
    import sys
    import types

    from ytdl_studio.app import _restore_windows_standard_streams

    stdout_file = (tmp_path / "stdout.txt").open("wb")
    stderr_file = (tmp_path / "stderr.txt").open("wb")
    native_handles = {
        101: os.dup(stdout_file.fileno()),
        102: os.dup(stderr_file.fileno()),
    }
    standard_handles = {
        -11 & 0xFFFFFFFF: 101,
        -12 & 0xFFFFFFFF: 102,
    }

    class FakeFunction:
        def __init__(self, implementation):
            self._implementation = implementation
            self.argtypes = None
            self.restype = None

        def __call__(self, *args):
            return self._implementation(*args)

    class FakeKernel32:
        def __init__(self):
            self.GetStdHandle = FakeFunction(
                lambda standard_handle: standard_handles[standard_handle]
            )
            self.GetFileType = FakeFunction(lambda _handle: 3)
            self.AttachConsole = FakeFunction(
                lambda _pid: (_ for _ in ()).throw(
                    AssertionError("redirected handles should be reused")
                )
            )

    monkeypatch.setattr(
        ctypes, "WinDLL", lambda *args, **kwargs: FakeKernel32(), raising=False
    )
    monkeypatch.setitem(
        sys.modules,
        "msvcrt",
        types.SimpleNamespace(
            open_osfhandle=lambda handle, _flags: native_handles[handle]
        ),
    )

    saved_stdout, saved_stderr = sys.stdout, sys.stderr
    restored = []
    try:
        with monkeypatch.context() as patch:
            patch.setattr(sys, "platform", "win32")
            patch.setattr(sys, "stdout", None)
            patch.setattr(sys, "stderr", None)
            _restore_windows_standard_streams()
            assert sys.stdout is not None and sys.stdout is not saved_stdout
            assert sys.stderr is not None and sys.stderr is not saved_stderr
            print("YTDock 2.3.4", file=sys.stdout)
            print("diagnostic", file=sys.stderr)
            restored = [sys.stdout, sys.stderr]
            sys.stdout, sys.stderr = saved_stdout, saved_stderr
    finally:
        for stream in restored:
            stream.close()
        stdout_file.close()
        stderr_file.close()

    assert (tmp_path / "stdout.txt").read_text(encoding="utf-8").strip() == "YTDock 2.3.4"
    assert (tmp_path / "stderr.txt").read_text(encoding="utf-8").strip() == "diagnostic"


def test_checksums_only_include_final_packages(tmp_path):
    checksums = _load_script("checksums")
    final_names = [
        "YTDock-1.2.3-linux-x86_64.AppImage",
        "YTDock-1.2.3-windows-x64-setup.exe",
        "YTDock-1.2.3-macos-arm64.dmg",
        "YTDock-1.2.3-macos-x86_64.dmg",
    ]
    excluded_names = [
        "ytdock-1.2.3-py3-none-any.whl",
        "ytdock-1.2.3.tar.gz",
        "YTDock.exe",
        "YTDLStudio-1.2.3-windows-x64.exe",
        "YTDock-1.2.3-windows-x64-portable.exe",
        "YTDock-1.2.3-macos-arm64.zip",
    ]
    for name in [*final_names, *excluded_names]:
        (tmp_path / name).write_bytes(b"artifact")

    found = checksums.distribution_artifacts(tmp_path)
    assert [path.name for path in found] == sorted(final_names)


def test_platform_icon_assets():
    png_signature = b"\x89PNG\r\n\x1a\n"
    resources = ROOT / "src" / "ytdl_studio" / "resources"
    assert (ROOT / "assets" / "icon.svg").read_bytes().startswith(b"<svg")

    for name, expected_size in (("icon.png", 512), ("icon_256.png", 256)):
        png = (resources / name).read_bytes()
        assert png.startswith(png_signature)
        width, height = struct.unpack_from(">II", png, 16)
        assert (width, height) == (expected_size, expected_size)

    ico = (resources / "icon.ico").read_bytes()
    reserved, image_type, count = struct.unpack_from("<HHH", ico, 0)
    assert (reserved, image_type, count) == (0, 1, 7)
    ico_sizes = []
    for index in range(count):
        width, height, _, _, _, _, size, offset = struct.unpack_from(
            "<BBBBHHII", ico, 6 + 16 * index
        )
        assert ico[offset : offset + len(png_signature)] == png_signature
        ico_sizes.append((width or 256, height or 256))
    assert ico_sizes == [
        (16, 16),
        (24, 24),
        (32, 32),
        (48, 48),
        (64, 64),
        (128, 128),
        (256, 256),
    ]

    icns = (resources / "icon.icns").read_bytes()
    assert icns[:4] == b"icns"
    assert int.from_bytes(icns[4:8], "big") == len(icns)
    chunks = set()
    offset = 8
    while offset < len(icns):
        kind = icns[offset : offset + 4]
        length = int.from_bytes(icns[offset + 4 : offset + 8], "big")
        assert length >= 8
        assert icns[offset + 8 : offset + 8 + len(png_signature)] == png_signature
        chunks.add(kind)
        offset += length
    assert offset == len(icns)
    assert chunks == set(b"icp4 icp5 icp6 ic07 ic08 ic09 ic10 ic11 ic12 ic13 ic14".split())


def test_packaging_files_reference_ytdock_assets():
    spec = (ROOT / "packaging" / "YTDock.spec").read_text(encoding="utf-8")
    assert "icon.ico" in spec and "icon.icns" in spec
    installer = (ROOT / "scripts" / "installer.iss").read_text(encoding="utf-8")
    assert "AppName=YTDock" in installer
    assert r"SetupIconFile=..\src\ytdl_studio\resources\icon.ico" in installer
    assert "OutputBaseFilename=YTDock-{#Version}-windows-x64-setup" in installer
    assert 'IconFilename: "{app}\\YTDock.exe"' in installer
    workflow = (ROOT / ".github" / "workflows" / "build.yml").read_text(
        encoding="utf-8"
    )
    assert "workflow_dispatch:" in workflow
    assert "default: latest" in workflow
    assert "YTDOCK_BUILD_VERSION: ${{ needs.version.outputs.version }}" in workflow
    upload = workflow.split("- name: Upload distribution artifact", 1)[1]
    assert "dist/*.whl" not in upload
    assert "dist/*.tar.gz" not in upload
    assert "dist/YTDock.exe" not in upload
