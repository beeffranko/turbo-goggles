"""MS43 checksum verify/repair against every stock MS430069 and MS43X001 bin.

Run from ECU-Workbench/:  python workbench-ui/tests/test_ms43_checksum.py   (needs setup)
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "workbench-ui"))
import ms43_checksum as C  # noqa: E402

# Shipped in the ms4x-net/ms43 repo with a stale calibration CRC (its CRC record is identical
# to E46_M54B25_EU4_LHD's although the calibration data differs). MS4X Flasher fixes it on write.
KNOWN_STALE = {"Siemens_MS43_MS430069_E39_M54B25_EU4_LHD.bin": {"calibration CRC16"}}

bins = sorted((ROOT / "MS43/xdf-bins/ms43/firmware").glob("*.bin")) + \
    sorted((ROOT / "MS43/flasher/MS43X-Custom-Firmware/MS43X001/firmware").glob("*.bin"))
if not bins:
    sys.exit("SKIP: run setup first")

for b in bins:
    img = b.read_bytes()
    bad = {r["name"] for r in C.verify(img) if not r["ok"]}
    assert bad == KNOWN_STALE.get(b.name, set()), f"{b.name}: {bad}"
    fixed, res = C.fix(img)
    diff = [i for i in range(len(img)) if img[i] != fixed[i]]
    if not bad:
        assert not diff, f"fix changed a valid image {b.name}"
    else:
        assert diff == [0x73FE0, 0x73FE1], diff
print(f"OK  {len(bins)} bins: all five checksums verify (1 known-stale repo file repaired in exactly 2 bytes)")

img = bytearray((ROOT / "MS43/xdf-bins/ms43/firmware/Siemens_MS43_MS430069_E46_M54B30_US.bin").read_bytes())
img[0x76D42] ^= 0x01  # an ignition map cell (calibration CRC area only)
assert {r["name"] for r in C.verify(img) if not r["ok"]} == {"calibration CRC16"}
img2 = bytearray(img)
img2[0x712C6] ^= 0x01  # a monitor value: calibration sum AND calibration CRC
assert {r["name"] for r in C.verify(img2) if not r["ok"]} == {"calibration monitor sum", "calibration CRC16"}
for im in (img, img2):
    fixed, res = C.fix(im)
    assert all(r["ok"] for r in res)
    changed = {i for i in range(len(im)) if im[i] != fixed[i]}
    assert changed <= {0x72FFC, 0x72FFD, 0x72FFE, 0x72FFF, 0x73FE0, 0x73FE1}, sorted(map(hex, changed))
print("OK  edits are detected and repaired, touching only checksum bytes")
