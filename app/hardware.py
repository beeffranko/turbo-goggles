"""USB/serial/CAN/ENET interface detection.

Classification is heuristic (USB VID:PID + descriptor strings). Anything the
table does not recognise is still listed as a generic serial/USB device.
"""
from __future__ import annotations

import platform
import threading
import time
from pathlib import Path

try:
    from serial.tools import list_ports
except ImportError:  # pragma: no cover
    list_ports = None

# (vid, pid) -> (category, label, python-can interface hint)
USB_TABLE = {
    (0x1D50, 0x606F): ("can", "candleLight / gs_usb (CANable, CANtact, Canable-FD)", "gs_usb"),
    (0x16D0, 0x117E): ("can", "CANable (SLCAN firmware)", "slcan"),
    (0xAD50, 0x60C4): ("can", "CANable / CANtact (SLCAN firmware)", "slcan"),
    (0x0C72, 0x000C): ("can", "PEAK PCAN-USB", "pcan"),
    (0x0C72, 0x0011): ("can", "PEAK PCAN-USB Pro", "pcan"),
    (0x0C72, 0x0012): ("can", "PEAK PCAN-USB FD", "pcan"),
    (0x0C72, 0x0014): ("can", "PEAK PCAN-USB X6", "pcan"),
    (0x0BFD, 0x0124): ("can", "Kvaser Leaf", "kvaser"),
    (0x1CBE, 0x021A): ("can", "Kvaser / TI-based CAN", "kvaser"),
    (0x0483, 0x5740): ("can?", "STM32 virtual COM (often an SLCAN clone)", "slcan"),
    (0x0403, 0x6001): ("kdcan", "FTDI FT232R (typical BMW K+DCAN cable)", None),
    (0x0403, 0x6015): ("kdcan", "FTDI FT-X (K+DCAN cable or OBDLink)", None),
    (0x0403, 0x6010): ("esp32", "FTDI FT2232 (ESP-WROVER-KIT / JTAG)", None),
    (0x0403, 0x6014): ("kdcan", "FTDI FT232H", None),
    (0x303A, 0x1001): ("esp32", "Espressif USB-Serial/JTAG (ESP32-S3/C3/C6 native USB)", None),
    (0x303A, 0x0002): ("esp32", "Espressif ESP32-S2/S3 TinyUSB CDC", None),
    (0x303A, 0x4001): ("esp32", "Espressif ESP32-S3 (CDC)", None),
    (0x10C4, 0xEA60): ("esp32?", "Silabs CP210x USB-UART (common ESP32 dev board)", None),
    (0x1A86, 0x7523): ("esp32?", "WCH CH340 USB-UART (common ESP32 dev board)", None),
    (0x1A86, 0x55D4): ("esp32?", "WCH CH9102 USB-UART (LilyGo / ESP32 dev board)", None),
    (0x1A86, 0x55D3): ("esp32?", "WCH CH343 USB-UART", None),
}

KEYWORDS = [  # applied to description/manufacturer/product, first hit wins
    ("obdlink", ("can", "OBDLink (STN chip, ELM327/STN protocol)", "slcan?")),
    ("k+dcan", ("kdcan", "BMW K+DCAN cable", None)),
    ("dcan", ("kdcan", "BMW K+DCAN cable", None)),
    ("canable", ("can", "CANable", "slcan")),
    ("slcan", ("can", "SLCAN adapter", "slcan")),
    ("pcan", ("can", "PEAK PCAN", "pcan")),
    ("candlelight", ("can", "candleLight / gs_usb", "gs_usb")),
    ("esp32", ("esp32", "ESP32 board", None)),
]

CATEGORY_NAMES = {
    "can": "USB-CAN adapter", "can?": "Possible USB-CAN adapter",
    "kdcan": "FTDI / K+DCAN cable", "esp32": "ESP32 board", "esp32?": "USB-UART (possible ESP32)",
    "enet": "ENET (Ethernet) link", "socketcan": "SocketCAN interface", "serial": "Serial device",
    "usb": "USB device",
}


def _classify(vid, pid, *texts):
    blob = " ".join(t for t in texts if t).lower()
    for kw, hit in KEYWORDS:
        if kw in blob:
            return hit
    if vid is not None and (vid, pid) in USB_TABLE:
        return USB_TABLE[(vid, pid)]
    return None


