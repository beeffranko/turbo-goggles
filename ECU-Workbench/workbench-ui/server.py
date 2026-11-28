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
from fastapi.responses import FileResponse, StreamingResponse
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
    "C167BootTool": "ME7.5/tools/C167BootTool",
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


# ----------------------------------------------------------------------------
# Auto-downloader / setup manager (streaming NDJSON progress)
# ----------------------------------------------------------------------------
SETUP_REPOS = [
    ("ME7Sum",                "https://github.com/nyetwurk/ME7Sum.git",                "ME7.5/tools/ME7Sum"),
    ("HaniCore",              "https://github.com/MartinHani/HaniCore.git",            "ME7.5/firmware-hanicore/HaniCore"),
    ("ecuxplot",              "https://github.com/nyetwurk/ecuxplot.git",              "ME7.5/tools/ecuxplot"),
    ("ms43 (XDF + 430069)",   "https://github.com/ms4x-net/ms43.git",                  "MS43/xdf-bins/ms43"),
    ("MS43X-Custom-Firmware", "https://github.com/ms4x-net/MS43X-Custom-Firmware.git", "MS43/flasher/MS43X-Custom-Firmware"),
    ("ms4x_flasher",          "https://github.com/ms4x-net/ms4x_flasher.git",          "MS43/flasher/ms4x_flasher"),
    ("C167BootTool (ME7 boot mode, GPL-3)", "https://github.com/EcuProg7/C167BootTool.git", "ME7.5/tools/C167BootTool"),
]
# GitHub repos whose latest *release asset* we also try to pull (Windows binaries).
SETUP_RELEASES = [
    ("ME7Sum (release .exe)",   "nyetlabs/ME7Sum",                "ME7.5/tools/ME7Sum-release"),
    ("MS43X (release package)", "ms4x-net/MS43X-Custom-Firmware", "MS43/flasher/MS43X-release"),
    ("MS4X Flasher (release)",  "ms4x-net/ms4x_flasher",          "MS43/flasher/ms4x_flasher-release"),
]


def _git(args, cwd=None, timeout=300):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout)


