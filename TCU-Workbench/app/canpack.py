"""DBC-style signal packing/unpacking + generic counter/checksum helpers.

Bit numbering follows the DBC convention:
  * Intel (little endian, `@1`): start bit = LSB position, bit n = byte n//8, bit n%8.
  * Motorola (big endian, `@0`): start bit = MSB position in the same numbering;
    following bits walk toward bit 0 of a byte, then to bit 7 of the next byte.

The generated ESP32 C++ (codegen/can_pack.h) implements the identical algorithm,
and tests/test_canpack.py cross-checks this module against cantools.
"""
from __future__ import annotations


def _bit_positions(start: int, length: int, intel: bool) -> list[int]:
    """Return absolute bit positions from LSB of the value to MSB."""
    if intel:
        return [start + i for i in range(length)]
    pos, out = start, []
    for _ in range(length):  # MSB first
        out.append(pos)
        if pos % 8 == 0:
            pos += 15
        else:
            pos -= 1
    return out[::-1]


def pack_raw(data: bytearray, start: int, length: int, intel: bool, raw: int) -> None:
    raw &= (1 << length) - 1
    for i, p in enumerate(_bit_positions(start, length, intel)):
        byte, bit = divmod(p, 8)
        if byte >= len(data):
            raise ValueError(f"signal bit {p} outside {len(data)}-byte frame")
        if (raw >> i) & 1:
            data[byte] |= 1 << bit
        else:
            data[byte] &= ~(1 << bit) & 0xFF


def unpack_raw(data: bytes, start: int, length: int, intel: bool, signed: bool = False) -> int:
    raw = 0
    for i, p in enumerate(_bit_positions(start, length, intel)):
        byte, bit = divmod(p, 8)
        if byte < len(data) and (data[byte] >> bit) & 1:
            raw |= 1 << i
    if signed and raw & (1 << (length - 1)):
        raw -= 1 << length
    return raw


def phys_to_raw(value: float, length: int, signed: bool, factor: float, offset: float) -> int:
    raw = round((value - offset) / factor)
    lo, hi = (-(1 << (length - 1)), (1 << (length - 1)) - 1) if signed else (0, (1 << length) - 1)
    return max(lo, min(hi, raw))


def pack_signal(data: bytearray, sig: dict, value: float) -> None:
    raw = phys_to_raw(value, sig["length"], sig.get("signed", False), sig.get("factor", 1), sig.get("offset", 0))
    pack_raw(data, sig["start"], sig["length"], sig.get("intel", True), raw)


def unpack_signal(data: bytes, sig: dict) -> float:
    raw = unpack_raw(data, sig["start"], sig["length"], sig.get("intel", True), sig.get("signed", False))
    v = raw * sig.get("factor", 1) + sig.get("offset", 0)
    return round(v, 6)


# ------------------------------------------------------------------ checksums
def crc8(buf: bytes, poly: int = 0x1D, init: int = 0xFF, xorout: int = 0xFF) -> int:
    crc = init
    for b in buf:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ poly) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc ^ xorout


def checksum(cs: dict, can_id: int, data: bytes) -> int:
    """cs = {type: none|sum8|xor8|crc8, byte: n, add_id: bool, init, xorout, poly}"""
    t = cs.get("type", "none")
    idx = cs.get("byte", 0)
    body = bytes(b for i, b in enumerate(data) if i != idx)
    if cs.get("add_id"):
        body = bytes([can_id & 0xFF, (can_id >> 8) & 0xFF]) + body
    if t == "sum8":
        return (sum(body) + cs.get("init", 0)) & 0xFF
    if t == "xor8":
        x = cs.get("init", 0)
        for b in body:
            x ^= b
        return x & 0xFF
    if t == "crc8":
        return crc8(body, cs.get("poly", 0x1D), cs.get("init", 0xFF), cs.get("xorout", 0xFF))
    return data[idx] if idx < len(data) else 0


def build_frame(msg: dict, values: dict, counter: int) -> bytes:
    """Build payload for a profile TX message.

    Each signal has `src`: a value key, or "const" (uses `value`), or "counter".
    """
    data = bytearray(bytes.fromhex(msg.get("init", "")) if msg.get("init") else bytes(msg["dlc"]))
    data = data.ljust(msg["dlc"], b"\x00")[: msg["dlc"]]
    for sig in msg["signals"]:
        src = sig.get("src", "const")
        if src == "counter":
            pack_raw(data, sig["start"], sig["length"], sig.get("intel", True),
                     counter % (sig.get("max", (1 << sig["length"]) - 1) + 1))
        elif src == "const":
            pack_signal(data, sig, sig.get("value", 0))
        elif src == "invert_of":  # e.g. BMW "XOR 0xF" companion nibbles
            ref = next(s for s in msg["signals"] if s["name"] == sig["ref"])
            raw = unpack_raw(data, ref["start"], ref["length"], ref.get("intel", True))
            pack_raw(data, sig["start"], sig["length"], sig.get("intel", True), raw ^ ((1 << sig["length"]) - 1))
        else:
            pack_signal(data, sig, float(values.get(src, sig.get("value", 0))))
    cs = msg.get("checksum")
    if cs and cs.get("type", "none") != "none":
        data[cs["byte"]] = checksum(cs, msg["id"], bytes(data))
    return bytes(data)
