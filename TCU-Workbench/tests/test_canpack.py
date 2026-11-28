"""Cross-check app.canpack against cantools using the real opendbc layouts in our profiles."""
import json
import random
from pathlib import Path

import cantools
import pytest

from app import canpack

PROFILES = Path(__file__).resolve().parent.parent / "app" / "data" / "profiles"


def _db_for(msg):
    sigs = []
    for s in msg["signals"]:
        sigs.append(cantools.database.can.Signal(
            name=s["name"], start=s["start"], length=s["length"],
            byte_order="little_endian" if s.get("intel", True) else "big_endian",
            is_signed=s.get("signed", False),
            conversion=cantools.database.conversion.LinearConversion(s.get("factor", 1), s.get("offset", 0), False)))
    return cantools.database.can.Message(frame_id=msg["id"], name=msg["name"], length=msg.get("dlc", 8),
                                         signals=sigs, strict=False)


@pytest.mark.parametrize("pfile", sorted(PROFILES.glob("*.json")))
def test_profile_layouts_match_cantools(pfile):
    prof = json.loads(pfile.read_text())
    rnd = random.Random(1)
    for msg in prof["tx"] + prof["rx"]:
        m = _db_for(msg)
        for _ in range(200):
            raw = bytes(rnd.randrange(256) for _ in range(msg.get("dlc", 8)))
            ref = m.decode(raw, decode_choices=False, scaling=True)
            for s in msg["signals"]:
                assert canpack.unpack_signal(raw, s) == pytest.approx(ref[s["name"]], abs=1e-6), (msg["name"], s["name"])
            # pack every signal from the decoded values and compare whole payload with cantools.encode
            data = bytearray(msg.get("dlc", 8))
            for s in msg["signals"]:
                canpack.pack_signal(data, s, ref[s["name"]])
            assert bytes(data) == m.encode(ref, scaling=True, strict=False, padding=False)


def test_crc8_j1850_reference():
    # SAE J1850 CRC-8 check value for "123456789" is 0x4B
    assert canpack.crc8(b"123456789", 0x1D, 0xFF, 0xFF) == 0x4B
