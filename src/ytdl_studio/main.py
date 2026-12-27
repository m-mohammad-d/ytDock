"""Console-script entry points for YTDL Studio.

``ytdl-studio`` launches the desktop interface without a console window on
Windows; ``ytdl-studio-cli`` launches the same interface with console logging
for troubleshooting and also supports ``--version`` and ``--diagnostics``.
"""

from __future__ import annotations

import sys

from ytdl_studio.app import run_gui


def main() -> int:
    """GUI entry point (``ytdl-studio``)."""

    return run_gui(sys.argv, console_logging=False)


def cli_main() -> int:
    """Console-logging entry point (``ytdl-studio-cli``)."""

    return run_gui(sys.argv, console_logging=True)


if __name__ == "__main__":  # pragma: no cover - manual invocation
    raise SystemExit(main())
