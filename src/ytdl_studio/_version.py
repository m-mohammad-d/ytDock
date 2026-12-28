"""Default YTDock version.

This module is the single source of the default version. Release builds may
override it with ``YTDOCK_BUILD_VERSION`` at build time without editing this
file; the override is propagated to package metadata, frozen builds, platform
packages, and ``--version`` output.
"""

__version__ = "1.0.0"
