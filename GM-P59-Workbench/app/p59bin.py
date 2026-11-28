"""GM P59 (1 MB) flash image inspector / safety validator.

Pure Python, no dependencies. Used by /api/validate-bin and the tests.

What it checks
  * size is exactly 1,048,576 bytes (P59, 0x00000-0xFFFFF); 524,288-byte P01 images are rejected
  * blank / erased images (all 0xFF or 0x00) and 512 KB images padded up to 1 MB
  * OS ID at 0x504 (the location PCM Hammer reads for P01/P59), falling back to a scan for known OS IDs
  * hardware part numbers (big-endian u32 scan for the known P59 hardware numbers)
  * VIN: 17-char ASCII run (stock P59 images keep it at 0x4021 or 0x6021) using valid VIN characters, check digit verified (North-American position 9)
  * calibration segment ID candidates at the P01/P59 segment-table locations (informational only)

Checksums are NOT recomputed here: PCM Hammer validates every segment checksum before it writes,
and Universal Patcher fixes them after patching. This module is the "don't flash the wrong file" gate.
"""
from __future__ import annotations

import hashlib
import re
import struct

P59_SIZE = 1_048_576
P01_SIZE = 524_288
OS_ID_OFFSET = 0x504

KNOWN_OS = {
    12579405: "P59 — 2003 truck/van OS",
    12593058: "P59 — 2003 truck OS (later service OS)",
    12585950: "P59 — 2004 truck OS (6.0L / SS)",
    12587603: "P59 — 2004 OS; any engine/trans/DBW/DBC/flex combination (community XDF in the LS repo)",
    12606960: "P59 — GM update of 12587603 for 1/2-ton trucks",
    12592433: "P59 — 2004 CTS-V OS",
    12592618: "P59 — 2005-2007 truck OS (most common P59 OS)",
    12587811: "P59 — 2006 truck OS",
    12606807: "P59 — 2006 truck/van OS",
    12613246: "P59 — 2006 truck OS",
    12619623: "P59 — 2006 truck/Tahoe OS",
}
# Well-known 512 KB P01 operating systems: seeing one of these means "this is not a P59 image".
KNOWN_P01_OS = {
    12202088: "P01 — 2001 truck/LS1 OS",
    12208322: "P01 — 2001 truck OS",
    12209203: "P01 — 2002 OS",
    12212156: "P01 — 2002 truck OS",
    12216125: "P01 — 2002 5.3L flex-fuel / 8.1L OS",
}
# Service / hardware numbers for P59 Blue/Green 80-pin PCMs. The ones also listed as "DBC" have the IAC
# driver populated (drive-by-cable capable) per the LS_Based_Engine_Repository OS_Features notes.
KNOWN_HW = {
    12586242: "P59 service no. (2004, DBW)",
    12586243: "P59 service no. (2004, DBC capable; hw 12583659)",
    12589463: "P59 service no. (2005-2007, DBW)",
    12589462: "P59 service no. (2005-2006, DBC capable; hw 12589161)",
    12576106: "P59 service no. (2003, DBC capable; hw 12570558)",
    12570558: "P59 hardware no. (2003)",
    12583659: "P59 hardware no. (2004)",
    12589161: "P59 hardware no. (2005-2006)",
}
# Calibration segment bases (P01 layout; on a P59 0x8000 holds the engine calibration ID). Shown only
# when the u32 at base+4 looks like a GM 12xxxxxx part number — informational, never used for pass/fail.
SEGMENTS = [
    (0x8000, "Engine calibration"),
    (0xE000, "Engine diagnostics"),
    (0x1E000, "Transmission calibration"),
    (0x23000, "Transmission diagnostics"),
    (0x27000, "Fuel system"),
    (0x2C000, "System"),
    (0x30000, "Speedometer"),
]

_VIN_RE = re.compile(rb"[A-HJ-NPR-Z0-9]{17}")
_VIN_VAL = {**{str(d): d for d in range(10)},
            **dict(zip("ABCDEFGH", range(1, 9))), **dict(zip("JKLMN", range(1, 6))),
            "P": 7, "R": 9, **dict(zip("STUVWXYZ", range(2, 10)))}
_VIN_W = [8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2]


def vin_check_digit_ok(vin: str) -> bool:
    total = sum(_VIN_VAL[c] * w for c, w in zip(vin, _VIN_W))
    r = total % 11
    return vin[8] == ("X" if r == 10 else str(r))


def _u32(data: bytes, off: int) -> int | None:
    if off + 4 > len(data):
        return None
    return struct.unpack_from(">I", data, off)[0]


def _is_partno(v: int | None) -> bool:
    return v is not None and 10_000_000 <= v <= 99_999_999


def _is_gm_partno(v: int | None) -> bool:
    """GM 8-digit part numbers for this PCM generation all start with 12."""
    return v is not None and 12_000_000 <= v <= 12_999_999


def _scan_u32(data: bytes, values) -> list[dict]:
    hits = []
    for v in values:
        needle = struct.pack(">I", v)
        start = 0
        while len(hits) < 32:
            i = data.find(needle, start)
            if i < 0:
                break
            hits.append({"value": v, "offset": i})
            start = i + 1
    return hits


