"""ESP32-S3 dual-CAN bridge PlatformIO project generator."""
from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path

from . import canpack
from .canbench import load_profile
from .config import DIRS

SRC = Path(__file__).resolve().parent / "codegen_src"

VARS = ["rpm", "pedal_pct", "torque_nm", "torque_max_nm", "torque_min_nm", "coolant_c", "oil_c",
        "map_kpa", "baro_hpa", "brake", "paddle_up", "paddle_down", "kickdown", "pedal_pressed",
        "engine_running"]
VAR_ENUM = ["V_RPM", "V_PEDAL", "V_TORQUE", "V_TORQUE_MAX", "V_TORQUE_MIN", "V_COOLANT", "V_OIL",
            "V_MAP", "V_BARO", "V_BRAKE", "V_PADDLE_UP", "V_PADDLE_DN", "V_KICKDOWN",
            "V_PEDAL_PRESSED", "V_ENGINE_RUNNING"]
INPUT_VARS = ["rpm", "pedal_pct", "map_kpa", "coolant_c", "oil_c", "baro_hpa", "brake", "paddle_up", "paddle_down"]
CS_TYPES = {"none": "CS_NONE", "sum8": "CS_SUM8", "xor8": "CS_XOR8", "crc8": "CS_CRC8"}
TWAI_TIMING = {125000: "TWAI_TIMING_CONFIG_125KBITS()", 250000: "TWAI_TIMING_CONFIG_250KBITS()",
               500000: "TWAI_TIMING_CONFIG_500KBITS()", 1000000: "TWAI_TIMING_CONFIG_1MBITS()"}
MCP_SPEED = {125000: "CAN_125KBPS", 250000: "CAN_250KBPS", 500000: "CAN_500KBPS", 1000000: "CAN_1000KBPS"}
MCP_CLOCK = {8: "MCP_8MHZ", 16: "MCP_16MHZ", 20: "MCP_20MHZ"}

DEFAULT_CONFIG = {
    "name": "bridge-8hp",
    "profile": "bmw_ptcan",
    "board": "esp32-s3-devkitc-1",
    "can_out": {"tx_pin": 7, "rx_pin": 6, "bitrate": 500000},
    "can_in": {"enabled": False, "sck": 12, "miso": 13, "mosi": 11, "cs": 10, "bitrate": 500000,
               "crystal_mhz": 8, "timeout_ms": 200},
    "inputs": {
        "rpm": {"source": "pulse", "pin": 15, "ppr": 2, "edge": "falling", "failsafe": 0},
        "pedal_pct": {"source": "analog", "pin": 1, "v_min": 0.5, "v_max": 4.5, "out_min": 0, "out_max": 100,
                      "divider": 1.5625, "failsafe": 0},
        "map_kpa": {"source": "analog", "pin": 2, "v_min": 0.5, "v_max": 4.5, "out_min": 20, "out_max": 250,
                    "divider": 1.5625, "failsafe": 100},
        "coolant_c": {"source": "const", "value": 85, "failsafe": 85},
        "oil_c": {"source": "const", "value": 90, "failsafe": 90},
        "baro_hpa": {"source": "const", "value": 1013, "failsafe": 1013},
        "brake": {"source": "digital", "pin": 16, "active_low": True, "failsafe": 1},
        "paddle_up": {"source": "digital", "pin": 17, "active_low": True, "failsafe": 0},
        "paddle_down": {"source": "digital", "pin": 18, "active_low": True, "failsafe": 0},
    },
    "torque": {
        "rpm": [800, 1500, 2500, 3500, 4500, 5500, 6500, 7000],
        "nm": [180, 300, 380, 400, 400, 380, 330, 290],
        "scale_pct": 100, "pedal_gamma": 1.0, "idle_nm": 20, "overrun_nm": -30, "min_nm": -60,
    },
    "kickdown_pct": 95, "engine_running_rpm": 400,
    "frames": {},  # {"<id>": {"enabled": bool, "period_ms": n, "checksum": {...}}}
}


