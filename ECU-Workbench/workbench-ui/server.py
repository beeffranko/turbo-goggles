"""ECU-Workbench local dashboard backend (FastAPI).

Run:  python server.py        ->  http://localhost:8080
Binds to 127.0.0.1 only. All file operations are confined to the workbench root.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

UI_DIR = Path(__file__).resolve().parent
ROOT = UI_DIR.parent
STATIC = UI_DIR / "static"
CONFIG_FILE = UI_DIR / "config.json"
IS_WIN = platform.system() == "Windows"

REPOS = {
    "ME7Sum": "ME7.5/tools/ME7Sum",
    "ecuxplot": "ME7.5/tools/ecuxplot",
    "HaniCore": "ME7.5/firmware-hanicore/HaniCore",
    "ms43 (XDFs + MS430069 bins)": "MS43/xdf-bins/ms43",
    "MS43X-Custom-Firmware": "MS43/flasher/MS43X-Custom-Firmware",
    "ms4x_flasher": "MS43/flasher/ms4x_flasher",
}

BROWSABLE = {
    "me7-backups": "ME7.5/backups",
    "me7-xdf-bins": "ME7.5/xdf-bins",
    "ms43-backups": "MS43/backups",
    "ms43-xdf-bins": "MS43/xdf-bins",
    "ms43x-firmware": "MS43/flasher/MS43X-Custom-Firmware",
    "hanicore": "ME7.5/firmware-hanicore",
}

DEFAULT_CONFIG = {
    "tunerpro": r"C:\Program Files (x86)\TunerPro RT\TunerPro.exe" if IS_WIN else "",
    "ms4x_flasher": r"C:\Program Files\MS4x Flasher\MS4x Flasher.exe" if IS_WIN else "/opt/ms4x-flasher/MS4x Flasher",
    "nefmoto": r"C:\Program Files (x86)\NefMoto\ME7 ECU Flasher\NefMotoECUFlasher.exe" if IS_WIN else "",
    "me7_95040": r"C:\ECU-Workbench\ME7.5\tools\me7_95040\me7_95040.exe" if IS_WIN else "",
    "ecuxplot": "",
    "me7sum": "",  # blank = auto-detect
}

# USB VID:PID -> (chip, description, family)
USB_IDS = {
    (0x0403, 0x6001): ("FT232R/FT232RL", "FTDI FT232R - classic K+DCAN / KKL / VAG-COM cable", "ftdi"),
    (0x0403, 0x6015): ("FT230X/FT231X", "FTDI FT-X series cable", "ftdi"),
    (0x0403, 0x6010): ("FT2232", "FTDI dual-channel", "ftdi"),
    (0x0403, 0x6014): ("FT232H", "FTDI FT232H", "ftdi"),
    (0x0403, 0xFA20): ("Ross-Tech", "Ross-Tech HEX-USB (VCDS) - not a raw serial cable", "ftdi"),
    (0x1A86, 0x7523): ("CH340", "WCH CH340 clone - often unreliable for bootmode timing", "clone"),
    (0x067B, 0x2303): ("PL2303", "Prolific PL2303 - avoid fakes; no latency timer", "clone"),
    (0x10C4, 0xEA60): ("CP210x", "Silicon Labs CP210x USB-UART", "other"),
}


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_FILE.exists():
        try:
            cfg.update(json.loads(CONFIG_FILE.read_text()))
        except Exception:
            pass
    return cfg


def safe_path(rel: str) -> Path:
    p = (ROOT / rel).resolve()
    if p != ROOT and ROOT not in p.parents:
        raise HTTPException(400, "path outside workbench")
    return p


def find_me7sum() -> str | None:
    cfg = load_config().get("me7sum")
    if cfg and Path(cfg).exists():
        return cfg
    base = ROOT / "ME7.5/tools"
    names = ["me7sum.exe"] if IS_WIN else ["me7sum"]
    for pattern in ["bin/{n}", "ME7Sum/build/*/bin/{n}", "ME7Sum/{n}", "ME7Sum-release/**/{n}"]:
        for n in names:
            for hit in base.glob(pattern.format(n=n)):
                if hit.is_file():
                    return str(hit)
    return shutil.which("me7sum")


def latency_timer(device: str) -> int | None:
    """Linux: read FTDI latency timer from sysfs."""
    name = Path(device).name
    f = Path(f"/sys/bus/usb-serial/devices/{name}/latency_timer")
    try:
        return int(f.read_text().strip())
    except Exception:
        return None


app = FastAPI(title="ECU Workbench")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/status")
def status():
    repos = []
    for name, rel in REPOS.items():
        p = ROOT / rel
        rev = None
        if (p / ".git").exists():
            try:
                rev = subprocess.run(["git", "-C", str(p), "rev-parse", "--short", "HEAD"],
                                     capture_output=True, text=True, timeout=5).stdout.strip()
            except Exception:
                rev = "?"
        repos.append({"name": name, "path": rel, "present": p.exists(), "rev": rev})
    cfg = load_config()
    tools = {k: bool(v) and Path(v).exists() for k, v in cfg.items() if k != "me7sum"}
    return {
        "root": str(ROOT), "os": platform.system(), "python": sys.version.split()[0],
        "repos": repos, "me7sum": find_me7sum(), "tools": tools, "config": cfg,
    }


@app.get("/api/ports")
def ports():
    try:
        from serial.tools import list_ports
    except ImportError:
        return {"error": "pyserial not installed (pip install pyserial)", "ports": []}
    out = []
    for p in list_ports.comports():
        info = USB_IDS.get((p.vid, p.pid)) if p.vid is not None else None
        desc = (p.description or "") + " " + (p.manufacturer or "")
        fam = info[2] if info else ("ftdi" if "FTDI" in desc.upper() else ("usb" if p.vid else "native"))
        if fam == "native" and not IS_WIN and Path(p.device).name.startswith("ttyS"):
            continue  # skip legacy motherboard ttyS* noise on Linux
        out.append({
            "device": p.device,
            "description": p.description,
            "manufacturer": p.manufacturer,
            "serial": p.serial_number,
            "vid": f"{p.vid:04X}" if p.vid is not None else None,
            "pid": f"{p.pid:04X}" if p.pid is not None else None,
            "chip": info[0] if info else None,
            "note": info[1] if info else None,
            "family": fam,
            "latency_ms": latency_timer(p.device) if not IS_WIN else None,
        })
    out.sort(key=lambda x: (x["family"] != "ftdi", x["device"]))
    return {"os": platform.system(), "ports": out, "scanned_at": time.time()}


@app.get("/api/files/{area}")
def files(area: str):
    if area not in BROWSABLE:
        raise HTTPException(404, "unknown area")
    base = safe_path(BROWSABLE[area])
    items = []
    if base.exists():
        for f in base.rglob("*"):
            if ".git" in f.parts or not f.is_file():
                continue
            if f.suffix.lower() not in {".bin", ".ori", ".xdf", ".adx", ".ini", ".hex", ".eep"}:
                continue
            items.append({"path": str(f.relative_to(ROOT)).replace("\\", "/"),
                          "size": f.stat().st_size, "mtime": f.stat().st_mtime})
    items.sort(key=lambda x: x["path"])
    return {"area": area, "base": BROWSABLE[area], "files": items}


@app.post("/api/upload/{area}")
async def upload(area: str, file: UploadFile = File(...)):
    if area not in ("me7-backups", "ms43-backups"):
        raise HTTPException(400, "uploads go to backups only")
    dest_dir = safe_path(BROWSABLE[area])
    dest_dir.mkdir(parents=True, exist_ok=True)
    name = Path(file.filename or "upload.bin").name
    dest = dest_dir / name
    if dest.exists():
        dest = dest_dir / f"{dest.stem}_{time.strftime('%Y%m%d-%H%M%S')}{dest.suffix}"
    dest.write_bytes(await file.read())
    return {"saved": str(dest.relative_to(ROOT)).replace("\\", "/"), "size": dest.stat().st_size}


class Me7SumReq(BaseModel):
    file: str
    fix: bool = False


@app.post("/api/me7sum")
def me7sum(req: Me7SumReq):
    exe = find_me7sum()
    if not exe:
        raise HTTPException(500, "me7sum not found - run setup, or set 'me7sum' in workbench-ui/config.json")
    src = safe_path(req.file)
    if not src.is_file():
        raise HTTPException(404, "file not found")
    cmd = [exe, "-v", str(src)]
    out_rel = None
    if req.fix:
        bdir = ROOT / "ME7.5/backups"
        bdir.mkdir(parents=True, exist_ok=True)
        dst = bdir / f"{src.stem}_csfixed_{time.strftime('%Y%m%d-%H%M%S')}.bin"
        cmd.append(str(dst))
        out_rel = str(dst.relative_to(ROOT)).replace("\\", "/")
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "me7sum timed out")
    return {"cmd": " ".join(f'"{c}"' if " " in c else c for c in cmd), "returncode": r.returncode,
            "stdout": r.stdout, "stderr": r.stderr,
            "output": out_rel if out_rel and (ROOT / out_rel).exists() else None}


class LaunchReq(BaseModel):
    tool: str
    file: str | None = None


@app.post("/api/launch")
def launch(req: LaunchReq):
    cfg = load_config()
    exe = cfg.get(req.tool)
    if not exe or not Path(exe).exists():
        raise HTTPException(404, f"'{req.tool}' not found at '{exe}'. Install it (see DOWNLOAD_LINKS.md) "
                                 f"or set its path in workbench-ui/config.json.")
    args = [exe]
    if req.file:
        args.append(str(safe_path(req.file)))
    kw = {"creationflags": 0x00000008} if IS_WIN else {"start_new_session": True}  # DETACHED_PROCESS
    subprocess.Popen(args, cwd=str(Path(exe).parent), **kw)
    return {"launched": args}


class ConfigReq(BaseModel):
    values: dict


@app.post("/api/config")
def save_config(req: ConfigReq):
    cfg = load_config()
    for k, v in req.values.items():
        if k in DEFAULT_CONFIG and isinstance(v, str):
            cfg[k] = v
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2))
    return cfg


@app.post("/api/open-folder")
def open_folder(req: LaunchReq):
    p = safe_path(req.file or ".")
    if IS_WIN:
        os.startfile(str(p))  # type: ignore[attr-defined]
    else:
        opener = shutil.which("xdg-open") or shutil.which("open")
        if not opener:
            raise HTTPException(500, "no file opener (xdg-open) available")
        subprocess.Popen([opener, str(p)], start_new_session=True)
    return {"opened": str(p)}


PINOUTS = STATIC / "data/pinouts.json"
PINOUTS_LOCAL = STATIC / "data/pinouts.local.json"


@app.get("/api/pinouts")
def get_pinouts():
    data = json.loads(PINOUTS.read_text())
    if PINOUTS_LOCAL.exists():
        try:
            for k, v in json.loads(PINOUTS_LOCAL.read_text()).items():
                if k in data and isinstance(v, list):
                    data[k]["rows"] = v
                    data[k]["edited"] = True
        except Exception:
            pass
    return data


class PinoutReq(BaseModel):
    table: str
    rows: list[dict]


@app.post("/api/pinouts")
def save_pinouts(req: PinoutReq):
    local = json.loads(PINOUTS_LOCAL.read_text()) if PINOUTS_LOCAL.exists() else {}
    local[req.table] = [{k: str(v) for k, v in r.items()} for r in req.rows]
    PINOUTS_LOCAL.write_text(json.dumps(local, indent=2))
    return {"saved": req.table, "rows": len(req.rows)}


app.mount("/static", StaticFiles(directory=STATIC), name="static")

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("WORKBENCH_PORT", "8080"))
    print(f"ECU Workbench -> http://localhost:{port}   (root: {ROOT})")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
