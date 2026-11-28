"""Compile the generated bridge config + can_pack.h on the host and compare frames with app.canpack."""
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from app import canpack, codegen
from app.canbench import derived

HERE = Path(__file__).resolve().parent


def _cfgs():
    yield {"profile": "bmw_ptcan"}
    yield {"profile": "gm_gmlan"}
    # exercise checksums + custom frame with Motorola/inverted nibbles
    yield {"profile": "bmw_ptcan", "frames": {
        "170": {"checksum": {"type": "crc8", "byte": 0, "add_id": True, "init": 0, "xorout": 0x55}},
        "168": {"checksum": {"type": "sum8", "byte": 0, "add_id": True}},
        "169": {"checksum": {"type": "xor8", "byte": 0}}},
        "custom_frames": [{"id": 0x3FD, "name": "Custom", "dlc": 5, "period_ms": 100, "init": "ff00",
                           "checksum": {"type": "none"},
                           "signals": [
                               {"name": "Ctr", "start": 8, "length": 4, "intel": True, "src": "counter", "max": 14},
                               {"name": "Sel", "start": 23, "length": 4, "intel": False, "src": "paddle_up"},
                               {"name": "SelInv", "start": 19, "length": 4, "intel": False, "src": "invert_of", "ref": "Sel"},
                               {"name": "Mx", "start": 31, "length": 10, "intel": False, "signed": True,
                                "factor": 0.1, "offset": -5, "src": "map_kpa"}]}]}


@pytest.mark.skipif(not shutil.which("g++"), reason="g++ not available")
@pytest.mark.parametrize("cfg", list(_cfgs()))
def test_generated_frames_match_python(tmp_path, cfg):
    files = codegen.generate(cfg)
    for rel in ("include/config.h", "include/frame_types.h", "include/can_pack.h"):
        (tmp_path / Path(rel).name).write_text(files[rel])
    exe = tmp_path / "h"
    subprocess.run(["g++", "-std=c++17", "-Wall", "-Werror", "-I", str(tmp_path), str(HERE / "host_frames.cpp"),
                    "-o", str(exe)], check=True)
    frames = codegen.resolved_frames(codegen.normalize(cfg))
    rnd = random.Random(7)
    for _ in range(60):
        vals = {"rpm": rnd.uniform(0, 7000), "pedal_pct": rnd.uniform(0, 100), "torque_nm": rnd.uniform(-60, 60),
                "torque_max_nm": rnd.uniform(0, 600), "torque_min_nm": rnd.uniform(-100, 0),
                "coolant_c": rnd.uniform(-30, 120), "oil_c": rnd.uniform(-30, 140), "map_kpa": rnd.uniform(0, 30),
                "baro_hpa": rnd.uniform(900, 1050), "brake": rnd.randint(0, 1), "paddle_up": rnd.randint(0, 1),
                "paddle_down": rnd.randint(0, 1), "kickdown": rnd.randint(0, 1)}
        # quantise to float32 the same way the C++ side receives them
        vals = {k: float(f"{v:.3f}") for k, v in vals.items()}
        v = derived(vals)
        counter = rnd.randint(0, 100)
        args = [str(v.get(n, 0)) for n in codegen.VARS] + [str(counter)]
        out = subprocess.run([str(exe), *args], capture_output=True, text=True, check=True).stdout.split("\n")
        for m, line in zip(frames, out):
            want = f"{m['id']:X} " + canpack.build_frame(m, v, counter).hex(" ")
            assert line.strip() == want, (m["name"], vals)
        assert out[len(frames)].startswith("interp3000")
