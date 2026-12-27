"""Animated GIFs from the bitmaps SolidWorks writes, in plain Python: no imaging library is needed. Pure and unit-tested."""

import struct
from collections import Counter


def read_bmp(data: bytes) -> tuple[int, int, list]:
    """(width, height, rows from the top as lists of 15-bit colours) of a 24- or 32-bit bitmap."""
    if data[:2] != b"BM":
        raise ValueError("not a bitmap")
    start, (width, height), (planes, bits) = struct.unpack_from("<I", data, 10)[0], struct.unpack_from("<ii", data, 18), struct.unpack_from("<HH", data, 26)
    if bits not in (24, 32):
        raise ValueError(f"{bits}-bit bitmaps are not read")
    step, stride = bits // 8, (width * bits + 31) // 32 * 4
    rows = []
    for y in range(abs(height)):
        row = data[start + y * stride:start + y * stride + width * step]
        rows.append([(r >> 3) << 10 | (g >> 3) << 5 | b >> 3 for b, g, r in zip(row[0::step], row[1::step], row[2::step])])
    return width, abs(height), rows if height < 0 else rows[::-1]


def palette(frames: list, size: int = 256) -> tuple[list, dict]:
    """The colours that occur most and an even spread of all others, and which of them stands for each colour there is."""
    full = Counter()
    for rows in frames:
        for row in rows:
            full.update(row)
    chosen = [c for c, _ in full.most_common(size)]
    if len(full) > size:
        levels = (0, 10, 21, 31)
        spread = [r << 10 | g << 5 | b for r in levels for g in levels for b in levels]
        chosen = list(dict.fromkeys(spread + chosen))[:size]
    parts = [(c >> 10, c >> 5 & 31, c & 31) for c in chosen]
    index = {c: i for i, c in enumerate(chosen)}
    for c in full:
        if c not in index:
            r, g, b = c >> 10, c >> 5 & 31, c & 31
            index[c] = min(range(len(parts)), key=lambda i: (parts[i][0] - r) ** 2 + (parts[i][1] - g) ** 2 + (parts[i][2] - b) ** 2)
    return parts, index


def lzw(pixels: bytes, bits: int = 8) -> bytes:
    """GIF's compression of palette numbers."""
    clear, stop = 1 << bits, (1 << bits) + 1
    out, hold, held = bytearray(), 0, 0
    table = {bytes((i,)): i for i in range(clear)}
    size, free = bits + 1, stop + 1

    def put(code):
        nonlocal hold, held
        hold |= code << held
        held += size
        while held >= 8:
            out.append(hold & 255)
            hold >>= 8
            held -= 8
    put(clear)
    now = b""
    for p in pixels:
        more = now + bytes((p,))
        if more in table:
            now = more
            continue
        put(table[now])
        if free < 4096:
            table[more] = free
            free += 1
            if free - 1 == 1 << size and size < 12:
                size += 1
        else:
            put(clear)
            table = {bytes((i,)): i for i in range(clear)}
            size, free = bits + 1, stop + 1
        now = bytes((p,))
    if now:
        put(table[now])
    put(stop)
    if held:
        out.append(hold & 255)
    return bytes(out)


def animated_gif(bitmaps: list, seconds: float = 0.1, loop: bool = True) -> bytes:
    """One GIF of many bitmaps (their bytes) of the same size."""
    frames = [read_bmp(b) for b in bitmaps]
    width, height = frames[0][:2]
    if any(f[:2] != (width, height) for f in frames):
        raise ValueError("the pictures differ in size")
    colours, index = palette([f[2] for f in frames])
    table = b"".join(bytes(v << 3 | v >> 2 for v in c) for c in colours).ljust(768, b"\0")
    out = bytearray(b"GIF89a" + struct.pack("<HHBBB", width, height, 0xF7, 0, 0) + table)
    if loop:
        out += b"\x21\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00"
    for _, _, rows in frames:
        out += b"\x21\xf9\x04\x04" + struct.pack("<H", max(2, round(seconds * 100))) + b"\0\0"
        out += b"\x2c" + struct.pack("<HHHHB", 0, 0, width, height, 0) + b"\x08"
        data = lzw(bytes(index[c] for row in rows for c in row))
        for i in range(0, len(data), 255):
            out += bytes((len(data[i:i + 255]),)) + data[i:i + 255]
        out += b"\0"
    return bytes(out + b"\x3b")
