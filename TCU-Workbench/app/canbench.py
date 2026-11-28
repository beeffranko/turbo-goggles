"""Live CAN bench: periodic simulated engine frames out, decoded TCU/GWS frames in."""
from __future__ import annotations

import json
import threading
import time
from collections import deque

from . import canpack
from .config import PROFILES

try:
    import can  # python-can
except ImportError:  # pragma: no cover
    can = None


def load_profile(pid: str) -> dict:
    p = PROFILES / f"{pid}.json"
    if not p.exists() or "/" in pid or "\\" in pid:
        raise FileNotFoundError(pid)
    return json.loads(p.read_text("utf-8"))


def list_profiles() -> list[dict]:
    out = []
    for p in sorted(PROFILES.glob("*.json")):
        d = json.loads(p.read_text("utf-8"))
        out.append({"id": d["id"], "name": d["name"], "bitrate": d["bitrate"]})
    return out


DEFAULT_VALUES = {
    "rpm": 800.0, "torque_nm": 30.0, "torque_max_nm": 400.0, "torque_min_nm": -40.0,
    "pedal_pct": 0.0, "coolant_c": 85.0, "oil_c": 90.0, "brake": 1, "kickdown": 0,
    "baro_hpa": 1013.0, "map_kpa": 35.0,
}


def derived(values: dict) -> dict:
    v = dict(values)
    v["pedal_pressed"] = 1 if v.get("pedal_pct", 0) > 1 else 0
    v["engine_running"] = 2 if v.get("rpm", 0) > 400 else 0
    return v


