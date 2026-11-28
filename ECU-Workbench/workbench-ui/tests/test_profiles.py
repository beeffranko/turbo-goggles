"""Profile calculators: a stock profile must not change its own base bin; edits land where expected.

Run from ECU-Workbench/:  python workbench-ui/tests/test_profiles.py   (needs setup to have run)
"""
import copy
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "workbench-ui"))
import profiles as P  # noqa: E402

XF = ROOT / "MS43/flasher/MS43X-Custom-Firmware/MS43X001/definitions/Siemens_MS43_MS43X001_512K.xdf"
FW = ROOT / "MS43/flasher/MS43X-Custom-Firmware/MS43X001/firmware"
STOCK = {"ecu": "ms43x", "engine": {"displacement_cc": 2978.5, "cylinders": 6},
         "injectors": {"flow_cc_min": 272, "rated_bar": 3.5},
         "fuel": {"pressure_bar": 3.5, "flex": False, "density_kg_dm3": 0.72, "stoich_afr": 14.7},
         "load": {"source": "maf"}, "boost": {"mode": "off"}, "limits": {"limiter": "fuel", "launch": "off"}}
ENGINES = {"M54B30": (2978.5, 272), "M54B25": (2494.1, 225), "M54B22": (2170.9, 210)}

if __name__ == "__main__":
    if not XF.exists():
        sys.exit("SKIP: run setup first")
    n = 0
    for b in sorted(FW.glob("*.bin")):
        eng = next(k for k in ENGINES if k in b.name)
        p = copy.deepcopy(STOCK)
        p["engine"]["displacement_cc"], p["injectors"]["flow_cc_min"] = ENGINES[eng]
        plan = P.build_plan(p, XF, b)
        changed = [e["item"] for e in plan["edits"] if e.get("changes")]
        assert not changed, f"stock profile changed {changed} in {b.name}"
        n += 1
    print(f"OK  stock profile = 0 byte changes on all {n} MS43X001 base bins")
    p = copy.deepcopy(STOCK)
    p["injectors"] = {"flow_cc_min": 440, "rated_bar": 3.0}
    p["limits"] = {"limiter": "ignition", "launch": "clutch", "launch_rpm": 4200}
    plan = {e["item"]: e for e in P.build_plan(p, XF, FW / "Siemens_MS43_MS43X001_E46_M54B30_US.bin")["edits"]}
    assert abs(plan["c_inj_flow"]["new"] - 440 * math.sqrt(3.5 / 3.0)) < 0.06
    assert plan["c_conf_n_max"]["new"] == 1 and plan["c_conf_lc"]["new"] == 1
    assert abs(plan["c_lc_n_max"]["stored"] - 4200) <= 32
    print("OK  injector/limiter/launch edits")
    # limits are never stored above what was asked (rounded down to the map step)
    import xdf as X
    q = copy.deepcopy(STOCK)
    q["boost"] = {"mode": "closed_loop", "overboost_kpa": 205, "targets_kpa": "160,170,180,190,190,190"}
    q["limits"] = {"limiter": "fuel", "launch": "clutch", "launch_rpm": 4200, "rev_soft_rpm": 6800, "rev_hard_rpm": 6900}
    q["injectors"]["deadtime"] = "6:2.0, 8:1.3, 10:0.95, 12:0.75, 14:0.62, 16:0.53"
    bf = FW / "Siemens_MS43_MS43X001_E46_M54B30_US.bin"
    x = X.load(XF)
    data = bytearray(bf.read_bytes())
    plan = P.build_plan(q, XF, bf)["edits"]
    for e in plan:
        if e.get("found") and e.get("cells"):
            X.encode_cells(x["items"][e["i"]], data, x, e["cells"])
    for e in plan:
        if any(c.get("round") == "down" for c in e.get("cells", [])):
            vals = X.decode(x["items"][e["i"]], bytes(data), x)["values"]
            assert all(v <= e["cells"][0]["value"] + 1e-9 for r in vals for v in r), e["item"]
    boost = next(e for e in plan if e["item"] == "ip_bc_map_req_ron98__gear__n")
    rows = X.decode(x["items"][boost["i"]], bytes(data), x)["values"]
    assert [round(max(r)) for r in rows] == [160, 170, 180, 190, 190, 190]
    print("OK  dead time, rev limits (never above request), boost by gear")
    k = P.recipe_me7({"engine": {"displacement_cc": 1796, "cylinders": 4}, "injectors": {"flow_cc_min": 440, "rated_bar": 3.0},
                      "fuel": {"pressure_bar": 3.0}})[0]["value"]
    assert abs(k - 0.07229) < 1e-4, k
    print("OK  ME7 KRKTE matches the calculator tab (0.07229 for 1796 cc / 440 cc)")
