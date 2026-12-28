"""Console-script entry points for YTDock.

``ytdock`` launches the desktop interface without a console window on
Windows; ``ytdock-cli`` launches the same interface with console logging
for troubleshooting and also supports ``--version`` and ``--diagnostics``.
"""

from __future__ import annotations

import sys

from ytdl_studio.app import run_gui


def main() -> int:
    """GUI entry point (``ytdock``)."""

    return run_gui(sys.argv, console_logging=False)


def cli_main() -> int:
    """Console-logging entry point (``ytdock-cli``)."""

    return run_gui(sys.argv, console_logging=True)


if __name__ == "__main__":  # pragma: no cover - manual invocation
    raise SystemExit(main())