def find_vins(data: bytes, limit: int = 5) -> list[dict]:
    out, seen = [], set()
    for m in _VIN_RE.finditer(data):
        vin = m.group().decode()
        if vin in seen or vin.isdigit() or vin.isalpha():
            continue
        # reject runs that are part of a longer printable string (likely text, not a VIN field)
        s, e = m.start(), m.end()
        if (s > 0 and 0x30 <= data[s - 1] <= 0x5A) or (e < len(data) and 0x30 <= data[e] <= 0x5A):
            continue
        seen.add(vin)
        out.append({"vin": vin, "offset": s, "check_digit_ok": vin_check_digit_ok(vin)})
        if len(out) >= limit:
            break
    out.sort(key=lambda v: not v["check_digit_ok"])
    return out


def inspect(data: bytes, filename: str = "") -> dict:
    size = len(data)
    errors: list[str] = []
    warnings: list[str] = []
    info: list[str] = []

    rep = {
        "filename": filename,
        "size": size,
        "size_hex": f"0x{size:X}",
        "expected_size": P59_SIZE,
        "sha256": hashlib.sha256(data).hexdigest(),
        "md5": hashlib.md5(data).hexdigest(),
    }

    if size == P01_SIZE:
        errors.append("This is a 524,288-byte (512 KB) image — a P01, not a P59. Flashing a 512 KB P01 file "
                      "onto a 1 MB P59 will brick the PCM. DO NOT WRITE THIS FILE TO A P59.")
        rep["pcm_guess"] = "P01 (512 KB)"
    elif size != P59_SIZE:
        errors.append(f"Size is {size:,} bytes — a P59 image must be exactly 1,048,576 bytes (0x00000-0xFFFFF). "
                      "Truncated reads, headers added by other tools, or a different PCM family produce this.")
        rep["pcm_guess"] = "unknown"
    else:
        rep["pcm_guess"] = "P59 (1 MB)"

    if size:
        if data.count(0xFF) == size or data.count(0x00) == size:
            errors.append("Image is completely blank (all 0xFF / 0x00) — the read failed.")
        elif size == P59_SIZE:
            upper = data[P01_SIZE:]
            if upper.count(0xFF) == len(upper) or upper.count(0x00) == len(upper):
                errors.append("Upper 512 KB (0x80000-0xFFFFF) is empty — this is a 512 KB P01 image padded "
                              "to 1 MB, or a partial read. Do not flash it.")
            elif upper == data[:P01_SIZE]:
                errors.append("Upper half mirrors the lower half — a 512 KB image doubled to 1 MB. Do not flash it.")

    # --- OS ID
    os_at = _u32(data, OS_ID_OFFSET)
    os_id, os_src = None, None
    if os_at in KNOWN_OS or os_at in KNOWN_P01_OS or _is_partno(os_at):
        os_id, os_src = os_at, f"0x{OS_ID_OFFSET:X}"
    else:
        hits = _scan_u32(data, list(KNOWN_OS) + list(KNOWN_P01_OS))
        if hits:
            os_id, os_src = hits[0]["value"], f"0x{hits[0]['offset']:X} (scan)"
    rep["os_id"] = os_id
    rep["os_id_source"] = os_src
    rep["os_desc"] = KNOWN_OS.get(os_id) or KNOWN_P01_OS.get(os_id) or ("unrecognised OS — check the XDF library" if os_id else None)
    if os_id is None:
        warnings.append("No OS ID found at 0x504 — the image may be encrypted/corrupt or not a GM P01/P59 flash.")
    elif os_id in KNOWN_P01_OS:
        errors.append(f"OS {os_id} is a P01 (512 KB) operating system — not compatible with a P59.")
    elif os_id not in KNOWN_OS:
        info.append(f"OS {os_id} is not in the built-in list; make sure your XDF matches this exact OS.")

    # --- hardware number
    hw_hits = _scan_u32(data, KNOWN_HW)
    rep["hardware"] = [{"hw": h["value"], "offset": f"0x{h['offset']:X}", "desc": KNOWN_HW[h["value"]]} for h in hw_hits[:4]]
    if not hw_hits:
        info.append("No known P59 hardware number found in the flash (it is normally stored outside the "
                    "flash image — PCM Hammer's 'Read Properties' shows it from the live PCM).")

    # --- VIN
    vins = find_vins(data)
    rep["vin_candidates"] = vins
    good = [v for v in vins if v["check_digit_ok"]]
    rep["vin"] = (good or vins or [{"vin": None}])[0]["vin"]
    if not vins:
        info.append("No VIN found in the image (blank VIN or stored outside the flash).")

    # --- segment IDs (informational)
    segs = []
    for base, name in SEGMENTS:
        v = _u32(data, base + 4)
        if _is_gm_partno(v):
            segs.append({"name": name, "base": f"0x{base:X}", "id": v})
    rep["segments"] = segs

    rep["errors"], rep["warnings"], rep["info"] = errors, warnings, info
    rep["ok"] = not errors
    rep["verdict"] = "SAFE TO USE AS P59 IMAGE" if rep["ok"] else "REJECTED — DO NOT FLASH"
    return rep
