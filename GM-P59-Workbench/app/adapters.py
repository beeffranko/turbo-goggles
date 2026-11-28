"""J1850 VPW adapter detection (pyserial list_ports) and classification."""
from __future__ import annotations

# USB VID:PID -> (chip, family). family: "obdlink" | "allpro" | "ftdi" | "clone" | "other"
USB_IDS = {
    (0x0403, 0x6015): ("FTDI FT230X/FT231X", "ftdi"),   # OBDLink SX / EX use FT-X bridges
    (0x0403, 0x6001): ("FTDI FT232R", "ftdi"),          # AllPro USB, many genuine FTDI cables
    (0x0403, 0x6010): ("FTDI FT2232", "ftdi"),
    (0x0403, 0x6014): ("FTDI FT232H", "ftdi"),
    (0x1A86, 0x7523): ("WCH CH340", "clone"),
    (0x1A86, 0x5523): ("WCH CH341", "clone"),
    (0x067B, 0x2303): ("Prolific PL2303", "clone"),
    (0x10C4, 0xEA60): ("SiLabs CP210x", "other"),
}

PROFILES = {
    "obdlink": {
        "name": "OBDLink (ScanTool STN11xx / STN21xx)",
        "pcmhammer_device": "ScanTool OBDLink (SX / EX / MX+)",
        "baud": [115200, 500000, 2000000],
        "note": "Best supported J1850 VPW interface for PCM Hammer. Open at 115200; PCM Hammer can switch "
                "the STN chip to 500000/2000000 bps for faster 4x VPW reads/writes. MX+ over Bluetooth works "
                "but USB (SX/EX) is more reliable for full 1 MB writes.",
        "grade": "recommended",
    },
    "allpro": {
        "name": "AllPro (AllPro USB / OBDX-style VPW adapter)",
        "pcmhammer_device": "AllPro",
        "baud": [115200, 500000],
        "note": "Fully supported by PCM Hammer, including 4x VPW. Use the USB version for writes.",
        "grade": "recommended",
    },
    "ftdi": {
        "name": "Genuine FTDI USB-serial bridge",
        "pcmhammer_device": "Select your adapter type manually (ScanTool / AllPro / AVT)",
        "baud": [115200, 500000, 2000000],
        "note": "FTDI bridge detected. If this is an OBDLink SX/EX or AllPro, choose that device in PCM "
                "Hammer. Set the FTDI latency timer to 1-2 ms on Windows for best throughput.",
        "grade": "ok",
    },
    "clone": {
        "name": "Generic USB-serial clone (CH340 / PL2303) — likely ELM327 clone",
        "pcmhammer_device": "Not recommended",
        "baud": [38400, 115200],
        "note": "Cheap ELM327 clones drop packets during 4x VPW block writes and can leave the PCM half-written "
                "(bricked). Fine for reading DTCs — do NOT use for flashing a P59.",
        "grade": "avoid",
    },
    "other": {
        "name": "Unknown serial device",
        "pcmhammer_device": "?",
        "baud": [115200],
        "note": "Not identified as an OBDLink/AllPro adapter.",
        "grade": "unknown",
    },
}

ELM_WARNING = ("Avoid cheap ELM327 clones (CH340/PL2303, \"v1.5\"/\"v2.1\" Bluetooth dongles): they cannot keep up "
               "with 4x J1850 VPW block transfers and drop packets mid-write. Use an OBDLink SX/EX/MX+ or AllPro.")


def classify(device: str, description: str = "", manufacturer: str = "", product: str = "",
             vid: int | None = None, pid: int | None = None, serial_number: str = "") -> dict:
    text = " ".join(x or "" for x in (description, manufacturer, product, serial_number)).lower()
    chip, family = USB_IDS.get((vid, pid), (None, None)) if vid is not None else (None, None)
    if any(k in text for k in ("obdlink", "scantool", "stn11", "stn21", "stn22", "stn1110", "stn2120")):
        family = "obdlink"
    elif "allpro" in text or "all pro" in text:
        family = "allpro"
    elif "elm327" in text or "elm 327" in text:
        family = "clone"
    elif family is None:
        family = "other"
    prof = PROFILES[family]
    return {
        "device": device,
        "description": description or "",
        "manufacturer": manufacturer or "",
        "product": product or "",
        "vid_pid": f"{vid:04X}:{pid:04X}" if vid is not None and pid is not None else None,
        "chip": chip,
        "family": family,
        "adapter": prof["name"],
        "pcmhammer_device": prof["pcmhammer_device"],
        "baud": prof["baud"],
        "note": prof["note"],
        "grade": prof["grade"],
    }


def scan() -> dict:
    try:
        from serial.tools import list_ports
    except Exception as e:  # pyserial missing
        return {"ports": [], "error": f"pyserial not available: {e}", "elm_warning": ELM_WARNING}
    ports = []
    for p in list_ports.comports():
        ports.append(classify(p.device, p.description, getattr(p, "manufacturer", "") or "",
                              getattr(p, "product", "") or "", p.vid, p.pid, getattr(p, "serial_number", "") or ""))
    order = {"recommended": 0, "ok": 1, "unknown": 2, "avoid": 3}
    ports.sort(key=lambda x: (order[x["grade"]], x["device"]))
    best = next((p for p in ports if p["grade"] == "recommended"), None)
    return {"ports": ports, "best": best, "elm_warning": ELM_WARNING}