def setup_stream():
    """Yield NDJSON lines describing each setup step."""
    def ev(**k):
        return json.dumps(k) + "\n"

    if not shutil.which("git"):
        yield ev(step="git", status="error", msg="git not found on PATH — install Git first")
        yield ev(done=True, ok=False)
        return

    total = len(SETUP_REPOS) + len(SETUP_RELEASES) + 2
    n = 0

    for name, url, rel in SETUP_REPOS:
        n += 1
        dest = ROOT / rel
        try:
            if (dest / ".git").exists():
                yield ev(step=name, status="running", msg=f"updating {rel}", pct=int(n / total * 100))
                r = _git(["-C", str(dest), "pull", "--ff-only", "-q"])
                ok = r.returncode == 0
                yield ev(step=name, status="ok" if ok else "warn",
                         msg="updated" if ok else "pull failed (local changes?) — kept existing clone")
            else:
                yield ev(step=name, status="running", msg=f"cloning {url}", pct=int(n / total * 100))
                dest.parent.mkdir(parents=True, exist_ok=True)
                r = _git(["clone", "--depth", "1", url, str(dest)])
                ok = r.returncode == 0
                yield ev(step=name, status="ok" if ok else "error",
                         msg="cloned" if ok else (r.stderr.strip()[-300:] or "clone failed"))
        except Exception as e:
            yield ev(step=name, status="error", msg=str(e)[:300])

    # Release assets — best-effort; blocked networks just report a warning.
    for name, repo, rel in SETUP_RELEASES:
        n += 1
        dest = ROOT / rel
        yield ev(step=name, status="running", msg=f"querying GitHub release for {repo}", pct=int(n / total * 100))
        try:
            import urllib.request
            req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest",
                                         headers={"User-Agent": "ecu-workbench", "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode())
            assets = data.get("assets", [])
            pick = None
            for a in assets:  # prefer win/zip/exe
                if any(t in a["name"].lower() for t in (".exe", "win", ".zip")):
                    pick = a
                    break
            pick = pick or (assets[0] if assets else None)
            if not pick:
                yield ev(step=name, status="warn", msg=f"no downloadable asset in {data.get('tag_name','latest')}")
                continue
            dest.mkdir(parents=True, exist_ok=True)
            out = dest / pick["name"]
            areq = urllib.request.Request(pick["browser_download_url"], headers={"User-Agent": "ecu-workbench"})
            with urllib.request.urlopen(areq, timeout=120) as resp, open(out, "wb") as f:
                shutil.copyfileobj(resp, f)
            if out.suffix.lower() == ".zip":
                try:
                    import zipfile
                    with zipfile.ZipFile(out) as z:
                        z.extractall(dest)
                except Exception:
                    pass
            yield ev(step=name, status="ok", msg=f"downloaded {pick['name']} ({data.get('tag_name','')})")
        except Exception as e:
            yield ev(step=name, status="warn",
                     msg=f"release not fetched ({str(e)[:120]}). Use DOWNLOAD_LINKS.md / in-browser download.")

    # Build me7sum on Unix
    n += 1
    yield ev(step="build me7sum", status="running", msg="building ME7Sum from source", pct=int(n / total * 100))
    if not IS_WIN and shutil.which("make") and shutil.which("gcc"):
        src = ROOT / "ME7.5/tools/ME7Sum"
        try:
            r = subprocess.run(["make"], cwd=str(src), capture_output=True, text=True, timeout=300)
            hit = list(src.glob("build/*/bin/me7sum"))
            if hit:
                (ROOT / "ME7.5/tools/bin").mkdir(parents=True, exist_ok=True)
                link = ROOT / "ME7.5/tools/bin/me7sum"
                try:
                    if link.exists() or link.is_symlink():
                        link.unlink()
                    link.symlink_to(hit[0])
                except Exception:
                    shutil.copy2(hit[0], link)
                yield ev(step="build me7sum", status="ok", msg=f"built {hit[0].name}")
            else:
                yield ev(step="build me7sum", status="warn",
                         msg="build failed — install libgmp-dev (sudo apt install libgmp-dev)")
        except Exception as e:
            yield ev(step="build me7sum", status="warn", msg=str(e)[:200])
    else:
        yield ev(step="build me7sum", status="warn",
                 msg="Windows / no toolchain — use ME7Sum-release .exe or run build.cmd")

    n += 1
    yield ev(step="verify", status="running", msg="verifying", pct=100)
    report = []
    for _, _, rel in SETUP_REPOS:
        p = ROOT / rel
        rev = _git(["-C", str(p), "rev-parse", "--short", "HEAD"]).stdout.strip() if (p / ".git").exists() else None
        report.append({"path": rel, "ok": bool(rev), "rev": rev})
    yield ev(step="verify", status="ok", msg="done", report=report)
    yield ev(done=True, ok=all(r["ok"] for r in report), me7sum=bool(find_me7sum()))


@app.post("/api/setup")
def api_setup():
    return StreamingResponse(setup_stream(), media_type="application/x-ndjson")


# ----------------------------------------------------------------------------
# Generic streaming command runner — whitelisted executables only
# ----------------------------------------------------------------------------
def _resolve_exe(token: str) -> str | None:
    cfg = load_config()
    aliases = {
        "me7sum": find_me7sum(),
        "me7_95040": cfg.get("me7_95040"),
        "nefmoto": cfg.get("nefmoto"),
        "hanicore_me7boot": sys.executable,  # python runs the .py
    }
    if token in aliases:
        return aliases[token]
    return None


class StreamCmdReq(BaseModel):
    argv: list[str]          # e.g. ["me7sum", "<file>", "<out>"]  — argv[0] is an alias
    cwd_root: bool = True    # run from workbench ROOT


@app.post("/api/run-stream")
def run_stream(req: StreamCmdReq):
    if not req.argv:
        raise HTTPException(400, "empty argv")
    exe = _resolve_exe(req.argv[0])
    if not exe:
        raise HTTPException(404, f"tool '{req.argv[0]}' is not configured. "
                                 f"Set its path in Overview → External tools, or run Setup.")
    if not Path(exe).exists() and shutil.which(exe) is None:
        raise HTTPException(404, f"'{req.argv[0]}' resolves to '{exe}' which does not exist.")
    # Resolve any argument that looks like a workbench-relative path, confining it to ROOT.
    args = [exe]
    for a in req.argv[1:]:
        if a.startswith("-") or a == "":
            args.append(a)
        elif "/" in a or "\\" in a or a.endswith((".bin", ".ori", ".hex")):
            args.append(str(safe_path(a)))
        else:
            args.append(a)

    def gen():
        yield json.dumps({"line": "$ " + " ".join(
            f'"{x}"' if " " in x else x for x in args)}) + "\n"
        try:
            proc = subprocess.Popen(args, cwd=str(ROOT) if req.cwd_root else None,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, bufsize=1)
        except Exception as e:
            yield json.dumps({"line": f"! failed to start: {e}", "done": True, "rc": -1}) + "\n"
            return
        for line in iter(proc.stdout.readline, ""):
            yield json.dumps({"line": line.rstrip("\n")}) + "\n"
        proc.wait()
        yield json.dumps({"done": True, "rc": proc.returncode}) + "\n"

    return StreamingResponse(gen(), media_type="application/x-ndjson")


# ----------------------------------------------------------------------------
# 95040 EEPROM patcher — TRANSPARENT, user-reviewable byte edits.
# Offsets/values are supplied by the client and echoed back; nothing is baked in
# as authoritative. A full before/after hex diff is returned for the user to
# verify against a known-good reference before writing anything to an ECU.
# ----------------------------------------------------------------------------
class EepromPatchReq(BaseModel):
    file: str
    edits: list[dict]        # [{"offset": "0x12", "value": "0x02"}, ...]
    out_name: str | None = None
    page_size: int = 0       # 0 = don't touch checksums; else len of each page
    checksum: str = "none"   # "none" | "sum16_le_last2" (sum of page == stored last 2 bytes)


def _parse_int(v) -> int:
    if isinstance(v, int):
        return v
    v = str(v).strip()
    return int(v, 16) if v.lower().startswith("0x") else int(v)


@app.post("/api/eeprom-patch")
def eeprom_patch(req: EepromPatchReq):
    src = safe_path(req.file)
    if not src.is_file():
        raise HTTPException(404, "file not found")
    data = bytearray(src.read_bytes())
    orig = bytes(data)
    applied = []
    for e in req.edits:
        off = _parse_int(e["offset"])
        val = _parse_int(e["value"]) & 0xFF
        if off < 0 or off >= len(data):
            raise HTTPException(400, f"offset {hex(off)} out of range (size {len(data)})")
        applied.append({"offset": hex(off), "old": f"0x{data[off]:02X}", "new": f"0x{val:02X}"})
        data[off] = val

    cs_report = []
    if req.page_size and req.checksum == "sum16_le_last2":
        ps = req.page_size
        for p0 in range(0, len(data), ps):
            page = data[p0:p0 + ps]
            if len(page) < 3:
                continue
            body = sum(page[:-2]) & 0xFFFF
            data[p0 + ps - 2] = body & 0xFF
            data[p0 + ps - 1] = (body >> 8) & 0xFF
            cs_report.append({"page": hex(p0), "sum16": f"0x{body:04X}"})

    out_dir = src.parent if "backups" in str(src.parent) else ROOT / "ME7.5/backups"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / (req.out_name or f"{src.stem}_patched_{time.strftime('%Y%m%d-%H%M%S')}.bin")
    out.write_bytes(data)

    # byte-level diff for the UI
    diff = [{"offset": hex(i), "old": f"0x{orig[i]:02X}", "new": f"0x{data[i]:02X}"}
            for i in range(min(len(orig), len(data))) if orig[i] != data[i]][:256]
    return {
        "output": str(out.relative_to(ROOT)).replace("\\", "/"),
        "size": len(data), "applied": applied, "checksum_pages": cs_report,
        "diff": diff, "diff_count": len(diff),
        "warning": "Offsets and checksum method are AS SUPPLIED and NOT verified by this app. "
                   "Compare this diff against a known-good immo-off reference for your exact "
                   "cluster/DME before writing. A wrong edit can brick the EEPROM.",
    }


# ----------------------------------------------------------------------------
# Real photos: user-supplied images per diagram slot + clickable pin markers,
# plus optional openly-licensed reference photos from Wikimedia Commons.
# ----------------------------------------------------------------------------
IMG_DIR = STATIC / "img"
USER_IMG = IMG_DIR / "user"
REF_IMG = IMG_DIR / "ref"
PHOTO_META = IMG_DIR / "photos.json"
PHOTO_SLOTS = {
    "me7_connector": "ME7.5 121-pin connector (harness side)",
    "me7_pcb": "ME7.5 opened PCB (top view)",
    "me7_flash": "29F800BB flash chip close-up (pin 1 dot + pin 24)",
    "ms43_connectors": "MS43 X60001 / X60004 connectors",
    "obd2": "OBD2 female port / cable",
}
IMG_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
# Commons search terms per slot (generic reference photos; may not match your exact unit)
REF_QUERIES = {
    "me7_pcb": "Bosch Motronic ME7 circuit board",
    "me7_flash": "AM29F800 TSOP flash",
    "me7_connector": "Bosch ECU 121 pin connector",
    "ms43_connectors": "Siemens MS43 DME",
    "obd2": "OBD-II connector",
}


def _photo_meta() -> dict:
    try:
        return json.loads(PHOTO_META.read_text())
    except Exception:
        return {}


def _save_photo_meta(m: dict):
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    PHOTO_META.write_text(json.dumps(m, indent=2))


@app.get("/api/photos")
def photos():
    meta = _photo_meta()
    out = {}
    for slot, title in PHOTO_SLOTS.items():
        m = meta.get(slot, {})
        img = m.get("file")
        if img and not (STATIC / img).exists():
            img = None
        out[slot] = {"title": title, "url": f"/static/{img}?v={int((STATIC / img).stat().st_mtime)}" if img else None,
                     "source": m.get("source", "user" if img else None), "credit": m.get("credit"),
                     "markers": m.get("markers", [])}
    return out


@app.post("/api/photos/{slot}")
async def upload_photo(slot: str, file: UploadFile = File(...)):
    if slot not in PHOTO_SLOTS:
        raise HTTPException(404, "unknown slot")
    ext = Path(file.filename or "").suffix.lower()
    if ext not in IMG_EXT:
        raise HTTPException(400, "image must be jpg/png/webp/gif")
    data = await file.read()
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(400, "image larger than 15 MB")
    USER_IMG.mkdir(parents=True, exist_ok=True)
    for old in USER_IMG.glob(slot + ".*"):
        old.unlink()
    dest = USER_IMG / f"{slot}{ext}"
    dest.write_bytes(data)
    meta = _photo_meta()
    meta[slot] = {"file": str(dest.relative_to(STATIC)).replace("\\", "/"), "source": "user",
                  "credit": None, "markers": []}
    _save_photo_meta(meta)
    return {"slot": slot, "saved": meta[slot]["file"]}


class MarkersReq(BaseModel):
    markers: list[dict]   # [{"x":0.42,"y":0.61,"label":"pin 24","color":"#f85149"}]


@app.post("/api/photos/{slot}/markers")
def save_markers(slot: str, req: MarkersReq):
    meta = _photo_meta()
    if slot not in meta:
        raise HTTPException(404, "no photo in this slot")
    clean = []
    for m in req.markers[:200]:
        try:
            clean.append({"x": max(0.0, min(1.0, float(m["x"]))), "y": max(0.0, min(1.0, float(m["y"]))),
                          "label": str(m.get("label", ""))[:60], "color": str(m.get("color", "#f85149"))[:16]})
        except Exception:
            continue
    meta[slot]["markers"] = clean
    _save_photo_meta(meta)
    return {"slot": slot, "markers": len(clean)}


@app.delete("/api/photos/{slot}")
def delete_photo(slot: str):
    meta = _photo_meta()
    m = meta.pop(slot, None)
    if m and m.get("file", "").startswith(("img/user/", "img/ref/")):
        f = STATIC / m["file"]
        if f.exists():
            f.unlink()
    _save_photo_meta(meta)
    return {"slot": slot, "removed": bool(m)}


def _strip_html(s: str) -> str:
    import re
    return re.sub(r"<[^>]+>", "", s or "").strip()


@app.post("/api/photos/{slot}/reference")
def fetch_reference(slot: str):
    """Search Wikimedia Commons for an openly licensed reference photo for this slot."""
    import urllib.parse
    import urllib.request
    if slot not in REF_QUERIES:
        raise HTTPException(404, "unknown slot")
    q = urllib.parse.urlencode({
        "action": "query", "format": "json", "generator": "search", "gsrnamespace": "6",
        "gsrsearch": REF_QUERIES[slot] + " filetype:bitmap", "gsrlimit": "5",
        "prop": "imageinfo", "iiprop": "url|extmetadata", "iiurlwidth": "1600"})
    hdr = {"User-Agent": "ecu-workbench/1.0 (local bench tool)"}
    try:
        with urllib.request.urlopen(urllib.request.Request(
                "https://commons.wikimedia.org/w/api.php?" + q, headers=hdr), timeout=20) as r:
            pages = json.loads(r.read().decode()).get("query", {}).get("pages", {})
    except Exception as e:
        raise HTTPException(502, f"Wikimedia Commons unreachable ({str(e)[:100]}). "
                                 f"Grab a photo in your browser and drop it on the panel instead.")
    results = sorted(pages.values(), key=lambda p: p.get("index", 99))
    for p in results:
        ii = (p.get("imageinfo") or [{}])[0]
        url = ii.get("thumburl") or ii.get("url")
        em = ii.get("extmetadata", {})
        lic = _strip_html(em.get("LicenseShortName", {}).get("value", ""))
        if not url or not lic:
            continue
        artist = _strip_html(em.get("Artist", {}).get("value", "")) or "unknown"
        ext = Path(urllib.parse.urlparse(url).path).suffix.lower()
        if ext not in IMG_EXT:
            continue
        REF_IMG.mkdir(parents=True, exist_ok=True)
        dest = REF_IMG / f"{slot}{ext}"
        with urllib.request.urlopen(urllib.request.Request(url, headers=hdr), timeout=60) as r:
            dest.write_bytes(r.read())
        meta = _photo_meta()
        meta[slot] = {"file": str(dest.relative_to(STATIC)).replace("\\", "/"), "source": "wikimedia",
                      "credit": {"title": p.get("title"), "artist": artist, "license": lic,
                                 "page": ii.get("descriptionurl")},
                      "markers": []}
        _save_photo_meta(meta)
        return {"slot": slot, "credit": meta[slot]["credit"]}
    raise HTTPException(404, "no openly licensed match found on Commons — drop your own photo instead")


# ----------------------------------------------------------------------------
# Sibling apps (TCU Workbench on :8081 by default) — shown as a header link when running
# ----------------------------------------------------------------------------
@app.get("/api/peers")
def peers():
    import urllib.request
    out = []
    for name, url in [("TCU Workbench", os.environ.get("TCU_WORKBENCH_URL", "http://localhost:8081"))]:
        up = False
        try:
            with urllib.request.urlopen(url.rstrip("/") + "/api/status", timeout=0.8) as r:
                up = r.status == 200
        except Exception:
            pass
        out.append({"name": name, "url": url, "up": up})
    return out


# Built-in map editor (TunerPro-style XDF viewer/editor)
sys.path.insert(0, str(UI_DIR))
import mapeditor  # noqa: E402

app.include_router(mapeditor.make_router(ROOT, safe_path))
import profiles as profiles_mod  # noqa: E402
app.include_router(profiles_mod.make_router(ROOT, safe_path))
import checksums as checksums_mod  # noqa: E402
app.include_router(checksums_mod.make_router(ROOT, safe_path, find_me7sum))
import flash as flash_mod  # noqa: E402
app.include_router(flash_mod.make_router(ROOT, safe_path, find_me7sum))

app.mount("/static", StaticFiles(directory=STATIC), name="static")

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("WORKBENCH_PORT", "8080"))
    print(f"ECU Workbench -> http://localhost:{port}   (root: {ROOT})")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
