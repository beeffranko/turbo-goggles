"""Siemens MS43 checksum verify / repair (full 512 KiB image).

Five records: three CRC16 (boot, program, calibration) and two 32-bit additive
"monitor" sums (program, calibration). The covered ranges are read from the
descriptor blocks inside the image itself and sanity-checked.

Parameters (CRC16 reflected poly 0x8005 / 0xA001 with stored seeds, inclusive CRC ranges,
half-open additive ranges over little-endian 16-bit words, seed 0xA5A5A5A5, address mask
0x7FFFF, additive-before-CRC repair order) follow the MIT-licensed reference in
KingAiCodeForge/tunerpro-xdf-bin-cli-map-editor (raw_patch_checksum_profiles.py), which cites
the ms4x.net wiki. This is an independent implementation. It is verified against every stock
MS430069 and MS43X001 bin by tests/test_ms43_checksum.py.
"""
from __future__ import annotations

import struct

IMAGE_SIZE = 0x80000
MASK = 0x7FFFF

# name, stored-record offset, seed offset (LE16)
CRC_RECORDS = (
    ("boot CRC16", 0x03C24, 0x03FE6),
    ("program CRC16", 0x6FDE0, 0x6FFB6),
    ("calibration CRC16", 0x73FE0, 0x7000C),
)
# name, stored offset (LE32), seed offset (LE32), descriptor block offset
ADD_RECORDS = (
    ("program monitor sum", 0x6FDAE, 0x6FDB2, 0x6FDAE + 0x10),
    ("calibration monitor sum", 0x72FFC, 0x6FDB8, 0x6FDAE + 0x20),
)


class ChecksumError(ValueError):
    pass


def _table():
    t = []
    for b in range(256):
        c = b
        for _ in range(8):
            c = (c >> 1) ^ 0xA001 if c & 1 else c >> 1
        t.append(c)
    return t


_T = _table()


def crc16(data, seed: int) -> int:
    c = seed & 0xFFFF
    for v in data:
        c = (c >> 8) ^ _T[(c ^ v) & 0xFF]
    return c


def _u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def _u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def _crc_segments(img, off):
    count = _u16(img, off + 2)
    if not 1 <= count <= 16:
        raise ChecksumError(f"CRC record at 0x{off:05X} has implausible segment count {count}")
    segs = []
    for k in range(count):
        s, e = _u32(img, off + 4 + 8 * k), _u32(img, off + 8 + 8 * k)
        fs, fe = s & MASK, e & MASK
        if s > e or fe >= IMAGE_SIZE or fs > fe:
            raise ChecksumError(f"CRC record at 0x{off:05X} has invalid range 0x{s:X}..0x{e:X}")
        segs.append((fs, fe))  # inclusive
    return segs


def _add_segments(img, desc):
    segs = []
    for k in range(2):
        s, e = _u32(img, desc + 8 * k), _u32(img, desc + 4 + 8 * k)
        fs, fe = s & MASK, e & MASK
        if s >= e or fe > IMAGE_SIZE or fs % 2 or fe % 2:
            raise ChecksumError(f"additive descriptor at 0x{desc:05X} has invalid range 0x{s:X}..0x{e:X}")
        segs.append((fs, fe))  # half-open
    return segs


def _calc_crc(img, off, seed_off):
    segs = _crc_segments(img, off)
    c = _u16(img, seed_off)
    for s, e in segs:
        c = crc16(img[s:e + 1], c)
    return c, segs


def _calc_add(img, seed_off, desc):
    segs = _add_segments(img, desc)
    total = _u32(img, seed_off)
    for s, e in segs:
        n = (e - s) // 2
        total = (total + sum(struct.unpack_from(f"<{n}H", img, s))) & 0xFFFFFFFF
    return total, segs


def _check_image(img):
    if len(img) != IMAGE_SIZE:
        raise ChecksumError(f"MS43 checksums need the full 512 KiB image (got {len(img)} bytes). "
                            "64 KiB calibration-only files are checksummed by the flasher.")


def verify(img) -> list[dict]:
    img = bytes(img)
    _check_image(img)
    out = []
    for name, off, seed, desc in ADD_RECORDS:
        calc, segs = _calc_add(img, seed, desc)
        st = _u32(img, off)
        out.append({"name": name, "offset": f"0x{off:05X}", "stored": f"0x{st:08X}", "calc": f"0x{calc:08X}",
                    "ok": st == calc, "ranges": [f"0x{s:05X}-0x{e - 1:05X}" for s, e in segs]})
    for name, off, seed in CRC_RECORDS:
        calc, segs = _calc_crc(img, off, seed)
        st = _u16(img, off)
        out.append({"name": name, "offset": f"0x{off:05X}", "stored": f"0x{st:04X}", "calc": f"0x{calc:04X}",
                    "ok": st == calc, "ranges": [f"0x{s:05X}-0x{e:05X}" for s, e in segs]})
    return out


def fix(img) -> tuple[bytearray, list[dict]]:
    """Return a corrected copy. Additive sums first (they sit inside CRC coverage), then CRCs."""
    b = bytearray(img)
    _check_image(b)
    for _, off, seed, desc in ADD_RECORDS:
        struct.pack_into("<I", b, off, _calc_add(b, seed, desc)[0])
    for _, off, seed in CRC_RECORDS:
        struct.pack_into("<H", b, off, _calc_crc(b, off, seed)[0])
    res = verify(b)
    if not all(r["ok"] for r in res):
        raise ChecksumError("checksums still invalid after repair; refusing to produce this file")
    return b, res


def looks_like_ms43(img) -> bool:
    return len(img) == IMAGE_SIZE and img[0x70008:0x7000B] in (b"430", b"43X")