class Bench:
    def __init__(self):
        self.bus = None
        self.profile: dict | None = None
        self.values = dict(DEFAULT_VALUES)
        self.enabled: dict[int, bool] = {}
        self.tx_running = False
        self.demo = False
        self.frames: dict[int, dict] = {}  # last frame per arbitration id
        self.log: deque = deque(maxlen=300)
        self.decoded: dict[int, dict] = {}
        self.stats = {"tx": 0, "rx": 0, "errors": 0}
        self.error = ""
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()
        self.info: dict = {}

    # ------------------------------------------------------------- lifecycle
    def connect(self, interface: str, channel: str, bitrate: int, profile_id: str, demo: bool = False) -> dict:
        if can is None:
            raise RuntimeError("python-can is not installed")
        self.disconnect()
        self.profile = load_profile(profile_id)
        bitrate = int(bitrate or self.profile["bitrate"])
        kwargs: dict = {"interface": interface, "channel": channel or None, "bitrate": bitrate}
        if interface == "virtual":
            kwargs = {"interface": "virtual", "channel": channel or "tcu-bench", "receive_own_messages": True}
        elif interface == "slcan":
            kwargs["tty_baudrate"] = 115200
        elif interface == "socketcan":
            kwargs.pop("bitrate")  # configure with `ip link set canX type can bitrate N`
        elif interface == "gs_usb" and not channel:
            kwargs["channel"] = 0
        kwargs = {k: v for k, v in kwargs.items() if v is not None}
        self.bus = can.Bus(**kwargs)
        self.info = {"interface": interface, "channel": channel, "bitrate": bitrate, "profile": profile_id}
        self.enabled = {m["id"]: True for m in self.profile["tx"]}
        self.demo = demo and interface == "virtual"
        self.frames.clear(); self.decoded.clear(); self.log.clear()
        self.stats = {"tx": 0, "rx": 0, "errors": 0}
        self.error = ""
        self._stop.clear()
        self._threads = [threading.Thread(target=self._rx_loop, daemon=True),
                         threading.Thread(target=self._tx_loop, daemon=True)]
        if self.demo:
            self._threads.append(threading.Thread(target=self._demo_loop, daemon=True))
        for t in self._threads:
            t.start()
        return self.state()

    def disconnect(self) -> None:
        self._stop.set()
        for t in self._threads:
            t.join(timeout=1)
        self._threads = []
        if self.bus is not None:
            try:
                self.bus.shutdown()
            except Exception:  # noqa: BLE001
                pass
        self.bus = None
        self.tx_running = False

    # ------------------------------------------------------------------ loops
    def _tx_loop(self):
        counters: dict[int, int] = {}
        next_due: dict[int, float] = {}
        while not self._stop.is_set():
            now = time.monotonic()
            if self.tx_running and self.profile:
                vals = derived(self.values)
                for m in self.profile["tx"]:
                    if not self.enabled.get(m["id"], True):
                        continue
                    due = next_due.get(m["id"], 0)
                    if now >= due:
                        next_due[m["id"]] = now + m["period_ms"] / 1000
                        c = counters.get(m["id"], 0)
                        counters[m["id"]] = c + 1
                        self._send(m["id"], canpack.build_frame(m, vals, c))
            time.sleep(0.002)

    def _send(self, arb_id: int, data: bytes, demo=False):
        try:
            self.bus.send(can.Message(arbitration_id=arb_id, data=data, is_extended_id=arb_id > 0x7FF))
            if not demo:
                self.stats["tx"] += 1
        except Exception as e:  # noqa: BLE001
            self.stats["errors"] += 1
            self.error = str(e)

    def _rx_loop(self):
        rx_defs = {m["id"]: m for m in (self.profile or {}).get("rx", [])}
        tx_ids = {m["id"] for m in (self.profile or {}).get("tx", [])}
        while not self._stop.is_set():
            try:
                msg = self.bus.recv(timeout=0.1)
            except Exception as e:  # noqa: BLE001
                self.error = str(e)
                self.stats["errors"] += 1
                time.sleep(0.2)
                continue
            if msg is None:
                continue
            aid, data = msg.arbitration_id, bytes(msg.data)
            own = aid in tx_ids
            with self._lock:
                f = self.frames.setdefault(aid, {"id": aid, "count": 0, "first": time.time()})
                f.update(count=f["count"] + 1, data=data.hex(" "), dlc=len(data), ts=time.time(),
                         dir="tx" if own else "rx")
                if not own:
                    self.stats["rx"] += 1
                    self.log.append({"t": round(time.time(), 3), "id": aid, "data": data.hex(" ")})
                if aid in rx_defs:
                    self.decoded[aid] = {
                        "name": rx_defs[aid]["name"], "ts": time.time(),
                        "values": {s["name"]: canpack.unpack_signal(data, s) for s in rx_defs[aid]["signals"]},
                    }

    def _demo_loop(self):
        """Virtual-bus only: emulate a TCU + shifter so the UI can be exercised without hardware."""
        gears = [0, 1, 2, 3, 4, 5, 6, 7, 8]
        i = 0
        while not self._stop.is_set():
            for m in self.profile.get("rx", []):
                data = bytearray(8)
                for s in m["signals"]:
                    n = s["name"].lower()
                    if "gear" in n and "ratio" not in n:
                        val = gears[(i // 20) % len(gears)]
                    elif "counter" in n:
                        val = i % 15
                    elif "outputshaftspeed" in n:
                        val = self.values["rpm"] / 3.2
                    elif "ratio" in n:
                        val = 3.2
                    elif "shifter" in n or "prndl" in n or "lever" in n:
                        val = 2 + (i // 40) % 3
                    else:
                        val = 0
                    canpack.pack_signal(data, s, val)
                self._send(m["id"], bytes(data), demo=True)
            i += 1
            time.sleep(0.05)

    # ------------------------------------------------------------------- api
    def set_values(self, patch: dict) -> None:
        for k, v in patch.items():
            if k in self.values:
                self.values[k] = float(v)

    def state(self) -> dict:
        with self._lock:
            return {
                "connected": self.bus is not None, "info": self.info, "tx_running": self.tx_running,
                "demo": self.demo, "values": self.values, "stats": self.stats, "error": self.error,
                "enabled": {str(k): v for k, v in self.enabled.items()},
                "frames": sorted(({**f, "id_hex": f"0x{f['id']:03X}"} for f in self.frames.values()),
                                 key=lambda f: f["id"]),
                "decoded": {f"0x{k:03X}": v for k, v in self.decoded.items()},
                "log": list(self.log)[-60:],
            }


BENCH = Bench()
