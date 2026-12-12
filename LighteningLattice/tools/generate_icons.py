"""Generate the add-in's small, code-native toolbar symbol using only stdlib."""
import math
from pathlib import Path
import struct
import zlib

ROOT = Path(__file__).resolve().parents[1] / "LighteningLattice" / "resources"


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind+data))


def inside_hex(x, y, cx, cy, radius):
    dx, dy = abs(x-cx), abs(y-cy)
    return dx <= radius*math.sqrt(3)/2 and dy <= radius and math.sqrt(3)*dy+dx <= math.sqrt(3)*radius


def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    for size in (16, 32, 64):
        rows = bytearray()
        for y in range(size):
            rows.append(0)
            for x in range(size):
                colors = []
                for sy in (0.125, 0.375, 0.625, 0.875):
                    for sx in (0.125, 0.375, 0.625, 0.875):
                        px, py = (x+sx)/size, (y+sy)/size
                        body = inside_hex(px, py, 0.5, 0.5, 0.48)
                        hole = any(inside_hex(px, py, cx, cy, 0.12) for cx, cy in
                                   ((0.36, 0.37), (0.64, 0.37), (0.5, 0.63)))
                        colors.append((32, 188, 161, 255) if body and not hole else (0, 0, 0, 0))
                rows.extend(round(sum(c[channel] for c in colors)/16) for channel in range(4))
        png = b"\x89PNG\r\n\x1a\n"
        png += chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
        png += chunk(b"IDAT", zlib.compress(bytes(rows))) + chunk(b"IEND", b"")
        (ROOT / f"{size}x{size}.png").write_bytes(png)


if __name__ == "__main__":
    main()
