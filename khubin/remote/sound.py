"""The voice from the page. It comes in half its size, or a quarter of it, so that a weak mobile signal can carry it.

Normally a sample has 8 bits instead of 16, on a logarithmic scale of loudness (mu-law): what is quiet keeps its detail, and
measured with the recogniser this costs nothing. When the signal cannot even carry that, 4 bits say how far it is from one
sample to the next (like IMA ADPCM). Whole sentences are understood as well then, but one short command in fifteen is not.
mic-worklet.js and half.js do the same the other way round.
"""
from __future__ import annotations

from array import array

PACKET = 320                            # samples in 20 ms (16 kHz, mono), and bytes at 8 bits
HALF = 163                              # bytes at 4 bits: the sample before the first step (2), how large a step is (1), the steps


def _loud(byte: int) -> int:
    value = max(-127, byte - 256 if byte > 127 else byte)
    return round((256 ** (abs(value) / 127) - 1) / 255 * 32767) * (-1 if value < 0 else 1)


def _steps(size: int) -> list[tuple[int, int]]:
    """For each of the 16 codes: how far it goes, and how large the next step is."""
    out, step = [], _SIZES[size]
    for code in range(16):
        way = sum(part for bit, part in ((4, step), (2, step >> 1), (1, step >> 2)) if code & bit) + (step >> 3)
        out.append((-way if code & 8 else way, min(88, max(0, size + (-1, -1, -1, -1, 2, 4, 6, 8)[code & 7]))))
    return out


_LOUD = [_loud(byte) for byte in range(256)]
_SIZES = [round(7 * 1.1 ** i) for i in range(89)]
_STEPS = [_steps(size) for size in range(89)]


def unpack(packets: bytes) -> bytes:
    """8 bit -> 16 bit. Any number of packets."""
    return array("h", map(_LOUD.__getitem__, packets)).tobytes()


def unpack_half(packets: bytes) -> bytes:
    """4 bit -> 16 bit. Every packet stands for itself."""
    out = array("h")
    for at in range(0, len(packets), HALF):
        value, size = int.from_bytes(packets[at:at + 2], "little", signed=True), min(88, packets[at + 2])
        for two in packets[at + 3:at + HALF]:
            for code in (two & 15, two >> 4):
                way, size = _STEPS[size][code]
                value = min(32767, max(-32768, value + way))
                out.append(value)
    return out.tobytes()
