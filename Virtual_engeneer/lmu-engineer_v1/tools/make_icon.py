"""Gera assets/icone.ico e assets/icone.png: um volante branco sobre fundo roxo.

Só biblioteca padrão (sem Pillow). Desenho original, feito por código.
Uso: python tools/make_icon.py
"""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / "assets"
SIZES = (256, 128, 64, 48, 32, 16)
SS = 3  # amostras por eixo, para suavizar as bordas

TOP = (0x8F, 0x52, 0xFF)
BOTTOM = (0x38, 0x18, 0x88)
WHITE = (255, 255, 255)
MARK = (255, 214, 64)


def shade(u: float, v: float):
    """Cor do ponto (u, v) em [0,1], ou None se fora do ícone."""
    r = 0.19
    cx = min(max(u, r), 1 - r)
    cy = min(max(v, r), 1 - r)
    if (u - cx) ** 2 + (v - cy) ** 2 > r * r:
        return None
    t = (u + v) / 2
    color = tuple(TOP[i] + (BOTTOM[i] - TOP[i]) * t for i in range(3))

    wx, wy = 0.5, 0.53
    d = math.hypot(u - wx, v - wy)
    ring = 0.29 <= d <= 0.39
    hub = d <= 0.085
    spoke_h = abs(v - wy) <= 0.045 and d <= 0.30
    spoke_v = abs(u - wx) <= 0.045 and v >= wy and d <= 0.30
    if abs(u - wx) <= 0.028 and 0.55 - 0.40 <= v <= 0.55 - 0.40 + 0.115 and 0.27 <= d <= 0.41:
        return MARK
    if ring or hub or spoke_h or spoke_v:
        return WHITE
    return color


def render(size: int) -> bytes:
    rows = []
    for y in range(size):
        row = bytearray([0])  # filtro PNG "nenhum"
        for x in range(size):
            acc = [0.0, 0.0, 0.0]
            hit = 0
            for sy in range(SS):
                for sx in range(SS):
                    c = shade((x + (sx + 0.5) / SS) / size, (y + (sy + 0.5) / SS) / size)
                    if c is not None:
                        hit += 1
                        for i in range(3):
                            acc[i] += c[i]
            if hit:
                row += bytes(round(a / hit) for a in acc) + bytes([round(255 * hit / (SS * SS))])
            else:
                row += bytes(4)
        rows.append(bytes(row))
    return b"".join(rows)


def png(size: int) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(render(size), 9)) + chunk(b"IEND", b"")
    )


def ico(images: list[tuple[int, bytes]]) -> bytes:
    head = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for size, data in images:
        dim = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        blobs += data
        offset += len(data)
    return head + entries + blobs


def main() -> None:
    ASSETS.mkdir(exist_ok=True)
    images = [(s, png(s)) for s in SIZES]
    (ASSETS / "icone.ico").write_bytes(ico(images))
    (ASSETS / "icone.png").write_bytes(images[0][1])
    print(f"gravado: {ASSETS / 'icone.ico'} ({', '.join(str(s) for s in SIZES)} px)")


if __name__ == "__main__":
    main()
