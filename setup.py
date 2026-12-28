"""Setuptools shim that applies the controlled YTDock build version.

The default version comes from ``src/ytdl_studio/_version.py``. A semantic
``YTDOCK_BUILD_VERSION`` environment variable overrides it for package
metadata without modifying tracked source files.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from setuptools import setup

ROOT = Path(__file__).resolve().parent


def _load_build_config():
    path = ROOT / "scripts" / "build_config.py"
    spec = importlib.util.spec_from_file_location("ytdock_build_config", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


setup(version=_load_build_config().resolve_version())
