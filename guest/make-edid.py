"""Build a session-local EDID advertising 1080p60 and 1440p60."""
import sys


def timing(clock, width, hblank, height, vblank, hfront, hsync, vfront, vsync, flags):
    return bytes([
        clock & 255, clock >> 8,
        width & 255, hblank & 255, (width >> 8) << 4 | hblank >> 8,
        height & 255, vblank & 255, (height >> 8) << 4 | vblank >> 8,
        hfront & 255, hsync & 255, vfront << 4 | vsync,
        (hfront >> 8) << 6 | (hsync >> 8) << 4,
        0xFD, 0x1E, 0x11, 0, 0, flags,
    ])


data = bytearray.fromhex(
    "00ffffffffffff00 40670001 00000000 0124 0104 "
    "a5341d782a ee91a3544c99260f5054 000000"
    "01010101010101010101010101010101"
)
data.extend(timing(14850, 1920, 280, 1080, 45, 88, 44, 4, 5, 0x1E))
data.extend(timing(24150, 2560, 160, 1440, 41, 48, 32, 3, 5, 0x1A))
data.extend(b"\x00\x00\x00\xfc\x00PC Gaming\n   ")
data.extend(bytes.fromhex("000000fd00304b1e5f1e000a202020202020"))
data.extend((0, (-sum(data)) % 256))
assert len(data) == 128 and sum(data) % 256 == 0
sys.stdout.buffer.write(data)
