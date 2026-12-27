#!/usr/bin/env python3
"""Render ``assets/icon.svg`` into PNG, ICO, and ICNS application icons.

Only PySide6 is required (QtSvg renders the vector source at any size). The
ICO and ICNS containers are assembled directly from the PNG payloads so the
script stays dependency-free and deterministic on every platform.

Usage::

    python scripts/generate_icons.py
"""

from __future__ import annotations

import os
import shutil
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "assets" / "icon.svg"
RESOURCES = ROOT / "src" / "ytdl_studio" / "resources"

PNG_SIZES = (16, 24, 32, 48, 64, 128, 256, 512, 1024)
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)

# ICNS chunk type -> pixel size (all payloads are PNG-encoded).
ICNS_TYPES: tuple[tuple[bytes, int], ...] = (
    (b"icp4", 16),
    (b"icp5", 32),
    (b"icp6", 64),
    (b"ic07", 128),
    (b"ic08", 256),
    (b"ic09", 512),
    (b"ic10", 1024),
    (b"ic11", 32),
    (b"ic12", 64),
    (b"ic13", 256),
    (b"ic14", 512),
)


def render_png(size: int) -> bytes:
    """Rasterise the SVG at ``size`` x ``size`` and return PNG bytes."""

    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    renderer = QSvgRenderer(str(SOURCE))
    if not renderer.isValid():
        raise RuntimeError(f"Could not parse SVG: {SOURCE}")
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()

    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise RuntimeError(f"Failed to encode PNG at {size}px")
    data = bytes(buffer.data())
    buffer.close()
    return data


def build_ico(pngs: dict[int, bytes], sizes: tuple[int, ...]) -> bytes:
    """Assemble a PNG-compressed Windows ICO container."""

    count = len(sizes)
    header = struct.pack("<HHH", 0, 1, count)
    offset = 6 + 16 * count
    entries = bytearray()
    payload = bytearray()
    for size in sizes:
        data = pngs[size]
        dimension = 0 if size >= 256 else size
        entries += struct.pack(
            "<BBBBHHII",
            dimension,   # width (0 means 256)
            dimension,   # height
            0,           # palette colour count
            0,           # reserved
            1,           # colour planes
            32,          # bits per pixel
            len(data),
            offset,
        )
        payload += data
        offset += len(data)
    return bytes(header + entries + payload)


def build_icns(pngs: dict[int, bytes], types: tuple[tuple[bytes, int], ...]) -> bytes:
    """Assemble an Apple ICNS container from PNG payloads."""

    body = bytearray()
    for chunk_type, size in types:
        data = pngs[size]
        body += chunk_type + struct.pack(">I", len(data) + 8) + data
    total = len(body) + 8
    return b"icns" + struct.pack(">I", total) + bytes(body)


def main() -> int:
    if not SOURCE.is_file():
        print(f"Missing source icon: {SOURCE}", file=sys.stderr)
        return 1
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QGuiApplication

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841 - required by Qt fonts/paint engine

    RESOURCES.mkdir(parents=True, exist_ok=True)
    pngs = {size: render_png(size) for size in PNG_SIZES}
    for size, data in pngs.items():
        target = RESOURCES / f"icon_{size}.png"
        target.write_bytes(data)

    (RESOURCES / "icon.png").write_bytes(pngs[512])
    (RESOURCES / "icon.ico").write_bytes(build_ico(pngs, ICO_SIZES))
    (RESOURCES / "icon.icns").write_bytes(build_icns(pngs, ICNS_TYPES))
    shutil.copyfile(SOURCE, RESOURCES / "icon.svg")
    shutil.copyfile(RESOURCES / "icon.png", ROOT / "assets" / "icon.png")

    written = sorted(p.name for p in RESOURCES.iterdir() if p.is_file())
    print(f"Generated {len(written)} files in {RESOURCES}: {', '.join(written)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