def _f(x) -> str:
    v = float(x)
    s = repr(v)
    if "e" in s or "E" in s:
        return f"{v:.9g}f"
    return s + "f"


def _merge(base: dict, patch: dict) -> dict:
    out = json.loads(json.dumps(base))
    for k, v in (patch or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def normalize(cfg: dict) -> dict:
    c = _merge(DEFAULT_CONFIG, cfg)
    c["name"] = re.sub(r"[^A-Za-z0-9_-]", "-", c["name"] or "bridge")[:40] or "bridge"
    t = c["torque"]
    if len(t["rpm"]) != len(t["nm"]) or len(t["rpm"]) < 2:
        raise ValueError("torque curve needs matching rpm/nm arrays with ≥2 points")
    if any(b <= a for a, b in zip(t["rpm"], t["rpm"][1:])):
        raise ValueError("torque curve rpm breakpoints must be strictly increasing")
    if c["can_out"]["bitrate"] not in TWAI_TIMING:
        raise ValueError("unsupported CAN out bitrate")
    return c


def resolved_frames(c: dict) -> list[dict]:
    prof = load_profile(c["profile"])
    frames = []
    for m in prof["tx"]:
        o = c["frames"].get(str(m["id"]), {})
        if o.get("enabled", True) is False:
            continue
        m = json.loads(json.dumps(m))
        m["period_ms"] = int(o.get("period_ms", m["period_ms"]))
        if o.get("checksum"):
            m["checksum"] = {**m.get("checksum", {}), **o["checksum"]}
        frames.append(m)
    for m in c.get("custom_frames", []):
        frames.append(m)
    for m in frames:  # reject layouts that do not fit the frame (C++ would silently drop bits)
        if not 0 < m["dlc"] <= 8:
            raise ValueError(f"0x{m['id']:X}: dlc must be 1..8")
        for s in m["signals"]:
            if max(canpack._bit_positions(s["start"], s["length"], s.get("intel", True))) >= 8 * m["dlc"]:
                raise ValueError(f"0x{m['id']:X} {s['name']}: bits fall outside the {m['dlc']}-byte frame")
    return frames


def _sig_src(sig: dict, names: list[str]) -> tuple[str, str, int]:
    src = sig.get("src", "const")
    if src == "counter":
        return "SRC_COUNTER", "0", 0
    if src == "const":
        return "SRC_CONST", _f(sig.get("value", 0)), 0
    if src == "invert_of":
        return "SRC_INVERT", "0", names.index(sig["ref"])
    if src not in VARS:
        raise ValueError(f"signal {sig['name']}: unknown source '{src}'")
    return VAR_ENUM[VARS.index(src)], "0", 0


def config_h(c: dict) -> str:
    frames = resolved_frames(c)
    prof = load_profile(c["profile"])
    L = ["// GENERATED by TCU Workbench — edit in the web UI and re-export, or edit here by hand.",
         "#pragma once", '#include "frame_types.h"', "",
         f'#define BRIDGE_NAME "{c["name"]}"', f'#define BRIDGE_PROFILE "{prof["id"]}"', "",
         "// ---- CAN OUT (TWAI -> SN65HVD230/TJA1051 -> TCU bus)",
         f"#define CAN_OUT_TX_PIN {int(c['can_out']['tx_pin'])}",
         f"#define CAN_OUT_RX_PIN {int(c['can_out']['rx_pin'])}",
         f"#define CAN_OUT_BITRATE {int(c['can_out']['bitrate'])}",
         f"#define CAN_OUT_TIMING {TWAI_TIMING[int(c['can_out']['bitrate'])]}", ""]
    ci = c["can_in"]
    L += ["// ---- CAN IN (MCP2515 over SPI, from ECU)", f"#define CAN_IN_ENABLED {1 if ci['enabled'] else 0}",
          f"#define CAN_IN_SCK {int(ci['sck'])}", f"#define CAN_IN_MISO {int(ci['miso'])}",
          f"#define CAN_IN_MOSI {int(ci['mosi'])}", f"#define CAN_IN_CS {int(ci['cs'])}",
          f"#define CAN_IN_SPEED {MCP_SPEED.get(int(ci['bitrate']), 'CAN_500KBPS')}",
          f"#define CAN_IN_CLOCK {MCP_CLOCK.get(int(ci['crystal_mhz']), 'MCP_8MHZ')}",
          f"#define CAN_IN_TIMEOUT_MS {int(ci['timeout_ms'])}", ""]
    rpm_in = c["inputs"].get("rpm", {})
    L += ["// ---- Pulse tach input", "#define PULSE_DEBOUNCE_US 150", "#define PULSE_TIMEOUT_US 250000",
          f"#define PULSE_EDGE {'RISING' if rpm_in.get('edge') == 'rising' else 'FALLING'}", ""]
    t = c["torque"]
    L += ["// ---- Torque model (torque = idle + (curve(rpm)*scale - idle) * (pedal^gamma))",
          f"#define TQ_POINTS {len(t['rpm'])}",
          "static const float TQ_RPM[TQ_POINTS] = {" + ", ".join(_f(x) for x in t["rpm"]) + "};",
          "static const float TQ_NM[TQ_POINTS]  = {" + ", ".join(_f(x) for x in t["nm"]) + "};",
          f"#define TORQUE_SCALE_PCT {_f(t['scale_pct'])}", f"#define PEDAL_GAMMA {_f(t['pedal_gamma'])}",
          f"#define TORQUE_IDLE_NM {_f(t['idle_nm'])}", f"#define TORQUE_OVERRUN_NM {_f(t['overrun_nm'])}",
          f"#define TORQUE_MIN_NM {_f(t['min_nm'])}", f"#define KICKDOWN_PCT {_f(c['kickdown_pct'])}",
          f"#define ENGINE_RUNNING_RPM {_f(c['engine_running_rpm'])}",
          f"#define ENGINE_RUNNING_VALUE {_f(2 if prof['id'] == 'bmw_ptcan' else 1)}", ""]
    # inputs
    src_map = {"const": "IN_CONST", "analog": "IN_ANALOG", "digital": "IN_DIGITAL", "pulse": "IN_PULSE", "can": "IN_CAN"}
    rows = []
    for name in INPUT_VARS:
        i = c["inputs"].get(name)
        if not i:
            continue
        s = i.get("source", "const")
        if s not in src_map:
            raise ValueError(f"input {name}: unknown source {s}")
        cn = i.get("can", {})
        rows.append("  {%s, %s, %d, %s, %s, %s, %s, %s, %s, %d, %s, 0x%X, %d, %d, %d, %d, %s, %s, %s}," % (
            VAR_ENUM[VARS.index(name)], src_map[s], int(i.get("pin", -1)),
            _f(i.get("v_min", 0)), _f(i.get("v_max", 5)), _f(i.get("out_min", 0)), _f(i.get("out_max", 100)),
            _f(i.get("divider", 1)), _f(i.get("ppr", 1)), 1 if i.get("active_low", True) else 0,
            _f(i.get("value", 0)), int(cn.get("id", 0)), int(cn.get("start", 0)), int(cn.get("length", 8)),
            1 if cn.get("intel", True) else 0, 1 if cn.get("signed", False) else 0,
            _f(cn.get("factor", 1)), _f(cn.get("offset", 0)), _f(i.get("failsafe", 0))))
    L += ["// ---- Inputs: var, source, pin, v_min, v_max, out_min, out_max, divider, ppr, active_low, value,",
          "//      can_id, start, len, intel, signed, factor, offset, failsafe",
          f"#define INPUT_COUNT {len(rows)}", "static const InputDef INPUTS[INPUT_COUNT] = {", *rows, "};", ""]
    # frames
    L.append("// ---- Output frames (from profile '%s')" % prof["id"])
    for fi, m in enumerate(frames):
        names = [s["name"] for s in m["signals"]]
        L.append(f"// 0x{m['id']:03X} {m['name']}  every {m['period_ms']} ms")
        L.append(f"static const SigDef F{fi}_SIGS[] = {{")
        for s in m["signals"]:
            src, val, ref = _sig_src(s, names)
            L.append("  {%d, %d, %d, %d, %s, %s, %s, %s, %d, %d},  // %s" % (
                s["start"], s["length"], 1 if s.get("intel", True) else 0, 1 if s.get("signed") else 0,
                _f(s.get("factor", 1)), _f(s.get("offset", 0)), src, val, ref,
                int(s.get("max", (1 << s["length"]) - 1)), s["name"]))
        L.append("};")
    L.append(f"#define FRAME_COUNT {len(frames)}")
    L.append("static const FrameDef FRAMES[FRAME_COUNT] = {")
    for fi, m in enumerate(frames):
        cs = m.get("checksum") or {"type": "none"}
        init = bytes.fromhex(m.get("init", "")) if m.get("init") else b""
        init = (init + bytes(8))[:8]
        L.append("  {0x%X, %d, %d, %d, F%d_SIGS, %s, %d, %d, 0x%02X, 0x%02X, 0x%02X, {%s}}," % (
            m["id"], m["dlc"], m["period_ms"], len(m["signals"]), fi, CS_TYPES[cs.get("type", "none")],
            int(cs.get("byte", 0)), 1 if cs.get("add_id") else 0,
            int(cs.get("init", 0xFF if cs.get("type") == "crc8" else 0)) & 0xFF,
            int(cs.get("xorout", 0xFF if cs.get("type") == "crc8" else 0)) & 0xFF,
            int(cs.get("poly", 0x1D)) & 0xFF, ", ".join(f"0x{b:02X}" for b in init)))
    L.append("};")
    return "\n".join(L) + "\n"


def platformio_ini(c: dict) -> str:
    deps = "lib_deps =\n    autowp/autowp-mcp2515@^1.2.1\n" if c["can_in"]["enabled"] else ""
    return (
        "; GENERATED by TCU Workbench\n[platformio]\ndefault_envs = bridge\n\n[env:bridge]\n"
        "platform = espressif32@6.12.0\n"
        f"board = {c['board']}\nframework = arduino\nmonitor_speed = 115200\n"
        "build_flags =\n    -DARDUINO_USB_CDC_ON_BOOT=1\n    -Wall\n" + deps)


def readme(c: dict) -> str:
    prof = load_profile(c["profile"])
    cav = "\n".join(f"- {x}" for x in prof.get("caveats", []))
    return f"""# {c['name']} — ESP32-S3 CAN bridge ({prof['name']})

Generated by TCU Workbench. Build & flash:

```
pio run -t upload           # add --upload-port COMx / /dev/ttyACM0 if needed
pio device monitor
```

* CAN OUT (TWAI): TX GPIO{c['can_out']['tx_pin']}, RX GPIO{c['can_out']['rx_pin']} @ {c['can_out']['bitrate']} bps
* CAN IN (MCP2515): {'enabled' if c['can_in']['enabled'] else 'disabled'}
* Settings: `include/config.h` (regenerate from the UI or edit by hand). `bridge.json` holds the UI config.

## Profile caveats
{cav}

## Safety
Bench-test with the transmission's output shaft free and the vehicle on stands. Wrong
torque/RPM data changes line pressure and shift behaviour.
"""


def generate(cfg: dict) -> dict[str, str]:
    c = normalize(cfg)
    return {
        "platformio.ini": platformio_ini(c),
        "include/config.h": config_h(c),
        "include/frame_types.h": (SRC / "frame_types.h").read_text("utf-8"),
        "include/can_pack.h": (SRC / "can_pack.h").read_text("utf-8"),
        "src/main.cpp": (SRC / "main.cpp").read_text("utf-8"),
        "README.md": readme(c),
        "bridge.json": json.dumps(c, indent=2),
    }


def export(cfg: dict) -> tuple[Path, bytes]:
    files = generate(cfg)
    name = json.loads(files["bridge.json"])["name"]
    out = DIRS["bridge"] / name
    for rel, txt in files.items():
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(txt, "utf-8")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for rel, txt in files.items():
            z.writestr(f"{name}/{rel}", txt)
    return out, buf.getvalue()
