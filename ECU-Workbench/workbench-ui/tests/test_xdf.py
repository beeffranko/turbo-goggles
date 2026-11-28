"""Regression test for the built-in XDF engine.

Run from ECU-Workbench/:  python workbench-ui/tests/test_xdf.py
Needs the MS43 repos (run setup first). For every XDF/bin pair it checks that
every item decodes and that writing each value back leaves the bin byte-identical.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "workbench-ui"))
import xdf  # noqa: E402

PAIRS = [
    ("MS43/xdf-bins/ms43/definitions/Siemens_MS43_MS430069_ENG_512K_v1.16.xdf",
     "MS43/xdf-bins/ms43/firmware/Siemens_MS43_MS430069_E46_M54B30_US.bin"),
    ("MS43/flasher/MS43X-Custom-Firmware/MS43X001/definitions/Siemens_MS43_MS43X001_512K.xdf",
     "MS43/flasher/MS43X-Custom-Firmware/MS43X001/firmware/Siemens_MS43_MS43X001_E46_M54B30_US.bin"),
]


def check(xf, bf):
    X = xdf.load(ROOT / xf)
    src = (ROOT / bf).read_bytes()
    data = bytearray(src)
    cells = items = unparsable = 0
    for it in X["items"]:
        d = xdf.decode(it, src, X)
        items += 1
        if d["eq_error"]:
            unparsable += 1
            continue
        cl = [{"r": r, "c": c, "value": d["values"][r][c]}
              for r in range(it["rows"]) for c in range(it["cols"]) if d["values"][r][c] is not None]
        cells += len(cl)
        assert not xdf.encode_cells(it, data, X, cl), f"round-trip changed {it['title']}"
    assert bytes(data) == src, "bin changed during identity round-trip"
    # a real edit changes exactly the targeted bytes and reads back at the nearest step
    it = next(i for i in X["items"] if i["title"] == "ip_iga_ch__n__maf")
    ch = xdf.encode_cells(it, data, X, [{"r": 2, "c": 3, "value": -10.0}])
    assert len(ch) == 1 and sum(a != b for a, b in zip(src, data)) == 1
    assert abs(xdf.decode(it, bytes(data), X)["values"][2][3] - -10.0) <= 0.375
    print(f"OK  {X['title']}: {items} items, {cells} cells round-tripped, {unparsable} unparsable equations")


if __name__ == "__main__":
    missing = [p for pair in PAIRS for p in pair if not (ROOT / p).exists()]
    if missing:
        sys.exit(f"SKIP: run setup first (missing {missing[0]})")
    for pair in PAIRS:
        check(*pair)
    assert xdf.inverse("1000/X", 50, -32768, 32767) == 20
    assert xdf.inverse("0.5*X-40", 10, 0, 255) == 100
    print("OK  equation inverse")
