"""Tiny PNG renderer for the invitation QR code (no third-party runtime)."""

from __future__ import annotations

import struct
import zlib
from typing import List

from .qrcodegen import QrCode


def _chunk(kind: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload))
        + kind
        + payload
        + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    )


def qr_png(text: str, *, scale: int = 8, border: int = 4) -> bytes:
    """Return a black/white PNG QR code for ``text``."""
    code = QrCode.encode_text(text, QrCode.Ecc.MEDIUM)
    modules = code.get_size()
    side = (modules + border * 2) * scale
    rows: List[bytes] = []
    for y in range(side):
        row = bytearray(b"\x00")  # PNG filter: none
        qy = y // scale - border
        for x in range(side):
            qx = x // scale - border
            dark = 0 <= qx < modules and 0 <= qy < modules and code.get_module(qx, qy)
            row.append(0 if dark else 255)
        rows.append(bytes(row))
    ihdr = struct.pack(">IIBBBBB", side, side, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
        + _chunk(b"IEND", b"")
    )
