#!/usr/bin/env python3
"""Generate the block animations as BUSY Bar .anim files.

Format: lib/anim_file/anim_file_format.h in busy-app/busybar-firmware. Every
frame is stored whole and uncompressed (mask "fully white", pixels raw BGR).

Usage: anims.py OUTPUT_DIR
"""
import math
import struct
import sys

import server

W, H, FPS = 35, 16, 20
FLASH_FRAMES = 60      # 3 s
HEADER = "<8sBBBBHHBxIIII"
FULL_RAW = 0x10


def rgb(color):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def mix(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def block(state, paint):
    """One frame: the shaded block, repainted per pixel, with corners off."""
    pixels = []
    for y, shade in enumerate(server.SHADES[state]):
        for x in range(W):
            corner = x in (0, W - 1) and y in (0, H - 1)
            pixels.append((0, 0, 0) if corner else paint(x, y, rgb(shade)))
    return pixels


def working():
    """A soft diagonal glint crosses the block, then rests."""
    frames = []
    for n in range(48):
        head = -8 + n * 2.5          # off the right edge after about 22 frames

        def paint(x, y, base, head=head):
            near = 1 - abs(x + (H - y) * 0.6 - head) / 6
            return mix(base, (255, 236, 200), near * 0.75)
        frames.append(block("working", paint))
    return frames


def breathe():
    """A slow pulse, starting and ending at full brightness."""
    frames = []
    for n in range(50):              # 2.5 s a pulse, never below 68% brightness
        level = 0.84 + 0.16 * math.cos(2 * math.pi * n / 50)
        frames.append(block("waiting", lambda x, y, base: mix((0, 0, 0), base, level)))
    return frames


def asking():
    """Two rings run outward from the middle, the block lifting slightly as each leaves."""
    frames = []
    for n in range(30):              # 1.5 s a round
        def paint(x, y, base, n=n):
            far = math.hypot(x - W / 2, (y - H / 2) * 1.6)
            color = base
            for born in (0, 8):
                age = n - born
                if 0 <= age < 14:
                    color = mix(color, (255, 255, 255), 0.15 * (1 - age / 5))   # the pulse
                    ring = 1 - abs(far - age * 1.8) / 2.5
                    color = mix(color, (255, 255, 255), ring * (1 - age / 14))
            return color
        frames.append(block("asking", paint))
    return frames


def flash():
    """White burst, rings running outward one after another and sparks, ending on green."""
    sparks = [(3, 3, 4), (31, 12, 6), (26, 2, 9), (9, 13, 11), (19, 4, 13), (33, 5, 15),
              (6, 9, 19), (28, 10, 22), (14, 2, 25), (23, 13, 28), (2, 12, 31), (32, 3, 34),
              (11, 5, 38), (21, 9, 41), (30, 13, 45), (5, 2, 48), (25, 4, 50)]
    frames = []
    for n in range(FLASH_FRAMES):
        def paint(x, y, base, n=n):
            color = mix(base, (255, 255, 255), 1 - n / 7)
            far = math.hypot(x - W / 2, (y - H / 2) * 1.6)
            for born in (0, 10, 20, 30, 40):
                age = n - born
                if 0 <= age < 14:
                    ring = 1 - abs(far - age * 1.8) / 2.5
                    color = mix(color, (255, 255, 255), ring * (1 - age / 24))
            for sx, sy, at in sparks:
                age, far = n - at, abs(x - sx) + abs(y - sy)
                if 0 <= age < 6 and far <= (1 if age < 4 else 0):
                    color = mix(color, (255, 255, 255), 1 - age / 6)
            return color
        frames.append(block("waiting", paint))
    frames[-1] = breathe()[0]        # held until the pulse takes over
    return frames


def encode(sections):
    """sections: list of (name, frames). Returns the file as bytes."""
    frames = [f for _, part in sections for f in part]
    size = W * H * 3
    records = [struct.pack("<BHH", FULL_RAW, 0, size)
               + bytes(c for r, g, b in f for c in (b, g, r)) for f in frames]
    names = [("default", 0, len(frames) - 1)]
    at = 0
    for name, part in sections:
        names.append((name, at, at + len(part) - 1))
        at += len(part)
    table_len = sum(12 + len(n) + 1 for n, _, _ in names)
    first = struct.calcsize(HEADER) + table_len
    table = b"".join(
        struct.pack("<III", start, end, first + sum(map(len, records[:start])))
        + name.encode() + b"\0" for name, start, end in names)
    header = struct.pack(HEADER, b"bicycle1", 0, W, H, 0, 0, size, FPS,
                         len(table), sum(map(len, records)), len(names), len(frames))
    return header + table + b"".join(records)


FILES = {
    "idle.anim": lambda: encode([("loop", [block(None, lambda x, y, base: base)])]),
    "working.anim": lambda: encode([("loop", working())]),
    "waiting.anim": lambda: encode([("loop", breathe())]),
    "asking.anim": lambda: encode([("loop", asking())]),
    "flash0.anim": lambda: encode([("flash", flash())]),
    "flash1.anim": lambda: encode([("flash", flash())]),   # the same, to restart it
}

if __name__ == "__main__":
    for filename, make in FILES.items():
        with open("%s/%s" % (sys.argv[1], filename), "wb") as out:
            out.write(make())