def _serial_ports() -> list[dict]:
    out = []
    if not list_ports:
        return out
    for p in list_ports.comports():
        hit = _classify(p.vid, p.pid, p.description, p.manufacturer, p.product)
        cat, label, iface = hit if hit else ("serial", p.description or "Serial port", None)
        out.append({
            "kind": cat, "category": CATEGORY_NAMES.get(cat, cat), "label": label,
            "port": p.device, "vid": f"{p.vid:04x}" if p.vid is not None else None,
            "pid": f"{p.pid:04x}" if p.pid is not None else None,
            "serial": p.serial_number, "description": p.description,
            "can_interface": iface,
        })
    return out


def _usb_nonserial(seen: set) -> list[dict]:
    """gs_usb / PCAN devices do not expose a COM port; find them on the USB bus."""
    out = []
    ids: list[tuple[int, int, str]] = []
    sysfs = Path("/sys/bus/usb/devices")
    if sysfs.exists():
        for d in sysfs.iterdir():
            try:
                vid = int((d / "idVendor").read_text().strip(), 16)
                pid = int((d / "idProduct").read_text().strip(), 16)
                prod = (d / "product").read_text().strip() if (d / "product").exists() else ""
                ids.append((vid, pid, prod))
            except (OSError, ValueError):
                continue
    else:
        try:
            import usb.core  # type: ignore
            for dev in usb.core.find(find_all=True):
                ids.append((dev.idVendor, dev.idProduct, ""))
        except Exception:  # noqa: BLE001  (no libusb backend on this OS)
            pass
    for vid, pid, prod in ids:
        hit = _classify(vid, pid, prod)
        if not hit or (vid, pid) in seen:
            continue
        cat, label, iface = hit
        if cat not in ("can", "can?"):
            continue
        out.append({"kind": cat, "category": CATEGORY_NAMES[cat], "label": label, "port": None,
                    "vid": f"{vid:04x}", "pid": f"{pid:04x}", "description": prod,
                    "can_interface": iface})
    return out


def _socketcan() -> list[dict]:
    out = []
    net = Path("/sys/class/net")
    if not net.exists():
        return out
    for d in net.iterdir():
        try:
            if (d / "type").read_text().strip() == "280":  # ARPHRD_CAN
                state = (d / "operstate").read_text().strip()
                out.append({"kind": "socketcan", "category": CATEGORY_NAMES["socketcan"],
                            "label": f"{d.name} ({state})", "port": d.name, "can_interface": "socketcan"})
        except OSError:
            continue
    return out


def _enet() -> list[dict]:
    """BMW ENET cables use link-local auto-IP (169.254.x.x) against the ZGW."""
    out = []
    try:
        import psutil
        stats = psutil.net_if_stats()
        for name, addrs in psutil.net_if_addrs().items():
            for a in addrs:
                if getattr(a, "family", None) and str(a.family).endswith("AF_INET") and a.address.startswith("169.254."):
                    up = stats.get(name).isup if name in stats else None
                    out.append({"kind": "enet", "category": CATEGORY_NAMES["enet"],
                                "label": f"{name} link-local {a.address} (possible ENET cable)",
                                "port": name, "up": up, "can_interface": None})
    except Exception:  # noqa: BLE001
        pass
    return out


def scan() -> dict:
    serial = _serial_ports()
    seen = {(int(d["vid"], 16), int(d["pid"], 16)) for d in serial if d.get("vid")}
    devices = serial + _usb_nonserial(seen) + _socketcan() + _enet()
    return {"time": time.time(), "os": platform.system(), "devices": devices,
            "summary": {k: sum(1 for d in devices if d["kind"].rstrip("?") == k)
                        for k in ("can", "kdcan", "esp32", "enet", "socketcan")}}


class Scanner:
    """Background scanner so HTTP requests never block on slow USB enumeration."""

    def __init__(self, interval: float = 3.0):
        self.interval = interval
        self.last: dict = {"devices": [], "summary": {}, "time": 0}
        self._started = False

    def start(self):
        if self._started:
            return
        self._started = True

        def loop():
            while True:
                try:
                    self.last = scan()
                except Exception as e:  # noqa: BLE001
                    self.last = {"devices": [], "summary": {}, "error": str(e), "time": time.time()}
                time.sleep(self.interval)

        threading.Thread(target=loop, daemon=True).start()


SCANNER = Scanner()
